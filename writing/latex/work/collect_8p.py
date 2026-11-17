# -*- coding: utf-8 -*-
"""八人设数字权威聚合脚本（第一步核心计算）。
用法: python -I collect_8p.py <数据包根目录> <输出JSON路径>
所有路径作为参数传入；不在数据包目录内建任何文件。
repeated_scale_scores.csv 采用流式逐行读取，禁止整读。
"""
import csv, json, math, sys, os
from collections import defaultdict, Counter

ROOT = sys.argv[1]
OUT = sys.argv[2]

DET = os.path.join(ROOT, "详细版_对话与量表")
HUM = os.path.join(ROOT, "类人验证完整汇总")
SUP = os.path.join(ROOT, "补充实验_交接与统计")
SIMDATA = os.path.join(DET, "01_论文分析与图表", "八人设仿真", "data")

def rd(path, encoding="utf-8-sig"):
    with open(path, newline="", encoding=encoding) as f:
        return list(csv.DictReader(f))

def fl(x):
    if x is None or x == "":
        return None
    try:
        return float(x)
    except ValueError:
        return None

R = {"_sources": {}}

# ============ 1) 设计计数 ============
# run_index.csv: 320 运行、批次×人设
run_idx = rd(os.path.join(DET, "02_仿真状态记忆与逐次分数", "run_index.csv"))
batch_persona = defaultdict(set)
run_names = set()
for r in run_idx:
    batch_persona[r["batch"]].add(r["persona"])
    run_names.add(r["run_name"])
R["design"] = {
    "simulation_runs": len(run_idx),
    "unique_run_names": len(run_names),
    "batch_persona": {b: sorted(ps) for b, ps in sorted(batch_persona.items())},
    "cells": None,  # 稍后由 condition_semantics 填
}
# 条件语义 64 格
sem = rd(os.path.join(SIMDATA, "simulation_condition_semantics.csv"))
R["design"]["cells"] = len(sem)
R["design"]["condition_controller"] = {}
for r in sem:
    R["design"]["condition_controller"].setdefault(r["group"], set()).add(r["controller"])
R["design"]["condition_controller"] = {g: sorted(v) for g, v in R["design"]["condition_controller"].items()}
R["design"]["batch_of_persona"] = {}
run_count_by_p_g = Counter()
for r in run_idx:
    R["design"]["batch_of_persona"][r["persona"]] = r["batch"]
    run_count_by_p_g[(r["persona"], r["group"])] += 1
R["design"]["runs_per_cell_unique_values"] = sorted(set(run_count_by_p_g.values()))
R["design"]["cells_with_n5"] = sum(1 for v in run_count_by_p_g.values() if v == 5)

# 对照运行 runtime_by_run.csv（200 行）
rt_run = rd(os.path.join(DET, "04_类人验证_APES与baseline摘要", "data", "validation", "runtime_by_run.csv"))
rt_sess = rd(os.path.join(DET, "04_类人验证_APES与baseline摘要", "data", "validation", "runtime_by_session.csv"))
R["baseline_runtime"] = {
    "runs": len(rt_run),
    "sessions": len(rt_sess),
    "status_counts": dict(Counter(r["status"] for r in rt_run)),
    "sessions_per_run_values": sorted(set(fl(r["sessions"]) for r in rt_run)),
    "treatment_completed_true": sum(1 for r in rt_run if str(r.get("treatment_completed")).lower() == "true"),
    "treatment_completed_false": sum(1 for r in rt_run if str(r.get("treatment_completed")).lower() == "false"),
    "doctor_module_error_runs": sum(1 for r in rt_run if (fl(r.get("doctor_module_error_count")) or 0) > 0),
    "cost_cny_sum": sum(fl(r.get("cost_cny")) or 0.0 for r in rt_run),
    "unknown_cost_calls_sum": sum(fl(r.get("unknown_cost_calls")) or 0.0 for r in rt_run),
}
# 按实现 treatment-completion 与 doctor error
tc_by_impl = defaultdict(lambda: [0, 0])  # impl -> [true, total]
err_by_impl = Counter()
cost_by_impl = defaultdict(float)
for r in rt_run:
    impl = r.get("baseline_id") or "?"
    tc_by_impl[impl][1] += 1
    if str(r.get("treatment_completed")).lower() == "true":
        tc_by_impl[impl][0] += 1
    if (fl(r.get("doctor_module_error_count")) or 0) > 0:
        err_by_impl[impl] += 1
    cost_by_impl[impl] += fl(r.get("cost_cny")) or 0.0
