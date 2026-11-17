# 八人设实验事实表（论文写作专用）

- 整理日期：2026-11-18（替换 2026-11-04 五人设版；替换前版本存 `writing/latex/backup/20261118_pre-8persona/fact-sheet.md`）
- 来源包：`writing/data/论文交接_20261111_八人设/`（详细版 10,238 文件、类人验证 776、补充实验 133，已逐成员核验完整，见 git `20d87ee`/`57cd998`）
- 配套数字权威：`writing/latex/work/numbers-8p.json`（本表每个数字与其一致；聚合脚本 `work/collect_8p.py`、`work/collect_8p_part2.py` 可复算）
- 读数规则：全部数字取自包内 CSV/报告原文；合计与判定由脚本从这些表逐行重算（见 §18）。CSV 空值一律记"未记录/不适用"，不当 0，不插值。展示值 2–4 位小数，精确值以 CSV 为准。
- 禁写总则：全部结果为描述性模拟结果，不是真人临床疗效；不做显著性检验、不标星号、不做优劣排名。
- **对替换大纲（2026-11-18）的两处更正**：① 负性占比 |Δ|≤0.015 入带为 **2/8（林若宁、许芳华）**而非大纲预推的 3/8——顾晨 0.37704 对精确参考 0.36157 差 0.0155（>0.015，且对四舍五入参考 0.362 亦差 0.0150>0.015），以 0.0005 之差出带；标题计数须写 "two of eight"，顾晨作边缘个案报告。② "五批全 moderate"仅对 **BDI-II T0** 成立（八人全 20–28）；PHQ-9 T0 仅林若宁（10.48）与陈屿（11.04）为 moderate，其余六人 mild（5–9），六人双量表分档不一致。其余大纲预推值（320/200/64/4480/34,560/9.06–13.95/2,343/APES 排名/0.930×88/0.661/175 对/0.176–0.229）逐项核验一致（`numbers-8p.json: outline_prediction_checks`）。

---

## 1. 人设清单与批次归属

| 人设 | 英文 | 代码 | 批次 | 仿真 run | 对照 run | 说明 |
|---|---|---|---|---:|---:|---|
| 林若宁 | Lin Ruoning | LRN | 0929 | 40 | 25 | 拼音取自旧稿 `backup/20261118_pre-8persona/nmh-manuscript.tex` |
| 周远航 | Zhou Yuanhang | ZYH | 1024 | 40 | 25 | 同上 |
| 许芳华 | Xu Fanghua | XFH | 1025 | 40 | 25 | 同上 |
| 赵明远 | Zhao Mingyuan | ZMY | 1101 | 40 | 25 | 同上 |
| 苏晴岚 | Su Qinglan | SQL | 1101 | 40 | 25 | 八人设版已补齐对照与全部五项验证（不再"待补"） |
| 陈屿 | Chen Yu（拟） | CY | 1105 | 40 | 25 | **英文拼法包内与旧稿均无记录**，按旧稿拼音规则暂拟，定稿须编辑确认 |
| 顾晨 | Gu Chen（拟） | GC | 1105 | 40 | 25 | 同上 |
| 唐婉 | Tang Wan（拟） | TW | 1105 | 40 | 25 | 同上 |

来源：`详细版_对话与量表/02_仿真状态记忆与逐次分数/run_index.csv`（320 行）、`类人验证完整汇总/00_统一底表/coverage_overview.csv`（16 行，每人 baseline_run_n=25）、八人设仿真报告 `SUMMARY_REPORT.md` §2 人设代码表。人设-批次混杂不可分离：三新人设全部在 1105 批。

---

## 2. 统计单位与口径（硬约束，全部沿用并核验）

