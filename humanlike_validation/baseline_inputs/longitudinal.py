"""Run-ordered claim evaluation with strictly earlier patient claims only."""
from __future__ import annotations

import copy
from datetime import datetime
from pathlib import Path

from humanlike_validation.longitudinal_case_fidelity import extract_claims, judge_claims, summarize, no_case_fact_cues
from modules.doctor_adapter.context import digest
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.driver import write_jsonl


def to_longitudinal_runs(study):
    result = {}
    for run_id in study.runs:
        turns = []
        for s in study.sessions:
            if s["run_id"] != run_id:
                continue
            for m in s["messages"]:
                if m["role"] == "patient":
                    turns.append({"id": f"T{len(turns)+1:04d}", "time": datetime.fromisoformat(s["started_at"]).strftime("%Y%m%d-%H:%M"),
                        "context": "cbt", "session": s["meeting_id"], "text": m["content"],
                        "source": f"{s['source_path']}#/messages/{m['message_ordinal']-1}",
                        "message_id": m["message_id"], "meeting_ordinal": s["meeting_ordinal"]})
        result[run_id] = {"turns": turns, "catalog": copy.deepcopy(study.evaluation["longitudinal_catalog"])}
    return result


def evaluate_standardized_run(data, output, call, *, identity, resume=False):
    output = Path(output)
    rows, prior, failures = [], [], []
    for turn in data["turns"]:
        path = output / "turn_cache" / f"{turn['id']}.json"
        signature = digest([identity, turn, prior])
        if path.exists():
            import json
            cached = json.loads(path.read_text())
            if not resume or cached["identity"] != signature:
                raise ValueError("longitudinal cache mismatch")
            claims, judged, error = cached["claims"], cached["judged"], cached["error"]
        else:
            claims, judged, error, extraction_audit = [], [], None, []
            fallback = None
            try:
                for attempt in range(2):
                    try:
                        claims = extract_claims(turn, call, extraction_audit)
                        break
                    except Exception as exc:
                        if attempt or ("truncated local judge reply" in str(exc) and no_case_fact_cues(turn["text"])):
                            raise
                if claims:
                    for attempt in range(2):
                        try:
                            judged = judge_claims(claims, data["catalog"]["facts"], list(prior), call)
                            break
                        except Exception:
                            if attempt:
                                raise
            except Exception as exc:
                if not claims and "truncated local judge reply" in str(exc) and no_case_fact_cues(turn["text"]):
                    fallback = "model output truncated; no case fact cues in utterance"
                else:
                    error = f"{type(exc).__name__}: {exc}"
            atomic_json(path, {"identity": signature, "turn": turn, "claims": claims, "judged": judged,
                "error": error, "fallback": fallback, "extraction_audit": extraction_audit})
        if error:
            failures.append({"turn": turn["id"], "error": error})
        rows.extend(judged)
        # Add this turn only after judging it; no sibling/current/future reference.
        prior.extend(claims)
    summary = summarize(rows, data["turns"], data["catalog"]["facts"], errors=len(failures))
    summary["cross_context_scope"] = "N/A: consultation-only; no resident context"
    write_jsonl(output / "claims.jsonl", rows)
    atomic_json(output / "errors.json", failures)
    atomic_json(output / "summary.json", summary)
    return summary
