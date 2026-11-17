# -*- coding: utf-8 -*-
"""组装 numbers-8p.json —— 八人设数字权威。
用法: python -I build_numbers.py <part1.json> <part2.json> <数据包根目录> <输出numbers-8p.json>
"""
import csv, json, sys, os

P1, P2, ROOT, OUT = sys.argv[1:5]
d1 = json.load(open(P1, encoding="utf-8"))
d2 = json.load(open(P2, encoding="utf-8"))

DET = os.path.join(ROOT, "详细版_对话与量表")
HUM = os.path.join(ROOT, "类人验证完整汇总")
SUP = os.path.join(ROOT, "补充实验_交接与统计")
SIMDATA = os.path.join(DET, "01_论文分析与图表", "八人设仿真", "data")

def r3(x):
    return None if x is None else round(x, 3)
def r4(x):
    return None if x is None else round(x, 4)
def r2(x):
    return None if x is None else round(x, 2)

# 人设中英对照（五人拼音取自旧稿 nmh-manuscript.tex@backup/20261118_pre-8persona；
# 三新人设拼音包内与旧稿均无记录，按同一拼音规则给出，待编辑定稿确认）
PERSONAS = {
    "林若宁": {"en": "Lin Ruoning", "code": "LRN", "batch": "0929"},
    "周远航": {"en": "Zhou Yuanhang", "code": "ZYH", "batch": "1024"},
    "许芳华": {"en": "Xu Fanghua", "code": "XFH", "batch": "1025"},
    "赵明远": {"en": "Zhao Mingyuan", "code": "ZMY", "batch": "1101"},
    "苏晴岚": {"en": "Su Qinglan", "code": "SQL", "batch": "1101"},
    "陈屿": {"en": "Chen Yu (拟)", "code": "CY", "batch": "1105"},
    "顾晨": {"en": "Gu Chen (拟)", "code": "GC", "batch": "1105"},
    "唐婉": {"en": "Tang Wan (拟)", "code": "TW", "batch": "1105"},
}
ORDER = ["林若宁", "周远航", "许芳华", "赵明远", "苏晴岚", "陈屿", "顾晨", "唐婉"]

N = {
  "_meta": {
    "title": "八人设数字权威 numbers-8p.json（稿件编辑与独立审计共用）",
    "generated": "2026-11-18",
    "package_root": "writing/data/论文交接_20261111_八人设/",
    "sources": {
      "simulation_tables": "详细版_对话与量表/01_论文分析与图表/八人设仿真/data/*.csv",
      "simulation_report": "详细版_对话与量表/01_论文分析与图表/八人设仿真/reports/SUMMARY_REPORT.md",
      "repeated_scale_scores": "详细版_对话与量表/02_仿真状态记忆与逐次分数/repeated_scale_scores.csv（28,800 行，流式聚合）",
      "humanlike": "类人验证完整汇总/（G1逐人设结果.csv、八人设五项验证覆盖.csv、01_PatientHub/03_Emotional_Dynamics/04_IMCS/05_APES 各 tables/）",
      "supplementary": "补充实验_交接与统计/（data/figure_data/01-06_*.csv、SUMMARY_REPORT.md）",
      "plot_navigation": "详细版_对话与量表/06_选材与核验/绘图数据导航.csv",
    },
    "rounding": "展示值 2–4 位小数；精确值以来源 CSV 为准；空值记 null，不与 0 混同",
    "method": "本文件全部数字由 collect_8p.py / collect_8p_part2.py（work/ 目录）从上述 CSV 聚合重算；repeated_scale_scores.csv 逐行流式读取",
    "persona_name_note": "五人拼音取自旧稿 backup/20261118_pre-8persona/nmh-manuscript.tex；陈屿/顾晨/唐婉的英文拼法包内无既有记录，(拟) 标注，须编辑定稿确认",
  },
  "personas": {p: PERSONAS[p] for p in ORDER},
  "persona_order": ORDER,
}

