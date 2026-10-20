"""Explicit, accounted DeepSeek no-think backend for RoleplayDoh check only."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import json
import os
import time

from modules.doctor_adapter.context import digest
from modules.doctor_adapter.api_cost import usage_from
from modules.patient_adapter.llm_runtime import strict_json, validate_schema
from modules.patient_adapter.routing import validate_roleplay_check_policy


def validate_policy(policy):
    return validate_roleplay_check_policy(policy)


class DeepSeekCheckBackend:
    def __init__(self, policy, *, client=None, request_guard=None):
        self.policy = validate_policy(policy)
        self.client, self.request_guard = client, request_guard

    def request(self, runtime, messages, *, schema, validator=None, allow_json_repair=False):
        from runshells.simulation.baseline_recovery_transport import serializable, EMPTY_JSON_CORRECTION
        p = self.policy
        if self.client is None:
            from openai import OpenAI
            key = os.environ.get(p['api_key_env'])
            if not key:
                raise ValueError('missing environment credential for RoleplayDoh check')
            self.client = OpenAI(api_key=key, base_url=p['base_url'], timeout=p['timeout_seconds'], max_retries=0)
        # Keep the original local check's exact logical prompt, including its
        # schema instruction; only the backend/JSON transport changes.
        logical = copy.deepcopy(messages) + [{'role': 'user', 'content':
            '只输出符合以下schema的JSON对象，不附加说明。未知信息不编造。'
            '根据之前的任务填写字段的实际取值，输出JSON实例，不要复述schema定义。\n'
            + json.dumps(schema, ensure_ascii=False)}]
        options = {'model': p['model'], 'temperature': p['temperature'], 'max_tokens': p['max_tokens'],
            'extra_body': {'thinking': p['thinking']}, 'response_format': {'type': 'json_object'}}
        empty_before, error = False, None
        for attempt in range(1, p['retry'] + 1):
            effective = copy.deepcopy(logical)
            if empty_before:
                effective.append({'role': 'user', 'content': EMPTY_JSON_CORRECTION})
            wire = {'messages': effective, **copy.deepcopy(options)}
            # Probe guard is outside retry handling: exhausted budget stops all
            # requests rather than spending the native retry allowance again.
            if self.request_guard:
                self.request_guard.before(wire)
            cid = f'{runtime.run_id}_call_{len(runtime.calls)+1:06d}'
            call = {'call_id': cid, 'run_id': runtime.run_id, 'meeting_id': runtime.meeting_id,
                'purpose': p['purpose'], 'attempt': attempt, 'runtime_kind': runtime.kind,
                'request_options': copy.deepcopy(options), 'route': 'api', 'base_url': p['base_url'],
                'routing_profile': 'hybrid_cost_v1+roleplaydoh_deepseek_nothink_check_v1',
                'route_reason': 'explicit_versioned_check_backend_override',
                'config_sha256': runtime.config_sha256, 'logical_config_retained': True,
                'effective_policy_sha256': digest(p), 'messages': copy.deepcopy(logical),
                'input_sha256': digest(logical), 'input_context': copy.deepcopy(runtime.input_context),
                'schema': copy.deepcopy(schema), 'started_at': datetime.now(timezone.utc).isoformat()}
            event = {'call_id': cid, 'meeting_id': runtime.meeting_id, 'purpose': p['purpose'],
                'route': 'api', 'endpoint': p['base_url'], 'effective_sdk_options': wire,
                'generation_policy_id': p['policy_id'], 'generation_budget_applied': True,
                'empty_json_format_correction': empty_before}
            started, received = time.monotonic(), False
            receipt = runtime.accounting.begin(function='runshells.simulation.roleplay_check_backend.DeepSeekCheckBackend.request',
                purpose=p['purpose'], model=p['model'], endpoint=p['base_url'], route='api', attempt=attempt,
                options=options, context={'meeting_id': runtime.meeting_id, 'generation_policy_id': p['policy_id']})
            try:
                response = self.client.chat.completions.create(**wire)
                event['response'] = serializable(response)
                fee = runtime.accounting.received(receipt, response)
                received = True
                usage = usage_from(response) or {}
                call.update(cost_event_id=fee['event_id'], cost_cny=fee['cost_cny'], cost_status=fee['cost_status'],
                    pricing=fee['pricing'], usage=usage, response_model=response.model)
                if self.request_guard:
                    self.request_guard.received(usage)
                if not response.choices:
                    raise ValueError('check backend returned no choices')
                choice, message = response.choices[0], response.choices[0].message
                raw = message.content
                call.update(raw_response=raw, finish_reason=choice.finish_reason)
                event.update(response_model=response.model, finish_reason=choice.finish_reason)
                details = usage.get('completion_tokens_details') or {}
                if (not response.model or response.model != p['model'] or getattr(message, 'reasoning_content', None)
                        or details.get('reasoning_tokens', usage.get('reasoning_tokens', 0))
                        or isinstance(raw, str) and '<think>' in raw.lower()):
                    raise ValueError('check backend violated no-think/model contract')
                if choice.finish_reason != 'stop':
                    raise ValueError('check backend output incomplete or truncated')
                if not isinstance(raw, str) or not raw.strip():
                    empty_before = True
                    raise ValueError('empty check backend JSON content')
                empty_before = False
                try:
                    value = strict_json(raw)
                except ValueError:
                    if not allow_json_repair:
                        raise
                    from json_repair import repair_json
                    repaired = repair_json(raw)
                    value = strict_json(repaired)
                    call.update(json_repaired=True, repaired_response=repaired)
                validate_schema(value, schema)
                if validator:
                    value = validator(value)
                call.update(status='success', parsed_response=value)
                runtime.accounting.validated(receipt, 'success')
                runtime.last_result = value
            except Exception as exc:
                if runtime.accounting.failed:
                    raise
                error = exc
                if received:
                    runtime.accounting.validated(receipt, 'failed', error=exc)
                else:
                    fee = runtime.accounting.received(receipt, error=exc)
                    call.update(cost_event_id=fee['event_id'], cost_cny=fee['cost_cny'], cost_status=fee['cost_status'])
                call.update(status='error', error=f'{type(exc).__name__}: {exc}')
                status = getattr(exc, 'status_code', None)
                call['non_retryable_http_status'] = status if status in {400, 401, 402, 403, 404, 422} else None
            finally:
                call['elapsed_seconds'] = time.monotonic() - started
                runtime.calls.append(call)
                for path, row in [(runtime.ledger_path, call), (runtime.wire_path, {**event,
                        'status': call.get('status', 'error'), 'error': call.get('error'),
                        'elapsed_seconds': call['elapsed_seconds']})]:
                    if path:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        with path.open('a') as handle:
                            handle.write(json.dumps(row, ensure_ascii=False)+'\n')
            if call['status'] == 'success':
                return value
            if call.get('non_retryable_http_status'):
                break
        raise RuntimeError('patient roleplaydoh.check: retries exhausted') from error
