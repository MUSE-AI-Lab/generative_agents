"""Explicit patient transport, structured contract validation and request audit.

No workspace forced resolver; no global credentials/config mutation. JSON mode
is an explicit transport adaptation of native tools, not a deleted method step.
"""
from __future__ import annotations

import copy
import json
import os
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from modules.doctor_adapter.context import digest
from .routing import ALL_PURPOSE_ROUTES, ROUTING_PROFILE, validate_llm_config
from modules.doctor_adapter.api_cost import AgentCostLedger, usage_from
from modules.model.endpoint_pool import next_endpoint, resolve_endpoint_urls


def strict_json(text):
    if isinstance(text, dict):
        return copy.deepcopy(text)
    def unique(pairs):
        value = {}
        for k, v in pairs:
            if k in value:
                raise ValueError("duplicate response JSON key")
            value[k] = v
        return value
    value = json.loads(text, object_pairs_hook=unique,
                       parse_constant=lambda x: (_ for _ in ()).throw(ValueError("nonfinite JSON")))
    if not isinstance(value, dict):
        raise ValueError("structured response must be a JSON object")
    return value


def validate_schema(value, schema, root=None):
    """Validate native tool arguments; Pydantic output models validate themselves."""
    root = root or schema
    if "$ref" in schema:
        node = root
        for p in schema["$ref"].removeprefix("#/").split("/"):
            node = node[p]
        return validate_schema(value, node, root)
    if "anyOf" in schema:
        for choice in schema["anyOf"]:
            try:
                validate_schema(value, choice, root)
                return
            except (TypeError, ValueError):
                pass
        raise ValueError("response did not match any schema alternative")
    expected = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int,
             "number": (int, float), "boolean": bool, "null": type(None)}
    if expected in types and (not isinstance(value, types[expected]) or
                              expected in {"integer", "number"} and isinstance(value, bool)):
        raise TypeError(f"expected response {expected}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("response outside native enum")
    if "const" in schema and value != schema["const"]:
        raise ValueError("response differs from native constant")
    if isinstance(value, dict):
        if set(schema.get("required", [])) - set(value):
            raise ValueError("missing required native response field")
        for key, child in schema.get("properties", {}).items():
            if key in value:
                validate_schema(value[key], child, root)
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", float("inf")):
            raise ValueError("native response list length violated")
        for item in value:
            validate_schema(item, schema.get("items", {}), root)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", -float("inf")) or value > schema.get("maximum", float("inf")):
            raise ValueError("native numeric response outside range")


class PatientLLMRuntime:
    kind = "live"

    def __init__(self, config, *, run_id, ledger_path=None, clients=None):
        self.config = validate_llm_config(config)
        self.config_sha256 = digest(self.config)
        self.clients = dict(clients or {})
        if set(self.clients) - {"api", "local"}:
            raise ValueError("unknown injected patient client route")
        self.endpoint_urls = {route: resolve_endpoint_urls(options)
                              for route, options in self.config["routes"].items()}
        self.endpoint_clients = {}
        self.run_id, self.ledger_path = run_id, Path(ledger_path) if ledger_path else None
        self.calls, self.meeting_id = [], ""
        if self.ledger_path and self.ledger_path.exists():
            prior = [json.loads(x) for x in self.ledger_path.read_text().splitlines() if x.strip()]
            if any(x.get("run_id") != run_id for x in prior):
                raise ValueError("patient API ledger belongs to another run")
            if any(x.get("config_sha256") != self.config_sha256 or x.get("runtime_kind") != self.kind for x in prior):
                raise ValueError("patient ledger routing/config identity changed")
            self.calls = prior
        self.last_result = None
        self.input_context = {}
        root = (self.ledger_path.parent.parent.parent if self.ledger_path.parent.parent.name == "api_cost"
                else self.ledger_path.parent) if self.ledger_path else None
        self.accounting = AgentCostLedger(run_id, root, actor="patient")

    def bind_accounting_scope(self, experiment_root, **context):
        self.accounting = AgentCostLedger(self.run_id, experiment_root, actor="patient", context=context)

    def route_for(self, purpose):
        if purpose not in self.config["purpose_routes"]:
            raise ValueError(f"unregistered patient purpose: {purpose}")
        return self.config["purpose_routes"][purpose]

    def model_for(self, purpose):
        return self.config["routes"][self.route_for(purpose)]["model"]

    def _get_client(self, route, endpoint):
        if route in self.clients:
            # Route-wide fakes remain supported; endpoint maps exercise the real
            # routing without creating SDK clients or opening any connections.
            injected = self.clients[route]
            return injected[endpoint] if isinstance(injected, dict) else injected
        key = (route, endpoint)
        if key not in self.endpoint_clients:
            from openai import OpenAI
            cfg = self.config["routes"][route]
            api_key = os.environ.get(cfg["api_key_env"], "") if cfg.get("api_key_env") else cfg.get("api_key", "EMPTY")
            if not api_key:
                raise ValueError(f"missing patient {route} credential environment variable")
            self.endpoint_clients[key] = OpenAI(api_key=api_key, base_url=endpoint,
                                               timeout=cfg["timeout_seconds"], max_retries=0)
        return self.endpoint_clients[key]

    def _request(self, messages, *, purpose, schema=None, validator=None, allow_json_repair=False):
        route = self.route_for(purpose)
        cfg = self.config["routes"][route]
        messages = copy.deepcopy(messages)
        if schema is not None:
            instruction = "只输出符合以下schema的JSON对象，不附加说明。未知信息不编造。"
            if route == "local":
                instruction += "根据之前的任务填写字段的实际取值，输出JSON实例，不要复述schema定义。"
            messages.append({"role": "user", "content": instruction + "\n"
                             + json.dumps(schema, ensure_ascii=False)})
        options = {"model": cfg["model"], "temperature": cfg["temperature"]}
        if route == "api":
            options.update(reasoning_effort=cfg["reasoning_effort"], extra_body={"thinking": cfg["thinking"]})
        else:
            options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": cfg["enable_thinking"]}}
        if cfg.get("max_tokens"):
            options["max_tokens"] = cfg["max_tokens"]
        if schema is not None:
            options["response_format"] = ({"type": "json_object"} if route == "api" else
                {"type": "json_schema", "json_schema": {"name": "patient_arguments", "schema": copy.deepcopy(schema)}})
        error = None
        for attempt in range(1, cfg["retry"] + 1):
            endpoint = next_endpoint(cfg, self.endpoint_urls[route])
            call = {"call_id": f"{self.run_id}_call_{len(self.calls)+1:06d}", "run_id": self.run_id,
                    "meeting_id": self.meeting_id, "purpose": purpose, "attempt": attempt,
                    "runtime_kind": self.kind, "request_options": copy.deepcopy(options),
                    "route": route, "base_url": endpoint, "routing_profile": ROUTING_PROFILE,
                    "route_reason": "frozen_api_allowlist" if route == "api" else "native_auxiliary_local",
                    "config_sha256": self.config_sha256,
                    "messages": copy.deepcopy(messages), "input_sha256": digest(messages),
                    "input_context": copy.deepcopy(self.input_context), "schema": schema,
                    "started_at": datetime.now(timezone.utc).isoformat()}
            start = time.monotonic()
            client = self._get_client(route, endpoint)
            receipt = self.accounting.begin(function="modules.patient_adapter.llm_runtime.PatientLLMRuntime._request",
                purpose=purpose, model=cfg["model"], endpoint=endpoint, route=route, attempt=attempt,
                options=options, context={"meeting_id":self.meeting_id})
            response_received = False
            try:
                res = client.chat.completions.create(messages=messages, **options)
                event = self.accounting.received(receipt, res)
                response_received = True
                call.update(cost_event_id=event["event_id"], cost_cny=event["cost_cny"], cost_status=event["cost_status"],
                            pricing=event["pricing"], usage=usage_from(res), response_model=getattr(res, "model", None))
                if not res.choices or not isinstance(res.choices[0].message.content, str) or not res.choices[0].message.content.strip():
                    raise ValueError("empty patient API content")
                raw = res.choices[0].message.content
                call.update(response_model=getattr(res, "model", None), raw_response=raw,
                            finish_reason=res.choices[0].finish_reason,
                            usage=usage_from(res))
                if schema is not None:
                    try:
                        value = strict_json(raw)
                    except ValueError:
                        if not allow_json_repair:
                            raise
                        from json_repair import repair_json
                        repaired = repair_json(raw)
                        value = strict_json(repaired)
                        call.update(json_repaired=True, repaired_response=repaired)
                else:
                    value = raw
                if schema is not None:
                    validate_schema(value, schema)
                if validator:
                    value = validator(value)
                call.update(status="success", parsed_response=value.model_dump(mode="json") if hasattr(value, "model_dump") else value)
                self.last_result = value
                self.accounting.validated(receipt, "success")
            except Exception as exc:
                if self.accounting.failed: raise
                error = exc
                if response_received:
                    self.accounting.validated(receipt, "failed", error=exc)
                else:
                    event = self.accounting.received(receipt, error=exc)
                    call.update(cost_event_id=event["event_id"], cost_cny=event["cost_cny"], cost_status=event["cost_status"])
                call.update(status="error", error=f"{type(exc).__name__}: {exc}")
                status = getattr(exc, "status_code", None)
                call["non_retryable_http_status"] = status if status in {400, 401, 402, 403, 404, 422} else None
            finally:
                call["elapsed_seconds"] = time.monotonic() - start
                self.calls.append(call)
                if self.ledger_path:
                    self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
                    with self.ledger_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(call, ensure_ascii=False) + "\n")
            if call["status"] == "success":
                return value
            if call.get("non_retryable_http_status"):
                break
        raise RuntimeError(f"patient {purpose}: retries exhausted") from error

    def text(self, messages, *, purpose):
        return self._request(messages, purpose=purpose)

    def json(self, messages, *, purpose, schema, validator=None, allow_json_repair=False):
        return self._request(messages, purpose=purpose, schema=schema, validator=validator, allow_json_repair=allow_json_repair)

    def describe(self):
        value = copy.deepcopy(self.config)
        for options in value["routes"].values():
            options.pop("api_key", None)
        return {"kind": self.kind, "config_sha256": self.config_sha256, "options": value}


