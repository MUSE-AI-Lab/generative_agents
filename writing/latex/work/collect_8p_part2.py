# -*- coding: utf-8 -*-
"""八人设数字权威聚合脚本（第二步：类人验证 + 补充实验 + 准入 + 行数）。
用法: python -I collect_8p_part2.py <数据包根目录> <输出JSON路径>
"""
import csv, json, sys, os
from collections import defaultdict, Counter

ROOT = sys.argv[1]; OUT = sys.argv[2]
DET = os.path.join(ROOT, "详细版_对话与量表")
HUM = os.path.join(ROOT, "类人验证完整汇总")
SUP = os.path.join(ROOT, "补充实验_交接与统计")
SIMDATA = os.path.join(DET, "01_论文分析与图表", "八人设仿真", "data")
VAL = os.path.join(DET, "04_类人验证_APES与baseline摘要", "data", "validation")

def rd(p):
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))
def fl(x):
    if x in (None, ""): return None
    try: return float(x)
    except ValueError: return None

R = {}

# ============ 5) 情绪动态（full_composition + dynamics_by_persona_method） ============
fc = rd(os.path.join(HUM, "03_Emotional_Dynamics", "tables", "full_composition.csv"))
R["emotion_composition"] = {"rows": len(fc), "g1_by_persona": {}, "reference": {}, "baseline_neg_range": {}}
for r in fc:
    if r["scope"] != "full": continue
    grp = r["group"]
    if grp == "G1":
        R["emotion_composition"]["g1_by_persona"].setdefault(r["persona"], {})[r["label"]] = {
            "mean": fl(r["mean"]), "n": fl(r["n"]), "sessions": fl(r["sessions"]), "turns": fl(r["turns"])}
    elif grp in ("Eeyore", "HOPE"):
        R["emotion_composition"]["reference"].setdefault(grp, {})[r["label"]] = fl(r["mean"])
neg_by_method = defaultdict(list)
for r in fc:
    if r["scope"] == "full" and r["group"] not in ("G1", "G4", "G7", "Eeyore", "HOPE") and r["label"] == "negative":
        neg_by_method[r["group"]].append((fl(r["mean"]), r["persona"]))
for m, lst in neg_by_method.items():
    R["emotion_composition"]["baseline_neg_range"][m] = {"min": min(x for x, _ in lst), "max": max(x for x, _ in lst)}
# 全部 baseline（任一方法任一人设）的 neg 范围
all_bl_neg = [x for lst in neg_by_method.values() for x, _ in lst]
R["emotion_composition"]["baseline_neg_range"]["_ALL"] = {"min": min(all_bl_neg), "max": max(all_bl_neg)}

dyn = rd(os.path.join(HUM, "03_Emotional_Dynamics", "tables", "dynamics_by_persona_method.csv"))
R["emotion_deltas"] = {"rows": len(dyn), "g1_by_persona": {}, "reference": {}}
for r in dyn:
    m = r["metric"]
    if m in ("delta_positive", "delta_negative", "delta_neutral"):
        if r["group"] == "G1":
            R["emotion_deltas"]["g1_by_persona"].setdefault(r["persona"], {})[m] = {
                "mean": fl(r["mean"]), "sd": fl(r["sd"]), "n": fl(r["n"])}
        elif r["group"] in ("Eeyore", "HOPE"):
            R["emotion_deltas"]["reference"].setdefault(r["group"], {})[m] = fl(r["mean"])

# |Δneg|≤0.015 入带（负性占比 vs 参考 0.362）
ref_neg = R["emotion_composition"]["reference"].get("Eeyore", {}).get("negative")
R["emotion_band"] = {"reference_neg": ref_neg, "threshold": 0.015, "in_band": [], "edge": [], "out": []}
for p, labels in R["emotion_composition"]["g1_by_persona"].items():
    d = labels["negative"]["mean"] - ref_neg
    entry = {"persona": p, "neg": labels["negative"]["mean"], "delta": round(d, 4)}
    if abs(d) <= 0.015:
        R["emotion_band"]["in_band"].append(entry)
    elif abs(d) <= 0.05:
        R["emotion_band"]["edge"].append(entry)
    else:
        R["emotion_band"]["out"].append(entry)

