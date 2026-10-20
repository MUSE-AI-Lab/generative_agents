"""Preparation and scoring entrypoints; old archive CLI and scoring code unchanged."""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from modules.doctor_adapter.context import digest
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.driver import write_jsonl
from .study import load_study
from .patienthub import to_patienthub_samples, summarize_conditions as hub_summary
from .static_profile import to_static_samples, summarize_conditions as static_summary
from .ptc_emotion import to_ptc_sessions
from .longitudinal import to_longitudinal_runs, evaluate_standardized_run
from .state_expression import to_state_expression_rows, evaluate_state_rows


def evaluation_provenance():
    root = Path(__file__).resolve().parents[1]
    sources = [root/p for p in ("patienthub_eval.py", "static_profile_v6.py", "static_profile_recovery.py",
        "psi_bench_eval.py", "longitudinal_case_fidelity.py", "patienthub_rubric_zh_v1.json", "psyche_state_expression.py")]
    sources.extend(p for p in sorted(Path(__file__).parent.glob("*.py")) if p.name != "report.py")
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}


def prepare_inputs(experiment, output=None, *, allow_test_data=False, include_real_quality_issues=False, seed=42):
    study = load_study(experiment, allow_test_data=allow_test_data, include_real_quality_issues=include_real_quality_issues)
    output = Path(output or study.root / "evaluation_inputs/baseline_v1")
    hub = to_patienthub_samples(study)
    static, schedule = to_static_samples(study, seed=seed)
    full, comparison, eligibility = to_ptc_sessions(study)
    longitudinal = to_longitudinal_runs(study)
    # Scripted inputs have no real request provenance; do not fabricate states.
    state_rows = to_state_expression_rows(study) if not allow_test_data else []
    quality={rid:{'matches_main_generation_condition':meta['matches_main_generation_condition'],
        'doctor_data_quality':meta.get('doctor_data_quality'),'patient_data_quality':meta.get('patient_data_quality')}
        for rid,meta in study.runs.items()}
    identity = digest({"source": [(s["source_path"], s["source_sha256"]) for s in study.sessions],
                       'generation_quality':quality,
                       "evaluation_case": study.evaluation, "candidate_schedule": schedule, "evaluator": evaluation_provenance()})
    manifest_path = output / "input_manifest.json"
    if manifest_path.exists() and json.loads(manifest_path.read_text())["identity"] != identity:
        raise ValueError("existing evaluation projection has different source/protocol identity")
    write_jsonl(output / "patienthub/samples.jsonl", hub)
    write_jsonl(output / "static_profile_v6/samples.jsonl", static)
    atomic_json(output / "static_profile_v6/candidate_schedule.json", schedule)
    atomic_json(output / "static_profile_v6/fact_table.json", study.evaluation["static_fact_table"])
    write_jsonl(output / "ptc_emotion/full_sessions.jsonl", full)
    write_jsonl(output / "ptc_emotion/comparison_sessions.jsonl", comparison)
    atomic_json(output / "ptc_emotion/eligibility.json", eligibility)
    write_jsonl(output / "state_expression/samples.jsonl", state_rows)
    for run_id, data in longitudinal.items():
        write_jsonl(output / "longitudinal" / run_id / "turns.jsonl", data["turns"])
        atomic_json(output / "longitudinal" / run_id / "catalog.json", data["catalog"])
    artifacts = {str(p.relative_to(output)): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in output.rglob("*") if p.is_file() and p.name != "input_manifest.json"}
    manifest = {"schema_version": 1, "identity": identity, "experiment": str(study.root), "source_provenance": evaluation_provenance(),
                "sessions": len(study.sessions), "outer_runs": len(study.runs), "case_count": 1,
                "patienthub_samples": len(hub), "static_questions": len(static), "ptc_full_sessions": len(full),
                "ptc_first8_eligible_sessions": len(comparison), "longitudinal_patient_turns": sum(len(x["turns"]) for x in longitudinal.values()),
                "contains_test_data": allow_test_data and any(not x["matches_main_generation_condition"] for x in study.runs.values()),
                "generation_quality": quality,
                "has_generation_quality_issues": any(not x['matches_main_generation_condition'] for x in study.runs.values()),
                "include_real_quality_issues": include_real_quality_issues,
                "baseline_ids": sorted({s["baseline_id"] for s in study.sessions}), "clinical_validation": False,
                "artifacts": artifacts,
                "excluded_runs": [{"run_id": rid, "status": row.get("status"), "error": row.get("error")}
                    for rid, row in study.manifest["runs"].items() if row.get("status") != "completed"]}
    atomic_json(manifest_path, manifest)
    return manifest


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def cached_sample(path, identity, execute, *, resume):
    if path.exists():
        prior = json.loads(path.read_text(encoding="utf-8"))
        if not resume or prior["identity"] != identity:
            raise ValueError("evaluation cache identity mismatch or explicit resume missing")
        return prior["result"]
    result = execute()
    atomic_json(path, {"identity": identity, "result": result})
    return result