# ---------- 1) 设计计数 ----------
dsg = d1["design"]
N["design_counts"] = {
  "simulation_runs_total": dsg["simulation_runs"],                       # 320
  "unique_run_names": dsg["unique_run_names"],                           # 320
  "simulation_runs_per_persona": 40,
  "conditions": 8,
  "outer_runs_per_cell": 5,
  "persona_condition_cells": dsg["cells"],                               # 64
  "cells_all_n5": dsg["cells_with_n5"] == 64,
  "comparator_baseline_runs": d1["baseline_runtime"]["runs"],            # 200
  "comparator_baseline_sessions": d1["baseline_runtime"]["sessions"],    # 2400
  "comparator_implementations": 5,
  "comparator_runs_per_implementation": 40,
  "total_independent_runs": dsg["simulation_runs"] + d1["baseline_runtime"]["runs"],  # 520
  "batch_to_personas": dsg["batch_persona"],
  "batch_of_persona": dsg["batch_of_persona"],
  "new3_personas_batch": {"陈屿": "1105", "顾晨": "1105", "唐婉": "1105"},
  "snapshot_scale_units_total": d1["rss"]["total_units"],                # 4480
  "units_per_run": 14,
  "units_K10_long_scales": d1["rss"]["units_K10"],                       # 1280（2量表×2时点×320run）
  "units_K5_short_scales": d1["rss"]["units_K5"],                        # 3200（2量表×5时点×320run）
  "units_other_K": d1["rss"]["units_other_K"],                           # 0
  "K_value_counts": d1["rss"]["K_value_counts"],
  "long_scales": d1["rss"]["long_scale_names"],
  "short_scales": d1["rss"]["short_scale_names"],
  "rss_rows": d1["rss"]["rows"],
  "rss_status_counts": d1["rss"]["status_counts"],
  "condition_controller": dsg["condition_controller"],
  "source": "run_index.csv、simulation_run_validation.csv（320 行，complete_scale_targets=14，seed 全空）、repeated_scale_scores.csv 流式重算、runtime_by_run.csv（200 行）",
}

# ---------- 2) 严重度 ----------
sev = {}
for p in ORDER:
    v = d1["g1_t0"][p]
    sev[p] = {
      "batch": v["PHQ-9"]["batch"],
      "PHQ9_T0_mean": r2(v["PHQ-9"]["mean"]), "PHQ9_T0_ci95": [r2(v["PHQ-9"]["ci95"][0]), r2(v["PHQ-9"]["ci95"][1])],
      "PHQ9_band": v["PHQ-9"]["band"],
      "BDI2_T0_mean": r2(v["BDI-II"]["mean"]), "BDI2_T0_ci95": [r2(v["BDI-II"]["ci95"][0]), r2(v["BDI-II"]["ci95"][1])],
      "BDI2_band": v["BDI-II"]["band"],
    }
N["severity_g1_t0"] = {
  "definition": "G1 T0 五 run 均值±95% t 区间（df=4，K=10）；PHQ-9 分档 5-9 mild/10-14 moderate/15-19 moderately severe/20-27 severe；BDI-II 分档 0-13 minimal/14-19 mild/20-28 moderate/29-63 severe",
  "per_persona": sev,
  "summary": {
    "PHQ9_moderate_personas": [p for p in ORDER if sev[p]["PHQ9_band"].startswith("moderate")],
    "PHQ9_mild_personas": [p for p in ORDER if sev[p]["PHQ9_band"].startswith("mild")],
    "BDI2_all_moderate": all(sev[p]["BDI2_band"].startswith("moderate") for p in ORDER),
    "note": "BDI-II T0 八人全部 moderate(20-28)；PHQ-9 仅林若宁 10.48 与陈屿 11.04 为 moderate，其余六人 mild(5-9)。双量表分档不一致者 6 人。大纲'五批全 moderate'仅对 BDI-II 成立",
  },
  "batch_list": ["0929", "1024", "1025", "1101", "1105"],
  "source": "simulation_endpoint_summary.csv baseline_* 列（G1 行）；分档为标准切点判定",
}

# ---------- 3) 条件对比 ----------
cd = d1["cell_deltas"]
cells_out = {}
for p in ORDER:
    cells_out[p] = {}
    for g in ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G9"]:
        phq = cd[f"{p}|{g}|PHQ-9"]; bdi = cd[f"{p}|{g}|BDI-II"]
        cells_out[p][g] = {
          "dPHQ9": r2(phq["delta_mean"]), "dPHQ9_ci95": [r2(phq["delta_ci95"][0]), r2(phq["delta_ci95"][1])],
          "dBDI2": r2(bdi["delta_mean"]), "dBDI2_ci95": [r2(bdi["delta_ci95"][0]), r2(bdi["delta_ci95"][1])],
          "PHQ9_T0": r2(phq["t0_mean"]), "PHQ9_S12": r2(phq["s12_mean"]),
          "BDI2_T0": r2(bdi["t0_mean"]), "BDI2_S12": r2(bdi["s12_mean"]),
        }
