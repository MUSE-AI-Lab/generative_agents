"""Incremental doctor API, independent of town lifecycle and patient objects."""
from __future__ import annotations

import copy
import json
from dataclasses import asdict, replace
from pathlib import Path

from .cbt_controller import DoctorCBTController
from .context import DoctorContext, DoctorTurn, PatientMessage, PublicIntake, SessionResult, SessionSpec, digest, load_config, provenance, safe_id
from .history import DoctorHistoryService, DoctorHistoryStore
from .llm_runtime import LLMRuntime
from .observable_state import ObservablePatientStateTracker, ObservedCaseContextProvider
from .prompt_builder import build_chat_prompt, clip_summary, parse_chat_reply, render_asset
from .session_context import SessionContextBuilder, SessionProgression
from .trace import TraceSink, atomic_json


class DoctorAdapter:
    def __init__(self, config=None, llm_runtime=None, history_store=None, trace_sink=None, *, run_dir=None, run_id="interactive", resume=False):
        self.config = load_config(config)
        self.run_id = safe_id(run_id)
        self.run_dir = Path(run_dir).resolve() if run_dir else None
        self.runtime = llm_runtime or LLMRuntime(self.config)
        self.identity = provenance(self.config)
        if self.run_dir:
            if self.run_dir.exists() and any(self.run_dir.iterdir()) and not resume:
                raise ValueError("existing run directory requires explicit resume")
            if resume and not (self.run_dir / "checkpoints/latest.json").is_file():
                raise ValueError("resume checkpoint missing")
            self.run_dir.mkdir(parents=True, exist_ok=True)
        if self.runtime.kind == "live" and self.run_dir and not self.runtime.accounting_scope:
            self.runtime.bind_accounting_scope(self.run_id, self.run_dir)
        self.trace = trace_sink or TraceSink(self.run_dir / "traces/doctor_trace.jsonl" if self.run_dir else None)
        self.history = history_store or DoctorHistoryStore(self.run_dir / "consult_history" if self.run_dir else None,
                       self.run_id, backend=self.config["history"]["backend"], embedding_config=self.config["llm"]["embedding"])
        if self.history.run_id != self.run_id or self.history.backend != self.config["history"]["backend"]:
            raise ValueError("injected history must belong to this run/backend")
        if self.history.records and not resume:
            raise ValueError("new run must start with empty consultation history")
        self.state, self.context, self.results = {}, None, []
        self.progression = SessionProgression(self.config, self.state)
        self.controller = DoctorCBTController(self.config, self.runtime, self.trace, self.progression, self.state)
        self.view_builder = SessionContextBuilder(self.config, self.runtime, self.trace)
        self.tracker = ObservablePatientStateTracker(self.config, self.runtime, self.trace)
        self.case_context = ObservedCaseContextProvider()
        self.history_service = DoctorHistoryService(self.config, self.runtime, self.trace, self.history)
        self.last_turn, self.message_results, self.pending_patient_id, self.closed_reason = None, {}, None, None
        if resume:
            self._restore()
        elif self.run_dir:
            atomic_json(self.run_dir / "resolved_doctor_config.json", self.config)
            self._write_manifest()

    def _write_manifest(self):
        if self.run_dir:
            errors = [{"role": r["role"], "meeting_id": r["meeting_id"], "error": r["meta"].get("error", "")}
                      for r in self.trace.records if r["meta"].get("error") or r["meta"].get("normalization_fallback")]
            fallbacks = sum(r["role"] == "doctor" and bool(r["meta"].get("fallback")) for r in self.trace.records)
            atomic_json(self.run_dir / "run_manifest.json", {"schema_version": 1, "run_id": self.run_id,
                       "case_id": self.context.intake.case_id if self.context else None,
                       "public_intake_sha256": digest(self.context.intake.to_dict()) if self.context else None,
                       "doctor_identity": self.identity, "runtime": self.runtime.describe(), "history_backend": self.history.backend,
                       "adapter_version": self.config["adapter_version"], "clinical_validation": False,
                       "live_models_used": self.runtime.kind == "live",
                       "data_quality": {"accepted_doctor_fallbacks": fallbacks, "module_errors": errors,
                            "matches_live_route_condition": self.runtime.kind == "live" and self.history.backend == "vector" and not errors and fallbacks == 0},
                       "completed_meetings": len(self.results), "stage_progression": [
                           {"meeting_id": r.meeting_id, "meeting_ordinal": r.meeting_ordinal, "cbt_session_id": r.cbt_session_before,
                            "next_cbt_session_id": r.next_cbt_session_id, "close_reason": r.close_reason,
                            "transition_action": r.transition_action} for r in self.results],
                       "artifact_refs": {"trace": "traces/doctor_trace.jsonl", "checkpoint": "checkpoints/latest.json", "history": "consult_history/manifest.json"}})

    def initialize(self, case, session):
        intake = case if isinstance(case, PublicIntake) else PublicIntake.from_dict(case)
        spec = session if isinstance(session, SessionSpec) else SessionSpec(**session)
        if intake.name == self.config["doctor"]["name"]:
            raise ValueError("doctor and patient identities must differ")
        if self.context and self.context.intake.to_dict() != intake.to_dict():
            raise ValueError("a DoctorAdapter run cannot change public case")
        if self.context and self.context.session.meeting_id == spec.meeting_id:
            expected = replace(spec, cbt_session_id=self.context.session.cbt_session_id)
            if expected != self.context.session:
                raise ValueError("same meeting ID cannot change SessionSpec")
            if self.last_turn:
                return self.last_turn
            return self._generate()
        if self.context and self.context.session.meeting_id not in self.state.get("processed_meetings", {}):
            raise ValueError("end the active session before opening the next meeting")
        if spec.meeting_id in self.state.get("processed_meetings", {}):
            raise ValueError("meeting ID has already been finalized")
        if spec.meeting_ordinal != len(self.results) + 1 or spec.meeting_ordinal > self.config["session_protocol"]["max_meetings"]:
            raise ValueError("invalid meeting ordinal or exhausted meeting budget")
        self.progression.now = spec.start_at
        current = self.progression.resolve_current_session(self.config["doctor"]["name"], intake.name)
        if current["completed"]:
            raise ValueError("treatment complete")
        if spec.cbt_session_id and spec.cbt_session_id != current["current_session"]:
            raise ValueError("requested CBT stage disagrees with actual progression")
        self.context = DoctorContext(intake, replace(spec, cbt_session_id=current["current_session"]), self.config["doctor"]["name"])
        if hasattr(self.runtime, "set_accounting_context"):
            self.runtime.set_accounting_context(case_id=intake.case_id, meeting_id=spec.meeting_id,
                meeting_ordinal=spec.meeting_ordinal, cbt_session_id=current["current_session"])
        self.last_turn, self.message_results, self.pending_patient_id, self.closed_reason = None, {}, None, None
        self.controller.start_meeting(self.context)
        if self.run_dir:
            atomic_json(self.run_dir / "public_intake.json", intake.to_dict())
        self._checkpoint()
        self._write_manifest()
        return self._generate()

    def respond(self, patient_message):
        if not self.context:
            raise ValueError("initialize before respond")
        message = patient_message if isinstance(patient_message, PatientMessage) else PatientMessage(patient_message)
        if not isinstance(message.text, str) or not message.text.strip():
            raise ValueError("patient message must be nonempty text")
        if not self.last_turn:
            raise ValueError("opening doctor speech not yet accepted; retry initialize")
        mid = safe_id(message.message_id) if message.message_id else self.pending_patient_id or f"{self.context.session.meeting_id}_p{self.last_turn.doctor_turn_no}"
        if mid in self.message_results:
            if self.message_results[mid]["text"] != message.text:
                raise ValueError("same message ID cannot change patient speech")
            return DoctorTurn(**self.message_results[mid]["response"])
        if self.closed_reason:
            raise ValueError("session is closed")
        if self.pending_patient_id:
            if mid != self.pending_patient_id or message.text != self.context.transcript[-1]["text"]:
                raise ValueError("retry the pending patient message before accepting another")
        else:
            if not self.last_turn.await_patient_reply:
                raise ValueError("doctor is not awaiting patient speech")
            if any(m["message_id"] == mid for m in self.context.transcript):
                raise ValueError("message ID collision")
            record = {"message_id": mid, "role": "patient", "speaker": self.context.intake.name,
                      "text": message.text, "loop_no": self.last_turn.doctor_turn_no}
            self.context.transcript.append(record)
            self.pending_patient_id = mid
            self.case_context.accept_patient_message(self.context, record)
            view = self.view_builder.build(self.context)
            observation = self.tracker.update(self.context, view)
            self.controller.update_observation(self.context, observation)
            self.trace.append("patient", meeting_id=self.context.session.meeting_id, turn_no=record["loop_no"], output=record)
            self._checkpoint()
        if self.last_turn.doctor_turn_no >= self.config["session_protocol"]["max_loops"]:
            self.closed_reason = "budget_exhausted"
            response = self._turn(None, self.last_turn.doctor_turn_no)
            self.last_turn = response
        else:
            response = self._generate()
        self.message_results[mid] = {"text": message.text, "response": asdict(response)}
        self.pending_patient_id = None
        self._checkpoint()
        return response

    def _turn(self, message, turn_no):
        return DoctorTurn(message, turn_no, self.context.session.meeting_id, self.context.session.cbt_session_id,
                          not bool(self.closed_reason), bool(self.closed_reason), self.closed_reason)

    def _generate(self):
        context = self.context
        turn_no = sum(m["role"] == "doctor" for m in context.transcript) + 1
        if turn_no > self.config["session_protocol"]["max_loops"]:
            raise ValueError("no D61 allowed")
        before = copy.deepcopy(self.state)
        view = self.view_builder.build(context)
        session_prompt = self.progression.get_doctor_injection_block(context.doctor_name, context.intake.name, True, context.session.meeting_id)
        try:
            decision = self.controller.decide(context, session_prompt, view, self.case_context.background(context.intake), turn_no)
            guidance = self.controller.guidance(decision)
            history = self.history_service.before_reply(context, view, turn_no)
            prompt = build_chat_prompt(self.config, context, view, guidance, history)
            def accept_speech(text):
                speech = parse_chat_reply(text, context.doctor_name)
                if decision["terminate"] and any(mark in speech for mark in ("?", "？")):
                    raise ValueError("closing doctor speech must not request an answer")
                return speech
            route, fallback, error = "forced", False, ""
            try:
                speech = self.runtime.text(prompt, caller="generate_chat_forced", route="forced", retry=self.config["llm"]["forced"]["retry"],
                             callback=accept_speech)
            except Exception as exc:
                route, fallback, error = "think", True, str(exc)
                speech = self.runtime.text(prompt, caller="generate_chat", route="think", retry=self.config["llm"]["think"]["retry"],
                             callback=accept_speech)
            if not isinstance(speech, str) or not speech.strip():
                raise RuntimeError("empty accepted doctor speech")
        except Exception as exc:
            # Keep accepted patient state, roll back unspoken Planner/safety decisions.
            self.state.clear()
            self.state.update(before)
            self.trace.append("doctor_generation_failed", meeting_id=context.session.meeting_id, turn_no=turn_no,
                              meta={"error": str(exc), "accepted": False})
            self._checkpoint()
            raise
        record = {"message_id": f"{context.session.meeting_id}_d{turn_no}", "role": "doctor", "speaker": context.doctor_name,
                  "text": speech, "loop_no": turn_no}
        context.transcript.append(record)
        self.trace.append("doctor", meeting_id=context.session.meeting_id, turn_no=turn_no, prompt_text=prompt, output=record,
                          meta={"route": "forced_llm" if route == "forced" else "think_llm", "fallback": fallback, "error": error,
                                "judge": decision, "accepted": True})
        override = decision.get("_termination_reason")
        if decision["terminate"] and (override or turn_no >= self.config["session_protocol"]["min_loops"]):
            self.closed_reason = override or "doctor_terminate_after_utterance"
        self.last_turn = self._turn(speech, turn_no)
        # Commit the reply cache with the accepted doctor message. A crash after
        # this checkpoint must not turn a retry of Pn into another D(n+2).
        if self.pending_patient_id:
            patient_text = next(m["text"] for m in context.transcript if m["message_id"] == self.pending_patient_id)
            self.message_results[self.pending_patient_id] = {"text": patient_text, "response": asdict(self.last_turn)}
            self.pending_patient_id = None
        self._checkpoint()
        return self.last_turn

    def end_session(self, reason=None):
        if not self.context:
            raise ValueError("initialize before end_session")
        mid = self.context.session.meeting_id
        prior = next((r for r in self.results if r.meeting_id == mid), None)
        if prior:
            return prior
        aborted = not bool(self.closed_reason)
        if aborted and reason not in {"external_abort", "patient_exhausted", "generation_failed"}:
            raise ValueError("open session requires an explicit abort reason")
        if self.closed_reason and reason and reason != self.closed_reason:
            raise ValueError("cannot relabel actual close reason")
        self.closed_reason = self.closed_reason or reason
        view = self.view_builder.build(self.context)
        prompt = render_asset(self.config, "consultation_summary", {"conversation": view["conversation"]})
        error = ""
        try:
            summary = self.runtime.text(prompt, caller="summarize_chats", route="think", retry=self.config["consultation_summary"]["retry"])
            summary = clip_summary(summary, self.config["consultation_summary"]["max_chars"])
            if not summary:
                raise ValueError("empty consultation summary")
        except Exception as exc:
            error = str(exc)
            summary = f"会谈摘要生成失败；请回查本场真实 transcript。原因：{type(exc).__name__}。"
        self.trace.append("consultation_summary", meeting_id=mid, prompt_text=prompt, output=summary, meta={"error": error, "route": "think_llm"})
        if self.context.transcript:
            self.history.append_completed_meeting(self.context, summary)
        completion = self.controller.finish_meeting(self.context, aborted=aborted)
        transition = completion["transition"]
        refs = {}
        if self.run_dir:
            relative = Path("sessions") / f"meeting_{self.context.session.meeting_ordinal:03d}"
            directory = self.run_dir / relative
            atomic_json(directory / "transcript.json", {"meeting_id": mid, "cbt_session_id": self.context.session.cbt_session_id,
                        "messages": self.context.transcript})
            (directory / "summary.txt").write_text(summary + "\n", encoding="utf-8")
            refs = {"transcript": str(relative / "transcript.json"), "summary": str(relative / "summary.txt"), "session_result": str(relative / "session_result.json")}
        result = SessionResult(mid, self.context.session.meeting_ordinal, self.context.session.cbt_session_id,
                 self.closed_reason, copy.deepcopy(self.context.transcript), summary, completion["completion_audit"],
                 transition["action"], transition["current_session"], bool(transition["completed"]), refs)
        self.results.append(result)
        if self.run_dir:
            atomic_json(self.run_dir / refs["session_result"], asdict(result))
        self.view_builder.cache.pop(mid, None)
        self._checkpoint()
        self._write_manifest()
        return result

    def export_trace(self):
        return {"schema_version": 1, "run_id": self.run_id, "identity": copy.deepcopy(self.identity),
                "runtime": self.runtime.describe(), "records": self.trace.export(), "sessions": [asdict(r) for r in self.results],
                "current_transcript": copy.deepcopy(self.context.transcript) if self.context else [],
                "observable_state": copy.deepcopy(self.tracker.observation), "therapy_state": copy.deepcopy(self.state)}

    def _checkpoint(self):
        if not self.run_dir or not self.context:
            return
        atomic_json(self.run_dir / "checkpoints/latest.json", {"schema_version": 1, "run_id": self.run_id,
             "identity": self.identity, "runtime_kind": self.runtime.kind, "state": self.state,
             "intake": self.context.intake.to_dict(), "session": asdict(self.context.session), "transcript": self.context.transcript,
             "last_turn": asdict(self.last_turn) if self.last_turn else None, "results": [asdict(r) for r in self.results],
             "message_results": self.message_results, "pending_patient_id": self.pending_patient_id,
             "closed_reason": self.closed_reason, "observation": self.tracker.observation,
             "patient_reports": self.case_context.patient_reports, "context_cache": self.view_builder.export_state()})

    def _restore(self):
        snapshot = json.loads((self.run_dir / "checkpoints/latest.json").read_text(encoding="utf-8"))
        if snapshot["run_id"] != self.run_id or snapshot["identity"] != self.identity or snapshot["runtime_kind"] != self.runtime.kind:
            raise ValueError("resume run/config/asset/code/runtime identity mismatch")
        self.state.update(snapshot["state"])
        self.context = DoctorContext(PublicIntake.from_dict(snapshot["intake"]), SessionSpec(**snapshot["session"]), self.config["doctor"]["name"], snapshot["transcript"])
        self.last_turn = DoctorTurn(**snapshot["last_turn"]) if snapshot["last_turn"] else None
        self.results = [SessionResult(**r) for r in snapshot["results"]]
        self.message_results, self.pending_patient_id = snapshot["message_results"], snapshot["pending_patient_id"]
        self.closed_reason, self.tracker.observation = snapshot["closed_reason"], snapshot["observation"]
        self.case_context.patient_reports = snapshot["patient_reports"]
        self.view_builder.cache = snapshot["context_cache"]
        self.progression.now = self.context.session.start_at
