"""R02 recovery: audited transport and explicit finite RoleplayDoh output budget.

Native PatientLLMRuntime retains schema validation, attempt counts, accounting,
model routing and acceptance. No hidden requests or reasoning-as-answer fallback.
PatientAct Response uses an explicit JSON envelope and official JSON-prefix
completion to avoid whitespace-only JSON-mode replies. Original logical input,
effective wire input and raw API response remain joined by patient call ID.
The known transmitted prefix is restored before the unchanged strict validator;
private API reasoning is never used as patient speech. No credentials are logged.
The versioned generation policy is separate from immutable original run configs.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
import time
from types import SimpleNamespace

from modules.doctor_adapter.context import digest
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.llm_runtime import PatientLLMRuntime

EMPTY_JSON_CORRECTION = (
    '上一尝试没有返回有效的JSON正文。请执行原任务并保留全部约束，在最终回答正文中直接输出'
    '符合以上schema的JSON对象实例，不要省略正文或只输出空白；不要把最终JSON仅放在思考内容中。'
)

# PatientAct's role instruction governs spoken content, while its native
# Response model also requires a private reasoning field. State the transport
# contract at the same priority as that instruction, without changing either.
PATIENTACT_RESPONSE_JSON_POLICY = 'patientact_response_json_prefix_v4'
PATIENTACT_RESPONSE_JSON_PREFIX = '{"reasoning":'
PATIENTACT_RESPONSE_JSON_ENVELOPE = (
    '\n\n输出接口约定（仅规定JSON封装，原病例、行为、信任和披露约束全部保留）：'
    '你的最终回答正文必须是符合末尾Response schema的JSON对象实例。'
    '上述“只说实际患者话语”“不要说出标签或推理”“第一人称”“通常1到3句话”'
    '均约束JSON中的content字段，不是要求省略JSON封装。'
    'reasoning字段填写原任务要求的私有推理，不作为患者话语展示；'
    'content字段填写实际患者回复，不能留空或用空白代替。'
    '格式示意（方括号内是字段含义，实际输出须按本轮任务生成）：'
    '{"reasoning":"[原任务的私有推理]","content":"[本轮实际患者话语]"}。'
    '不要输出schema定义、Markdown代码块或JSON之外的文字。'
)


def patientact_prefix_endpoint(endpoint):
    if endpoint.rstrip('/') not in ('https://api.deepseek.com', 'https://api.deepseek.com/v1'):
        raise ValueError('PatientAct prefix transport requires the official DeepSeek endpoint')
    return 'https://api.deepseek.com/beta'


def serializable(value):
    if hasattr(value, 'model_dump'):
        return value.model_dump(mode='json')
    if isinstance(value, dict):
        return {k: serializable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [serializable(v) for v in value]
    if isinstance(value, SimpleNamespace):
        return serializable(vars(value))
    return value


class WireClient:
    def __init__(self, client, runtime, route, endpoint, wire_path, *, max_stream_seconds=1200):
        self.client, self.runtime, self.route, self.endpoint = client, runtime, route, endpoint
        self.wire_path = Path(wire_path)
        self.max_stream_seconds = max_stream_seconds
        self.empty_signatures = set()
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def _progress(self, event, content, started, *, status='streaming'):
        atomic_json(self.wire_path.parent / 'transport_progress' / f"{event['call_id']}.json", {
            'call_id': event['call_id'], 'status': status, 'endpoint': self.endpoint,
            'elapsed_seconds': time.monotonic()-started, 'content_characters': len(content),
            'non_whitespace_characters': sum(not c.isspace() for c in content),
            'trailing_whitespace_characters': len(content)-len(content.rstrip()),
            'response_model': event.get('response_model'), 'finish_reason': event.get('finish_reason')})

    def create(self, **options):
        wire = copy.deepcopy(options)
        signature = digest(options)
        policy = self.runtime.generation_policy
        purpose = self.runtime.wire_purpose
        envelope_applied = (self.route == 'api' and purpose == 'patientact.Response'
                            and options.get('response_format', {}).get('type') == 'json_object')
        if envelope_applied:
            if not wire['messages'] or wire['messages'][0]['role'] != 'system':
                raise ValueError('PatientAct JSON envelope requires original leading system instruction')
            wire['messages'][0]['content'] += PATIENTACT_RESPONSE_JSON_ENVELOPE
            # The beta prefix API returns a continuation, not the prefix itself.
            # No values are supplied here, only syntax for the original schema.
            wire.pop('response_format')
        budget_applied = (self.route == 'local' and policy is not None
                          and purpose in policy['purposes'])
        if budget_applied:
            requested = wire.get('max_tokens')
            wire['max_tokens'] = min(requested, policy['local_max_tokens']) if requested else policy['local_max_tokens']
        corrected = (self.route == 'api' and options.get('response_format', {}).get('type') == 'json_object'
                     and signature in self.empty_signatures)
        if corrected:
            wire['messages'].append({'role': 'user', 'content': EMPTY_JSON_CORRECTION})
        if envelope_applied:
            wire['messages'].append({'role':'assistant', 'content':PATIENTACT_RESPONSE_JSON_PREFIX, 'prefix':True})
        streaming = self.route == 'local' and options.get('response_format', {}).get('type') == 'json_schema'
        if streaming:
            wire.update(stream=True, stream_options={'include_usage': True})
        event = {'call_id': f'{self.runtime.run_id}_call_{len(self.runtime.calls)+1:06d}',
                 'meeting_id': self.runtime.meeting_id, 'route': self.route, 'endpoint': self.endpoint,
                 'logical_request_sha256': signature, 'effective_sdk_options': copy.deepcopy(wire),
                 'empty_json_format_correction': corrected, 'local_json_streaming': streaming,
                 'response_json_envelope_policy_id': PATIENTACT_RESPONSE_JSON_POLICY if envelope_applied else None,
                 'response_json_transport': 'beta_json_prefix_strict_native_validation' if envelope_applied else None,
                 'purpose': purpose, 'generation_policy_id': policy['policy_id'] if budget_applied else None,
                 'generation_budget_applied': budget_applied}
        started = time.monotonic()
        stream = None
        content = ''
        try:
            if streaming:
                stream = self.client.chat.completions.create(**wire)
                parts, usage, response_id, model, finish = [], None, None, None, None
                last_progress = 0
                for chunk in stream:
                    if time.monotonic()-started > self.max_stream_seconds:
                        raise TimeoutError('local JSON stream exceeded bounded wall time')
                    response_id = chunk.id or response_id
                    model = chunk.model or model
                    event['response_model'] = model
                    if getattr(chunk, 'usage', None) is not None:
                        usage = chunk.usage
                    for choice in chunk.choices:
                        if choice.index != 0:
                            raise ValueError('unexpected multiple choices in native patient stream')
                        delta = getattr(choice.delta, 'content', None)
                        if delta is not None:
                            if not isinstance(delta, str):
                                raise TypeError('non-text native patient stream delta')
                            parts.append(delta)
                        if choice.finish_reason:
                            finish = choice.finish_reason
                    if time.monotonic()-last_progress >= 5:
                        content = ''.join(parts)
                        self._progress(event, content, started)
                        last_progress = time.monotonic()
                content = ''.join(parts)
                event['finish_reason'] = finish
                if finish is None:
                    raise ValueError('native patient stream ended without a finish reason')
                response = SimpleNamespace(id=response_id, model=model, usage=usage,
                    choices=[SimpleNamespace(index=0, finish_reason=finish,
                        message=SimpleNamespace(role='assistant', content=content))])
            else:
                response = self.client.chat.completions.create(**wire)
            event['response'] = serializable(response)
            if envelope_applied and response.choices:
                raw = response.choices[0].message.content
                # Accept full-object responses too; the API currently returns
                # just the continuation. Reattach exactly the sent syntax,
                # never infer fields from reasoning, prose or partial JSON.
                if isinstance(raw, str) and raw.strip() and not raw.lstrip().startswith('{'):
                    restored = PATIENTACT_RESPONSE_JSON_PREFIX + raw
                    response = SimpleNamespace(id=response.id,model=response.model,usage=response.usage,
                        choices=[SimpleNamespace(index=0,finish_reason=response.choices[0].finish_reason,
                            message=SimpleNamespace(role='assistant',content=restored))])
                    event.update(json_prefix_reconstructed=True,native_response_content=restored)
            choices = response.choices
            empty = not choices or not isinstance(choices[0].message.content, str) or not choices[0].message.content.strip()
            if empty:
                self.empty_signatures.add(signature)
            else:
                self.empty_signatures.discard(signature)
            event.update(status='received', empty_content=empty, response_model=response.model,
                         finish_reason=choices[0].finish_reason if choices else None)
            self.runtime.wire_last_result = {'call_id': event['call_id'], 'purpose': purpose,
                'finish_reason': event['finish_reason'], 'generation_budget_applied': budget_applied,
                'response_json_transport':event['response_json_transport']}
            return response
        except BaseException as exc:
            event.update(status='error', error=f'{type(exc).__name__}: {exc}', partial_content=content)
            raise
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception as exc:
                    event['stream_close_error'] = f'{type(exc).__name__}: {exc}'
                self._progress(event, content, started, status=event.get('status', 'error'))
            event['elapsed_seconds'] = time.monotonic()-started
            self.wire_path.parent.mkdir(parents=True, exist_ok=True)
            with self.wire_path.open('a', encoding='utf-8') as handle:
                handle.write(json.dumps(event, ensure_ascii=False)+'\n')


class RecoveryPatientRuntime(PatientLLMRuntime):
    def __init__(self, *args, wire_path, generation_policy=None, check_backend_policy=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.wire_path = Path(wire_path)
        self.wire_clients = {}
        self.generation_policy = copy.deepcopy(generation_policy)
        self.wire_purpose, self.wire_last_result = None, None
        self.check_backend = None
        if check_backend_policy is not None:
            from runshells.simulation.roleplay_check_backend import DeepSeekCheckBackend
            self.check_backend = DeepSeekCheckBackend(check_backend_policy)
        if self.generation_policy is not None:
            policy = self.generation_policy
            if (policy.get('schema_version') != 1 or policy.get('baseline_id') != 'roleplaydoh'
                    or policy.get('policy_id') != 'roleplaydoh_local_output_budget_v1'
                    or type(policy.get('local_max_tokens')) is not int or policy['local_max_tokens'] != 8192
                    or policy.get('purposes') != ['roleplaydoh.draft', 'roleplaydoh.check']
                    or policy.get('reject_structured_length_finish') is not True):
                raise ValueError('invalid explicit RoleplayDoh generation budget policy')

    def _request(self, messages, *, purpose, schema=None, validator=None, allow_json_repair=False):
        if purpose == 'roleplaydoh.check' and self.check_backend is not None:
            return self.check_backend.request(self, messages, schema=schema, validator=validator,
                allow_json_repair=allow_json_repair)
        previous = self.wire_purpose
        self.wire_purpose = purpose
        def accept(value):
            result = self.wire_last_result or {}
            if (purpose == 'patientact.Response' and result.get('response_json_transport')
                    and result.get('finish_reason') != 'stop'):
                raise ValueError('PatientAct prefix response ended without a complete stop')
            if (schema is not None and result.get('purpose') == purpose
                    and result.get('generation_budget_applied') and result.get('finish_reason') == 'length'):
                raise ValueError('structured native output truncated at generation budget')
            return validator(value) if validator else value
        try:
            return super()._request(messages, purpose=purpose, schema=schema,
                validator=accept if schema is not None else validator, allow_json_repair=allow_json_repair)
        finally:
            self.wire_purpose = previous

    def _get_client(self, route, endpoint):
        if route == 'api' and self.wire_purpose == 'patientact.Response':
            endpoint = patientact_prefix_endpoint(endpoint)
        key = route, endpoint
        if key not in self.wire_clients:
            self.wire_clients[key] = WireClient(super()._get_client(route, endpoint), self, route, endpoint, self.wire_path)
        return self.wire_clients[key]