R["baseline_runtime"]["by_implementation"] = {
    k: {"treatment_completed_true": v[0], "runs": v[1],
        "doctor_module_error_runs": err_by_impl.get(k, 0),
        "cost_cny_sum": round(cost_by_impl[k], 6)}
    for k, v in sorted(tc_by_impl.items())
}

# ============ repeated_scale_scores.csv 流式聚合 ============
# 单元定义：run_name × trigger_label × scale → repeat 计数（K）
rss_path = os.path.join(DET, "02_仿真状态记忆与逐次分数", "repeated_scale_scores.csv")
unit_repeats = Counter()          # (run,trigger,scale) -> count of rows
scale_names = Counter()
trigger_names = Counter()
severity_by_unit = {}             # (persona,batch,group,trigger,scale) -> Counter(severity)
status_counts = Counter()
n_rows = 0
with open(rss_path, newline="", encoding="utf-8-sig") as f:
    rd_ = csv.DictReader(f)
    cols = rd_.fieldnames
    for row in rd_:
        n_rows += 1
        key = (row["run_name"], row["trigger_label"], row["scale"])
        unit_repeats[key] += 1
        scale_names[row["scale"]] += 1
        trigger_names[row["trigger_label"]] += 1
        status_counts[row["status"]] += 1
        sk = (row["persona"], row["batch"], row["group"], row["trigger_label"], row["scale"])
        severity_by_unit.setdefault(sk, Counter())[row["severity"] or "<empty>"] += 1

k_counts = Counter(unit_repeats.values())
long_units = sum(1 for (rn, tr, sc), k in unit_repeats.items() if k == 10)
short_units = sum(1 for (rn, tr, sc), k in unit_repeats.items() if k == 5)
other_units = sum(1 for k in unit_repeats.values() if k not in (5, 10))
long_scale_names = sorted({sc for (rn, tr, sc), k in unit_repeats.items() if k == 10})
short_scale_names = sorted({sc for (rn, tr, sc), k in unit_repeats.items() if k == 5})
units_per_run = Counter()
for (rn, tr, sc) in unit_repeats:
    units_per_run[rn] += 1
R["rss"] = {
    "rows": n_rows,
    "columns": cols,
    "total_units": len(unit_repeats),
    "units_K10": long_units,
    "units_K5": short_units,
    "units_other_K": other_units,
    "K_value_counts": dict(k_counts),
    "long_scale_names": long_scale_names,
    "short_scale_names": short_scale_names,
    "triggers": dict(trigger_names),
    "scale_row_counts": dict(scale_names),
    "status_counts": dict(status_counts),
    "units_per_run_unique": sorted(set(units_per_run.values())),
    "runs_with_units": len(units_per_run),
}

# ============ 2) 严重度：G1 T0 双量表均值±95%t 区间与分档 ============
# PHQ-9: 5-9 mild, 10-14 moderate, 15-19 mod-severe, 20-27 severe
# BDI-II: 0-13 minimal, 14-19 mild, 20-28 moderate, 29-63 severe
def phq_band(m):
    if m < 5: return "minimal(<5)"
    if m < 10: return "mild(5-9)"
    if m < 15: return "moderate(10-14)"
    if m < 20: return "moderately_severe(15-19)"
    return "severe(20-27)"
def bdi_band(m):
    if m <= 13: return "minimal(0-13)"
    if m <= 19: return "mild(14-19)"
    if m <= 28: return "moderate(20-28)"
    return "severe(29-63)"