# ============ 6) 距离：G1逐人设结果 ============
g1res = rd(os.path.join(HUM, "G1逐人设结果.csv"))
R["g1_per_persona"] = {
    r["persona"]: {
        "ptc_early_eeyore_js": fl(r["ptc_early_eeyore_js"]),
        "valence_early_eeyore_js": fl(r["valence_early_eeyore_js"]),
        "emotion_transition_rate": fl(r["emotion_transition_rate"]),
        "patienthub_naturalness": fl(r["patienthub_naturalness"]),
        "imcs_overall_salience_percent": fl(r["imcs_overall_salience_percent"]),
        "apes_level": fl(r["apes_level"]), "apes_rank": fl(r["apes_rank"]),
        "apes_scored_sessions": fl(r["apes_scored_sessions"]),
    } for r in g1res}
vals = [v["valence_early_eeyore_js"] for v in R["g1_per_persona"].values()]
rank = sorted(R["g1_per_persona"].items(), key=lambda kv: kv[1]["valence_early_eeyore_js"])
R["valence_js_summary"] = {"min": min(vals), "max": max(vals),
                           "ranking_asc": [[k, v["valence_early_eeyore_js"]] for k, v in rank]}

# ============ 7) PatientHub ============
cas = rd(os.path.join(HUM, "01_PatientHub", "tables", "case_aspect_summary.csv"))
R["patienthub"] = {"rows": len(cas), "total_records": 0, "ok": 0, "na": 0, "error": 0, "not_evaluated": 0}
G1_sep = defaultdict(lambda: {"n": 0, "personas": []})
fact_g1 = {}
for r in cas:
    R["patienthub"]["ok"] += int(fl(r["n_ok"]) or 0)
    R["patienthub"]["na"] += int(fl(r["n_na"]) or 0)
    R["patienthub"]["error"] += int(fl(r["n_error"]) or 0)
    R["patienthub"]["not_evaluated"] += int(fl(r["n_not_evaluated"]) or 0)
    R["patienthub"]["total_records"] += int(fl(r["sessions"]) or 0)
    if r["group"] == "G1" and r["aspect"] == "factual_consistency":
        fact_g1[r["persona"]] = {"mean": fl(r["mean"]), "ok": int(fl(r["ok"]) or 0),
                                 "na": int(fl(r["n_na"]) or 0), "error": int(fl(r["n_error"]) or 0),
                                 "sessions": int(fl(r["sessions"]) or 0),
                                 "observable_session_fraction": fl(r["observable_session_fraction"]),
                                 "mean_factual_coverage": fl(r["mean_factual_coverage"])}
R["patienthub"]["factual_consistency_g1"] = fact_g1
# 九构念 G1 分离计数（G1 > 该人设全部5个baseline 的最大均值）
BASE = ("patient_psi", "roleplaydoh", "anna_base", "patientact", "mindvoyager")
aspects = sorted({r["aspect"] for r in cas})
sep = {}
for a in aspects:
    cnt = 0; plist = []
    for p in sorted({r["persona"] for r in cas}):
        g1m = next((fl(r["mean"]) for r in cas if r["group"] == "G1" and r["aspect"] == a and r["persona"] == p), None)
        bl = [fl(r["mean"]) for r in cas if r["group"] in BASE and r["aspect"] == a and r["persona"] == p and fl(r["mean"]) is not None]
        if g1m is not None and bl and g1m > max(bl):
            cnt += 1; plist.append(p)
    sep[a] = {"personas_separated": cnt, "of": 8, "who": plist}
R["patienthub"]["g1_separation_above_all_baselines"] = sep

