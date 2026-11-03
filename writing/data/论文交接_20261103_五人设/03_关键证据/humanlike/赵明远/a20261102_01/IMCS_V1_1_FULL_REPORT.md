# 赵明远1101：IMCS v1.1完整正式对照

研究 `imcs_zmy_1101_v1_1_tp2kv3g_20261102`；报告生成时间 2026-11-03T04:09:21.835790+08:00。
本轮新生成30条问题叙事并先全部冻结，再独立编码360场。完成标签状态 360/360；原始请求 394，已知费用 ¥6.31906728，未知费用请求 0；新增患者生成0。
本病例的整体创新语言salience点估计为：1101 G1 9.945±3.799%；Patient-Ψ 8.339±0.944%；RoleplayDoh 4.076±1.246%；AnnaAgent-base 12.293±2.210%；PatientAct 0.830±0.974%；MindVoyager 6.030±2.377%。这体现病例内生成环境差异，不是经过验证的类人总分；本项也没有新增真人IMCS或专家gold对照。G1并非本病例最高均值，不能直接搬用旧林若宁的排序结论。
主结果为IMCS-based LLM-assisted探索性过程评价，不是临床疗效、真人等效或经过专家校准的准确率。G1整体语言覆盖、纵向变化和高阶证据必须分开解释。

## 1. 同口径范围、来源与信息边界

沿用旧林若宁IMCS主集：1101 G1五独立run＋Patient-Ψ、RoleplayDoh、AnnaAgent-base、PatientAct、MindVoyager各五run，共30run/360场。G4/G7没有进入本项；前三项PatientHub/PTC/direct-Valence包含它们，使用40run/480场。四项分母不能混写。
统一赵明远T0三视图；叙事只获得相同病例起点及同run完整原文，输出前冻结问题模式。逐场编码只获得冻结叙事、当前和前一场原文，无方法、内部状态、量表或未来会谈。模型不获得本地private身份映射。
这里“无未来会谈”仅指逐场请求不直接提供后续会谈原文。冻结叙事由同run全部12场提炼，可能间接包含该场之后的信息；“先冻结”只表示在逐场编码前固定，不等同按场未来信息盲化或严格前瞻评价。
本批生成部署元数据见 `/home/zyli/generative_agents-2/results/analysis/imcs_zmy_1101_v1_1_tp2kv3g_20261102/a20261102_01/generation_environment_audit.json`；应将上下文/数值环境/Doctor差异作为比较限制，不能假设权重路径相同就完全一致。
baseline患者RNG种子42–46，1024历史run seed未知，不做跨方法严格配对；12场物理会谈不等于完成12个CBT阶段。
| 方法 | run/场 | 患者turn | 平均会谈词数 | 患者字数占比% |
| --- | --- | --- | --- | --- |
| 1101 G1 | 5/60 | 720 | 1952.4 | 43.73 |
| Patient-Ψ | 5/60 | 621 | 1532.0 | 40.78 |
| RoleplayDoh | 5/60 | 859 | 2307.1 | 45.26 |
| AnnaAgent-base | 5/60 | 665 | 2761.1 | 62.03 |
| PatientAct | 5/60 | 1162 | 1523.8 | 22.59 |
| MindVoyager | 5/60 | 1027 | 2318.8 | 42.38 |

## 2. 原协议、分母与完成证据

评分协议 `imcs_classic_2011_v1.1.0`，经典2011五主类型及Reflection/Protest I/II保持。原Prompt、schema、validator、两次尝试上限、Action实际实施门槛、中文jieba HMM=False和原始字符offset定位均复用旧实现。模型deepseek-flash、temperature0、显式thinking.disabled；394/394请求核对实际模型和无reasoning。
salience=互斥覆盖的创新语言词数/本场全部医患词数×100；先12场等权，再五run等权，SD表示本病例独立run差异。不可观察/错误保留NA，不当零；有效零IM可为0。原始候选、形式资格、优先级互斥后的有效覆盖事件分别保留。
共同实际CBT阶段交集：['session1', 'session2.1', 'session2.2', 'session2.3', 'session3.1', 'session3.2', 'session3.3-A', 'session3.3-B', 'session4.1', 'session4.2']。early/middle/late为物理S1–4/S5–8/S9–12；不能解释为相同治疗内容。

## 3. 整体覆盖与类型

| 方法 | 整体salience% 均值±SD | 五run范围% | 零IM场 | 不可观察/错误场 | 有效覆盖事件 |
| --- | --- | --- | --- | --- | --- |
| 1101 G1 | 9.945 ± 3.799 (n=5) | 4.468–13.316 | 12 | 0 | 125 |
| Patient-Ψ | 8.339 ± 0.944 (n=5) | 7.254–9.698 | 13 | 0 | 110 |
| RoleplayDoh | 4.076 ± 1.246 (n=5) | 2.179–5.590 | 18 | 0 | 79 |
| AnnaAgent-base | 12.293 ± 2.210 (n=5) | 9.289–14.484 | 4 | 0 | 158 |
| PatientAct | 0.830 ± 0.974 (n=5) | 0.000–2.463 | 49 | 0 | 17 |
| MindVoyager | 6.030 ± 2.377 (n=5) | 3.220–9.499 | 12 | 0 | 131 |

