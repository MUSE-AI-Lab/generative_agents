"""Use existing model CLASSES, never the workspace-overriding old factory."""
from __future__ import annotations

import copy
import json
import os
import re
from collections import deque
from pathlib import Path


def parse_json(text):
    value = str(text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```(?:json)?\s*|\s*```$", "", value)
    decoder = json.JSONDecoder()
    for index, char in enumerate(value):
        if char == "{":
            try:
                payload, _ = decoder.raw_decode(value[index:])
                if isinstance(payload, dict):
                    return payload
            except ValueError:
                continue
    raise ValueError("LLM response contains no JSON object")


def resolve_client_config(config):
    result = copy.deepcopy(config)
    env_name = result.pop("api_key_env", "")
    if env_name:
        result["api_key"] = os.environ.get(env_name, "")
    if not result.get("api_key"):
        raise ValueError(f"missing credential for {env_name or result.get('base_url', '')}")
    for key in ("provider", "model", "base_url"):
        if not result.get(key):
            raise ValueError(f"missing explicit LLM {key}")
    return result


def create_adapter_llm(config, *, accounting=None, route=None):
    from modules.model.llm_model import OllamaLLMModel
    from .accounted_model import AccountedOpenAIModel
    resolved = resolve_client_config(config)
    classes = {"openai": AccountedOpenAIModel, "ollama": OllamaLLMModel}
    if resolved["provider"] not in classes:
        raise ValueError("unsupported adapter LLM provider")
    if resolved["provider"] == "openai":
        return AccountedOpenAIModel(resolved, accounting, route)
    return classes[resolved["provider"]](resolved)


class LLMRuntime:
    kind = "live"

    def __init__(self, config):
        self.config = copy.deepcopy(config["llm"])
        self.clients = {}
        self.last_call = {}
        self.calls = []
        self.accounting_scope = None
        self.accounting = None

    def bind_accounting_scope(self, run_id, experiment_dir):
        from .api_cost import AgentCostLedger
        self.accounting_scope = (run_id, str(Path(experiment_dir).resolve()))
        self.accounting = AgentCostLedger(run_id, experiment_dir, actor="doctor")
        for client in self.clients.values():
            if hasattr(client, "accounting"): client.accounting = self.accounting

    def set_accounting_context(self, **context):
        if self.accounting is not None: self.accounting.context.update(context)

    def _check_accounting_scope(self):
        inherited = os.getenv("GA_API_COST_RUN_NAME", "")
        if not inherited:
            return
        actual = (inherited, str(Path(os.getenv("GA_API_COST_EXPERIMENT_DATA_ROOT", "")).resolve()))
        if self.accounting_scope != actual or os.getenv("GA_API_COST_PHASE") != "simulation":
            raise RuntimeError("inherited API ledger scope is not this standalone run; use an explicitly scoped independent process")

    def _completion(self, prompt, *, caller, route, retry=None, callback=None, schema=None):
        self._check_accounting_scope()
        if route not in {"think", "forced"}:
            raise ValueError("unknown LLM route")
        if route not in self.clients:
            self.clients[route] = create_adapter_llm(self.config[route], accounting=self.accounting, route=route)
            if self.accounting is None:
                self.accounting = getattr(self.clients[route], "accounting", None)
        options = self.config[route]
        extra = {"response_schema": schema} if schema and options["provider"] == "openai" else {}
        result = self.clients[route].completion(
            prompt=prompt, caller=caller, retry=retry or options["retry"], callback=callback,
            failsafe=None, temperature=options.get("temperature", 0.5), **extra,
        )
        self.last_call = {"route": "think_llm" if route == "think" else "forced_llm", "caller": caller,
                          "model": options["model"], "base_url": options["base_url"], "fallback": False}
        event = getattr(self.clients[route], "last_cost_event", None)
        if event:
            self.last_call.update(base_url=event.get("endpoint", options["base_url"]),
                                  cost_event_id=event["event_id"], cost_cny=event["cost_cny"], cost_status=event["cost_status"])
        self.calls.append(copy.deepcopy(self.last_call))
        if result is None or result == "":
            raise RuntimeError(f"{caller}: retries exhausted with no valid response")
        return result

    def json(self, prompt, *, caller, route="think", retry=None, schema=None):
        from .structured import strict_parse, validate
        callback = (lambda text: validate(strict_parse(text), schema)) if schema else parse_json
        return self._completion(prompt, caller=caller, route=route, retry=retry, callback=callback, schema=schema)

    def text(self, prompt, *, caller, route="think", retry=None, callback=None):
        return self._completion(prompt, caller=caller, route=route, retry=retry, callback=callback)

    def describe(self):
        return {"kind": self.kind, "options": {route: {k: v for k, v in options.items() if k != "api_key"}
                                                for route, options in self.config.items()}}


class ScriptedRuntime:
    """Deterministic plumbing fixture, never a clinical/model validation result."""
    kind = "scripted"

    def __init__(self, responses=None):
        self.responses = {key: deque(values) for key, values in (responses or {}).items()}
        self.calls = []
        self.last_call = {}

    def _call(self, prompt, caller, route):
        self.last_call = {"route": "scripted", "requested_route": route, "caller": caller, "fallback": False}
        self.calls.append({**self.last_call, "prompt_text": prompt})
        if caller in self.responses and self.responses[caller]:
            value = self.responses[caller].popleft()
            if isinstance(value, Exception):
                raise value
            return copy.deepcopy(value)
        if caller == "cbt_state_tracker":
            return {"emotion_level": "medium", "engagement": "medium", "resistance": False,
                    "problem_clarity": "vague", "risk_level": "none"}
        if caller == "cbt_session_task_planner":
            goals = re.findall(r"^- \d+\. \[([^]]+)\].*：(无进展|部分完成|完成)$", prompt, re.M)
            pending = [(key, status) for key, status in goals if status != "完成"]
            latest = prompt.split("<患者最新回复>")[-1].split("</患者最新回复>")[0].strip()
            updates = [{"subgoal_id": pending[0][0], "status": "completed"}] if pending and latest else []
            return {"subgoal_updates": updates, "next_subgoal_id": pending[0][0] if pending else "准备收尾"}
        if caller == "cbt_minimal_dialog_judge":
            output = {"turn_goal": "承接患者的具体表达并共同确定一个可行的小步骤", "terminate": False}
            if "<终止规则>" in prompt:
                output = {"turn_goal": "简短整合本次理解并安排下一步", "terminate": True}
            return output
        if caller == "cbt_response_strategy_selector":
            enums = re.findall(r'"enum": (\[[^\n]*?\])', prompt)
            if len(enums) >= 2:
                primary, micro = (json.loads(x) for x in enums[-2:])
                return {"primary_strategy": "support_stabilize" if "support_stabilize" in primary else primary[0],
                        "micro_skill": "validation" if "validation" in micro else micro[0]}
            return {}
        if caller == "consult_history_gate":
            return {"need_retrieval": "上次" in prompt, "query": "上次会谈", "reason": "scripted fixture"}
        if caller.startswith("generate_chat"):
            return "谢谢你告诉我这些。我们一起把这个想法和眼前的事实分开，先找一个可行的小步骤。"
        return "这是仅用于离线接口验证的会谈摘要；具体患者材料请以本场原文为准。"

    def json(self, prompt, *, caller, route="think", retry=None, schema=None):
        value = self._call(prompt, caller, route)
        if schema:
            from .structured import strict_parse, validate
            return validate(strict_parse(value) if isinstance(value, str) else value, schema)
        return parse_json(value) if isinstance(value, str) else value

    def text(self, prompt, *, caller, route="think", retry=None, callback=None):
        value = self._call(prompt, caller, route)
        # Script fixtures can supply already-decoded doctor speech.
        return str(value)

    def describe(self):
        return {"kind": self.kind, "clinical_validation": False}
