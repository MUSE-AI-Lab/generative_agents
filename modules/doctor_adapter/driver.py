"""Independent multi-session driver; patient receives only spoken doctor text.

Patient plugins implement begin_session(public_calendar), respond(str), and
optionally end_session(), export_state()/load_state(). No doctor prompts or
decisions are passed across this boundary. Resume is supported at completed
meeting boundaries, where both participants have persisted their state.
"""
from __future__ import annotations

import argparse
import importlib
import json
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from .adapter import DoctorAdapter
from .context import PatientMessage, PublicIntake, SessionSpec, load_config, safe_id
from .llm_runtime import LLMRuntime, ScriptedRuntime, resolve_client_config
from .trace import atomic_json


class ScriptedPatient:
    """Synthetic interface fixture; never a patient-simulator baseline."""
    def __init__(self, messages=None):
        self.messages = messages
        self.index = 0

    def begin_session(self, public_calendar):
        self.calendar = dict(public_calendar)

    def respond(self, doctor_message):
        if self.messages is not None:
            if self.index >= len(self.messages):
                return None
            reply = self.messages[self.index]
        else:
            reply = (f"这是接口测试第 {self.index + 1} 次回复。我还没有执行上次提到的行动，"
                     "刚才注意到自己把没有及时回复理解成了被否定；想先检查这个想法。")
        self.index += 1
        return reply

    def end_session(self):
        pass

    def export_state(self):
        return {"index": self.index}

    def load_state(self, value):
        self.index = int(value["index"])