ep = rd(os.path.join(SIMDATA, "simulation_endpoint_summary.csv"))
R["endpoint_rows"] = len(ep)
# endpoint_summary 为宽表：baseline_* 即 T0、endpoint_* 即 S12、change_s12_minus_t0 即 Δ
R["g1_t0"] = {}
for r in ep:
    if r["group"] != "G1":
        continue
    sc = r["scale"]
    m = fl(r["baseline_mean"]); lo = fl(r["baseline_ci95_lower"]); hi = fl(r["baseline_ci95_upper"])
    band = phq_band(m) if "PHQ" in sc else (bdi_band(m) if "BDI" in sc else None)
    R["g1_t0"].setdefault(r["persona"], {})[sc] = {
        "batch": r["batch"], "mean": m, "ci95": [lo, hi], "n": fl(r["n_outer_runs"]),
        "K": fl(r["measurement_repeats_per_snapshot"]), "band": band,
    }

# ============ 3) 条件对比：64 格 ΔPHQ-9/ΔBDI-II ============
cells = {}
for r in ep:
    key = (r["persona"], r["group"], r["scale"])
    cells.setdefault(key, []).append(r)
# endpoint_summary 是宽表：一行含 baseline/endpoint/change。逐行直接取。
R["cell_deltas"] = {}
for r in ep:
    key = f'{r["persona"]}|{r["group"]}|{r["scale"]}'
    R["cell_deltas"][key] = {
        "batch": r["batch"], "n": fl(r["n_outer_runs"]), "K": fl(r["measurement_repeats_per_snapshot"]),
        "t0_mean": fl(r["baseline_mean"]), "s12_mean": fl(r["endpoint_mean"]),
        "delta_mean": fl(r["change_s12_minus_t0"]),
        "delta_ci95": [fl(r["change_ci95_lower"]), fl(r["change_ci95_upper"])],
    }
# G1 跨人范围、G6/G4 对 G1、极值
g1_phq = [fl(r["change_s12_minus_t0"]) for r in ep if r["group"] == "G1" and "PHQ" in r["scale"]]
g1_bdi = [fl(r["change_s12_minus_t0"]) for r in ep if r["group"] == "G1" and "BDI" in r["scale"]]
all_phq = [(fl(r["change_s12_minus_t0"]), r["persona"], r["group"]) for r in ep if "PHQ" in r["scale"]]
all_bdi = [(fl(r["change_s12_minus_t0"]), r["persona"], r["group"]) for r in ep if "BDI" in r["scale"]]
R["condition_contrast"] = {
    "g1_phq_range": [min(g1_phq), max(g1_phq)],
    "g1_bdi_range": [min(g1_bdi), max(g1_bdi)],
    "phq_extremes": {"most_negative": min(all_phq), "most_positive": max(all_phq)},
    "bdi_extremes": {"most_negative": min(all_bdi), "most_positive": max(all_bdi)},
    "g6_vs_g1_bdi_more_negative_count": 0,
    "g4_vs_g1_bdi_more_negative_count": 0,
    "g6_vs_g1_phq_more_negative_count": 0,
    "g4_vs_g1_phq_more_negative_count": 0,
}
def _sc_key(s):
    return "PHQ" if "PHQ" in s else ("BDI" if "BDI" in s else s)

dmap = {(_p, r["group"], _sc_key(r["scale"])): fl(r["change_s12_minus_t0"])
        for r in ep for _p in [r["persona"]]}
personas = sorted({r["persona"] for r in ep})
for p in personas:
    for g, cnt_key in (("G4", "g4_vs_g1_bdi_more_negative_count"), ("G6", "g6_vs_g1_bdi_more_negative_count")):
        if dmap[(p, g, "BDI")] < dmap[(p, "G1", "BDI")]:
            R["condition_contrast"][cnt_key] += 1
    for g, cnt_key in (("G4", "g4_vs_g1_phq_more_negative_count"), ("G6", "g6_vs_g1_phq_more_negative_count")):
        if dmap[(p, g, "PHQ")] < dmap[(p, "G1", "PHQ")]:
            R["condition_contrast"][cnt_key] += 1
# scale 名核对（endpoint 表中实际 scale 字符串）
R["endpoint_scale_names"] = sorted({r["scale"] for r in ep})