| 要点 | 事实 | 来源 |
|---|---|---|
| 独立单位 | 每个 persona×condition 的统计单位是独立 outer run；不是会谈、turn、条目或快照 | 八人设仿真报告 `SUMMARY_REPORT.md` §2 |
| 每格样本量 | 每人设×条件 **n=5**；64 格全部 n=5（`runs_per_cell` 唯一值 {5}） | 本次重算 `run_index.csv`；`simulation_endpoint_summary.csv` 128 行 n_outer_runs 全 5 |
| 总 run 数 | 320 仿真 run（8 人×8 条件×5）＋200 对照 run（8 人×5 实现×5）＝**520 个独立 run** | `run_index.csv`（320）、`04_类人验证_APES与baseline摘要/data/validation/runtime_by_run.csv`（200） |
| 长量表 | PHQ-9、BDI-II 只在 T0 与 S12 测量，每快照 **K=10**；流式重算 K=10 单元 **1,280**（320 run×2 量表×2 时点） | `repeated_scale_scores.csv` 逐行流式计数（本次）；`simulation_run_validation.csv` complete_scale_targets=14 |
| 短量表 | 总体抑郁/焦虑只在 S2/S4/S6/S8/S10 测量，每快照 **K=5**；K=5 单元 **3,200**（320×2×5）；无其他 K 值 | 同上 |
| 单元数 | 每 run 14 个"时点×量表"单元；320×14＝**4,480**（=`simulation_outcomes_long.csv` 行数） | 本次流式重算；绘图数据导航第 8 行 |
| Δ 定义 | Δ＝S12−T0，先同 run 内相减再跨 5 run 汇总；负值＝分数下降 | 八人设仿真报告 §2 |
| 区间 | 95% t 区间，df=4；描述性，无多重比较校正 | 同上 |
| 快照内 SD | 同一冻结快照 K 次生成的样本 SD，先 run 内跨实际时点平均再跨 5 run；**不是 run 间 SD 也不是区间** | 同上 §6 |
| 重复不等于样本 | K 次复评、12 场会谈、30 个条目、14 个单元都不增加独立 n | 同上 §2 |
| G2 的 S 标签 | 来自虚拟步数映射，不是真实完成同样 CBT 会谈 | 同上 §2 |
| 随访 | 本包无延迟随访、无 T4；时点仅 T0/S2–S12 | 同上 §2（旧五人版 grep T4 0 命中沿用） |
| 仿真 seed | 320 run 的 seed 列全部为空；无 run 级 seed，不补造 | 本次重算 `simulation_run_validation.csv`（seed 非空 0 行） |
| 跨人设 | 八人分别报告，不得合并成单一疗效样本；人设与批次绑定（1101 两人、1105 三人） | 八人设仿真报告 §2/§9 |
| 条件语义 | 以逐 run overlay 为准，64 行；G1/G4/G7 `progressive-d`，其余 `legacy` | `simulation_condition_semantics.csv`（本次重算 controller 唯一值） |
| 自动评分 | 自动 Judge 未经独立中文专业 gold 校准（八人版仍未有专家 gold；A–D 补充仅部分量化评审稳定性） | 补充实验 `SUMMARY_REPORT.md`；旧稿 §2 沿用 |
| 类人评价区间 | PatientHub/PTC/Valence 沿用既有 run bootstrap 区间（20,000 次、seed 20261019）；本次不重抽评分 | 类人验证汇总各章 README 口径 |

---

## 3. 数据规模（逐项可核对）

| 项目 | 数值 | 来源 |
|---|---:|---|
| 仿真 run | 320（8 人×8 条件×5） | `run_index.csv`；报告 §2 |
| 快照×量表单元 | 4,480（320×14） | 本次流式重算；`simulation_outcomes_long.csv` 4,480 行 |
| 终点汇总行 | 128（8×8×2 长量表） | `simulation_endpoint_summary.csv`（本次 `len=128`） |
| 快照内 SD 行 | 256（8×8×4 量表） | `simulation_measurement_stability_summary.csv`（`len=256`） |
| 轨迹汇总行 | 896 | `simulation_trajectory_summary.csv`（`len=896`） |
| 条件语义行 | 64 | `simulation_condition_semantics.csv` |
| 条目变化行 | 9,600 | `simulation_item_changes_by_run.csv` |
| 逐次评分行 | 28,800 | `repeated_scale_scores.csv`（流式计数） |
| 对照 run | 200（8 人×5 实现×5），2,400 会话，全部 completed、每 run 12 场 | `runtime_by_run.csv`、`runtime_by_session.csv` |
| PatientHub 评审记录 | 34,560（8 人×8 组×60 场×9 构念） | `01_PatientHub/tables/case_aspect_summary.csv` 求和；类人验证 README 总口径一致 |
| PTC/Valence 准入会谈 | 3,366/3,840（≥8 患者 turn；46,798 个患者回复两类标签） | `03_Emotional_Dynamics/tables/session_admission.csv`（64 行）；README |
| IMCS 可观察主值 | 2,879/2,880 场（唐婉 359/360） | 类人验证 README；`八人设五项验证覆盖.csv` |
| APES 严格可评分 | 2,343/2,880 场 | `05_APES/tables/八人设主结果.csv` coded_n 求和 |
| 补充实验评审任务 | 5,292 | `补充实验_交接与统计/data/`（task_index.csv 5,292 行，见统计表索引） |
| 总独立 run | **520**（320 仿真＋200 对照） | 上各行 |

**重叠子集不能相加**：PatientHub/PTC/Valence 的 640 个被评价 run（每人 8 组×5＝40 run，480 场）与 IMCS/APES 的 240 个被评价 run（每人 6 组×5＝30 run，360 场）都取自上述 520 个生成 run；评价子集不可与 320/200 再相加。来源：`八人设五项验证覆盖.csv`（40 行 source_runs）；类人验证 README 表格。

---

## 4. 条件语义（8 个条件，64 格）

| 代码 | 条件 | controller | 来源 |
|---|---|---|---|
| G1 | 村庄 CBT（完整模型） | progressive-d | `simulation_condition_semantics.csv` |
| G2 | 无干预 | legacy | 同上 |
| G3 | 随机居民中性社交 | legacy | 同上 |
| G4 | 咨询室 CBT | progressive-d | 同上 |
| G5 | 随机居民负性支持 | legacy | 同上 |
| G6 | 支持性咨询 | legacy | 同上 |
| G7 | CBT 去记忆写入消融 | progressive-d | 同上 |
| G9 | 随机居民正性支持 | legacy | 同上 |