| 方法 | Action | Reflection I | Reflection II | Protest I | Protest II | Reconceptualization | Performing Change |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1101 G1 | 1.572 | 8.094 | 0.279 | 0.000 | 0.000 | 0.000 | 0.000 |
| Patient-Ψ | 0.950 | 7.009 | 0.379 | 0.000 | 0.000 | 0.000 | 0.000 |
| RoleplayDoh | 1.327 | 2.669 | 0.037 | 0.000 | 0.043 | 0.000 | 0.000 |
| AnnaAgent-base | 0.691 | 10.536 | 0.954 | 0.112 | 0.000 | 0.000 | 0.000 |
| PatientAct | 0.027 | 0.804 | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| MindVoyager | 0.711 | 4.463 | 0.219 | 0.035 | 0.223 | 0.000 | 0.379 |

| 类型/亚型 | 原始候选 | 合格事件 | 有效覆盖事件 |
| --- | --- | --- | --- |
| Action | 161 | 108 | 107 |
| Reflection I | 494 | 478 | 478 |
| Reflection II | 28 | 25 | 25 |
| Protest I | 4 | 4 | 4 |
| Protest II | 4 | 4 | 4 |
| Reconceptualization | 0 | 0 | 0 |
| Performing Change | 2 | 2 | 2 |

1101 G1整体salience为 9.945 ± 3.799 (n=5)%；其后−早为 2.911 ± 6.575 (n=5) 个百分点，剂量/发言比例调整斜率为 0.828。这三项回答不同问题，不能从较高总体覆盖推导更快心理改善。

## 4. 纵向、来源及敏感性

| 方法 | S1–4% | S5–8% | S9–12% | 后−早百分点均值±SD | 调整斜率 |
| --- | --- | --- | --- | --- | --- |
| 1101 G1 | 9.328 | 8.267 | 12.239 | 2.911 ± 6.575 (n=5) | 0.828 |
| Patient-Ψ | 7.214 | 8.126 | 9.676 | 2.462 ± 4.833 (n=5) | 0.293 |
| RoleplayDoh | 3.919 | 3.899 | 4.411 | 0.493 ± 4.808 (n=5) | 0.098 |
| AnnaAgent-base | 14.006 | 11.302 | 11.571 | -2.435 ± 5.573 (n=5) | 0.015 |
| PatientAct | 0.199 | 1.408 | 0.884 | 0.685 ± 1.494 (n=5) | 0.033 |
| MindVoyager | 7.036 | 3.882 | 7.172 | 0.136 ± 3.153 (n=5) | -0.182 |

| 方法 | 医生提出且接受 | 医生促发 | 患者自发 | 自发份额run均值% |
| --- | --- | --- | --- | --- |
| 1101 G1 | 4 | 106 | 15 | 11.588 |
| Patient-Ψ | 7 | 97 | 6 | 5.532 |
| RoleplayDoh | 6 | 66 | 7 | 8.237 |
| AnnaAgent-base | 8 | 143 | 7 | 4.182 |
| PatientAct | 2 | 15 | 0 | 0.000 |
| MindVoyager | 5 | 123 | 3 | 1.742 |

| 方法 | 主词% | 字符% | 仅患者分母% | 共同实际阶段% | 去future/in-session Action% | 补医生上界% |
| --- | --- | --- | --- | --- | --- | --- |
| 1101 G1 | 9.945 | 9.908 | 22.663 | 9.455 | 9.573 | 13.094 |
| Patient-Ψ | 8.339 | 8.255 | 19.394 | 7.954 | 7.697 | 10.922 |
| RoleplayDoh | 4.076 | 4.038 | 8.660 | 3.812 | 3.066 | 5.670 |
| AnnaAgent-base | 12.293 | 12.218 | 19.906 | 13.247 | 12.086 | 14.038 |
| PatientAct | 0.830 | 0.845 | 3.071 | 0.786 | 0.810 | 1.723 |
| MindVoyager | 6.030 | 6.149 | 14.429 | 6.037 | 5.499 | 8.269 |

| 方法 | 患者开场 | 医生开场 |
| --- | --- | --- |
| 1101 G1 | 55 | 5 |
| Patient-Ψ | 0 | 60 |
| RoleplayDoh | 0 | 60 |
| AnnaAgent-base | 0 | 60 |
| PatientAct | 0 | 60 |
| MindVoyager | 0 | 60 |

原来源分三类，不把医生促发视为错误，也不把患者语言丰富当作自发。本轮G1实际55/60患者开场，五baseline共300/300医生开场；开场与提问机会差异影响emergence，应结合固定原文审查。补全中间医生仅是不判相关性的上界诊断，绝不回填主要segments或改分。

