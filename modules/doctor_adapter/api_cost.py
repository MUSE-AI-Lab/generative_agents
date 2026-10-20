"""Explicit accounting for isolated doctor/patient agents only.

No environment mutation or town phase changes. Responses are priced before
business parsing; start/validation journals reference, never duplicate, charges.
"""
from __future__ import annotations

import copy
import fcntl
import json
import os
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from modules.model.api_cost import calculate_cost, load_pricing_config

DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "humanlike_outputs/doctor_adapter/standalone_accounting"


def endpoint_for_log(url):
    parsed = urlsplit(str(url))
    host = parsed.hostname or ""
    if ":" in host: host = f"[{host}]"
    if parsed.port: host += f":{parsed.port}"
    return urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def as_dict(value):
    if isinstance(value, dict): return dict(value)
    if hasattr(value, "model_dump"): return value.model_dump(mode="json")
    return vars(value) if hasattr(value, "__dict__") else {}


def usage_from(response):
    raw = as_dict(response)
    usage = as_dict(raw.get("usage", getattr(response, "usage", None)))
    def serializable(value):
        if isinstance(value, (list, tuple)):
            return [serializable(x) for x in value]
        if isinstance(value, dict) or hasattr(value, "model_dump") or hasattr(value, "__dict__"):
            return {k:serializable(v) for k,v in as_dict(value).items()}
        return value
    return serializable(usage) if usage else None


@contextmanager
def locked(path):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try: yield f
        finally: fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def append(path, row):
    with locked(path) as f:
        f.seek(0, os.SEEK_END)
        f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        f.flush(); os.fsync(f.fileno())


def read_rows(path):
    if not Path(path).exists(): return []
    with locked(path) as f:
        f.seek(0)
        return [json.loads(line) for line in f if line.strip()]


def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".cost_", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=2); f.write("\n"); f.flush(); os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def normalize_cost(response, requested_model, endpoint, started, pricing):
    usage = usage_from(response)
    u = usage or {}
    def number(name):
        raw = u.get(name)
        if raw is None: return None
        if type(raw) is not int or raw < 0:
            raise ValueError("invalid token usage")
        return raw
    prompt, output = number("prompt_tokens"), number("completion_tokens")
    hit, miss = number("prompt_cache_hit_tokens"), number("prompt_cache_miss_tokens")
    details = as_dict(u.get("completion_tokens_details"))
    reasoning = details.get("reasoning_tokens", u.get("reasoning_tokens"))
    if reasoning is not None and (type(reasoning) is not int or reasoning < 0 or
                                  output is not None and reasoning > output):
        raise ValueError("invalid reasoning token usage")
    tokens = {"prompt_cache_hit": hit, "prompt_cache_miss": miss, "prompt": prompt,
              "completion": output, "reasoning": reasoning,
              "visible_output": output - reasoning if output is not None and reasoning is not None else None,
              "total": (prompt + output) if prompt is not None and output is not None else number("total_tokens")}
    parsed = urlsplit(endpoint)
    if parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
        return {"usage": usage, "tokens": tokens, "cost_cny": 0., "cost_status": "not_billable_local",
                "pricing": {"known": False, "reason": "local inference; API expense only"}}
    official = parsed.hostname == "api.deepseek.com" and parsed.scheme == "https"
    if not official:
        return {"usage": usage, "tokens": tokens, "cost_cny": None, "cost_status": "unknown_provider",
                "pricing": {"known": False, "reason": "not the official DeepSeek account endpoint"}}
    known_usage = all(x is not None for x in (hit, miss, output)) and (prompt is None or prompt == hit + miss)
    rates = calculate_cost(model=requested_model, request_started_at=started, hit_tokens=hit or 0,
        miss_tokens=miss or 0, completion_tokens=output or 0, reasoning_tokens=reasoning, pricing=pricing)
    known = known_usage and rates["known"]
    return {"usage": usage, "tokens": tokens, "cost_cny": rates["total_cost_cny"] if known else None,
            "cost_status": "estimated" if known else "unknown_usage" if not known_usage else "unknown_price",
            "pricing": rates}