# ============ 8) IMCS ============
ims = rd(os.path.join(HUM, "04_IMCS", "tables", "method_summary.csv"))
R["imcs"] = {"rows": len(ims), "g1_overall": {}, "exceed_g1": {}, "late_minus_early": {}}
for r in ims:
    if r["metric"] == "overall" and r["group"] == "G1":
        R["imcs"]["g1_overall"][r["persona"]] = {"mean": fl(r["mean"]), "sd": fl(r["sd"]), "n": fl(r["n"])}
    if r["metric"] == "late_minus_early" and r["group"] == "G1":
        R["imcs"]["late_minus_early"][r["persona"]] = {"mean": fl(r["mean"]), "sd": fl(r["sd"]), "n": fl(r["n"])}
for p in R["imcs"]["g1_overall"]:
    g1m = R["imcs"]["g1_overall"][p]["mean"]
    over = []
    for r in ims:
        if r["metric"] == "overall" and r["persona"] == p and r["group"] != "G1":
            m = fl(r["mean"])
            if m is not None and m > g1m:
                over.append({"method": r["group"], "mean": m})
    R["imcs"]["exceed_g1"][p] = over
g1v = [v["mean"] for v in R["imcs"]["g1_overall"].values()]
R["imcs"]["g1_range"] = [min(g1v), max(g1v)]

# ============ 9) APES ============
ap8 = rd(os.path.join(HUM, "05_APES", "tables", "八人设主结果.csv"))
R["apes"] = {"rows": len(ap8), "by_persona": {}, "totals": {}}
tot_coded = 0; tot_sess = 0; tot_g1_coded = 0; tot_g1_planned = 0
rank_dist = Counter()
for r in ap8:
    R["apes"]["by_persona"][r["persona"]] = {
        "run_n": fl(r["run_n"]), "session_n": fl(r["session_n"]), "coded_n": fl(r["coded_n"]),
        "coded_fraction": fl(r["coded_fraction"]), "valid_passage_n": fl(r["valid_passage_n"]),
        "candidate_n": fl(r["candidate_n"]), "g1_coded_n": fl(r["g1_coded_n"]), "g1_planned_n": fl(r["g1_planned_n"]),
        "g1_mean": fl(r["g1_mean"]), "g1_observed_rank": fl(r["g1_observed_rank"]),
        "n_observed_methods": fl(r["n_observed_methods"]), "best_baseline_method": r["best_baseline_method"],
        "best_baseline_mean": fl(r["best_baseline_mean"]), "g1_minus_best_baseline": fl(r["g1_minus_best_baseline"]),
        "all_tasks_valid": r["all_tasks_valid"], "execution_finished": r["execution_finished"]}
    tot_coded += fl(r["coded_n"]); tot_sess += fl(r["session_n"])
    tot_g1_coded += fl(r["g1_coded_n"]); tot_g1_planned += fl(r["g1_planned_n"])
    rank_dist[str(fl(r["g1_observed_rank"]))] += 1
R["apes"]["totals"] = {"session_n": tot_sess, "coded_n": tot_coded, "g1_coded_n": tot_g1_coded,
                       "g1_planned_n": tot_g1_planned, "rank_distribution": dict(rank_dist)}

# ============ 12) PTC/Valence 准入 ============
sa = rd(os.path.join(HUM, "03_Emotional_Dynamics", "tables", "session_admission.csv"))
R["admission"] = {"rows": len(sa), "by_group": {}, "by_persona": {}, "totals": {}}
tot_elig = 0; tot_raw = 0
for r in sa:
    g = r["group"]
    e = int(fl(r["eligible_sessions"])); rw = int(fl(r["raw_sessions"]))
    tot_elig += e; tot_raw += rw
    R["admission"]["by_group"].setdefault(g, [0, 0])
    R["admission"]["by_group"][g][0] += e; R["admission"]["by_group"][g][1] += rw
    R["admission"]["by_persona"].setdefault(r["persona"], [0, 0])
    R["admission"]["by_persona"][r["persona"]][0] += e
    R["admission"]["by_persona"][r["persona"]][1] += rw