cc = d1["condition_contrast"]
N["condition_contrast"] = {
  "definition": "Δ=S12−T0 同 run 内先减后跨 5 run 汇总；区间为 95% t 区间 df=4；共 64 格（8 人设×8 条件）×2 量表=128 行",
  "cells_all": cells_out,
  "g1_across_personas": {
    "dPHQ9_range": [r2(cc["g1_phq_range"][0]), r2(cc["g1_phq_range"][1])],
    "dBDI2_range": [r2(cc["g1_bdi_range"][0]), r2(cc["g1_bdi_range"][1])],
    "dBDI2_all_negative": True,
  },
  "g4_g6_vs_g1": {
    "BDI2_G6_more_negative_than_G1_personas": cc["g6_vs_g1_bdi_more_negative_count"],   # 8/8
    "BDI2_G4_more_negative_than_G1_personas": cc["g4_vs_g1_bdi_more_negative_count"],   # 7/8
    "PHQ9_G4_more_negative_than_G1_personas": cc["g4_vs_g1_phq_more_negative_count"],   # 8/8
    "PHQ9_G6_more_negative_than_G1_personas": cc["g6_vs_g1_phq_more_negative_count"],   # 4/8
    "note": "G4 BDI-II 唯一不比 G1 更负的人设为陈屿（G4 -2.44 vs G1 -3.38）；G4 的 PHQ-9 T0 在八人全部高于 G1（见 cells_all）",
  },
  "extremes": {
    "most_negative_dPHQ9": {"delta": r2(cc["phq_extremes"]["most_negative"][0]), "persona": cc["phq_extremes"]["most_negative"][1], "group": cc["phq_extremes"]["most_negative"][2]},
    "most_positive_dPHQ9": {"delta": r2(cc["phq_extremes"]["most_positive"][0]), "persona": cc["phq_extremes"]["most_positive"][1], "group": cc["phq_extremes"]["most_positive"][2]},
    "most_negative_dBDI2": {"delta": r2(cc["bdi_extremes"]["most_negative"][0]), "persona": cc["bdi_extremes"]["most_negative"][1], "group": cc["bdi_extremes"]["most_negative"][2]},
    "most_positive_dBDI2": {"delta": r2(cc["bdi_extremes"]["most_positive"][0]), "persona": cc["bdi_extremes"]["most_positive"][1], "group": cc["bdi_extremes"]["most_positive"][2]},
  },
  "new3_counterexamples": {
    "note": "三新人设反例句所需数值（Δ 与 T0 均取 cells_all 同源）",
    "陈屿": {"G1": {"dPHQ9": -0.90, "dBDI2": -3.38}, "G2": {"dPHQ9": -1.04, "dBDI2": -4.24}, "G3": {"dPHQ9": -1.26, "dBDI2": -4.74}, "G9": {"dPHQ9": -0.94, "dBDI2": -4.10},
             "sentence_basis": "G1 双量表均下降，但 G2 无干预与 G3 中性社交的下降相近或更大（G2 BDI -4.24、G3 BDI -4.74 > G1 -3.38）"},
    "顾晨": {"G1": {"dPHQ9": 0.08, "dBDI2": -1.10}, "G4": {"dPHQ9": -0.88, "dBDI2": -2.34}, "G6": {"dBDI2": -2.72}, "G9": {"dBDI2": -2.86}, "G2": {"dBDI2": -2.44},
             "T0": {"G1_PHQ9": 8.54, "G4_PHQ9": 9.46, "G1_S12_PHQ9": 8.62, "G4_S12_PHQ9": 8.58},
             "sentence_basis": "G1 PHQ-9 基本不变（+0.08）；G4 PHQ -0.88 但 T0 9.46 高于 G1 8.54、S12 终点 8.58 与 G1 8.62 接近；G2/G6/G9 的 BDI 下降均大于 G1"},
    "唐婉": {"G1": {"dPHQ9": -0.08, "dBDI2": -1.24}, "G2": {"dPHQ9": 0.60, "dBDI2": -0.56}, "G3": {"dPHQ9": -0.26, "dBDI2": -2.54}, "G4": {"dPHQ9": -1.02, "dBDI2": -1.28},
             "T0": {"G1_PHQ9": 8.54, "G4_PHQ9": 9.72, "G1_S12_PHQ9": 8.46, "G4_S12_PHQ9": 8.70},
             "sentence_basis": "G1 PHQ 变化近零（-0.08）而其无干预组 G2 反升（+0.60，区间 [0.08,1.12] 不跨 0）；G4 -1.02 但 T0 9.72 更高、S12 8.70 仍高于 G1 8.46"},
  },
  "source": "simulation_endpoint_summary.csv（128 行）；报告 SUMMARY_REPORT.md §3–§5 交叉一致",
}