class ScriptedPatientRuntime(PatientLLMRuntime):
    """Schema-aware deterministic fixture; never a live baseline result."""
    kind = "scripted"

    def __init__(self, responses=None, *, run_id="fixture"):
        self.config = {}
        self.run_id, self.calls, self.meeting_id = run_id, [], ""
        self.responses = {k: deque(v) for k, v in (responses or {}).items()}
        self.input_context = {}

    def route_for(self, purpose):
        if purpose not in ALL_PURPOSE_ROUTES:
            raise ValueError(f"unregistered patient purpose: {purpose}")
        return ALL_PURPOSE_ROUTES[purpose]

    def model_for(self, purpose):
        return "deepseek-flash" if self.route_for(purpose) == "api" else "qwen3-8b-vllm"

    def _request(self, messages, *, purpose, schema=None, validator=None, allow_json_repair=False):
        queued = self.responses.get(purpose)
        value = queued.popleft() if queued else fixture_value(schema, purpose)
        call = {"call_id": f"{self.run_id}_call_{len(self.calls)+1:06d}", "run_id": self.run_id,
                "meeting_id": self.meeting_id, "purpose": purpose, "messages": copy.deepcopy(messages),
                "schema": copy.deepcopy(schema), "input_sha256": digest(messages),
                "input_context": copy.deepcopy(self.input_context), "runtime_kind": self.kind}
        call.update(route="scripted", intended_route=self.route_for(purpose), routing_profile=ROUTING_PROFILE)
        self.calls.append(call)
        if isinstance(value, Exception):
            call.update(status="error", error=str(value))
            raise value
        if schema is not None:
            try:
                value = strict_json(value)
            except ValueError:
                if not allow_json_repair:
                    raise
                from json_repair import repair_json
                value = strict_json(repair_json(value))
                call["json_repaired"] = True
            validate_schema(value, schema)
        if validator:
            value = validator(value)
        call.update(status="success", parsed_response=value.model_dump(mode="json") if hasattr(value, "model_dump") else value)
        self.last_result = value
        return value

    def describe(self):
        return {"kind": self.kind, "clinical_validation": False}