def evaluate_inputs(inputs, output, *, judge, judge_metadata, evaluators=("patienthub", "static", "ptc", "longitudinal"), resume=False,
                    ptc_reference_rows=None, ptc_external_baselines=None, workers=1):
    inputs, output = Path(inputs), Path(output)
    manifest = json.loads((inputs / "input_manifest.json").read_text(encoding="utf-8"))
    for relative, expected in manifest["artifacts"].items():
        source = (inputs / relative).resolve()
        if not source.is_relative_to(inputs.resolve()) or hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError("prepared evaluation input/source changed")
    identity = digest([manifest["identity"], judge_metadata, evaluation_provenance(), list(evaluators),
                       ptc_reference_rows, ptc_external_baselines])
    path = output / "evaluation_manifest.json"
    if path.exists() and (not resume or json.loads(path.read_text())["identity"] != identity):
        raise ValueError("evaluation output requires matching explicit resume")
    metadata = {"identity": identity, "judge": judge_metadata, "input_identity": manifest["identity"],
                "contains_test_data": manifest["contains_test_data"],
                "generation_quality":manifest.get('generation_quality',{}),
                "has_generation_quality_issues":manifest.get('has_generation_quality_issues',False),
                "clinical_validation": False, "status": "running"}
    atomic_json(path, metadata)
    summaries = {}
    def parallel_map(function, items):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(function, items))
    if "patienthub" in evaluators:
        from humanlike_validation.patienthub_eval import load_rubric, evaluate
        samples = read_jsonl(inputs / "patienthub/samples.jsonl")
        rubric = load_rubric(Path(__file__).resolve().parents[1] / "patienthub_rubric_zh_v1.json")
        settings = {"model": judge_metadata["model"], "temperature": 0, "seed": judge_metadata.get("seed", 42), "max_tokens": judge_metadata.get("max_tokens", 8192)}
        results = evaluate(output / "patienthub", samples, rubric, settings, {s["id"] for s in samples}, judge.request, retries=2, resume=resume)
        summaries["patienthub"] = hub_summary(samples, results)
    if "static" in evaluators:
        from humanlike_validation.static_profile_v6 import evaluate_sample
        samples = read_jsonl(inputs / "static_profile_v6/samples.jsonl")
        facts = json.loads((inputs / "static_profile_v6/fact_table.json").read_text())
        def score_static(sample):
            return cached_sample(output / "static_profile_v6/samples" / f"{sample['sample_id']}.json", digest([identity, sample]),
                lambda s=sample: evaluate_sample(s, facts, judge.text), resume=resume)
        rows = parallel_map(score_static, samples)
        write_jsonl(output / "static_profile_v6/rows.jsonl", rows)
        summaries["static"] = static_summary(rows)
    if "ptc" in evaluators:
        from humanlike_validation.psi_bench_eval import evaluate_session, patient_turn_rows, make_comparison_prompt, classify, summarize
        rows, comparison_rows = [], []
        def score_full(session):
            return cached_sample(output / "ptc_emotion/full" / f"{session['id']}.json", digest([identity, session, "full_chinese"]),
                lambda s=session: list(evaluate_session(s, judge.text)), resume=resume)
        for result in parallel_map(score_full, read_jsonl(inputs / "ptc_emotion/full_sessions.jsonl")):
            rows.extend(result)
        def score_comparison(session):
            def execute(s=session):
                result = []
                for row in patient_turn_rows([s]):
                    for kind in ("ptc", "emotion"):
                        prompt = make_comparison_prompt(kind, s["messages"], row["message_index"])
                        item = classify(judge.text, kind, prompt)
                        row.update({f"{kind}_{k}": v for k, v in item.items()})
                    result.append(row)
                return result
            return cached_sample(output / "ptc_emotion/comparison" / f"{session['id']}.json", digest([identity, session, "bilingual_first8"]), execute, resume=resume)
        for result in parallel_map(score_comparison, read_jsonl(inputs / "ptc_emotion/comparison_sessions.jsonl")):
            comparison_rows.extend(result)
        write_jsonl(output / "ptc_emotion/rows.jsonl", rows)
        write_jsonl(output / "ptc_emotion/comparison_rows.jsonl", comparison_rows)
        summaries["ptc"] = {"full_by_run": summarize(rows, ("dataset", "run")),
                            "first8_eligibility": json.loads((inputs / "ptc_emotion/eligibility.json").read_text()),
                            "scope": "expression labels; distribution comparison requires an explicitly frozen external reference"}
        if ptc_reference_rows is not None:
            if comparison_rows:
                from .aggregation import compare_ptc_distributions
                comparison, draws = compare_ptc_distributions(comparison_rows, ptc_reference_rows,
                    external_baselines=ptc_external_baselines)
                summaries["ptc"]["reference_comparison"] = comparison
                atomic_json(output / "ptc_emotion/bootstrap_draws.json", draws)
            else:
                summaries["ptc"]["reference_comparison"] = {"status": "not_observable", "reason": "no eligible first-eight generated sessions"}
    if "longitudinal" in evaluators:
        def score_longitudinal(folder):
            data = {"turns": read_jsonl(folder / "turns.jsonl"), "catalog": json.loads((folder / "catalog.json").read_text())}
            result = evaluate_standardized_run(data, output / "longitudinal" / folder.name,
                lambda prompt: judge.text(prompt, "longitudinal"), identity=identity, resume=resume)
            return folder.name, result
        values = dict(parallel_map(score_longitudinal, sorted((inputs / "longitudinal").iterdir())))
        summaries["longitudinal"] = values
    if "state" in evaluators:
        summaries["state"] = evaluate_state_rows(read_jsonl(inputs / "state_expression/samples.jsonl"),
            output / "state_expression", lambda prompt: judge.text(prompt, "state"), workers=workers)
    for key, value in summaries.items():
        atomic_json(output / f"{key}_summary.json", value)
    error_count = 0
    if "patienthub" in summaries:
        error_count += sum(r["status"]=="error" for r in summaries["patienthub"]["session_aspects"])
    if "static" in summaries:
        error_count += sum(len(r.get("processing_errors",[])) for r in read_jsonl(output / "static_profile_v6/rows.jsonl"))
    if "ptc" in summaries:
        error_count += sum(r.get(f"{kind}_status")!="ok" for r in read_jsonl(output / "ptc_emotion/rows.jsonl") for kind in ("ptc","emotion"))
        error_count += sum(r.get(f"{kind}_status")!="ok" for r in read_jsonl(output / "ptc_emotion/comparison_rows.jsonl") for kind in ("ptc","emotion"))
    if "longitudinal" in summaries:
        error_count += sum(r["extraction_or_judge_errors"] for r in summaries["longitudinal"].values())
    if "state" in summaries:
        error_count += sum(r["scoring_errors"] for r in summaries["state"].values())
    metadata.update(status="complete_with_errors" if error_count else "completed", scoring_errors=error_count)
    atomic_json(path, metadata)
    return summaries