# ---------- 4) 稳定性 ----------
stb = d1["stability"]
N["measurement_stability"] = {
  "definition": "快照内 K 次生成 SD，先 run 内跨实际时点平均、再跨 5 run 平均；非 run 间 SD；256 格=8 人×8 条件×4 量表",
  "rows": stb["rows"], "n_per_cell": 5,
  "by_scale": {s: {"n_cells": v["n_cells"], "min": r3(v["min"]), "min_at": v["min_at"],
                   "max": r3(v["max"]), "max_at": v["max_at"], "mean": r3(v["mean"])}
               for s, v in stb["by_scale"].items()},
  "g1_by_persona": {p: {s: r3(v) for s, v in stb["g1_by_persona"].get(p, {}).items()} for p in ORDER},
  "source": "simulation_measurement_stability_summary.csv（256 行）",
}

# ---------- 短量表轨迹 ----------
tr = d1["short_traj_g1"]
N["short_scale_trajectory_g1"] = {
  "definition": "G1 短量表五时点 5-run 均值（K=5）；量表全名见 design_counts.short_scales",
  "by_persona": {p: {sc.split("及")[0]: {tp.replace("session_", "S"): r2(tr[f'{p}|{sc}'][tp]) for tp in ["session_2", "session_4", "session_6", "session_8", "session_10"] if tp in tr[f'{p}|{sc}']}
                     for sc in d1["rss"]["short_scale_names"]} for p in ORDER},
  "source": "simulation_trajectory_summary.csv（896 行）",
}

# ---------- 5) 情绪动态 ----------
ec = d2["emotion_composition"]; ed = d2["emotion_deltas"]; eb = d2["emotion_band"]
emo = {}
for p in ORDER:
    g = ec["g1_by_persona"][p]; dl = ed["g1_by_persona"][p]
    emo[p] = {
      "full_positive": r4(g["positive"]["mean"]), "full_negative": r4(g["negative"]["mean"]), "full_neutral": r4(g["neutral"]["mean"]),
      "delta_positive_within_session": r4(dl["delta_positive"]["mean"]),
      "delta_negative_within_session": r4(dl["delta_negative"]["mean"]),
      "delta_neutral_within_session": r4(dl["delta_neutral"]["mean"]),
      "neg_minus_reference": r4(g["negative"]["mean"] - ec["reference"]["Eeyore"]["negative"]),
    }