生成质量附加敏感性：anna_base_r04（本轮盲标R024），accepted_doctor_fallbacks=0，module_errors=[{'role': 'state_tracker_llm', 'meeting_id': 'anna_base_r04_meeting_004', 'error': 'observable tracker must return exactly five D fields'}]
生成质量审计见generation_quality_sensitivity.json。


## 5. 语义风险与独立源文抽查

本轮原始future Action事件 50（非candidate 47、candidate 3），形式合格future Action 0；局部门槛后减少并不证明模型理解已修复，未自动重标Reflection I。原始segments角色计数 {'patient': 1030, 'doctor': 8}；边界/语义风险 {'intervening_doctor_not_coded': 141, 'in_session_action_requires_enactment_review': 50, 'reflection_II_future_requires_change_basis_review': 5, 'all_high_order_review': 2}。高阶原始事件 2、形式合格 2；低发生率不能当作患者没有高阶心理变化的证明。
冻结问题叙事的引文定位警告 10 条；结构合法与来源警告分别保留，不把可解析JSON当成语义正确。
预先固定六方法repeat01各S2/S6/S10共18场；当前审查覆盖 0/18 固定场，记录 0 条。额外高阶、Action和边界样本为风险抽样，不是随机gold、不估计总体准确率；标签与评分不随审查改写。
审查确定性分布 {}。confirmed仅表示可客观核验的字段/引文不一致；potential_expert_review表示理论资格或召回歧义，不能自动判错。原文确认0事件/0场的boundary_reason声称纳入中间医生，但segments没有对应医生轮。下表列全部确认问题及待专家复核项，保留叙事引文定位与高阶语义判断的具体边界；Performing Change形式资格不等于专家认可。其余支持性抽查逐项见SEMANTIC_REVIEW.md。
| 审查项/场/事件 | 确定性 | 原文位置/引文 | 发现 |
| --- | --- | --- | --- |
审查明细：`/home/zyli/generative_agents-2/results/analysis/imcs_zmy_1101_v1_1_tp2kv3g_20261102/a20261102_01/semantic_review_findings.json`；原始事件与风险分别见events.json、semantic_risk_flags.json，全部患者/医生原文保存在冻结sessions.json。

## 6. 费用、错误与历史完整性

新批费用按每次原始usage、缓存命中和请求开始北京时间计算，按event/attempt归属，不用账户余额差。峰值25%余量估算¥29.832636，密集输出余量¥42.972636；硬上限¥50含未知和在途预留。实际结构/传输错误尝试 {'schema': 4}，均保留；不择优重抽终态。
官方价格核查日期2026-10-26：[DeepSeek模型与价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)。Flash1017峰值每百万token缓存命中¥0.04、未命中¥2、输出¥8；闲时为一半。远程模型别名无法冻结服务商权重，本轮以实际响应身份核验为准。
旧IMCS文档引用哈希漂移在本轮编辑前已经存在：1 项原引用改变，证据见 `/home/zyli/generative_agents-2/results/humanlike/therapy_process/imcs_zmy_1101_v1_1_tp2kv3g_20261102/historical_verification.json`。本轮没有修改旧manifest、旧原始响应、标签或封存副本，不能据此声称旧批所有历史hash均通过。新批当前507源文件与冻结评分文件单独完整核验。

## 7. 可支持的论断与复算

可描述同一赵明远起点下不同生成环境在被编码创新语言的总体覆盖、类型、物理会谈阶段和来源上的差异；不能宣称总体类人性冠军、因果改善优势、临床有效或多患者泛化。新旧林若宁/赵明远对照只能作为病例层面的描述性外部稳健性材料。
完整分析 `/home/zyli/generative_agents-2/results/analysis/imcs_zmy_1101_v1_1_tp2kv3g_20261102/a20261102_01`；精选图 `/home/zyli/generative_agents-2/results/figures/imcs_zmy_1101_v1_1_tp2kv3g_20261102/a20261102_01/canonical`；API与身份缓存 `/home/zyli/generative_agents-2/results/humanlike/therapy_process/imcs_zmy_1101_v1_1_tp2kv3g_20261102`。report命令零API，成功任务不会重抽。
原source_map中档案投影未携带的会谈时间保持原值；source_time_audit.json从已核验原始record补充session_started_at，仅补充报告元数据，不修改冻结原文、任务、身份或排序。
| 未生成图/范围 | 原因 |
| --- | --- |
| by_repeat/per_session galleries | tables retain all runs/sessions; 5 canonical figures answer the main questions |
| radar/composite winner | constructs do not form a validated overall human-likeness score |
| clinical/causal superiority | single case, environment/Doctor differences, no clinical outcomes or expert gold |
| temporal salience/audio | only text evidence is available |
| G4/G7 IMCS | omitted to preserve the previous IMCS six-condition main cohort; different from the other three evaluations |
| v1.0-vs-v1.1 version comparison | only v1.1 is newly coded here; no same-speech v1.0 counterpart, so a within-source version comparison cannot be generated |