class MultiSessionDriver:
    def __init__(self, doctor, patient, *, start_at="2026-06-14T09:30:00+08:00"):
        self.doctor, self.patient = doctor, patient
        self.start_at = datetime.fromisoformat(start_at)
        if self.start_at.tzinfo is None:
            raise ValueError("start_at requires timezone")

    def run(self, intake, max_meetings=None):
        intake = intake if isinstance(intake, PublicIntake) else PublicIntake.from_dict(intake)
        doctor = self.doctor
        limit = doctor.config["session_protocol"]["max_meetings"] if max_meetings is None else max_meetings
        if not 1 <= limit <= doctor.config["session_protocol"]["max_meetings"]:
            raise ValueError("invalid meeting budget")
        if doctor.context and doctor.context.session.meeting_id not in doctor.state.get("processed_meetings", {}):
            raise ValueError("driver resume requires a finalized meeting; use DoctorAdapter to recover an active conversation")
        if doctor.results:
            if not doctor.run_dir or not hasattr(self.patient, "load_state"):
                raise ValueError("resumed driver needs a restorable patient")
            path = doctor.run_dir / "patient_checkpoint.json"
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            if snapshot["meeting_id"] != doctor.results[-1].meeting_id:
                raise ValueError("patient/doctor checkpoint meeting mismatch")
            self.patient.load_state(snapshot["state"])
        for ordinal in range(len(doctor.results) + 1, limit + 1):
            if doctor.results and doctor.results[-1].treatment_completed:
                break
            moment = self.start_at + timedelta(days=(ordinal - 1) * doctor.config["session_protocol"]["interval_days"])
            mid = f"{doctor.run_id}_meeting_{ordinal:03d}"
            public_calendar = {"meeting_id": mid, "meeting_ordinal": ordinal, "start_at": moment.isoformat()}
            self.patient.begin_session(public_calendar)
            turn = doctor.initialize(intake, SessionSpec(**public_calendar))
            exhausted = False
            try:
                while turn.await_patient_reply:
                    reply = self.patient.respond(turn.message)
                    if reply is None:
                        exhausted = True
                        break
                    if not isinstance(reply, str) or not reply.strip():
                        raise ValueError("patient plugin must return nonempty final speech or None")
                    turn = doctor.respond(PatientMessage(reply, f"{mid}_p{turn.doctor_turn_no}"))
            except Exception:
                # Retain active checkpoint for explicit recovery; do not invent a completion.
                raise
            result = doctor.end_session("patient_exhausted" if exhausted else None)
            if hasattr(self.patient, "end_session"):
                self.patient.end_session()
            if doctor.run_dir and hasattr(self.patient, "export_state"):
                atomic_json(doctor.run_dir / "patient_checkpoint.json", {"meeting_id": result.meeting_id, "state": self.patient.export_state()})
            if exhausted or result.treatment_completed:
                break
        return list(doctor.results)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Standalone Progressive D observable CBT doctor")
    parser.add_argument("--config")
    parser.add_argument("--case", help="PublicIntake JSON only; no private case state")
    parser.add_argument("--demo", action="store_true", help="use a labelled synthetic public intake and scripted patient")
    parser.add_argument("--mode", choices=["scripted", "live"], default="scripted")
    parser.add_argument("--patient-factory", help="module:function accepting patient-config mapping")
    parser.add_argument("--patient-config")
    parser.add_argument("--output-root")
    parser.add_argument("--experiment-id", default="doctor_adapter_smoke")
    parser.add_argument("--condition-id", default="scripted_fixture")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--run-id")
    parser.add_argument("--max-meetings", type=int)
    parser.add_argument("--start-at", default="2026-06-14T09:30:00+08:00")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    if args.case:
        intake = PublicIntake.from_dict(json.loads(Path(args.case).read_text(encoding="utf-8")))
    elif args.demo:
        intake = PublicIntake("synthetic_case", "测试患者", age=18, help_seeking_topic="学习和人际困扰",
                              sources={"help_seeking_topic": "synthetic plumbing fixture"})
    else:
        parser.error("provide --case public-intake.json or explicitly use --demo")
    if args.patient_factory:
        module, name = args.patient_factory.split(":", 1)
        patient_config = json.loads(Path(args.patient_config).read_text(encoding="utf-8")) if args.patient_config else {}
        patient = getattr(importlib.import_module(module), name)(patient_config)
    elif args.demo:
        patient = ScriptedPatient()
    else:
        parser.error("provide --patient-factory or explicitly use --demo")
    if args.mode == "scripted":
        runtime = ScriptedRuntime()
        config["history"]["backend"] = "lexical"
    else:
        for route in ("think", "forced"):
            resolve_client_config(config["llm"][route])
        runtime = LLMRuntime(config)
    if args.repeat < 1:
        parser.error("repeat must be positive")
    if args.resume and not args.run_id:
        parser.error("resume requires explicit --run-id")
    run_id = safe_id(args.run_id or f"run_{uuid.uuid4().hex[:12]}")
    root = Path(args.output_root or config["output"]["output_root"]).resolve()
    experiment_dir = root / safe_id(args.experiment_id)
    run_dir = experiment_dir / "runs" / safe_id(args.condition_id) / intake.case_id / f"repeat_{args.repeat:02d}" / run_id
    experiment_path = experiment_dir / "experiment_manifest.json"
    manifest = json.loads(experiment_path.read_text(encoding="utf-8")) if experiment_path.exists() else {"schema_version": 1, "experiment_id": args.experiment_id, "runs": {}}
    if run_id in manifest["runs"] and manifest["runs"][run_id]["run_dir"] != str(run_dir.relative_to(experiment_dir)):
        raise ValueError("run_id must be unique within experiment")
    if args.resume and run_id not in manifest["runs"]:
        raise ValueError("resume experiment manifest entry missing")
    if args.mode == "live":
        from modules.model.api_cost import configure_tracking
        runtime.bind_accounting_scope(run_id, experiment_dir)
        configure_tracking(run_id, phase="simulation", experiment_data_root=experiment_dir, rebuild=False)
    doctor = DoctorAdapter(config, runtime, run_dir=run_dir, run_id=run_id, resume=args.resume)
    entry = {"condition_id": args.condition_id, "case_id": intake.case_id, "repeat_id": args.repeat,
             "run_dir": str(run_dir.relative_to(experiment_dir)), "runtime_kind": runtime.kind,
             "patient_type": f"{type(patient).__module__}:{type(patient).__name__}", "start_at": args.start_at,
             "api_cost": f"api_cost/{run_id}/calls.jsonl" if args.mode == "live" else None,
             "status": "running"}
    if args.resume and any(manifest["runs"][run_id].get(k) != entry[k] for k in ("patient_type", "start_at", "runtime_kind")):
        raise ValueError("resumed driver identity/calendar mismatch")
    manifest["runs"][run_id] = entry
    atomic_json(experiment_path, manifest)
    try:
        results = MultiSessionDriver(doctor, patient, start_at=args.start_at).run(intake, args.max_meetings)
    except Exception as exc:
        entry.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        atomic_json(experiment_path, manifest)
        raise
    finally:
        if args.mode == "live":
            from .api_cost import summarize_experiment
            summarize_ledger(experiment_dir / "api_cost" / run_id, len(doctor.results))
            summarize_experiment(experiment_dir)
    entry.update(status="completed" if results and results[-1].treatment_completed else "meeting_budget_or_patient_exhausted", completed_meetings=len(results))
    atomic_json(experiment_path, manifest)
    atomic_json(run_dir / "trace_export.json", doctor.export_trace())
    if args.mode == "live":
        summarize_ledger(experiment_dir / "api_cost" / run_id, len(results))
    print(json.dumps({"run_dir": str(run_dir), "meetings": len(results), "treatment_completed": bool(results and results[-1].treatment_completed),
                      "runtime_kind": runtime.kind}, ensure_ascii=False))
    return 0


def summarize_ledger(directory, meeting_count):
    """Aggregate actual calls without the old summary's town path assumptions."""
    from .api_cost import summarize_ledger as summarize
    return summarize(directory, meeting_count)


if __name__ == "__main__":
    raise SystemExit(main())
