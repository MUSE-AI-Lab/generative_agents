#!/usr/bin/env python3
"""Isolated run-per-process patient baseline generation; no model service startup."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import uuid
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from modules.doctor_adapter import DoctorAdapter
from modules.doctor_adapter.context import load_config, safe_id
from modules.doctor_adapter.llm_runtime import LLMRuntime, ScriptedRuntime
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.case_mapping import load_case
from modules.patient_adapter.driver import BaselineExperimentDriver
from modules.patient_adapter.llm_runtime import PatientLLMRuntime, ScriptedPatientRuntime
from modules.patient_adapter.registry import BASELINES, create_patient, load_patient_config


def patient_runtime_for(baseline, mode, patient_config, run_id, experiment, *, check_backend_policy=None):
    if mode == 'scripted':
        return ScriptedPatientRuntime(run_id=run_id)
    options = {'run_id': run_id, 'ledger_path': experiment / 'api_cost' / run_id / 'patient_calls.jsonl'}
    if baseline in {'roleplaydoh', 'patientact'}:
        from runshells.simulation.baseline_recovery_transport import RecoveryPatientRuntime
        policy = (json.loads((ROOT / 'experiments/config/patient_adapter/roleplaydoh_recovery_budget_v1.json').read_text())
                  if baseline == 'roleplaydoh' else None)
        return RecoveryPatientRuntime(patient_config['llm'], **options, generation_policy=policy,
            wire_path=experiment / 'api_cost' / run_id / 'recovery_transport_calls.jsonl',
            check_backend_policy=check_backend_policy if check_backend_policy is not None else patient_config.get('check_backend_policy'))
    return PatientLLMRuntime(patient_config['llm'], **options)


def update_registration(experiment, run_id, entry, *, register=False, resume=False):
    """Merge under a process lock; parallel runs must not overwrite siblings."""
    from modules.doctor_adapter.api_cost import locked
    path = experiment / "experiment_manifest.json"
    with locked(experiment / ".manifest.lock"):
        manifest = json.loads(path.read_text()) if path.exists() else {
            "schema_version": 1, "experiment_id": experiment.name, "runs": {}}
        prior = manifest["runs"].get(run_id)
        if register and prior and not resume:
            raise ValueError("run_id already registered in experiment")
        if register and resume and (not prior or prior.get("run_dir") != entry["run_dir"]):
            raise ValueError("resume experiment registration mismatch")
        manifest["runs"][run_id] = entry
        atomic_json(path, manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", choices=[*BASELINES, "all"], default="all")
    parser.add_argument("--mode", choices=["scripted", "live", "patient-live-smoke"], default="scripted")
    parser.add_argument("--case")
    parser.add_argument("--doctor-config")
    parser.add_argument("--patient-config")
    parser.add_argument('--roleplay-check-backend-policy', type=Path)
    parser.add_argument("--experiment-id", required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=1, help="Independent run processes; default remains sequential")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-meetings", type=int, default=12)
    parser.add_argument("--output-root", default="humanlike_outputs/doctor_adapter")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if args.repeat < 1 or args.repeats < 1 or args.parallel < 1:
        parser.error("repeat counts must be positive")
    if args.baseline == "all" or args.repeats > 1:
        if args.run_id or args.resume or args.patient_config:
            parser.error("explicit run/resume/patient config is supported for one baseline/repeat")
        commands = []
        for baseline in BASELINES if args.baseline == "all" else (args.baseline,):
            for repeat in range(args.repeat, args.repeat + args.repeats):
                command = [sys.executable, str(Path(__file__).resolve()), "--baseline", baseline, "--mode", args.mode,
                    "--experiment-id", args.experiment_id, "--repeat", str(repeat), "--seed", str(args.seed),
                    "--max-meetings", str(args.max_meetings), "--output-root", args.output_root]
                for flag, value in (("--case", args.case), ("--doctor-config", args.doctor_config)):
                    if value:
                        command.extend([flag, value])
                if args.roleplay_check_backend_policy and baseline=='roleplaydoh':
                    command.extend(['--roleplay-check-backend-policy',str(args.roleplay_check_backend_policy.resolve())])
                commands.append((baseline, repeat, command))
        def execute(item):
            baseline, repeat, command = item
            folder = Path(args.output_root).resolve() / safe_id(args.experiment_id)
            log_path = folder / "logs" / f"{baseline}_r{repeat:02d}.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            started_at, clock = datetime.now(timezone.utc).isoformat(), time.monotonic()
            with log_path.open("w", encoding="utf-8") as log:
                result = subprocess.run(command, cwd=ROOT, check=False, stdout=log, stderr=subprocess.STDOUT)
            outcome = {"baseline_id": baseline, "repeat_id": repeat, "returncode": result.returncode,
                "started_at": started_at, "ended_at": datetime.now(timezone.utc).isoformat(),
                "elapsed_seconds": time.monotonic()-clock, "log": str(log_path), "command": command}
            atomic_json(folder / "process_outcomes" / f"{baseline}_r{repeat:02d}.json", outcome)
            print(json.dumps(outcome, ensure_ascii=False), flush=True)
            return outcome
        with ThreadPoolExecutor(max_workers=args.parallel) as pool:
            outcomes = list(pool.map(execute, commands))
        folder = Path(args.output_root).resolve() / safe_id(args.experiment_id)
        atomic_json(folder / "batch_result.json", {"schema_version": 1, "runs": outcomes})
        from modules.doctor_adapter.api_cost import summarize_experiment
        summarize_experiment(folder)
        return int(any(x["returncode"] for x in outcomes))
    if args.mode != "scripted":
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env", override=False)
    case, intake, evaluation, bundle = load_case(args.case)
    cfg = load_config(args.doctor_config)
    patient_config = load_patient_config(args.baseline, args.patient_config)
    patient_config["seed"] = args.seed + args.repeat - 1
    experiment = Path(args.output_root).resolve() / safe_id(args.experiment_id)
    run_id = safe_id(args.run_id or f"{args.baseline}_r{args.repeat:02d}_{uuid.uuid4().hex[:10]}")
    run_dir = experiment / "runs" / args.baseline / case.case_id / f"repeat_{args.repeat:02d}" / run_id
    if args.resume and not args.run_id:
        parser.error("resume requires --run-id")
    if args.mode == "live":
        runtime = LLMRuntime(cfg)
        from modules.model.api_cost import configure_tracking
        runtime.bind_accounting_scope(run_id, experiment)
        configure_tracking(run_id, phase="simulation", experiment_data_root=experiment, rebuild=False)
    else:
        cfg["history"]["backend"] = "lexical"
        runtime = ScriptedRuntime()
    doctor = DoctorAdapter(cfg, runtime, run_dir=run_dir, run_id=run_id, resume=args.resume)
    check_policy=patient_config.get('check_backend_policy') if args.mode=='live' else None
    if args.roleplay_check_backend_policy:
        if args.baseline!='roleplaydoh' or args.mode=='scripted' or args.resume:
            parser.error('check backend policy requires a fresh live RoleplayDoh; existing R02 uses its recorded recovery entry')
        from runshells.simulation.roleplay_check_backend import validate_policy
        check_policy=validate_policy(json.loads(args.roleplay_check_backend_policy.read_text()))
    patient_runtime = patient_runtime_for(args.baseline, args.mode, patient_config, run_id, experiment,
        check_backend_policy=check_policy)
    patient = create_patient(args.baseline, patient_config, runtime=patient_runtime, run_id=run_id, run_dir=run_dir)
    patient.initialize(case)
    driver = BaselineExperimentDriver(doctor, patient, repeat_id=args.repeat, resume=args.resume)
    case_dir = experiment / "cases" / case.case_id
    from modules.doctor_adapter.api_cost import locked
    with locked(experiment / ".case.lock"):
        if (case_dir / "common_case.json").exists() and json.loads((case_dir / "common_case.json").read_text()) != bundle:
            raise ValueError("experiment cannot change frozen common case")
        atomic_json(case_dir / "common_case.json", bundle)
    entry = {"run_dir": str(run_dir.relative_to(experiment)), "case_id": case.case_id,
        "baseline_id": args.baseline, "variant_id": patient_config["variant_id"], "repeat_id": args.repeat, "mode": args.mode, "status": "running"}
    if getattr(patient_runtime, 'generation_policy', None):
        policy_path = run_dir / 'effective_generation_policy.json'
        # Existing resume records describe the original activation boundary.
        if not policy_path.exists():
            from modules.doctor_adapter.context import digest
            policy = patient_runtime.generation_policy
            atomic_json(policy_path, {'policy': policy, 'policy_sha256': digest(policy),
                'activation': 'run_start' if not args.resume else 'explicit_closed_boundary_resume',
                'committed_sessions_preserved': len(driver.committed),
                'effective_options_source': str(patient_runtime.wire_path.relative_to(experiment))})
        entry['effective_generation_policy_file'] = str(policy_path.relative_to(experiment))
    if check_policy:
        from modules.doctor_adapter.context import digest
        check_path=run_dir/'effective_check_backend_policy.json'
        if check_path.exists():
            if json.loads(check_path.read_text())['policy_sha256'] != digest(check_policy):
                raise ValueError('recorded RoleplayDoh check policy changed; recovery refused')
        else:
            atomic_json(check_path,{'policy':check_policy,'policy_sha256':digest(check_policy),
                'activation':'run_start','mixed_backend_pilot':False,
                'effective_options_source':str(patient_runtime.wire_path.relative_to(experiment))})
        entry['effective_check_backend_policy_file']=str(check_path.relative_to(experiment))
    update_registration(experiment, run_id, entry, register=True, resume=args.resume)
    try:
        results = driver.run(intake, args.max_meetings)
    except Exception as exc:
        entry.update(status="interrupted", error=f"{type(exc).__name__}: {exc}")
        update_registration(experiment, run_id, entry)
        raise
    finally:
        from modules.doctor_adapter.api_cost import summarize_experiment
        summarize_experiment(experiment)
    entry.update(status="completed", completed_meetings=len(results))
    update_registration(experiment, run_id, entry)
    print(json.dumps({"run_id": run_id, "baseline": args.baseline, "mode": args.mode, "completed_meetings": len(results),
                      "patient_calls": len(patient_runtime.calls), "run_dir": str(run_dir)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
