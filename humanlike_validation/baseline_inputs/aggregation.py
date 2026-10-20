"""Generic condition statistics retaining existing per-run metric definitions."""
from __future__ import annotations

import random
from collections import Counter, defaultdict

from humanlike_validation.psi_bench_eval import LABELS, _turn_distance, analyze_clustered


def mean_ci(values, *, draws=2000, seed=42):
    values = [x for x in values if x is not None]
    if not values:
        return {"mean": None, "ci95": None, "n_outer_runs": 0}
    result = {"mean": sum(values)/len(values), "ci95": None, "n_outer_runs": len(values)}
    if len(values) > 1:
        rng = random.Random(seed)
        boot = sorted(sum(rng.choices(values,k=len(values)))/len(values) for _ in range(draws))
        result["ci95"] = [boot[int(.025*(draws-1))], boot[int(.975*(draws-1))]]
    return result


def ratio_metrics(summary, prefix=""):
    result = {}
    for key, value in summary.items():
        path = prefix + key
        if isinstance(value, dict):
            result.update(ratio_metrics(value, path+"."))
        elif (key.endswith(("accuracy", "rate", "coverage")) or key == "random_baseline") and (value is None or isinstance(value,(int,float))):
            result[path] = value
    return result


def equal_run_static_summaries(runs):
    metrics = {run: ratio_metrics(summary) for run, summary in runs.items()}
    keys = sorted({k for value in metrics.values() for k in value})
    return {key: mean_ci([value.get(key) for value in metrics.values()]) for key in keys}


def compare_ptc_distributions(rows, reference_rows, *, external_baselines=None, reference_name="ESC_real", draws=2000, seed=42):
    """First-eight comparison, with optional reuse of the archived external design.

    Generated methods are conditions, never the original function's external
    `baselines`. Without aligned external synthetic groups we use the same JS
    distance and repeat/session clustering in a generic reference comparison.
    """
    conditions = sorted({r["dataset"] for r in rows})
    if not conditions or not reference_rows:
        raise ValueError("generated conditions and a frozen reference are required")
    if reference_name in conditions:
        raise ValueError("reference and generated identities must differ")
    reference = [{**r, "dataset": reference_name} for r in reference_rows]
    if external_baselines:
        external = [{**r, "dataset": name} for name, values in external_baselines.items() for r in values]
        return analyze_clustered([*rows,*reference,*external], conditions=conditions,
            baselines=sorted(external_baselines), reference=reference_name, turns=8, bootstraps=draws, seed=seed)
    grouped = defaultdict(list)
    for r in [*rows,*reference]:
        grouped[(r["dataset"],r["id"])].append(r)
    for (dataset,mid), values in grouped.items():
        if sorted(r["turn_index"] for r in values)!=list(range(8)):
            raise ValueError("each comparison session must contain exactly the first eight patient turns")
        if dataset!=reference_name and (len({r.get('repeat') for r in values})!=1 or values[0].get('repeat') is None):
            raise ValueError("generated reference comparisons require repeat clusters")
    rng = random.Random(seed)
    comparisons, draw_values = {}, {c:{k:[] for k in LABELS} for c in conditions}
    complete={}
    ref_sessions=[v for (name,_),v in grouped.items() if name==reference_name]
    for condition in conditions:
        ours=[r for r in rows if r["dataset"]==condition]
        comparisons[condition]={};complete[condition]={}
        for kind in LABELS:
            valid=sum(r.get(f'{kind}_status')=='ok' and r.get(f'{kind}_label') in LABELS[kind] for r in ours)
            ref_valid=all(r.get(f'{kind}_status')=='ok' and r.get(f'{kind}_label') in LABELS[kind] for r in reference)
            complete[condition][kind]=valid==len(ours) and ref_valid
            # Keep every admitted first-eight session. A failed classification
            # makes only this condition/metric NA; never impute a category or
            # drop a short/low-coverage session to produce a ranking.
            metric=(_turn_distance(reference,ours,kind,8) if complete[condition][kind] else
                    {'mean':None,'per_turn':[None]*8,'valid_turns':0})
            metric.update(status='ok' if complete[condition][kind] else 'NA_incomplete_classification',
                label_valid_n=valid,label_expected_n=len(ours),label_coverage=valid/len(ours),
                invalid_label_n=len(ours)-valid)
            comparisons[condition][kind]=metric
    for _ in range(draws):
        ref_draw=[r for cluster in rng.choices(ref_sessions,k=len(ref_sessions)) for r in cluster]
        for condition in conditions:
            by_repeat=defaultdict(list)
            for (name,_),values in grouped.items():
                if name==condition:
                    by_repeat[values[0]['repeat']].append(values)
            sample=[]
            for repeat in rng.choices(sorted(by_repeat),k=len(by_repeat)):
                clusters=by_repeat[repeat]
                sample.extend(r for cluster in rng.choices(clusters,k=len(clusters)) for r in cluster)
            for kind in LABELS:
                draw_values[condition][kind].append(_turn_distance(ref_draw,sample,kind,8)['mean']
                    if complete[condition][kind] else None)
    for condition in conditions:
        for kind in LABELS:
            values=sorted(x for x in draw_values[condition][kind] if x is not None)
            comparisons[condition][kind]['ci95']=[values[int(.025*(len(values)-1))],values[int(.975*(len(values)-1))]] if values else None
    return {"design":{"reference":reference_name,"unit":"repeat/session clusters; external reference session clusters",
        "case_count":1,"turns":8,"js":"SciPy Jensen-Shannon distance, natural-log base","seed":seed,"draws":draws,
        "scope":"expression distribution only; no same-stimulus claim"},"comparisons":comparisons}, draw_values