def fixture_value(schema, purpose):
    if schema is None:
        return "这是离线接口测试话语。我还在犹豫，尚未执行建议的行动。"
    special = {
        "anna.generate_complaint_chain": {"chain": [{"stage": i, "content": "协作消息前担心被否定"} for i in (1, 2, 3)]},
        "anna.is_recognized": {"is_recognized": False}, "anna.is_need": {"is_need": True},
        "anna.situationalising_events": {"situation": "你在协作消息框前反复删改，担心主动后没人回应。"},
        "anna.emotion_inference": {"emotion": "nervousness"},
        "patientact.Behavior": {"reasoning": "fixture", "behavior": "recounting"},
        "patientact.TrustUpdate": {"reasoning": "fixture", "direction": "unchanged"},
        "mindvoyager.OpennessAssessment": {"rating": 4, "key_examples": [], "progression": "fixture", "turning_point": "fixture"},
        "mindvoyager.QuestionFacilitationAssessment": {"rating": 4, "justification": "fixture"},
        "roleplaydoh.check": {"result": {"questions": ["是否符合起点病例？"], "extra_questions": [], "extra_questions_justification": []}},
        "roleplaydoh.refine": {"result": {"answers": ["Yes"], "response": "这是离线接口测试。我担心主动以后仍然没人回应。"}},
    }
    if purpose in special:
        return special[purpose]
    root = schema
    def value(node):
        if "$ref" in node:
            ref = root
            for key in node["$ref"].removeprefix("#/").split("/"):
                ref = ref[key]
            return value(ref)
        if "enum" in node:
            return node["enum"][0]
        if "const" in node:
            return node["const"]
        if "anyOf" in node:
            return value(node["anyOf"][0])
        kind = node.get("type", "object")
        if kind == "object":
            return {k: value(v) for k, v in node.get("properties", {}).items() if k in node.get("required", node.get("properties", {}))}
        if kind == "array":
            return [value(node.get("items", {"type": "string"})) for _ in range(node.get("minItems", 1))]
        return {"string": "离线结构化接口测试", "integer": node.get("minimum", 1), "number": node.get("minimum", 1.), "boolean": False, "null": None}[kind]
    return value(schema)