R["admission"]["totals"] = {"eligible": tot_elig, "raw": tot_raw}
# PTC 与 Valence 同一准入集（详见 README/coverage 表口径）

# ============ 10) A–D 补充评估 ============
ja = rd(os.path.join(SUP, "data", "figure_data", "06_judge_agreement.csv"))
R["judge_agreement"] = {"rows": len(ja), "by_comparison": {}}
byc = defaultdict(list)
for r in ja:
    a = fl(r["agreement"])
    if a is not None:
        byc[r["comparison"]].append((a, r["persona"], r["construct"], int(fl(r["n_paired"]))))
for c, lst in byc.items():
    R["judge_agreement"]["by_comparison"][c] = {
        "n_cells": len(lst), "mean_agreement": sum(x for x, *_ in lst) / len(lst),
        "min": min(x for x, *_ in lst), "max": max(x for x, *_ in lst)}

oe = rd(os.path.join(SUP, "data", "figure_data", "02_oe_order.csv"))
R["oe_order"] = {"rows": len(oe), "reversal_by_persona": {}}
for r in oe:
    if r["state"] == "reversal":
        R["oe_order"]["reversal_by_persona"].setdefault(r["persona"], {})[r["scope"]] = {
            "reversals": int(fl(r["reversals"]) or 0), "pairs": int(fl(r["pairs"]) or 0),
            "count": int(fl(r["count"]) or 0), "fraction": fl(r["fraction"])}

rf = rd(os.path.join(SUP, "data", "figure_data", "04_rf_information.csv"))
R["rf_info_g1"] = {r["persona"]: {"mean_F_minus_R": fl(r["mean_F_minus_R"]), "mean_R": fl(r["mean_R"]),
                                  "mean_F": fl(r["mean_F"]), "paired_windows": fl(r["paired_windows"]),
                                  "planned_windows": fl(r["planned_windows"])} for r in rf if r["method"] == "G1"}
R["rf_info_totals"] = {"rows": len(rf),
                       "paired_windows_sum": sum(int(fl(r["paired_windows"]) or 0) for r in rf),
                       "planned_windows_sum": sum(int(fl(r["planned_windows"]) or 0) for r in rf)}

cov1 = rd(os.path.join(SUP, "data", "figure_data", "01_coverage.csv"))
R["sup_coverage"] = {"rows": len(cov1),
                     "analyzable_sum": sum(int(fl(r["analyzable_sessions"]) or 0) for r in cov1),
                     "source_sum": sum(int(fl(r["source_sessions"]) or 0) for r in cov1)}

tr = rd(os.path.join(SUP, "data", "tables", "d_translation_summary.csv"))
R["translation"] = [{"subset": r["subset"], "source": r["source"], "kind": r["kind"],
                     "fragments": fl(r["fragments"]), "patient_turns": fl(r["patient_turns"]),
                     "turn_agreement": r["turn_agreement"]} for r in tr]

ef = rd(os.path.join(SUP, "data", "flat", "e_absolute_fact_diagnostic.csv"))
R["fact_conflict"] = [{"persona": r["persona"], "observed_E_materials": fl(r["observed_E_materials"]),
                       "valid_E_factual_scores": fl(r["valid_E_factual_scores"]),
                       "E_score_le3_count": fl(r["E_score_le3_count"]),
                       "O_E_both_valid_paired_n": fl(r["O_E_both_valid_paired_n"]),
                       "target_detected_score_drop_count": fl(r["target_detected_score_drop_count"])} for r in ef]