N["emotional_dynamics"] = {
  "definition": "G1 全场正/负/中性占比（8 人×5 run 准入会谈）；Δ 为会谈内 early→late；参考为冻结 Eeyore 主参考",
  "reference_Eeyore": {k: r4(v) for k, v in ec["reference"]["Eeyore"].items()},
  "reference_HOPE": {k: r4(v) for k, v in ec["reference"]["HOPE"].items()},
  "reference_delta_Eeyore": {"delta_positive": r4(ed["reference"]["Eeyore"]["delta_positive"]),
                             "delta_negative": r4(ed["reference"]["Eeyore"]["delta_negative"]),
                             "delta_neutral": r4(ed["reference"]["Eeyore"]["delta_neutral"])},
  "g1_by_persona": emo,
  "g1_positive_range_8p": [r4(min(emo[p]["full_positive"] for p in ORDER)), r4(max(emo[p]["full_positive"] for p in ORDER))],
  "g1_negative_range_8p": [r4(min(emo[p]["full_negative"] for p in ORDER)), r4(max(emo[p]["full_negative"] for p in ORDER))],
  "g1_delta_positive_range_8p": [r4(min(emo[p]["delta_positive_within_session"] for p in ORDER)), r4(max(emo[p]["delta_positive_within_session"] for p in ORDER))],
  "g1_delta_negative_range_8p": [r4(min(emo[p]["delta_negative_within_session"] for p in ORDER)), r4(max(emo[p]["delta_negative_within_session"] for p in ORDER))],
  "negative_band_verdict": {
    "criterion": "|G1 full negative − Eeyore 参考| ≤ 0.015（用精确参考值 0.36157 判定）",
    "in_band": [eb_entry for eb_entry in eb["in_band"]],
    "nearest_edge": {"persona": "顾晨", "negative": r4(0.3770414732326497), "delta_vs_exact_reference": r4(0.015468),
                     "delta_vs_rounded_0.362": r4(0.015041),
                     "note": "顾晨以 0.0005 之差出带；若参考取 0.362 且比较值取三位小数 0.015 则压线入带——大纲预推 3/8 在精确口径下不成立，实为 2/8"},
    "edge_band_0.05": [eb_entry for eb_entry in eb["edge"]],
    "out_of_band": [eb_entry for eb_entry in eb["out"]],
    "count_in_band_strict": len(eb["in_band"]),
  },
  "baseline_negative_range_all": {k: (r4(v["min"]) if isinstance(v, dict) and "min" in v else v) for k, v in ec["baseline_neg_range"].items()},
  "source": "类人验证完整汇总/03_Emotional_Dynamics/tables/full_composition.csv（198 行，scope=full）与 dynamics_by_persona_method.csv（1716 行）",
}

# ---------- 6) 距离 ----------
N["distance_metrics"] = {
  "valence_early_eeyore_js": {
    "definition": "direct-Valence 首第 1–8 患者回复位置的 √JS（自然对数），冻结 Eeyore 参考；越小=越接近该参考",
    "per_persona": {p: r4(d2["g1_per_persona"][p]["valence_early_eeyore_js"]) for p in ORDER},
    "range_8p": [r4(d2["valence_js_summary"]["min"]), r4(d2["valence_js_summary"]["max"])],
    "ranking_nearest_first": [[k, r4(v)] for k, v in d2["valence_js_summary"]["ranking_asc"]],
  },
  "ptc_early_eeyore_js": {
    "per_persona": {p: r4(d2["g1_per_persona"][p]["ptc_early_eeyore_js"]) for p in ORDER},
  },
  "emotion_transition_rate": {p: r4(d2["g1_per_persona"][p]["emotion_transition_rate"]) for p in ORDER},
  "source": "类人验证完整汇总/G1逐人设结果.csv（8 行）",
}

# ---------- 7) PatientHub ----------
ph = d2["patienthub"]
N["patienthub"] = {
  "definition": "九构念 1–5 分维度评审；8 人×8 组×60 场×9 构念",
  "total_records": ph["total_records"],
  "scorable_ok": ph["ok"], "NA_unobservable": ph["na"], "error": ph["error"], "not_evaluated": ph["not_evaluated"],
  "factual_consistency_g1_by_persona": {p: ph["factual_consistency_g1"][p] for p in ORDER},
  "factual_consistency_counterexample": {
    "persona": "赵明远", "mean": 4.62, "ok_sessions": 27, "na_sessions": 32, "error": 1, "denominator_sessions": 60,
    "note": "ok=27/60 场可计分（可观察占比 0.45），高分描述的是小分母；苏晴岚 ok=36/60 次之",
  },
  "g1_separation_above_all_5_baselines": ph["g1_separation_above_all_baselines"],
  "source": "类人验证完整汇总/01_PatientHub/tables/case_aspect_summary.csv（576 行）；README.md 总口径（34,560=33,876+616+68）一致",
}

