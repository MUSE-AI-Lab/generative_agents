"""Common lifecycle/acceptance, without imposing common patient memory."""
from __future__ import annotations

import copy
import random
from dataclasses import asdict

from modules.doctor_adapter.context import digest, safe_id
from .contracts import PatientCaseView, PatientTurn, SpokenMessage, public_calendar


def json_state(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, set):
        return sorted(value)
    if isinstance(value, dict):
        return {k: json_state(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_state(v) for v in value]
    return copy.deepcopy(value)


class BasePatientAdapter:
    baseline_id = "abstract"
    history_policy = "current_session_only"
    reset_policy = "native_session_reset"

    def __init__(self, config, *, runtime, run_id, run_dir=None):
        safe_id(run_id)
        self.config = copy.deepcopy(config)
        self.runtime, self.run_id, self.run_dir = runtime, run_id, run_dir
        self.rng = random.Random(self.config.get("seed", 42))
        self.case = None
        self.session = None
        self.messages, self.responses, self.events, self.completed = [], {}, [], []
        self.closed = True
        self.failed = False
        self.last_status = "ok"

    def initialize(self, common_case):
        case = common_case if isinstance(common_case, PatientCaseView) else PatientCaseView.from_dict(common_case)
        if self.case and self.case.sha256 != case.sha256:
            raise ValueError("patient run cannot change starting case")
        self.case = PatientCaseView.from_dict(case.to_dict())
        return {"case_sha256": self.case.sha256, "baseline_id": self.baseline_id}

    def begin_session(self, session):
        header = public_calendar(session)
        if not self.case or not self.closed or self.failed:
            raise ValueError("initialize/end the prior session; interrupted adapters cannot continue")
        if header["meeting_ordinal"] != len(self.completed) + 1:
            raise ValueError("patient meeting ordinal differs from committed history")
        self.session, self.messages, self.responses = header, [], {}
        self.runtime.meeting_id = header["meeting_id"]
        self._begin_native()
        self.closed = False
        self.events.append({"event": "begin", "session": header, "state": self.native_state()})

    def respond(self, doctor_message):
        if self.closed or self.failed:
            raise ValueError("patient session is closed/interrupted")
        if not isinstance(doctor_message, SpokenMessage) or doctor_message.role != "doctor":
            raise TypeError("patient accepts only actual doctor SpokenMessage")
        if doctor_message.meeting_id != self.session["meeting_id"]:
            raise ValueError("doctor message belongs to another session")
        previous = self.responses.get(doctor_message.message_id)
        if previous:
            if previous["doctor_text"] != doctor_message.content:
                raise ValueError("same doctor ID cannot change content")
            return PatientTurn(**previous["turn"])
        before = self.native_state()
        call_start = len(self.runtime.calls)
        self.last_status = "ok"
        try:
            content = self._respond_native(doctor_message.content)
            if not isinstance(content, str) or not content.strip():
                raise RuntimeError("empty patient speech is not an accepted turn")
        except Exception as exc:
            self.failed = True
            self.events.append({"event": "failed", "in_reply_to": doctor_message.message_id,
                                "error": f"{type(exc).__name__}: {exc}", "state_before": before,
                                "pending_native_state": self.native_state()})
            raise
        call_ids = tuple(c["call_id"] for c in self.runtime.calls[call_start:])
        turn = PatientTurn(content, doctor_message.message_id,
                           f"{self.session['meeting_id']}_generation_{len(self.responses)+1}", self.last_status, call_ids)
        self.messages.extend([{"role": "doctor", "content": doctor_message.content, "message_id": doctor_message.message_id},
                              {"role": "patient", "content": content, "in_reply_to": doctor_message.message_id}])
        self.responses[doctor_message.message_id] = {"doctor_text": doctor_message.content, "turn": asdict(turn)}
        self.events.append({"event": "response", "in_reply_to": doctor_message.message_id,
                            "state_before": before, "state_after": self.native_state(),
                            "accepted_content": content, "call_ids": list(call_ids), "status": self.last_status})
        return turn

    def end_session(self, close):
        if not isinstance(close, dict) or set(close) != {"meeting_id", "messages", "reason"}:
            raise ValueError("patient close permits public transcript and reason only")
        if not self.session or close["meeting_id"] != self.session["meeting_id"]:
            raise ValueError("patient close meeting mismatch")
        signature = digest(close)
        if self.closed:
            if self.completed and self.completed[-1]["close_sha256"] == signature:
                return copy.deepcopy(self.completed[-1])
            raise ValueError("closed patient meeting cannot change its public transcript")
        if self.failed or close["reason"] in {"aborted", "external_abort", "generation_failed"}:
            raise ValueError("interrupted sessions are audit prefixes, not completed patient memory")
        for m in close["messages"]:
            if set(m) != {"role", "content", "message_id"} or m["role"] not in {"doctor", "patient"}:
                raise ValueError("close transcript is public speech only")
        self._end_native(close)
        record = {"meeting_id": close["meeting_id"], "close_sha256": signature,
                  "history_policy": self.history_policy, "reset_policy": self.reset_policy,
                  "state_end": self.native_state(), "status": "completed"}
        self.completed.append(record)
        self.closed = True
        self.events.append({"event": "end", "public_messages_received": copy.deepcopy(close["messages"]), **record})
        return copy.deepcopy(record)

    def native_state(self):
        return {}

    def _begin_native(self):
        pass

    def _end_native(self, close):
        pass

    def boundary_memory(self):
        return {}

    def restore_boundary_memory(self, value):
        if value:
            raise ValueError("this native method has no persistent boundary memory")

    def export_state(self):
        return {"schema_version": 1, "baseline_id": self.baseline_id, "run_id": self.run_id,
                "case_sha256": self.case.sha256, "config_sha256": digest(self.config),
                "session": copy.deepcopy(self.session), "closed": self.closed, "failed": self.failed,
                "completed": copy.deepcopy(self.completed), "native_state": self.native_state(),
                "boundary_memory": self.boundary_memory(), "rng_state": json_state(self.rng.getstate()),
                "history_policy": self.history_policy, "reset_policy": self.reset_policy}

    def load_state(self, value):
        if not self.case or any(value.get(k) != v for k, v in {
            "schema_version": 1, "baseline_id": self.baseline_id, "run_id": self.run_id,
            "case_sha256": self.case.sha256, "config_sha256": digest(self.config)}.items()):
            raise ValueError("patient resume case/config/run identity mismatch")
        if not value["closed"] or value["failed"]:
            raise ValueError("only committed session-boundary patient recovery is supported")
        self.completed = copy.deepcopy(value["completed"])
        self.session = copy.deepcopy(value["session"])
        self.closed = True
        def tuples(v):
            return tuple(tuples(x) for x in v) if isinstance(v, list) else v
        self.rng.setstate(tuples(value["rng_state"]))
        self.restore_boundary_memory(value["boundary_memory"])

    def export_trace(self):
        return {"schema_version": 1, "run_id": self.run_id, "baseline_id": self.baseline_id,
                "events": copy.deepcopy(self.events), "calls": copy.deepcopy(self.runtime.calls)}