- 八人设版 **PatientHub/PTC/Valence 覆盖全部 8 条件**（每人 8 组×60 场），IMCS/APES 取 G1＋5 对照共 6 组——旧稿"Conditions G2, G3, G5, G6 and G9 carry no probe evaluation at all"**作废**。来源：`八人设五项验证覆盖.csv`；`01_PatientHub/tables/case_aspect_summary.csv` group 列。
- G7 仍保留起始材料、主诉图及咨询历史渠道；各条件含场景、医生流程与部署差异，不能写成单组件因果效应（旧稿口径沿用）。
- 苏晴岚"待补"表述**作废**：八人设版 8/8 全覆盖（含对照 25 run 与五项验证）。

---

## 5. 长量表终点：八人设×八条件（PHQ-9 / BDI-II）

口径：T0/S12 为 5 run 均值；Δ＝S12−T0；括号为 95% t 区间（df=4）；每格 n=5，K=10。来源：`simulation_endpoint_summary.csv`（128 行，本次逐行重算并与八人设仿真报告 §3–§4 交叉一致）。

@@ENDPOINT@@

### 5.9 跨人设描述性观察（不得升格为显著性/排名）

1. **G1 的 BDI-II 在八人全部为负向**（−3.38 至 −0.32）；**PHQ-9 方向不一致**（−1.76 至 +0.34，许芳华/顾晨 +0.08、苏晴岚 +0.34）。G1 ΔPHQ-9 排序：林 −1.76、陈屿 −0.90、赵 −0.80、周 −0.38、唐 −0.08、许/顾 +0.08、苏 +0.34。来源：同上；报告 §4。
2. **陈屿反例**：G1 PHQ −0.90/BDI −3.38，但 G2 无干预 −1.04/−4.24、G3 中性社交 −1.26/−4.74、G9 正性支持 −0.94/−4.10 均相近或更大；且陈屿 G1 的 BDI T0＝27.66 为八人最高（回归趋势须一起看）。来源：报告 §3/§4。
3. **顾晨反例**：G1 PHQ +0.08 基本不变、BDI −1.10；G2 BDI −2.44、G6 −2.72、G9 −2.86 点估计均更大。G4 PHQ −0.88 但 T0 9.46＞G1 8.54、S12 终点 8.58 与 G1 8.62 接近。来源：报告 §3；§5 表。
4. **唐婉反例**：G1 PHQ −0.08 近零；其无干预组 G2 PHQ **+0.60（+0.08, +1.12，区间不跨 0）反升**；G4 PHQ −1.02 但 T0 9.72 更高、S12 8.70 仍高于 G1 的 8.46。来源：报告 §3。
5. **G4 与 G6 的 BDI-II 分别在 7/8 与 8/8 人设比 G1 更负**（G4 唯一例外陈屿：−2.44 vs G1 −3.38）；G4 的 PHQ-9 在 8/8 人设更负、G6 在 4/8。同时 **G4 的 PHQ-9 T0 在八人全部高于 G1**，不能按 Δ 均值认定 G4 优越。来源：本次重算 `simulation_endpoint_summary.csv`。
6. **极值格**：最负 ΔPHQ-9＝林若宁 G4 −2.14；最正＝周远航 G2 +0.68。最负 ΔBDI-II＝赵明远 G9 **−6.32（−8.05, −4.59）**（全包最大单格降幅，沿用）；最正＝苏晴岚 G2 +0.62。来源：同上。
7. **G5 方向随人设翻转**（沿用并扩展）：赵明远 G5 BDI −3.10 vs 苏晴岚 G2 +0.62 等；新增三人均为负但幅度小于各自 G3/G9。来源：同上。
8. G1−G2 与 G1−G7 的描述性差值（三新人设，非配对检验）：陈屿 +0.14/+0.86（PHQ/BDI）、顾晨 −0.14/+1.34、唐婉 −0.68/−0.68；G1−G7 为 0.18/−0.06、0.02/0.58、−0.12/−0.28，方向不统一。来源：报告 §5 表。

---

## 6. 短量表过程（G1，S2–S10）

口径：每时点 5 run 均值，K=5；短量表不补 T0/S12；其余条件见 `simulation_trajectory_summary.csv`（896 行）。来源：`simulation_trajectory_summary.csv`。

@@SHORT@@

要点：八人短量表均不单调。陈屿 G1 两项 S2→S10 各降 0.40（中间波动）；顾晨 G1 不降反升（抑郁 7.32→8.16、焦虑 7.68→8.40）；唐婉各降 0.52/0.48 且 G7 折返。多时点区间宽度接近或超过 1 分。来源：八人设仿真报告 §5；本表。

---

## 7. 快照内生成波动（measurement stability，256 格）

