"""Local/API scoring transport with explicit options, independent of generation."""
import json
import time
import uuid
from pathlib import Path
from datetime import datetime, timezone

from modules.doctor_adapter.context import digest
from modules.doctor_adapter.api_cost import append, usage_from


class APIEvaluationJudge:
    def __init__(self, base_url, model, *, api_key_env="PATIENTHUB_API_KEY", max_tokens=8192, timeout=120, ledger=None):
        if 'api.deepseek.com' in base_url:
            raise ValueError('DeepSeek evaluation uses deepseek_judge/run_judge.py with explicit no-think and same-Judge ESC; this legacy local-Judge route cannot supply that provenance')
        import os
        from openai import OpenAI
        self.client = OpenAI(base_url=base_url, api_key=os.environ.get(api_key_env, "EMPTY"), timeout=timeout, max_retries=0)
        self.model, self.max_tokens = model, max_tokens
        self.ledger = Path(ledger) if ledger else None
        self.base_url = base_url

    def _create(self, kind, **request):
        started = time.monotonic()
        event = {'event_id':uuid.uuid4().hex, 'purpose':kind, 'model':request.get('model',self.model),
            'endpoint':self.base_url, 'input_sha256':digest(request.get('messages',[])),
            'started_at':datetime.now(timezone.utc).isoformat()}
        event['request_parameters']={k:request[k] for k in ('temperature','max_tokens','seed','extra_body','response_format') if k in request}
        try:
            response = self.client.chat.completions.create(**request)
            event.update(status='received', usage=usage_from(response),
                response_model=response.model, finish_reason=response.choices[0].finish_reason if response.choices else None)
            return response
        except Exception as exc:
            event.update(status='error', error=f'{type(exc).__name__}: {exc}', usage=None)
            raise
        finally:
            event['elapsed_seconds'] = time.monotonic()-started
            if self.ledger: append(self.ledger,event)

    def request(self, request):
        request = dict(request)
        template = request.pop("chat_template_kwargs", None)
        if template is not None:
            request["extra_body"] = {"chat_template_kwargs": template}
        response = self._create('patienthub', **request)
        # The existing PatientHub validator checks choices/finish_reason itself.
        return response.model_dump(mode="json")

    def text(self, prompt, kind=None):
        options={'model':self.model, 'temperature':0, 'max_tokens':self.max_tokens,
            'messages':[{"role":"user","content":prompt}],
            'extra_body':{"chat_template_kwargs":{"enable_thinking":False}}}
        if kind=='state':
            # Match the historical conformity CLI's judge transport exactly.
            options.update(max_tokens=600,response_format={'type':'json_object'},messages=[
                {'role':'system','content':'你是离线心理语言研究编码员。严格执行用户指定的 JSON schema。不要回显输入资料或解释过程。'},
                {'role':'user','content':prompt+'\n/nothink'}])
        if kind in {'ptc', 'emotion'}:
            from humanlike_validation.psi_bench_eval import LABELS
            options['response_format'] = {'type': 'json_schema', 'json_schema': {
                'name': 'expression_label', 'schema': {'type': 'object',
                    'properties': {'label': {'type': 'string', 'enum': list(LABELS[kind])}},
                    'required': ['label'], 'additionalProperties': False}}}
        response = self._create(kind or 'static', **options)
        if not response.choices:
            raise ValueError('empty local judge reply')
        if response.choices[0].finish_reason=='length':
            # The existing longitudinal evaluator recognizes this sentinel.
            raise ValueError('truncated local judge reply')
        return response.choices[0].message.content
