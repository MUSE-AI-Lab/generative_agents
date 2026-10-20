"""Baseline lifecycle orchestration composed with the unchanged DoctorAdapter.

The doctor's accepted transcript is the speech source. Only a public projection
is supplied to patient.end_session. Recovery rejects any partially committed run.
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from modules.doctor_adapter.context import PatientMessage, SessionSpec, digest
from modules.doctor_adapter.context import PROJECT_ROOT
from modules.doctor_adapter.trace import atomic_json
from .contracts import SpokenMessage
from .routing import ROUTING_PROFILE
from modules.doctor_adapter.api_cost import summarize_ledger, summarize_experiment


def code_identity():
    root = Path(__file__).parent
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*.py"))}


def patient_assets_identity():
    paths = list((PROJECT_ROOT / "data/prompts/patient_adapter").glob("*"))
    paths.extend((Path(__file__).parent / "compat").rglob("*.json"))
    paths.extend(PROJECT_ROOT/p for p in ("references/PatientHub/data/prompts/client/mindVoyager.yaml",
        "references/patient-psi/app/api/getDataFromKV.ts", "references/patient-psi/lib/chat/actions.tsx",
        "references/patient-psi/app/api/data/patient-types.jsx"))
    return {str(p.relative_to(PROJECT_ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths) if p.is_file()}


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")
    temporary.replace(path)


class BaselineExperimentDriver:
    def __init__(self, doctor, patient, *, repeat_id=1, start_at="2026-06-14T09:30:00+08:00", resume=False):
        self.doctor, self.patient = doctor, patient
        if doctor.run_id != patient.run_id or not doctor.run_dir:
            raise ValueError("baseline driver requires the same isolated run identity and output directory")
        if type(repeat_id) is not int or repeat_id < 1:
            raise ValueError("repeat must be positive")
        self.run_dir = doctor.run_dir
        self.repeat_id, self.start_at = repeat_id, datetime.fromisoformat(start_at)
        if self.start_at.tzinfo is None:
            raise ValueError("baseline calendar requires timezone")
        self.committed = []
        if doctor.runtime.kind == "live" and doctor.runtime.accounting_scope:
            self.accounting_root = Path(doctor.runtime.accounting_scope[1])
        elif hasattr(patient.runtime, "accounting"):
            self.accounting_root = patient.runtime.accounting.root
        else:
            self.accounting_root = self.run_dir
        cost_context = {"case_id":patient.case.case_id, "baseline_id":patient.baseline_id, "repeat_id":repeat_id}
        if hasattr(patient.runtime, "bind_accounting_scope") and hasattr(patient.runtime, "accounting"):
            patient.runtime.bind_accounting_scope(self.accounting_root, **cost_context)
        if hasattr(doctor.runtime, "set_accounting_context"):
            doctor.runtime.set_accounting_context(**cost_context)
        self.identity = {"case_sha256": patient.case.sha256, "patient_config_sha256": digest(patient.config),
            "patient_code_sha256": code_identity(), "doctor_identity": doctor.identity,
            "patient_assets_sha256": patient_assets_identity(),
            "baseline_id": patient.baseline_id, "variant_id": patient.config["variant_id"], "repeat_id": repeat_id,
            "patient_runtime_kind": patient.runtime.kind, "doctor_runtime_kind": doctor.runtime.kind,
            "patient_routing_profile": ROUTING_PROFILE,
            "patient_routes_sha256": digest(patient.config["llm"]["routes"]),
            "patient_effective_runtime_sha256": digest(patient.runtime.describe()),
            "start_at": self.start_at.isoformat()}
        checkpoint = self.run_dir / "baseline_checkpoint.json"
        if resume:
            value = json.loads(checkpoint.read_text(encoding="utf-8"))
            if value["identity"] != self.identity:
                raise ValueError("baseline recovery identity mismatch")
            self.committed = value["committed_meetings"]
            mids = [r.meeting_id for r in doctor.results]
            if mids != self.committed or (doctor.context and doctor.context.session.meeting_id not in self.committed):
                raise ValueError("pending/active doctor state cannot be resumed by the baseline driver")
            if set(doctor.history.records) != set(self.committed):
                raise ValueError("uncommitted doctor history detected; recovery refused")
            patient.load_state(value["patient_state"])
            if [r["meeting_id"] for r in patient.completed] != self.committed:
                raise ValueError("patient/doctor committed meeting mismatch")
        elif doctor.results or checkpoint.exists():
            raise ValueError("existing baseline run requires explicit committed-boundary resume")
        atomic_json(self.run_dir / "resolved_patient_config.json", patient.config)
        atomic_json(self.run_dir / "patient_projection.json", patient.projection)
        self._manifest("ready")

    def _manifest(self, status, **extra):
        if hasattr(self.patient.runtime, "accounting") or self.doctor.runtime.kind == "live":
            summarize_ledger(self.accounting_root / "api_cost" / self.doctor.run_id, len(self.committed))
            summarize_experiment(self.accounting_root)
        fallbacks = sum(e.get("event") == "response" and e.get("status") == "method_fallback"
                        for e in self.patient.events)
        payload = {"schema_version": 1, "run_id": self.doctor.run_id, "case_id": self.patient.case.case_id,
            "baseline_id": self.patient.baseline_id, "variant_id": self.patient.config["variant_id"],
            "repeat_id": self.repeat_id, "identity": self.identity,
            "implementation_identity": self.patient.implementation_identity, "upstream_commit": self.patient.upstream_commit,
            "history_policy": self.patient.history_policy, "reset_policy": self.patient.reset_policy,
            "patient_runtime": self.patient.runtime.describe(), "status": status,
            "patient_routing_profile": ROUTING_PROFILE,
            "api_cost_directory": str(self.accounting_root / "api_cost" / self.doctor.run_id),
            "patient_data_quality": {"method_fallback_turns": fallbacks,
                                     "matches_hybrid_route_condition": fallbacks == 0},
            "committed_meetings": self.committed, "clinical_validation": False,
            "matches_main_generation_condition": status == "completed" and self.patient.runtime.kind == "live"
                and self.doctor.runtime.kind == "live" and self.doctor.history.backend == "vector"
                and fallbacks == 0
                and extra.get("requested_max_meetings") == self.doctor.config["session_protocol"]["max_meetings"],
            **extra}
        if (self.run_dir / "run_manifest.json").exists():
            quality = json.loads((self.run_dir / "run_manifest.json").read_text())["data_quality"]
            payload["doctor_data_quality"] = quality
            payload["matches_main_generation_condition"] &= quality["matches_live_route_condition"]
        atomic_json(self.run_dir / "baseline_run_manifest.json", payload)

    def _spoken_doctor(self, turn):
        record = self.doctor.export_trace()["current_transcript"][-1]
        if record["role"] != "doctor" or record["text"] != turn.message:
            raise ValueError("doctor returned speech differs from its accepted ledger")
        return SpokenMessage(record["message_id"], turn.meeting_id, "doctor", record["text"])

    def _save_trace(self):
        trace = self.patient.export_trace()
        write_jsonl(self.run_dir / "traces/patient_trace.jsonl", trace["events"])
        write_jsonl(self.run_dir / "traces/patient_readable_history.jsonl", trace["calls"])

    def run(self, intake, max_meetings=None):
        if intake.case_id != self.patient.case.case_id:
            raise ValueError("public/patient case identity mismatch")
        limit = self.doctor.config["session_protocol"]["max_meetings"] if max_meetings is None else max_meetings
        if type(limit) is not int or not 1 <= limit <= self.doctor.config["session_protocol"]["max_meetings"]:
            raise ValueError("invalid meeting budget")
        timing_path = self.run_dir / "run_timing.json"
        timing = json.loads(timing_path.read_text()) if timing_path.exists() else {"schema_version": 1, "segments": [], "sessions": []}
        run_clock = time.monotonic()
        segment = {"started_at": datetime.now().astimezone().isoformat(), "status": "running"}
        timing["segments"].append(segment)
        atomic_json(timing_path, timing)
        active_timing = None
        self._manifest("running", requested_max_meetings=limit)
        try:
            for ordinal in range(len(self.committed) + 1, limit + 1):
                if patient_assets_identity() != self.identity["patient_assets_sha256"]:
                    raise ValueError("patient prompt/principle/resource changed during this run")
                if self.doctor.results and self.doctor.results[-1].treatment_completed:
                    break
                moment = self.start_at + timedelta(days=(ordinal-1)*self.doctor.config["session_protocol"]["interval_days"])
                mid = f"{self.doctor.run_id}_meeting_{ordinal:03d}"
                header = {"meeting_id": mid, "meeting_ordinal": ordinal, "start_at": moment.isoformat()}
                directory = self.run_dir / "sessions" / f"meeting_{ordinal:03d}"
                session_clock = time.monotonic()
                active_timing = {"meeting_id": mid, "meeting_ordinal": ordinal,
                    "started_at": datetime.now().astimezone().isoformat(), "status": "running"}
                timing["sessions"].append(active_timing)
                atomic_json(timing_path, timing)
                self.patient.begin_session(header)
                atomic_json(directory / "patient_state_start.json", self.patient.export_state())
                turn = self.doctor.initialize(intake, SessionSpec(**header))
                patient_generations = {}
                while turn.await_patient_reply:
                    spoken = self._spoken_doctor(turn)
                    self.patient.runtime.input_context = {"public_calendar": header, "doctor_message_id": spoken.message_id,
                        "patient_readable_history_policy": self.patient.history_policy,
                        "earlier_spoken_doctor_ids": [x["message_id"] for x in self.patient.messages if x["role"] == "doctor"]}
                    reply = self.patient.respond(spoken)
                    pid = f"{mid}_p{turn.doctor_turn_no}"
                    patient_generations[pid] = asdict(reply)
                    turn = self.doctor.respond(PatientMessage(reply.content, pid))
                    self._save_trace()
                result = self.doctor.end_session()
                public = [{"message_id": m["message_id"], "role": m["role"], "content": m["text"]} for m in result.transcript]
                close = {"meeting_id": mid, "messages": public, "reason": result.close_reason}
                p_result = self.patient.end_session(close)
                standard = {"schema_version": "baseline-transcript-v1", "run_id": self.doctor.run_id,
                    "case_id": self.patient.case.case_id, "baseline_id": self.patient.baseline_id,
                    "variant_id": self.patient.config["variant_id"], "repeat_id": self.repeat_id,
                    "meeting_id": mid, "meeting_ordinal": ordinal, "cbt_session_id": result.cbt_session_before,
                    "started_at": header["start_at"], "patient": intake.name, "doctor": self.doctor.config["doctor"]["name"],
                    "runtime_kind": {"doctor": self.doctor.runtime.kind, "patient": self.patient.runtime.kind},
                    "messages": [{**m, "message_ordinal": i, "loop_no": source["loop_no"], "accepted": True,
                        "patient_generation": patient_generations.get(m["message_id"])} for i, (m, source) in enumerate(zip(public, result.transcript), 1)],
                    "termination": {"reason": result.close_reason, "status": "completed",
                        "transition_action": result.transition_action, "next_cbt_session_id": result.next_cbt_session_id,
                        "treatment_completed": result.treatment_completed}, "source": result.artifact_refs["transcript"]}
                atomic_json(directory / "standardized_transcript.json", standard)
                atomic_json(directory / "patient_state_end.json", self.patient.export_state())
                atomic_json(directory / "patient_session_result.json", p_result)
                write_jsonl(directory / "patient_readable_history.jsonl",
                    [c for c in self.patient.runtime.calls if c["meeting_id"] == mid]
                    + [{"purpose": "public_session_close", "messages": close["messages"], "model_call": False}])
                self.committed.append(mid)
                atomic_json(self.run_dir / "baseline_checkpoint.json", {"schema_version": 1, "identity": self.identity,
                            "committed_meetings": self.committed, "patient_state": self.patient.export_state()})
                self._save_trace()
                self._manifest("running", requested_max_meetings=limit)
                active_timing.update(status="completed", ended_at=datetime.now().astimezone().isoformat(),
                    elapsed_seconds=time.monotonic()-session_clock)
                atomic_json(timing_path, timing)
                active_timing = None
        except Exception as exc:
            if active_timing:
                active_timing.update(status="interrupted", ended_at=datetime.now().astimezone().isoformat(),
                    elapsed_seconds=time.monotonic()-session_clock)
            segment.update(status="interrupted", ended_at=datetime.now().astimezone().isoformat(),
                elapsed_seconds=time.monotonic()-run_clock)
            atomic_json(timing_path, timing)
            self._save_trace()
            if self.doctor.context:
                atomic_json(self.run_dir / "aborted_transcript.json", {"status": "interrupted",
                    "meeting_id": self.doctor.context.session.meeting_id,
                    "messages": self.doctor.export_trace()["current_transcript"]})
            self._manifest("interrupted", error=f"{type(exc).__name__}: {exc}")
            raise
        segment.update(status="completed", ended_at=datetime.now().astimezone().isoformat(),
            elapsed_seconds=time.monotonic()-run_clock)
        atomic_json(timing_path, timing)
        self._manifest("completed", requested_max_meetings=limit, actual_meetings=len(self.committed),
            treatment_completed=bool(self.doctor.results and self.doctor.results[-1].treatment_completed))
        return list(self.doctor.results)