口径：`mean_snapshot_sd`＝同一冻结快照 K 次生成 SD，先 run 内跨实际时点平均再跨 5 run；不是 run 间 SD。来源：`simulation_measurement_stability_summary.csv`（256 行，8×8×4）。

| 量表 | 格数 | 最小 | 最大 | 均值 |
|---|---:|---|---|---:|
| PHQ-9 | 64 | 0.610（许芳华 G5） | 1.250（苏晴岚 G1） | 0.926 |
| BDI-II | 64 | 1.376（唐婉 G4） | 2.119（许芳华 G4） | 1.739 |
| 总体抑郁短量表 | 64 | 0.380（陈屿 G7） | 1.054（许芳华 G3） | 0.743 |
| 总体焦虑短量表 | 64 | 0.575（林若宁 G9） | 0.966（唐婉 G2） | 0.725 |

G1 的代表值（与报告 §6 逐值一致）：

@@STAB@@

解释边界：BDI-II 快照内波动（均值 1.739）高于 PHQ-9（0.926）；稳定性只说明重复生成波动小，不代表测量有效或与专家一致。来源：报告 §6；本表。

---

## 8. PatientHub 九构念（8 人×8 组×60 场）

### 8.1 记录级总量

34,560 条维度评审：**33,876 有分（ok）、616 NA（不可观察）、68 error、0 not_evaluated**；NA 不置零，均值只计有效项。来源：`01_PatientHub/tables/case_aspect_summary.csv` 逐行求和（本次）；类人验证 README 总口径逐值一致。

### 8.2 构念与 G1 分离计数

九构念（前七类人＋两项教学效用，不相加为总分）：`factual_consistency`、`self_consistency`、`psychological_alignment`、`naturalness`、`emotional_depth`、`appropriate_resistance`、`absence_of_self_curing`、`feedback_quality`、`learning_opportunities`。

G1 高于该人设全部 5 个对照实现最高值的人设数（本次重算）：

| 构念 | G1 全分离人设数 | 人设 |
|---|---:|---|
| feedback_quality | 5/8 | 林若宁、周远航、陈屿、顾晨、唐婉 |
| learning_opportunities | 4/8 | 林若宁、周远航、陈屿、唐婉 |
| self_consistency | 3/8 | 周远航、顾晨、唐婉 |
| factual_consistency | 1/8 | 林若宁 |
| naturalness / psychological_alignment / emotional_depth / appropriate_resistance / absence_of_self_curing | 0/8 | —（最高值均在对照实现） |

来源：`case_aspect_summary.csv`（mean 列逐组比较，本次重算；`numbers-8p.json: patienthub.g1_separation_above_all_5_baselines`）。

### 8.3 事实一致性（factual_consistency，G1）

| 人设 | 均值 | ok 场 | NA 场 | error | 可观察占比 |
|---|---:|---:|---:|---:|---:|
| 赵明远 | 4.620 | **27** | 32 | 1 | 0.45 |
| 苏晴岚 | 4.583 | 36 | 23 | 1 | 0.60 |
| 周远航 | 4.341 | 43 | 12 | 5 | 0.72 |
| 陈屿 | 4.456 | 45 | 15 | 0 | 0.75 |
| 顾晨 | 4.301 | 45 | 14 | 1 | 0.75 |
| 林若宁 | 4.956 | 46 | 14 | 0 | 0.77 |
| 许芳华 | 4.880 | 52 | 8 | 0 | 0.87 |
| 唐婉 | 4.526 | 52 | 5 | 3 | 0.87 |

- 反例句（沿用并扩展）：赵明远 G1 事实一致性 4.620 只基于 60 场中 **27 场可计分**（32 NA、1 error）；苏晴岚 36/60 次之。高分描述的是小分母，不能当全面一致性。来源：`case_aspect_summary.csv` n_ok/n_na/n_error 列。
- G1 naturalness 逐人（1–5 分，`G1逐人设结果.csv`）：林 4.617、许 4.517、周 4.417、赵 4.367、唐 4.233、顾 4.217、苏 4.150、陈屿 4.133。

---

## 9. PTC 互动风格距离（√JS，首 1–8 患者 turn，Eeyore 参考）

G1 早期 PTC 距离（8 人）：林若宁 0.510、顾晨 0.508、唐婉 0.502、陈屿 0.488、许芳华 0.483、赵明远 0.450、苏晴岚 0.465、周远航 0.440。来源：`类人验证完整汇总/G1逐人设结果.csv`。

- 补充实验（A–D 包）对 8 人六方法重新计算 PTC 参考距离：G1 在 **7/8 人设**是六方法中最远（赵明远例外：G1≈0.401 vs RoleplayDoh≈0.408）。来源：`补充实验_交接与统计/data/flat/reference_distances_flat.csv`（1,344 行）＋补充实验 SUMMARY_REPORT.md 图 3。
- 参考集为三套公开英文资料 266 片段（ESC/HOPE/AnnoMI）；不能称 266 名独立临床患者（旧稿口径沿用；固定参考标签 7,592 条，类人验证 README）。

---