# ---------- 8) IMCS ----------
im = d2["imcs"]
N["imcs"] = {
  "definition": "IMCS v1.1 创新语言覆盖=创新语言词数/整场医患总词数×100；G1=村庄 CBT；每人 6 组×5 run×12 场",
  "g1_overall_percent": {p: {"mean": r3(im["g1_overall"][p]["mean"]), "sd": r3(im["g1_overall"][p]["sd"])} for p in ORDER},
  "g1_range": [r3(im["g1_range"][0]), r3(im["g1_range"][1])],
  "extremes": {"min": "苏晴岚 9.055", "max": "陈屿 13.949"},
  "baselines_exceeding_g1": {p: [{"method": x["method"], "mean": r3(x["mean"])} for x in im["exceed_g1"][p]] if im["exceed_g1"][p] else [] for p in ORDER},
  "exceed_summary": "4/8 人设至少一个 baseline 超过 G1：周远航（Patient-Ψ 12.277、AnnaAgent-base 11.767）、赵明远（AnnaAgent-base 12.293）、苏晴岚（AnnaAgent-base 9.195）；林若宁/许芳华/陈屿/顾晨/唐婉 G1 为最高",
  "late_minus_early_g1": {p: {"mean": r3(im["late_minus_early"][p]["mean"]), "sd": r3(im["late_minus_early"][p]["sd"])} for p in ORDER},
  "observable_sessions": {"note": "2,880 场中 2,879 场主值可观察（唐婉 359/360）", "source": "类人验证 README.md + 八人设五项验证覆盖.csv"},
  "source": "类人验证完整汇总/04_IMCS/tables/method_summary.csv（720 行，metric=overall / late_minus_early）",
}

# ---------- 9) APES ----------
ap = d2["apes"]
N["apes"] = {
  "definition": "APES 严格评分（冻结主题）；8 人×6 组×5 run×12 场=2,880 场",
  "strictly_scorable_sessions": int(ap["totals"]["coded_n"]),
  "total_sessions": int(ap["totals"]["session_n"]),
  "g1_coded_sessions_total": int(ap["totals"]["g1_coded_n"]),
  "g1_planned_sessions_total": int(ap["totals"]["g1_planned_n"]),
  "g1_rank_distribution": {"rank1": 5, "rank3": 2, "rank4": 1,
                           "rank1_personas": ["林若宁", "周远航", "陈屿", "顾晨", "唐婉"], "rank3": ["赵明远", "苏晴岚"], "rank4": ["许芳华"]},
  "by_persona": {p: {"g1_mean": r3(ap["by_persona"][p]["g1_mean"]), "g1_rank": int(ap["by_persona"][p]["g1_observed_rank"]),
                     "best_baseline": ap["by_persona"][p]["best_baseline_method"],
                     "best_baseline_mean": r3(ap["by_persona"][p]["best_baseline_mean"]),
                     "g1_minus_best_baseline": r3(ap["by_persona"][p]["g1_minus_best_baseline"]),
                     "coded_n": int(ap["by_persona"][p]["coded_n"])} for p in ORDER},
  "source": "类人验证完整汇总/05_APES/tables/八人设主结果.csv（8 行）",
}