# 三新人设反例所需数值
R["new3_contrast"] = {}
for p in ("陈屿", "顾晨", "唐婉"):
    R["new3_contrast"][p] = {g: {"PHQ": dmap[(p, g, "PHQ")], "BDI": dmap[(p, g, "BDI")]} for g in
                             ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G9") if (p, g, "PHQ") in dmap}
    # T0 起点对比 G4 vs G1
    R["new3_contrast"][p]["_t0"] = {
        "G1_PHQ": next(fl(r["baseline_mean"]) for r in ep if r["persona"] == p and r["group"] == "G1" and "PHQ" in r["scale"]),
        "G4_PHQ": next(fl(r["baseline_mean"]) for r in ep if r["persona"] == p and r["group"] == "G4" and "PHQ" in r["scale"]),
        "G1_BDI": next(fl(r["baseline_mean"]) for r in ep if r["persona"] == p and r["group"] == "G1" and "BDI" in r["scale"]),
        "G4_BDI": next(fl(r["baseline_mean"]) for r in ep if r["persona"] == p and r["group"] == "G4" and "BDI" in r["scale"]),
    }

# ============ 4) 稳定性：256 格 ============
stab = rd(os.path.join(SIMDATA, "simulation_measurement_stability_summary.csv"))
R["stability"] = {"rows": len(stab), "by_scale": {}}
by_scale = defaultdict(list)
for r in stab:
    v = fl(r["mean_snapshot_sd"])
    by_scale[r["scale"]].append((v, r["persona"], r["group"]))
for sc, vs in by_scale.items():
    vals = [v for v, _, _ in vs]
    vmin, pmin, gmin = min(vs)
    vmax, pmax, gmax = max(vs)
    R["stability"]["by_scale"][sc] = {
        "n_cells": len(vs),
        "min": vmin, "min_at": [pmin, gmin],
        "max": vmax, "max_at": [pmax, gmax],
        "mean": sum(vals) / len(vals),
        "median": sorted(vals)[len(vals) // 2],
    }
# G1 逐人设（与 SUMMARY_REPORT §6 对核）
R["stability"]["g1_by_persona"] = {}
for r in stab:
    if r["group"] == "G1":
        R["stability"]["g1_by_persona"].setdefault(r["persona"], {})[r["scale"]] = fl(r["mean_snapshot_sd"])
# n_outer_runs 唯一值
R["stability"]["n_unique"] = sorted({r["n_outer_runs"] for r in stab})

# ============ 轨迹（短量表 S2→S10，G1） ============
traj = rd(os.path.join(SIMDATA, "simulation_trajectory_summary.csv"))
R["trajectory_rows"] = len(traj)
R["short_traj_g1"] = {}
for r in traj:
    if r["group"] == "G1":
        R["short_traj_g1"].setdefault(f'{r["persona"]}|{r["scale"]}', {})[r["timepoint"]] = fl(r["mean_score"])

# ============ 恢复谱系 ============
rec = rd(os.path.join(SIMDATA, "simulation_recovery_lineage.csv"))
R["recovery"] = {
    "rows": len(rec),
    "new_independent_runs_values": [fl(r["new_independent_runs"]) for r in rec],
    "entries": [{"batch": r["batch"], "persona": r["persona"], "group": r["group"],
                 "run": r["run_name"], "reason": r["reason"]} for r in rec],
}

# ============ 评分质量（算术差异/直接答案覆盖） ============
sq = rd(os.path.join(SIMDATA, "simulation_scoring_quality_by_persona.csv"))
R["scoring_quality"] = [
    {"persona": r["persona"], "batch": r["batch"], "code": r["persona_code"],
     "outer_runs": fl(r["outer_runs"]), "recovered": fl(r["recovered_original_runs"]),
     "arith_mismatch": fl(r["arithmetic_mismatch_records"]),
     "direct_answer_override": fl(r["direct_answer_override_records"])} for r in sq]

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(R, f, ensure_ascii=False, indent=1, default=str)
print("OK part1 ->", OUT)
print("design runs:", R["design"]["simulation_runs"], "cells:", R["design"]["cells"],
      "n5 cells:", R["design"]["cells_with_n5"], "unique per-cell run counts:", R["design"]["runs_per_cell_unique_values"])
print("rss rows:", n_rows, "units:", R["rss"]["total_units"], "K10:", long_units, "K5:", short_units,
      "other:", other_units, "per-run units:", R["rss"]["units_per_run_unique"])
print("long scales:", long_scale_names, "| short:", short_scale_names)
print("g1_t0:", json.dumps(R["g1_t0"], ensure_ascii=False)[:400])