## 10. direct-Valence 组成与情绪动态（标题级数字在此，注意 §0 更正）

口径：positive/negative/neutral 独立标签，与 PTC 同准入集（3,366/3,840 场）；会谈内 early/middle/late 按患者真实位置；参考为冻结 Eeyore（主）与 HOPE（敏感性）。来源：`03_Emotional_Dynamics/tables/full_composition.csv`（198 行）、`dynamics_by_persona_method.csv`（1,716 行）。

| 人设 | G1 full 正 | G1 full 负 | G1 full 中 | 负−参考（精确 0.36157） | Δpos（会谈内） | Δneg |
|---|---:|---:|---:|---:|---:|---:|
| 林若宁 | 0.049 | **0.365** | 0.586 | **+0.0035（入带）** | −0.033 | −0.193 |
| 周远航 | 0.034 | 0.486 | 0.480 | +0.1249 | +0.028 | −0.223 |
| 许芳华 | 0.099 | **0.376** | 0.526 | **+0.0141（入带）** | −0.046 | −0.190 |
| 赵明远 | 0.049 | 0.412 | 0.539 | +0.0504 | +0.054 | −0.211 |
| 苏晴岚 | 0.038 | 0.518 | 0.445 | +0.1560 | −0.038 | −0.155 |
| 陈屿 | 0.044 | 0.437 | 0.519 | +0.0753 | −0.025 | −0.104 |
| 顾晨 | 0.072 | 0.377 | 0.551 | **+0.0155（差 0.0005 出带）** | +0.006 | −0.280 |
| 唐婉 | 0.069 | 0.409 | 0.522 | +0.0473 | −0.026 | −0.246 |

- 参考值（Eeyore）：负 **0.362**（精确 0.36157）、正 0.235、中 0.403；HOPE：负 0.300/正 0.130/中 0.571。参考会谈内 Δ：正 **+0.384**、负 −0.329、中 −0.055。来源：`full_composition.csv` 与 `dynamics_by_persona_method.csv` 的 Eeyore/HOPE 行。
- **入带判定（更正大纲）**：|Δ|≤0.015 用精确参考值判定为 **2/8（林若宁 0.365、许芳华 0.376）**；顾晨 0.37704 差 0.0155，以 0.0005 之差出带（对四舍五入参考 0.362 亦为 0.0150>0.015），应作边缘个案写。赵明远（0.0504）与唐婉（0.0473）处 +0.05 边缘带；周远航/苏晴岚/陈屿明显偏高。
- 正性占比 8 人 **0.034–0.099** vs 参考 0.235：全场正性全部远低于参考。会谈内 Δpos **−0.046 至 +0.054**（vs 参考 +0.384，不足其 1/7）——"正性上升未复现"在八人上方向不变。负性 early→late 全部下降（−0.104 至 −0.280），主要转中性。
- 对照实现的 full 负性范围（8 人合计）：0.174–0.786（PatientAct 最低、RoleplayDoh 最高，逐方法范围见 `numbers-8p.json`）。来源：`full_composition.csv` 非 G1/G4/G7 行。

---

## 11. IMCS v1.1 创新语言覆盖（8 人×6 组）

| 人设 | G1 overall %（SD） | 超过 G1 的对照 | G1 late−early（SD） |
|---|---|---|---|
| 林若宁 | **13.078**（3.481） | — | +1.796（7.671） |
| 周远航 | 11.494（4.662） | Patient-Ψ 12.277、AnnaAgent-base 11.767 | +2.798（3.613） |
| 许芳华 | 10.167（3.697） | — | +2.194（8.190） |
| 赵明远 | 9.945（3.799） | AnnaAgent-base 12.293 | +2.911（6.575） |
| 苏晴岚 | 9.055（3.525） | AnnaAgent-base 9.195 | +5.918（3.076） |
| 陈屿 | **13.949**（0.395） | — | +3.490（10.290） |
| 顾晨 | 11.942（2.185） | — | +0.882（6.298） |
| 唐婉 | 12.431（1.296） | — | −1.800（4.255） |

- G1 范围 **9.06–13.95%**：苏晴岚 9.055 与陈屿 13.949 为新极值（大纲预推一致）。来源：`04_IMCS/tables/method_summary.csv`（720 行，metric=overall）。
- **4/8 人设有对照超过 G1**（周/赵/苏；林/许/陈屿/顾晨/唐婉 G1 最高）——"varies by persona"加强。来源：同上（本次重算）。
- late−early 的 SD 普遍≥均值（唐婉为唯一负值 −1.8），不能写"稳步上升"。来源：同上 metric=late_minus_early。
- IMCS 只取 G1＋5 对照（G4/G7 未纳入）；2,879/2,880 场主值可观察。来源：`八人设五项验证覆盖.csv`；README。

---

## 12. APES 探针（八人设新增素材）

