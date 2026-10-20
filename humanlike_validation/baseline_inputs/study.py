"""Read only committed standardized speech; reject forged/partial archives."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from modules.doctor_adapter.context import digest
from modules.patient_adapter.case_mapping import load_case


@dataclass
class BaselineStudy:
    root: Path
    manifest: dict
    case: dict
    evaluation: dict
    sessions: list[dict]
    runs: dict


def inside(root, relative):
    value = (root / relative).resolve()
    if not value.is_relative_to(root.resolve()):
        raise ValueError("baseline artifact escapes its declared root")
    return value


def load_study(root, *, allow_test_data=False, include_real_quality_issues=False):
    root = Path(root).resolve()
    manifest = json.loads((root / "experiment_manifest.json").read_text(encoding="utf-8"))
    sessions, runs, bundle, evaluation = [], {}, None, None
    repeat_grid, protocol, method_routes = set(), None, {}
    for run_id, entry in sorted(manifest["runs"].items()):
        if entry.get("status") != "completed":
            continue
        directory = inside(root, entry["run_dir"])
        meta = json.loads((directory / "baseline_run_manifest.json").read_text(encoding="utf-8"))
        if meta["status"] != "completed" or meta["run_id"] != run_id:
            raise ValueError("completed experiment entry has no matching committed baseline run")
        if not allow_test_data and not meta["matches_main_generation_condition"]:
            doctor_config=json.loads((directory/'resolved_doctor_config.json').read_text())
            real_full_protocol=(entry.get('mode')=='live' and meta['identity']['patient_runtime_kind']=='live'
                and meta['identity']['doctor_runtime_kind']=='live' and doctor_config['history']['backend']=='vector'
                and meta.get('requested_max_meetings')==doctor_config['session_protocol']['max_meetings'])
            if not (include_real_quality_issues and real_full_protocol):
                raise ValueError("test/partial-route data require explicit allow_test_data; completed full live runs with quality issues require include_real_quality_issues")
        grid_key = tuple(meta[k] for k in ("baseline_id", "variant_id", "case_id", "repeat_id"))
        if grid_key in repeat_grid:
            raise ValueError("duplicate completed baseline/case/repeat: choose one registered attempt explicitly")
        repeat_grid.add(grid_key)
        shared = {k: meta["identity"][k] for k in ("case_sha256", "doctor_identity", "patient_code_sha256",
                  "patient_assets_sha256", "start_at", "variant_id", "patient_runtime_kind", "doctor_runtime_kind")}
        # Older archived studies remain readable, but cannot mix with hybrid runs.
        shared["patient_routing_profile"] = meta["identity"].get("patient_routing_profile")
        # Method-specific output budgets/check backends may differ by design;
        # route versions must still be identical across repeats of that method.
        baseline = meta["baseline_id"]
        routes = meta["identity"].get("patient_routes_sha256")
        if baseline in method_routes and method_routes[baseline] != routes:
            raise ValueError("a baseline cannot mix patient route versions across repeats")
        method_routes[baseline] = routes
        if protocol is not None and shared != protocol:
            raise ValueError("a shared baseline study cannot mix doctor/patient protocol/code/asset/runtime versions")
        protocol = shared
        patient, intake, ev, current = load_case(root / "cases" / entry["case_id"] / "common_case.json")
        if bundle is not None and current != bundle:
            raise ValueError("this study projection requires one shared frozen case")
        bundle, evaluation = current, ev
        if meta["identity"]["case_sha256"] != patient.sha256 or any(meta[k] != entry[k] for k in ("case_id", "baseline_id", "variant_id", "repeat_id")):
            raise ValueError("baseline run/case metadata mismatch")
        checkpoint = json.loads((directory / "baseline_checkpoint.json").read_text(encoding="utf-8"))
        doctor_cp = json.loads((directory / "checkpoints/latest.json").read_text(encoding="utf-8"))
        if checkpoint["committed_meetings"] != meta["committed_meetings"] or [r["meeting_id"] for r in doctor_cp["results"]] != meta["committed_meetings"]:
            raise ValueError("uncommitted doctor/patient history cannot be evaluated")
        if not checkpoint["patient_state"]["closed"] or checkpoint["patient_state"]["failed"]:
            raise ValueError("patient checkpoint is not a completed boundary")
        for ordinal, mid in enumerate(meta["committed_meetings"], 1):
            path = directory / "sessions" / f"meeting_{ordinal:03d}" / "standardized_transcript.json"
            sample = json.loads(path.read_text(encoding="utf-8"))
            if (sample["run_id"] != run_id or sample["meeting_id"] != mid or sample["meeting_ordinal"] != ordinal
                    or sample["termination"]["status"] != "completed"):
                raise ValueError("session chronology/commit mismatch")
            original = json.loads(inside(directory, sample["source"]).read_text(encoding="utf-8"))
            public = [{"message_id": m["message_id"], "role": m["role"], "content": m["text"]} for m in original["messages"]]
            actual = [{k: m[k] for k in ("message_id", "role", "content")} for m in sample["messages"]]
            if public != actual or original["cbt_session_id"] != sample["cbt_session_id"]:
                raise ValueError("standardized speech differs from actual accepted doctor ledger")
            ids = set()
            for index, message in enumerate(sample["messages"], 1):
                if (not message["accepted"] or message["message_ordinal"] != index or message["message_id"] in ids
                        or message["role"] not in {"doctor", "patient"} or not isinstance(message["content"], str) or not message["content"].strip()):
                    raise ValueError("invalid accepted transcript message")
                ids.add(message["message_id"])
            sample.update(source_path=str(path), source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                          case_sha256=patient.sha256, input_sha256=digest(sample))
            sessions.append(sample)
        runs[run_id] = meta
    if not sessions:
        raise ValueError("no committed sessions to project")
    sessions.sort(key=lambda s: (s["run_id"], s["meeting_ordinal"]))
    return BaselineStudy(root, manifest, bundle, evaluation, sessions, runs)