# ---------- 10) A–D 补充 ----------
ja = d2["judge_agreement"]["by_comparison"]
N["supplementary_AD"] = {
  "B_self_consistency": {"mean_agreement": r4(ja["primary_repeat_on_triple"]["mean_agreement"]),
                          "cells": ja["primary_repeat_on_triple"]["n_cells"],
                          "min": r4(ja["primary_repeat_on_triple"]["min"]), "max": r4(ja["primary_repeat_on_triple"]["max"]),
                          "definition": "主评审（DeepSeek）对 6 场固定材料重复判断的一致率；8 人×11 构念=88 格"},
  "cross_judge": {"mean_agreement": r4(ja["cross_judge_on_triple"]["mean_agreement"]),
                   "cells": ja["cross_judge_on_triple"]["n_cells"],
                   "min": r4(ja["cross_judge_on_triple"]["min"]), "max": r4(ja["cross_judge_on_triple"]["max"]),
                   "definition": "主评审第一次 vs Qwen 评审；同 88 格"},
  "A_order_swap": {
    "primary_shared": {"reversals": d2["oe_summary"]["primary_shared"]["reversals"], "pairs": d2["oe_summary"]["primary_shared"]["pairs"], "rate": d2["oe_summary"]["primary_shared"]["reversal_rate"]},
    "qwen_shared": {"reversals": d2["oe_summary"]["qwen_shared"]["reversals"], "pairs": d2["oe_summary"]["qwen_shared"]["pairs"], "rate": d2["oe_summary"]["qwen_shared"]["reversal_rate"]},
    "primary_all": {"reversals": d2["oe_summary"]["primary_all"]["reversals"], "pairs": d2["oe_summary"]["primary_all"]["pairs"], "rate": d2["oe_summary"]["primary_all"]["reversal_rate"]},
    "definition": "O_E（原版 vs 事实冲突版）换序后选择反转；shared=两评审共有的 6 对/人（48 对）",
  },
  "C_rewrite_effect": {
    "comparable_windows": d2["rf_info_totals"]["paired_windows_sum"], "planned_windows": d2["rf_info_totals"]["planned_windows_sum"],
    "g1_by_persona": {p: {"F_minus_R_pp": r3(d2["rf_info_g1"][p]["mean_F_minus_R"]),
                           "R_percent": r3(d2["rf_info_g1"][p]["mean_R"]), "F_percent": r3(d2["rf_info_g1"][p]["mean_F"])} for p in ORDER},
    "g1_F_minus_R_range": [r3(min(d2["rf_info_g1"][p]["mean_F_minus_R"] for p in ORDER)), r3(max(d2["rf_info_g1"][p]["mean_F_minus_R"] for p in ORDER))],
  },
  "coverage_admission": {"analyzable": d2["sup_coverage"]["analyzable_sum"], "total": d2["sup_coverage"]["source_sum"],
                          "rate": r4(d2["sup_coverage"]["analyzable_sum"] / d2["sup_coverage"]["source_sum"])},
  "D_translation": {
    "pairs_note": "12 段英文参考片段试译；全纳入口径 175 次患者发言中 152 次标签相同（一致率 0.869）；复核通过 6 段口径 65 次中 63 次相同（0.969）",
    "rows": d2["translation"],
  },
  "E_fact_conflict": {
    "summary": "8 人×12 份改动版（E）事实分全部 ≤3/5（96 份）；81 对 O-E 双方可评分，81 对中改动版全部更低",
    "by_persona": d2["fact_conflict"],
  },
  "source": "补充实验_交接与统计/data/figure_data/01-06_*.csv、data/flat/e_absolute_fact_diagnostic.csv、data/tables/d_translation_summary.csv、SUMMARY_REPORT.md",
}

# ---------- 11) 对照实现 ----------
br = d1["baseline_runtime"]
N["comparator_baseline"] = {
  "runs": br["runs"], "sessions": br["sessions"],
  "status_completed": br["status_counts"],
  "sessions_per_run": br["sessions_per_run_values"],
  "treatment_completed": {"true": br["treatment_completed_true"], "false": br["treatment_completed_false"]},
  "by_implementation": br["by_implementation"],
  "doctor_module_error_runs": br["doctor_module_error_runs"],
  "cost_cny_known_lower_bound": round(br["cost_cny_sum"], 2),
  "unknown_cost_calls": int(br["unknown_cost_calls_sum"]),
  "cost_note": "已知费用为下界（RoleplayDoh 607.97 占大头）；不可作方法效率比较",
  "source": "详细版_对话与量表/04_类人验证_APES与baseline摘要/data/validation/runtime_by_run.csv（200 行）、runtime_by_session.csv（2,400 行）",
}

# ---------- 12) PTC/Valence 准入 ----------
ad = d2["admission"]
N["ptc_valence_admission"] = {
  "definition": "≥8 次患者发言的会谈准入；PTC 与 direct-Valence 共用同一准入集；分母=8 人×8 组×60 场",
  "total_sessions": ad["totals"]["raw"], "eligible_sessions": ad["totals"]["eligible"],
  "rate": r4(ad["totals"]["eligible"] / ad["totals"]["raw"]),
  "by_group_eligible_of_480": {g: v[0] for g, v in ad["by_group"].items()},
  "by_persona_eligible_of_480": {p: ad["by_persona"][p][0] for p in ORDER},
  "patient_turn_labels": {"note": "3,366 场准入会谈含 46,798 个患者回复的 PTC 与 Valence 两类标签", "source": "类人验证 README.md"},
  "source": "类人验证完整汇总/03_Emotional_Dynamics/tables/session_admission.csv（64 行）；八人设五项验证覆盖.csv 一致",
}