- 严格可评分 **2,343/2,880 场**（每人 360 场中 254–315 场；陈屿最低 262/360? 见逐人行：林 315、周 291、许 306、赵 306、苏 254、陈屿 262、顾 294、唐 315）。来源：`05_APES/tables/八人设主结果.csv` coded_n（合计 2,343）。
- G1 严格水平排名（6 方法内）：**第 1 名 5 人**（林若宁 4.081、周远航 4.045、陈屿 3.963、顾晨 4.119、唐婉 4.183）；赵明远/苏晴岚第 3；许芳华第 4。G1−最强对照差 −0.055～+0.075。来源：同表 g1_observed_rank/g1_minus_best_baseline。
- 逐人最优对照均为 AnnaAgent-base（best_baseline_method=anna_base，8/8）。来源：同表。
- 陈屿与顾晨的 G1 早晚差各只基于 2 个配对 run（类人验证 README 提示，时序解释须限定）。来源：README"陈屿与顾晨的 G1 早晚差各只使用两个配对 run"。

---

## 13. A–D 补充评估（新增测量稳健性素材，5,292 评审任务）

| 项 | 数值 | 来源 |
|---|---|---|
| A 换序（O_E 对） | 主评审共有 48 对反转 **28（58.3%）**；Qwen 共有 48 对反转 **43（89.6%）**；主评审全部 96 对反转 57（59.4%）；Qwen 共有材料 96 答 **91 次选 B** | `figure_data/02_oe_order.csv`；补充实验 SUMMARY_REPORT.md 图 2 |
| B 双评审自一致 | 主评审（DeepSeek）重复判断一致率均值 **0.930**（88 格＝8 人×11 构念；范围 0.5–1.0） | `figure_data/06_judge_agreement.csv` |
| 跨模型一致 | 主评审 vs Qwen 均值 **0.661**（88 格；范围 0–1.0） | 同上 |
| C 背景改写效应 | 可比较 **138/144** 场；G1 的 F−R −1.87 至 +4.49 个百分点（唐婉 +4.49 最大；顾晨 −1.87） | `figure_data/04_rf_information.csv`；`data/tables/c_imcs_pairs.csv` |
| 材料可分析率 | 2,528/2,880 场（87.8%）达 ≥8 患者发言标准 | `figure_data/01_coverage.csv` |
| D 中英翻译 | 12 段全纳入：175 次发言 **152 次标签相同（0.869）**；复核通过 6 段：65 次中 63 相同（0.969） | `data/tables/d_translation_summary.csv` |
| E 事实冲突测试 | 96 份改动版事实分全部 ≤3/5；81 对 O-E 双方可评分且改动版全部更低 | `data/flat/e_absolute_fact_diagnostic.csv` |

- 例证（报告原文）：许芳华情绪倾向自一致 6/6、跨评审 2/6；赵明远事实一致性仅 3 份可比（自一致 1/3、跨评审 2/3）。来源：补充实验 SUMMARY_REPORT.md 图 6 段。
- 写法边界：A–D 是评审稳定性证据，**不是专家 gold 校准**；"Judge 未校准"局限仅部分填补。

---

## 14. 对照实现运行质量（200 run）

- 200/200 `completed`，每 run 12 场（2,400 会话）。来源：`runtime_by_run.csv`/`runtime_by_session.csv`。
- `treatment_completed`：**65 True / 135 False**（完成 12 场会谈≠完成 12 个 CBT 阶段）。按实现：MindVoyager 26/40、AnnaAgent-base 14/40、Patient-Ψ 14/40、RoleplayDoh 9/40、PatientAct 2/40。来源：同上（本次重算）。
- `doctor_module_error_count>0`：**12 run**（AnnaAgent-base 5、MindVoyager 3、Patient-Ψ 3、RoleplayDoh 1、PatientAct 0）。来源：同上。
- 已知费用合计 **935.14 CNY**（下界；RoleplayDoh 607.97 占 65%）；`unknown_cost_calls` 合计 **234**。不得作方法效率比较。来源：同上。
- baseline 患者 seed 42–46（导读记载，`runtime_by_run.csv` 无 seed 列，未落表——旧稿口径沿用）。

---

## 15. PTC/Valence 准入（≥8 患者 turn）

- 总计 **3,366/3,840** 场（87.7%）。按组（每组 8 人×60 场＝480）：G1 436、G4 405、G7 433、Patient-Ψ 392、RoleplayDoh 423、AnnaAgent-base 372、PatientAct 447、MindVoyager 458。按人设（各 480）：林 414、周 384、许 438、赵 425、苏 431、陈屿 419、顾 432、唐 423。来源：`03_Emotional_Dynamics/tables/session_admission.csv`（64 行，本次求和；与 `八人设五项验证覆盖.csv` 一致）。
- 旧稿"G2/G3/G5/G6/G9 无探针评价"句作废（见 §4）。

---

## 16. 异常、恢复与审计边界（必须保留）