# A 换序（02_oe_order.csv，O_E 事实冲突对）：三种 scope 的反转/对数
R["oe_summary"] = {}
for scope in ("primary_all", "primary_shared", "qwen_shared"):
    rev = sum(int(fl(r["reversals"]) or 0) for r in oe if r["scope"] == scope and r["state"] == "reversal")
    pairs = sum(int(fl(r["pairs"]) or 0) for r in oe if r["scope"] == scope and r["state"] == "reversal")
    R["oe_summary"][scope] = {"reversals": rev, "pairs": pairs, "reversal_rate": round(rev / pairs, 4) if pairs else None}

# ============ 13) 数据可用性段行数 ============
def rowcount(p):
    with open(p, newline="", encoding="utf-8-sig") as f:
        return sum(1 for _ in csv.DictReader(f))
tables = {
    "simulation_endpoint_summary.csv": os.path.join(SIMDATA, "simulation_endpoint_summary.csv"),
    "simulation_endpoint_distribution.csv": os.path.join(SIMDATA, "simulation_endpoint_distribution.csv"),
    "simulation_measurement_stability_summary.csv": os.path.join(SIMDATA, "simulation_measurement_stability_summary.csv"),
    "simulation_trajectory_summary.csv": os.path.join(SIMDATA, "simulation_trajectory_summary.csv"),
    "simulation_outcomes_long.csv": os.path.join(SIMDATA, "simulation_outcomes_long.csv"),
    "simulation_item_changes_by_run.csv": os.path.join(SIMDATA, "simulation_item_changes_by_run.csv"),
    "simulation_condition_semantics.csv": os.path.join(SIMDATA, "simulation_condition_semantics.csv"),
    "simulation_run_validation.csv": os.path.join(SIMDATA, "simulation_run_validation.csv"),
    "patienthub_case_aspect_summary.csv": os.path.join(HUM, "01_PatientHub", "tables", "case_aspect_summary.csv"),
    "alignment_by_persona_method.csv": os.path.join(HUM, "03_Emotional_Dynamics", "tables", "alignment_by_persona_method.csv"),
    "dynamics_by_persona_method.csv": os.path.join(HUM, "03_Emotional_Dynamics", "tables", "dynamics_by_persona_method.csv"),
    "full_composition.csv": os.path.join(HUM, "03_Emotional_Dynamics", "tables", "full_composition.csv"),
    "session_admission.csv": os.path.join(HUM, "03_Emotional_Dynamics", "tables", "session_admission.csv"),
    "imcs_method_summary.csv": os.path.join(HUM, "04_IMCS", "tables", "method_summary.csv"),
    "apes_main.csv": os.path.join(HUM, "05_APES", "tables", "八人设主结果.csv"),
    "repeated_scale_scores.csv": os.path.join(DET, "02_仿真状态记忆与逐次分数", "repeated_scale_scores.csv"),
    "runtime_by_run.csv": os.path.join(VAL, "runtime_by_run.csv"),
    "runtime_by_session.csv": os.path.join(VAL, "runtime_by_session.csv"),
}
R["table_rows"] = {}
for k, p in tables.items():
    try:
        R["table_rows"][k] = rowcount(p)
    except FileNotFoundError:
        R["table_rows"][k] = "MISSING"

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(R, f, ensure_ascii=False, indent=1, default=str)
print("OK part2 ->", OUT)
print("admission totals:", R["admission"]["totals"])
print("patienthub:", {k: R["patienthub"][k] for k in ("rows", "total_records", "ok", "na", "error", "not_evaluated")})
print("imcs g1 range:", R["imcs"]["g1_range"])
print("apes totals:", R["apes"]["totals"])
print("emotion band in_band:", R["emotion_band"]["in_band"])
print("emotion ref:", R["emotion_composition"]["reference"])
print("judge agreement:", {k: (v["n_cells"], round(v["mean_agreement"], 4)) for k, v in R["judge_agreement"]["by_comparison"].items()})
print("table_rows:", json.dumps(R["table_rows"], ensure_ascii=False))
