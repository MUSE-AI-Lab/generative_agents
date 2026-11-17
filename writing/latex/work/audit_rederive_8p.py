# -*- coding: utf-8 -*-
"""独立数字审计：从八人设数据包 CSV 重derive 关键数字族。
审计官专用，只读数据包，输出 work/audit_rederived.json。"""
import csv, json, collections, os

BASE = r"D:/CarrieOu/04-Experiments/20260126-GenerativeAgentsCN/generative_agents/writing/data/论文交接_20261111_八人设"
OUT = r"D:/CarrieOu/04-Experiments/20260126-GenerativeAgentsCN/generative_agents/writing/latex/work/audit_rederived.json"

def rd(p):
    with open(p, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

res = {}

# ---------- 1. 每人负性/正性占比 + 入带计数 ----------
fc = rd(BASE + "/类人验证完整汇总/03_Emotional_Dynamics/tables/full_composition.csv")
# 空 persona 行：先看是什么
blank = [r for r in fc if not r["persona"]]
res["full_composition_blank_persona_rows"] = [
    {k: r[k] for k in ("method","label","scope","n","mean","sessions","turns")} for r in blank
]
per = {}
for r in fc:
    if not r["persona"] or r["method"] != "G1" or r["scope"] != "full":
        continue
    per.setdefault(r["persona"], {})[r["label"]] = float(r["mean"])
REF_NEG = 0.36157  # ask 给定的精确参考值
band = {}
for p, d in per.items():
    dn = d["negative"] - REF_NEG
    dp = d.get("positive")
    band[p] = {
        "neg": round(d["negative"], 6),
        "pos": round(dp, 6) if dp is not None else None,
        "abs_dn": round(abs(dn), 6),
        "in_band_strict": abs(dn) <= 0.015,
        "in_band_shown3dp": abs(round(d["negative"], 3) - round(REF_NEG, 3)) <= 0.015,
        "delta_neg": round(dn, 6),
        "delta_pos_neg_gap": round(d["negative"] - dp, 6) if dp is not None else None,
    }
res["neg_share_vs_ref"] = dict(sorted(band.items()))
inband = sorted([p for p, v in band.items() if v["in_band_strict"]])
inband3 = sorted([p for p, v in band.items() if v["in_band_shown3dp"]])
res["inband_strict_count"] = len(inband)
res["inband_strict_personas"] = inband
res["inband_shown3dp_count"] = len(inband3)
res["inband_shown3dp_personas"] = inband3

# ---------- 2. 参考敏感性（找官方参考值） ----------
try:
    rs = rd(BASE + "/类人验证完整汇总/03_Emotional_Dynamics/tables/reference_sensitivity.csv")
    res["reference_sensitivity_sample"] = rs[:6]
    res["reference_sensitivity_rows"] = len(rs)
except Exception as e:
    res["reference_sensitivity_error"] = str(e)

# ---------- 3. IMCS 范围 ----------
g1p = rd(BASE + "/类人验证完整汇总/G1逐人设结果.csv")
imcs = {r["persona"]: float(r["imcs_overall_salience_percent"]) for r in g1p}
res["imcs_per_persona"] = {k: round(v, 3) for k, v in sorted(imcs.items())}
res["imcs_min"] = round(min(imcs.values()), 4)
res["imcs_max"] = round(max(imcs.values()), 4)
res["imcs_n_persona"] = len(imcs)

# ---------- 4. APES 可评分数 ----------
apes = {r["persona"]: r["apes_scored_sessions"] for r in g1p}
res["apes_scored_sessions_per_persona"] = dict(sorted(apes.items()))
try:
    res["apes_scored_sum"] = sum(int(v) for v in apes.values())
except Exception:
    res["apes_scored_sum"] = None
mr = rd(BASE + "/类人验证完整汇总/05_APES/tables/八人设主结果.csv")
res["apes_g1_coded_n"] = {r["persona"]: r["g1_coded_n"] for r in mr}
res["apes_g1_coded_sum"] = sum(int(r["g1_coded_n"]) for r in mr)
res["apes_g1_mean_per_persona"] = {r["persona"]: round(float(r["g1_mean"]), 4) for r in mr}
# 全部 coded（六方法）
mz = rd(BASE + "/类人验证完整汇总/05_APES/tables/方法汇总.csv")
res["apes_method_summary"] = {
    r["persona"] + "|" + r["method"]: {
        "n_scored_runs": r["n_scored_runs"], "valid_sessions": r["valid_sessions"],
        "mean": round(float(r["mean"]), 4)
    } for r in mz
}

# ---------- 5. A–D 一致性两值 ----------
ja = rd(BASE + "/补充实验_交接与统计/data/figure_data/06_judge_agreement.csv")
two = {}
for r in ja:
    two.setdefault(r["comparison"], {"same": 0, "n": 0})
    two[r["comparison"]]["same"] += int(r["same"])
    two[r["comparison"]]["n"] += int(r["n_paired"])
for k, v in two.items():
    v["pct"] = round(100 * v["same"] / v["n"], 2)
res["judge_agreement_two_values"] = two
res["judge_agreement_cells"] = len(ja)
# 每人 triple_common
tc = sorted(set(int(r["triple_common_n"]) for r in ja))
res["judge_triple_common_values"] = tc

# ---------- 6. 格数候选 ----------
pc = rd(BASE + "/类人验证完整汇总/03_Emotional_Dynamics/tables/position_coverage.csv")
meths = sorted(set(r["method"] for r in pc))
res["position_coverage"] = {
    "methods": meths, "n_methods": len(meths),
    "turns": 16, "cells_per_persona": len(meths) * 16,
    "total_rows": len(pc),
}
cov = rd(BASE + "/补充实验_交接与统计/data/figure_data/01_coverage.csv")
res["coverage_grid"] = {
    "rows": len(cov),
    "personas": len(set(r["persona"] for r in cov)),
    "methods": sorted(set(r["method"] for r in cov)),
    "cells": len(cov),
}
res["coverage_sum_analyzable_G1"] = sum(int(r["analyzable_sessions"]) for r in cov if r["method"] == "G1")
res["coverage_sum_analyzable_all"] = sum(int(r["analyzable_sessions"]) for r in cov)

# ---------- 7. 运行规模 ----------
rss = rd(BASE + "/详细版_对话与量表/02_仿真状态记忆与逐次分数/repeated_scale_scores.csv")
runs = {}
for r in rss:
    runs.setdefault(r["run_name"], r["persona"])
res["total_runs"] = len(runs)
res["runs_per_persona"] = dict(sorted(collections.Counter(runs.values()).items()))
res["personas_8"] = sorted(set(runs.values()))
# 会话规模：trigger × persona 唯一 (run,trigger)
sess = set((r["run_name"], r["trigger_label"]) for r in rss)
res["unique_run_trigger_sessions"] = len(sess)
res["triggers"] = sorted(set(r["trigger_label"] for r in rss))

# ---------- 8. 补充实验 execution totals（找 34,560 / 256 候选） ----------
etp = BASE + "/补充实验_交接与统计/data/execution_totals.json"
if os.path.exists(etp):
    res["execution_totals"] = json.load(open(etp, encoding="utf-8"))
else:
    res["execution_totals"] = "missing"

# ---------- 9. PTC 组成与其它 ED 图数据 ----------
ptc = rd(BASE + "/补充实验_交接与统计/data/figure_data/05_ptc_composition.csv")
res["ptc_composition_rows"] = len(ptc)
oe = rd(BASE + "/补充实验_交接与统计/data/figure_data/02_oe_order.csv")
res["oe_order_rows"] = len(oe)
res["oe_reversals_total"] = sum(int(r["reversals"]) for r in oe if r.get("reversals"))
rf = rd(BASE + "/补充实验_交接与统计/data/figure_data/04_rf_information.csv")
res["rf_rows"] = len(rf)
dist = rd(BASE + "/补充实验_交接与统计/data/figure_data/03_ptc_reference_distance.csv")
res["ptc_distance_rows"] = len(dist)
g1dist = [r for r in dist if r["method"] == "G1" and r["matching"] == "unmatched_descriptive"]
res["g1_ptc_sqrtjs_range"] = [
    round(min(float(r["sqrt_js_ln"]) for r in g1dist), 4),
    round(max(float(r["sqrt_js_ln"]) for r in g1dist), 4),
]

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=2, default=str)
print("written", OUT)
print(json.dumps({k: res[k] for k in (
    "inband_strict_count","inband_strict_personas","inband_shown3dp_count","inband_shown3dp_personas",
    "imcs_min","imcs_max","judge_agreement_two_values","total_runs","apes_g1_coded_sum",
    "coverage_sum_analyzable_G1","g1_ptc_sqrtjs_range")}, ensure_ascii=False, indent=1))