| 事项 | 事实 | 来源 |
|---|---|---|
| 恢复 run | **5 条**：1025 许芳华 G6/R02（网络/TLS）、1101 赵明远 G1/R04（PHQ-9 JSON 解析失败）、1101 苏晴岚 G4/R04（checkpoint 竞争）、1105 顾晨 G1/R01 与 G2/R05（评分异常补评，均沿原身份） | `simulation_recovery_lineage.csv`（5 行） |
| 是否新增样本 | 全部 `new_independent_runs=0`；1105 两项补评分纳入其原 run | 同上；报告 §2 |
| 算术差异记录 | 逐人：林 2、周 23、许 19、赵 11、苏 15、陈屿 6、顾晨 30、唐婉 16；合计 **122** | `simulation_scoring_quality_by_persona.csv`；`simulation_run_validation.csv` 列合计一致 |
| 直接答案审查覆盖 | 林 51、周 67、许 32、赵 44、苏 96、陈屿 41、顾晨 59、唐婉 58；合计 **448** | 同上 |
| 0929 校验等级 | 无逐组冻结收据（frozen_inventory_verified 含 False）；不冒称同等级历史哈希证明 | `simulation_run_validation.csv`；报告 §2 |
| 模型/路由 | 仿真 `qwen3-8b-vllm`、强制路由 `deepseek-flash`；同名服务不证明权重/基础设施等价 | `simulation_run_validation.csv`（320 行唯一值） |
| 完成性 | 320 run 全部 summary_ready=True、complete_scale_targets=14 | 同上 |

---

## 17. 禁用主张（banned claims，随八人数据更新）

1. 任何"显著/显著优于/临床有效/缓解/治愈"或疗效排名——每格 n=5，区间描述性、未校正。
2. "G1 统一优于 G2"——陈屿 G2 BDI −4.24＞|G1 −3.38|；苏晴岚 G2 BDI +0.62；周远航 G2 PHQ +0.68。
3. "G1 统一优于 G4/G6/G9"——G4 BDI 在 7/8、G6 BDI 在 8/8 人设比 G1 更负；赵明远 G9 BDI −6.32 全包最大降幅。
4. "G7 记忆消融导致反弹"——无随访点；G7 与 G1 差值方向不统一（报告 §5）。
5. "T4 延迟随访"——无该时点。
6. 八人设合并成单一疗效样本（n=40/64/320）——人设与批次绑定，逐人报告。
7. 把 K 次复评/12 场会谈/30 条目/14 单位当独立样本。
8. Judge 已获专家 gold 校准——仍无专家 gold；A–D 只是评审稳定性。
9. "八人设均改善"——G1 PHQ 许/顾 +0.08、苏 +0.34；唐婉 G2 +0.60 反升。
10. 用 S12 或 Δ 均值判 G4 更优——G4 的 PHQ T0 八人全部高于 G1。
11. 量表下降＝类人/康复。
12. PTC 距离小＝整体更类人——G1 在 7/8 人设距离最远（A–D 包）。
13. PatientHub 九项相加为总分/雷达排名。
14. IMCS 覆盖高＝深层改善验证——探索性 LLM 编码。
15. "266 名独立临床患者"——266 片段/7,592 参考标签。
16. "PTC/Valence 覆盖全部会谈"——3,366/3,840 场准入。
17. 已知费用当完整成本或效率排名——935.14 CNY 为下界、234 次未知调用。
18. 5 条恢复 run 当新增样本。
19. "五批全 moderate"不限定量表地写——仅 BDI-II T0 成立；PHQ-9 六人 mild（§0 更正②）。
20. "负性占比 3/8 接近参考"——严格口径 **2/8**，顾晨 0.0155 出带，只能作边缘个案（§0 更正①）。
21. "12 场会谈＝完成治疗"——200 对照 run 仅 65 个 treatment_completed。
22. 用 R01–R05 或相同 seed 跨条件配对——仿真无 seed。
23. G2 的 S12 当真实疗程时长。
24. 区间标星号/"不跨 0 即显著"。

---

## 18. 空值、未测与待补（不得插值）

| 项目 | 状态 | 来源 |
|---|---|---|
| 陈屿/顾晨/唐婉英文拼音 | 包内与旧稿均无记录；暂按拼音规则拟（Chen Yu/Gu Chen/Tang Wan），须编辑确认 | 本次全包检索（README/底表/旧稿）无命中 |
| 专家 gold 校准 | 未开展（A–D 仅评审稳定性） | 补充实验 SUMMARY_REPORT.md |
| T4/延迟随访 | 未测 | §2 |
| 仿真 run seed | 未记录（320 行全空） | `simulation_run_validation.csv` |
| IMCS G4/G7 | 未纳入（IMCS/APES 只取 G1＋5 对照） | `八人设五项验证覆盖.csv` |
| 陈屿/顾晨 APES 早晚差 | 各仅 2 个配对 run，时序结论受限 | 类人验证 README |
| 费用完整值 | 已知 935.14 CNY 为下界，234 次未知调用 | `runtime_by_run.csv` |
| baseline 同协议长量表 | 未测 | 旧稿口径沿用 |

---

## 19. 写作时最常引用的数字（速查）