class AgentCostLedger:
    def __init__(self, run_id=None, experiment_root=None, *, actor="doctor", context=None):
        self.run_id = run_id or "standalone_" + uuid.uuid4().hex
        if not self.run_id or self.run_id in {".", ".."} or any(s in self.run_id for s in ("/", "\\")):
            raise ValueError("unsafe isolated accounting run ID")
        self.root = Path(experiment_root or DEFAULT_ROOT).resolve()
        self.directory = self.root / "api_cost" / self.run_id
        self.actor, self.context = actor, dict(context or {})
        self.pricing = load_pricing_config()
        self.failed = False

    def begin(self, *, function, purpose, model, endpoint, route, attempt, options=None, context=None):
        if self.failed: raise RuntimeError("isolated API accounting previously failed; request refused")
        allowed = {"temperature", "max_tokens", "reasoning_effort", "thinking", "enable_thinking", "stream"}
        wire = dict(options or {})
        extra = wire.get("extra_body", {})
        wire.update({k:v for k,v in extra.items() if k in allowed})
        wire.update(extra.get("chat_template_kwargs", {}))
        safe = {k:v for k,v in wire.items() if k in allowed}
        safe["response_format_type"] = wire.get("response_format", {}).get("type")
        ctx = {**self.context, **dict(context or {})}
        context_keys = {"case_id", "baseline_id", "repeat_id", "meeting_id", "meeting_ordinal", "cbt_session_id"}
        event = {"schema_version": 3, "event_id": str(uuid.uuid4()), "run_name": self.run_id,
            "phase": "simulation", "actor": self.actor, "function": function, "purpose": purpose,
            "caller": purpose, "module": purpose, "requested_model": model, "endpoint": endpoint_for_log(endpoint),
            "route": route, "attempt": attempt, "context": {k:v for k,v in ctx.items() if k in context_keys},
            "request_started_at": datetime.now(timezone.utc).isoformat(), "request_options": safe,
            "transport_status": "pending", "validation_status": "pending", "status": "pending",
            "cost_cny": None, "cost_status": "unknown_pending", "pricing": {"known": False}, "tokens": {}}
        try: append(self.directory / "attempts_started.jsonl", event)
        except Exception:
            self.failed = True; raise
        return event

    def received(self, event, response=None, error=None):
        event = copy.deepcopy(event)
        event.update(response_received_at=datetime.now(timezone.utc).isoformat(),
            response_id=as_dict(response).get("id", getattr(response, "id", None)),
            response_model=as_dict(response).get("model", getattr(response, "model", None)),
            transport_status="success" if error is None else "failed",
            status="success" if error is None else "failed", error_type=type(error).__name__ if error else None,
            http_status=getattr(error, "status_code", None) if error else None)
        try:
            event.update(normalize_cost(response, event["requested_model"], event["endpoint"], event["request_started_at"], self.pricing))
        except (TypeError, ValueError):
            event.update(usage=None, tokens={}, cost_cny=None, cost_status="unknown_invalid_usage", pricing={"known":False})
        if error: event["validation_status"] = "not_run"
        try:
            append(self.directory / "calls.jsonl", event)
            summarize_ledger(self.directory)
        except Exception:
            self.failed = True; raise
        return event

    def validated(self, event, status, *, error=None):
        try:
            append(self.directory / "validation.jsonl", {"event_id": event["event_id"],
                "validation_status": status, "error_type": type(error).__name__ if error else None})
            summarize_ledger(self.directory)
        except Exception:
            self.failed = True; raise


def ledger_events(directory):
    directory = Path(directory)
    events = {e["event_id"]: e for e in read_rows(directory / "attempts_started.jsonl")}
    events.update({e["event_id"]:e for e in read_rows(directory / "calls.jsonl")})
    for update in read_rows(directory / "validation.jsonl"):
        if update["event_id"] in events: events[update["event_id"]].update(update)
    return list(events.values())


def metrics(events):
    known = [e for e in events if e.get("cost_status") == "estimated" or
             ("cost_status" not in e and e.get("pricing", {}).get("known") and e.get("status") == "success")]
    api = [e for e in events if urlsplit(e.get("endpoint", "")).hostname == "api.deepseek.com"]
    return {"call_count": len(events), "successful_calls": sum(e.get("transport_status", e.get("status")) == "success" for e in events),
        "failed_calls": sum(e.get("transport_status", e.get("status")) == "failed" for e in events),
        "pending_calls": sum(e.get("transport_status") == "pending" for e in events),
        "validation_failed_calls": sum(e.get("validation_status") == "failed" for e in events),
        "deepseek_calls": len(api), "local_calls": sum(e.get("cost_status") == "not_billable_local" for e in events),
        "unknown_cost_calls": sum(e.get("cost_cny") is None for e in events),
        "recorded_tokens": sum(e.get("tokens", {}).get("total") or 0 for e in events),
        "recorded_cost_cny": round(sum(e["cost_cny"] for e in known), 9),
        "reasoning_tokens": sum(e.get("tokens", {}).get("reasoning") or 0 for e in events),
        "scope": "usage-based API estimate; missing usage is unknown; local compute cost excluded"}


def summary(events):
    groups = {}
    context_fields = {"meeting_id", "case_id", "baseline_id", "repeat_id"}
    for field in ("actor", "purpose", "function", "meeting_id", "case_id", "baseline_id", "repeat_id"):
        bucket = {}
        for e in events:
            value = e.get("context", {}).get(field, "") if field in context_fields else e.get(field, "unknown")
            value = str(value)
            bucket.setdefault(value, []).append(e)
        groups["by_" + field] = {k: metrics(v) for k,v in sorted(bucket.items())}
    return {"schema_version": 3, "generated_at": datetime.now(timezone.utc).isoformat(), **metrics(events), **groups}


def summarize_ledger(directory, meeting_count=None):
    directory = Path(directory)
    with locked(directory / ".summary.lock"):
        result = summary(ledger_events(directory))
        previous = json.loads((directory / "summary.json").read_text()) if (directory / "summary.json").exists() else {}
        result["completed_meetings"] = previous.get("completed_meetings", 0) if meeting_count is None else meeting_count
        result["recorded_cost_per_meeting_cny"] = result["recorded_cost_cny"] / result["completed_meetings"] if result["completed_meetings"] else None
        atomic_json(directory / "summary.json", result)
        return result


def summarize_experiment(root):
    root = Path(root)
    with locked(root / "api_cost/.experiment_summary.lock"):
        events = {}
        for path in sorted((root / "api_cost").glob("*/calls.jsonl")):
            for e in ledger_events(path.parent): events[e["event_id"]] = e
        # Include runs killed before their first response as explicit unknowns.
        for path in sorted((root / "api_cost").glob("*/attempts_started.jsonl")):
            for e in ledger_events(path.parent): events[e["event_id"]] = e
        result = summary(list(events.values()))
        run_ids = sorted({e["run_name"] for e in events.values()})
        result["by_run"] = {r:metrics([e for e in events.values() if e["run_name"] == r]) for r in run_ids}
        atomic_json(root / "api_cost/experiment_summary.json", result)
        return result
