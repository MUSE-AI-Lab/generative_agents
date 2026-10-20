"""Standalone SDK transport retaining the existing model's prompt/options rules."""
from __future__ import annotations

import time

from modules.model.llm_model import OpenAILLMModel, prepare_prompt_for_model, strip_qwen_think_tags
from modules.model.endpoint_pool import next_endpoint
from .api_cost import AgentCostLedger


class AccountedOpenAIModel(OpenAILLMModel):
    def __init__(self, config, ledger=None, route=None):
        self.accounting = ledger or AgentCostLedger(actor="doctor")
        self.route = route or "explicit"
        self.last_cost_event = None
        super().__init__(config)

    def setup(self, config):
        from openai import OpenAI
        return {url: OpenAI(api_key=self._api_key, base_url=url, timeout=self._request_timeout_seconds,
                           max_retries=0) for url in self._endpoint_urls}

    def completion(self, prompt, retry=None, callback=None, failsafe=None, caller="llm_normal", temperature=.5, response_schema=None):
        attempts = retry or self._default_retry
        self._meta_responses = []
        self._summary.setdefault(caller, [0, 0, 0])
        for attempt in range(1, attempts + 1):
            self._active_base_url = next_endpoint(self._endpoint_config, self._endpoint_urls)
            thinking, effort = self._reasoning_options_for_caller(caller)
            wire = {"model": self._model, "temperature": temperature,
                    "messages": [{"role":"user", "content":prepare_prompt_for_model(prompt, self._model)}]}
            if thinking is not None: wire["extra_body"] = {"thinking":thinking}
            if effort is not None: wire["reasoning_effort"] = effort
            if "qwen3" in self._model.lower():
                # Preserve the existing non-thinking prompt intent on actual vLLM.
                wire.setdefault("extra_body", {})["chat_template_kwargs"] = {"enable_thinking":False}
            if response_schema:
                # DeepSeek supports JSON object mode; local vLLM supports schemas.
                wire["response_format"] = ({"type": "json_schema", "json_schema": {
                    "name": "doctor_decision", "schema": response_schema}}
                    if "qwen3" in self._model.lower() else {"type": "json_object"})
            event = self.accounting.begin(function="modules.doctor_adapter.accounted_model.AccountedOpenAIModel.completion",
                purpose=caller, model=self._model, endpoint=self._active_base_url, route=self.route,
                attempt=attempt, options=wire)
            try:
                response = self._handle[self._active_base_url].chat.completions.create(**wire)
            except Exception as exc:
                self.last_cost_event = self.accounting.received(event, error=exc)
                if getattr(exc, "status_code", None) in {400,401,402,403,404,422}: break
                if attempt < attempts: time.sleep(5)
                continue
            self.last_cost_event = self.accounting.received(event, response)
            try:
                text = response.choices[0].message.content if response.choices else None
                if not isinstance(text,str) or not text.strip(): raise ValueError("empty doctor completion")
                text = strip_qwen_think_tags(text).strip()
                self._meta_responses.append(text)
                self._summary["total"][0] += 1; self._summary[caller][0] += 1
                value = callback(text) if callback else text
                if value is None: raise ValueError("doctor callback returned no value")
            except Exception as exc:
                self.accounting.validated(event,"failed",error=exc)
                if attempt < attempts: time.sleep(5)
                continue
            self.accounting.validated(event,"success")
            self._summary["total"][1] += 1; self._summary[caller][1] += 1
            return value
        self._summary["total"][2] += 1; self._summary[caller][2] += 1
        return failsafe