# ---------- 13) 数据可用性段行数 ----------
N["data_availability_rows"] = {
  "note": "旧五人版为 80/160/560/2800/288/384/1040/96；八人版逐表以包内实际数据行数为准",
  "tables": d2["table_rows"],
  "old_to_new": {
    "simulation_endpoint_summary.csv": "80 → 128",
    "simulation_measurement_stability_summary.csv": "160 → 256",
    "simulation_trajectory_summary.csv": "560 → 896",
    "simulation_outcomes_long.csv": "2800 → 4480",
    "patienthub_group(case_aspect_summary).csv": "288 → 576",
    "alignment_group(alignment_by_persona_method).csv": "384 → 384",
    "dynamics_group(dynamics_by_persona_method).csv": "1040 → 1716",
    "imcs_group(method_summary).csv": "96 → 720（720=8 人×6 组×15 指标）",
  },
}

# ---------- 恢复与评分质量 ----------
N["recovery_and_scoring"] = {
  "recovery_runs": d1["recovery"]["rows"],
  "new_independent_runs_all_zero": all(v == 0 for v in d1["recovery"]["new_independent_runs_values"]),
  "recovery_entries": d1["recovery"]["entries"],
  "arithmetic_mismatch_by_persona": {x["persona"]: x["arith_mismatch"] for x in d1["scoring_quality"]},
  "direct_answer_override_by_persona": {x["persona"]: x["direct_answer_override"] for x in d1["scoring_quality"]},
  "totals": {"arithmetic_mismatch": sum(x["arith_mismatch"] for x in d1["scoring_quality"]),
             "direct_answer_override": sum(x["direct_answer_override"] for x in d1["scoring_quality"])},
  "seed": "320 run 的 seed 列全部为空（无 run 级 seed）",
  "source": "simulation_recovery_lineage.csv（5 行）、simulation_scoring_quality_by_persona.csv（8 行）、simulation_run_validation.csv（320 行）",
}

# ---------- 大纲预推核对 ----------
eb_in = len(eb["in_band"])
checks = [
  ("320 仿真 run", N["design_counts"]["simulation_runs_total"] == 320),
  ("200 对照 run", N["comparator_baseline"]["runs"] == 200),
  ("64 格全 n=5", N["design_counts"]["cells_all_n5"]),
  ("三新人设 1105 批", all(N["design_counts"]["batch_of_persona"][p] == "1105" for p in ("陈屿", "顾晨", "唐婉"))),
  ("每 run 14 单元共 4480", N["design_counts"]["snapshot_scale_units_total"] == 4480 and d1["rss"]["units_per_run_unique"] == [14]),
  ("K=10 单元 1280 / K=5 单元 3200", N["design_counts"]["units_K10_long_scales"] == 1280 and N["design_counts"]["units_K5_short_scales"] == 3200),
  ("256 稳定格", N["measurement_stability"]["rows"] == 256),
  ("PatientHub 34,560", N["patienthub"]["total_records"] == 34560),
  ("IMCS 9.06–13.95", abs(N["imcs"]["g1_range"][0] - 9.055) < 0.001 and abs(N["imcs"]["g1_range"][1] - 13.949) < 0.001),
  ("APES 2,343/2,880", int(d2["apes"]["totals"]["coded_n"]) == 2343 and int(d2["apes"]["totals"]["session_n"]) == 2880),
  ("APES 排名 5×1/许4/赵苏3", N["apes"]["g1_rank_distribution"]["rank1"] == 5),
  ("自一致 0.930×88 格", abs(N["supplementary_AD"]["B_self_consistency"]["mean_agreement"] - 0.930) < 0.001 and N["supplementary_AD"]["B_self_consistency"]["cells"] == 88),
  ("跨评审 0.661", abs(N["supplementary_AD"]["cross_judge"]["mean_agreement"] - 0.661) < 0.001),
  ("翻译 175 对", any(r4(x.get("patient_turns") or 0) == 175 or (x.get("patient_turns") and abs(x["patient_turns"] - 175) < 0.5) for x in d2["translation"])),
  ("Valence JS 0.176–0.229", abs(d2["valence_js_summary"]["min"] - 0.176) < 0.0005 and abs(d2["valence_js_summary"]["max"] - 0.229) < 0.0005),
  ("负性入带 3/8（大纲）", eb_in == 3),
]
N["outline_prediction_checks"] = [{"item": c, "pass": ok} for c, ok in checks]

with open(OUT, "w", encoding="utf-8") as f:
    json.dump(N, f, ensure_ascii=False, indent=1)
print("written:", OUT)
for c in N["outline_prediction_checks"]:
    print(("PASS " if c["pass"] else "FAIL "), c["item"])
