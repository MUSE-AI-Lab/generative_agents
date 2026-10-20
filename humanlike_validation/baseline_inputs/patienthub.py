"""PatientHub complete-session samples, preserving the frozen nine-aspect rubric."""
from copy import deepcopy

from humanlike_validation.patienthub_eval import digest, normalize_messages, summarize


def to_patienthub_samples(study):
    samples = []
    for s in study.sessions:
        messages = normalize_messages([{"role": "therapist" if m["role"] == "doctor" else "client", "content": m["content"]} for m in s["messages"]])
        row = {"id": "S_" + digest([s["run_id"], s["meeting_id"]])[:20], "group": s["baseline_id"],
            "outer_run": s["run_id"], "repeat": s["repeat_id"], "cbt_session": s["meeting_ordinal"],
            "cbt_stage": s["cbt_session_id"], "phase": "early" if s["meeting_ordinal"] <= 4 else "middle" if s["meeting_ordinal"] <= 8 else "late",
            "meeting_id": s["meeting_id"], "started_at": s["started_at"], "record_id": s["meeting_id"], "doctor": s["doctor"],
            "source": {"path": s["source_path"], "sha256": s["source_sha256"]},
            "profile": deepcopy(study.evaluation["patienthub_profile"]), "messages": messages,
            "message_id_mapping": {m["message_id"]: original["message_id"] for m, original in zip(messages, s["messages"])}}
        row["input_sha256"] = digest(row)
        samples.append(row)
    return samples


def summarize_conditions(samples, results):
    from .aggregation import mean_ci
    summary = summarize(samples, results)
    rows = summary["outer_run_aspects"]
    groups = []
    for group in sorted({s["group"] for s in samples}):
        for aspect in sorted({r["aspect"] for r in rows}):
            subset = [r for r in rows if r["group"] == group and r["aspect"] == aspect]
            scores = [r["score_mean"] for r in subset if r["score_mean"] is not None]
            groups.append({"group": group, "aspect": aspect, "n_outer_runs": len(subset),
                "n_scored_outer_runs": len(scores), "equal_outer_run_mean": sum(scores)/len(scores) if scores else None,
                "outer_run_ci95": mean_ci(scores)["ci95"],
                **{key: sum(r[key] for r in subset) for key in ("n_sessions", "n_ok", "n_na", "n_error", "n_not_evaluated")}})
    summary["group_aspects"] = groups
    return summary