1. 总规模：**320 仿真＋200 对照＝520 个独立 run**；仿真 4,480 个快照×量表单元；对照 2,400 场会谈。
2. 每格 **n=5**；长量表 K=10（1,280 单元）、短量表 K=5（3,200 单元）；Δ 区间 df=4。
3. G1 ΔPHQ-9 八人：林 −1.76、陈屿 −0.90、赵 −0.80、周 −0.38、唐 −0.08、许/顾 +0.08、苏 +0.34；G1 ΔBDI-II 全负（−3.38…−0.32）。
4. 三新反例：陈屿 G2 −1.04/−4.24、G3 −1.26/−4.74 超 G1；顾晨 G1 PHQ +0.08、G4 T0 9.46>8.54；唐婉 G1 −0.08、G2 +0.60 反升。
5. 稳定性（64 格/量表）：PHQ 0.610–1.250（均值 0.926）、BDI 1.376–2.119（1.739）、抑郁短 0.380–1.054（0.743）、焦虑短 0.575–0.966（0.725）。
6. PatientHub：**34,560** 条＝33,876 ok＋616 NA＋68 error；赵明远 G1 事实一致性 ok=27/60。
7. Valence：G1 早期 JS **0.176–0.229**（许最近 0.176、周最远 0.229）；G1 负性 **2/8 入带**（林 0.365、许 0.376；顾晨 0.377 差 0.0005 出带）；正性 0.034–0.099 vs 参考 0.235；Δpos −0.046～+0.054 vs 参考 +0.384。
8. IMCS：G1 **9.06–13.95%**（苏最低、陈屿最高）；4/8 人有对照超过 G1。
9. APES：**2,343/2,880** 严格可评分；G1 排名 5×第 1、赵/苏第 3、许第 4。
10. A–D：自一致 **0.930**（88 格）、跨评审 **0.661**；换序反转主 28/48、Qwen 43/48；翻译 175 次中 152 相同。
11. 准入：**3,366/3,840**；G1 436/480、AnnaAgent-base 372/480 最低、MindVoyager 458/480 最高。
12. 对照：65/200 treatment_completed；12 run doctor error；935.14 CNY（下界）。
13. 恢复 5 条 run 均 new_independent_runs=0；算术差异 122、直接答案覆盖 448。
14. 八人 G1 T0：PHQ 8.24–11.04（2 moderate/6 mild）、BDI 21.80–27.66（全 moderate）。

---

## 20. 本次核对记录（可复现）

以下检查于 2026-11-18 在本机执行；脚本在 `writing/latex/work/`，Git Bash + `python -I`（隔离模式；`-I` 下另加 `-X utf8` 保证控制台编码），数据路径一律作为参数传入，未在数据包目录建任何文件。

1. **流式单元重算**：`collect_8p.py` 对 `repeated_scale_scores.csv`（24.5MB，28,800 行）逐行流式计数——单元 4,480、K=10 1,280、K=5 3,200、其他 K 0、每 run 14 单元；与 `simulation_outcomes_long.csv` 行数（4,480）一致。
2. **设计计数**：`run_index.csv` 320 行、64 格每格 5 run；`runtime_by_run.csv` 200 行、`runtime_by_session.csv` 2,400 行；`simulation_run_validation.csv` 320 行 seed 全空、complete_scale_targets 全 14、算术差异合计 122、覆盖合计 448。
3. **终点/稳定性/轨迹**：`simulation_endpoint_summary.csv` 128 行逐行读入并重算 G1 范围/极值/G4/G6 对比；`simulation_measurement_stability_summary.csv` 256 行四量表 min/max/mean；`simulation_trajectory_summary.csv` 896 行。
4. **类人验证**：`case_aspect_summary.csv` 576 行求和 ok/na/error＝33,876/616/68（与类人验证 README 宣称值逐值一致）；`full_composition.csv`/`dynamics_by_persona_method.csv` 提取 G1 组成与 Δ、Eeyore/HOPE 参考；`method_summary.csv`（IMCS）与`八人设主结果.csv`（APES）逐行读入；`session_admission.csv` 64 行求和 3,366/3,840；`G1逐人设结果.csv` 8 行。
5. **补充实验**：`figure_data/01-06_*.csv`、`e_absolute_fact_diagnostic.csv`、`d_translation_summary.csv` 聚合；02 表反转合计主 28/48、Qwen 43/48 与 SUMMARY_REPORT.md 图 2 文字一致。
6. **入带判定**：以 `full_composition.csv` 精确值对 Eeyore 精确参考（0.361573）计算 |Δ|≤0.015——林若宁 0.0035、许芳华 0.0141 入带；顾晨 0.015468 出带（对 0.362 亦 0.015041>0.015）。
7. **行数核对**：`numbers-8p.json:data_availability_rows` 由脚本逐文件 `csv.DictReader` 计数；与 `绘图数据导航.csv`、`统计表索引.csv` 声明行数一致。
8. **未运行**：未重跑仿真、未调用模型、未重评 Judge、未做显著性检验或插值；全部数字来自包内 CSV/报告的读取与算术聚合。
