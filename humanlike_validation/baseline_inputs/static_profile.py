"""Archive-independent v6 input; paired candidates, unchanged scoring functions."""
from __future__ import annotations

import json
import random

from humanlike_validation.static_profile_recovery import anonymize, build_pool
from humanlike_validation.static_profile_v6 import RECOVERY_FIELDS, RECOVERY_PROMPT, summarize
from modules.doctor_adapter.context import PROJECT_ROOT, digest


def to_static_samples(study, pool=None, seed=42):
    pool = pool or build_pool(PROJECT_ROOT / "frontend/static/assets/village/agents")
    samples, schedule = [], {}
    names = pool["names"] + [study.case["patient"]["name"], study.sessions[0]["doctor"]]
    persona = study.case["patient"]["name"]
    for s in study.sessions:
        dialogue = [{"session": 1, "messages": [{"turn": i, "role": "doctor" if m["role"] == "doctor" else "patient",
                       "content": anonymize(m["content"], names)} for i, m in enumerate(s["messages"], 1)]}]
        for field in RECOVERY_FIELDS:
            gt = anonymize(study.evaluation[field], names)
            key = json.dumps([s["case_id"], s["repeat_id"], s["meeting_ordinal"], field])
            sample_seed = int(digest([seed, key])[:16], 16)
            rng = random.Random(sample_seed)
            eligible = [p for p in pool["pools"][field] if p["text"] != gt and all(src["persona"] != persona for src in p["sources"])]
            same = [p for p in eligible if any(src["severity"] == "moderate" for src in p["sources"])]
            if len({src["persona"] for p in same for src in p["sources"]}) >= 3:
                eligible = same
            rng.shuffle(eligible)
            distractors, used = [], set()
            for item in eligible:
                other_personas = {src["persona"] for src in item["sources"]}
                if other_personas.isdisjoint(used):
                    distractors.append(item)
                    used.update(other_personas)
                if len(distractors) == 3:
                    break
            if len(distractors) != 3:
                raise ValueError("three distinct-persona static distractors are required")
            texts = [gt] + [p["text"] for p in distractors]
            rng.shuffle(texts)
            candidates = dict(zip("ABCD", texts))
            schedule[key] = {"candidates": candidates, "sample_seed": sample_seed}
            row = {"sample_id": digest([s["run_id"], s["meeting_id"], field]), "run": s["run_id"], "patient": persona,
                "persona": persona, "severity": "moderate", "condition": s["baseline_id"], "group": s["baseline_id"],
                "repeat": s["repeat_id"], "session_number": s["meeting_ordinal"], "mode": "single-session", "field": field,
                "seed": seed, "sample_seed": sample_seed, "gt": gt, "gt_label": next(k for k,v in candidates.items() if v==gt),
                "gt_source": {"case_id": s["case_id"], "case_sha256": s["case_sha256"]}, "candidates": candidates,
                "distractors": distractors, "sessions": [{"meeting": s["meeting_id"], "cbt_session": s["cbt_session_id"], "source": s["source_path"]}],
                "dialogue": dialogue, "prompt": RECOVERY_PROMPT + json.dumps({"field": field, "candidates": candidates, "sessions": dialogue}, ensure_ascii=False)}
            row["input_sha256"] = digest(row)
            samples.append(row)
    return samples, schedule


def summarize_conditions(rows):
    from .aggregation import equal_run_static_summaries
    groups = {}
    for condition in sorted({r["condition"] for r in rows}):
        runs = {r["run"]: summarize([x for x in rows if x["run"]==r["run"]]) for r in rows if r["condition"]==condition}
        groups[condition] = {"outer_runs": runs, "equal_outer_run_metrics": equal_run_static_summaries(runs),
                             "session_weighted_descriptive": summarize([r for r in rows if r["condition"]==condition])}
    return {"conditions": groups, "scope": "single frozen case; numerator/denominator retained; inferential unit is outer run"}
