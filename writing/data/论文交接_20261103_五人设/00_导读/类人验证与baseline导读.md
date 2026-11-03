# 四个人设的 baseline 与类人验证：论文使用导读

整理日期：2026-11-03（北京时间）；仅对明确选中的正式五重复结果离线汇总，无新增模型调用。CSV 的空值为未记录/不适用，不能当零。

## 1. 取哪些实验

| 仿真批次/人设 | 正式评价 study | baseline 生成来源 |
|---|---|---|
| 0929 林若宁 | formal5_20261019 | baseline_r02_formal5_20261018 |
| 1024 周远航 | zyh_1024_formal5_20261025 | baseline_zyh_1024_formal5_20261025 |
| 1025 许芳华 | xfh_1025_formal5_20261026 | baseline_xfh_1025_formal5_20261026 |
| 1101 赵明远 | zmy_1101_formal5_tp2kv3g_20261102 | baseline_zmy_1101_formal5_tp2kv3g_20261102 |

赵明远较早的 `...formal5_20261102` 和 `...formal5_tp2_20261102` 是前序尝试，本包不计作新的独立重复。最终报告实际生成于11月3日；study/analysis ID中的11月2日不是完成时间。林若宁名称中的 `r02_formal5` 是正式五重复批，不是早先单次R02 pilot。

每个人设的五种 baseline（Patient-Ψ、RoleplayDoh、AnnaAgent-base、PatientAct、MindVoyager）各5个独立生成run、每run12场，共25run/300场；四个人设共100run/1200场。患者生成seed为42–46；同一病例的随机重复不等于五名患者，不与seed未记录的历史仿真按R编号强行配对。

前三项评价（PatientHub、PTC、Emotional Dynamics）每个人设取G1/G4/G7各5run及25baseline，共40run/480场。IMCS v1.1仅取G1及五baseline，各5run，共30run/360场。IMCS的30run是前三项40run的子集，不能相加；baseline也不能再加到已含baseline的40run里。四病例前三项共160run/1920场，IMCS共120run/1440场。苏晴岚无baseline或类人验证记录，不纳入上述分母。

## 2. 指标、统计单位与建议图注

| 指标 | 可直接用于图表的表 | 定义与图注要点 |
|---|---|---|
| PatientHub | patienthub_group.csv、patienthub_run.csv | 九项分别呈现；前七项为类人构念，反馈质量和学习机会是辅助教学效用。均值及95% run bootstrap区间，先会谈等权再run等权，每病例×方法n=5；不把九项相加。NA是不可观察，不填零；事实coverage是Judge提出的披露覆盖，不是独立NLI确认。 |
| PTC | alignment_group.csv、alignment_run.csv，kind=ptc | 仅补充互动风格诊断。P/T/C/F四类；≥8患者turn会谈准入；首1–8位置自然对数Jensen–Shannon散度的平方根距离为主，越小表示与固定参考分布越近，不代表总体类人性越高。 |
| Emotional Dynamics | alignment_group.csv中kind=valence；dynamics_group.csv、run_dynamics.csv | direct-Valence为positive/negative/neutral三类，不能混旧九情绪。会谈内u=(i−0.5)/T分early/middle/late；并非12场治疗早中晚。transition_rate与variability是同一变化信息，不当两条独立证据。负性下降转中性不等于临床恢复。 |
| IMCS v1.1 | imcs_group.csv、imcs_types.csv、imcs_phases.csv、imcs_runs.csv | overall为创新语言覆盖词数/整场医患总词数×100；均值±SD为先12场等权再5run等权，SD不是95%CI。S1–4/S5–8/S9–12为物理疗程分段，与Emotion会谈内三段不同；high_order仅含Reconceptualization与Performing Change。 |
| 生成与覆盖 | baseline_runs.csv、baseline_methods.csv、coverage.csv、quality_summary.csv | process完成与treatment_completed分别保留；完成12场不保证完成12个CBT阶段，更不表示康复。PTC/Valence短会谈排除率应与主结果同看。 |

PatientHub/PTC/Valence采用既有run bootstrap区间（20,000次、seed20261019）；本次不重抽评分、不按结果剔除离群run、不以会谈或患者turn扩充独立n。四病例分面描述，不跨病例合并成n=20的同质“患者总体”，不绘制类人总分榜。

真人参考是固定1/5分层抽样的266个发布片段、3796患者turn、253个source:id簇（ESC177、HOPE58、AnnoMI31）；HOPE-only为敏感性参考。发布片段和来源簇都不是经确认的独立临床患者。四病例复用同一冻结参考，不能把参考重复四次当新增真人样本。林若宁正式研究复用既有0929 synthetic标签；其余病例的synthetic会谈独立评分。

## 3. 可放进结果段的描述

“在四个病例分别进行的五重复比较中，生成质量、PatientHub维度评分、情绪分布距离与创新语言覆盖呈现不同侧面。本研究因此分别报告各构念和可观察性，不合成总类人性分数。各病例内每方法n=5；区间仅表示所选病例的随机运行差异，不包含病例人群或Judge系统误差。”

IMCS的G1总体salience均值为林若宁13.078%、周远航11.494%、许芳华10.167%、赵明远9.945%。林若宁G1较高的原有排序不能直接迁移到其他病例：赵明远AnnaAgent-base为12.293%，高于G1的9.945%。这种点估计变化适合说明“结论依赖病例与评价构念”，不能据此作显著优劣推断。完整数值及SD以表为准。

## 4. 错误、NA与运行异常不能省略

| 人设 | baseline完成run/场 | Doctor模块异常run | PatientHub ok/NA/error | baseline已知费用CNY | baseline未知费用调用 |
|---|---|---|---|---|---|
| 林若宁 | 25/300 | 1 | 4194/126/0 | 89.02738036 | 1 |
| 周远航 | 25/300 | 1 | 4188/119/13 | 78.71608996 | 0 |
| 许芳华 | 25/300 | 1 | 4279/33/8 | 140.10757028 | 219 |
| 赵明远 | 25/300 | 1 | 4180/130/10 | 87.62063156 | 5 |

各病例PTC/Valence终态标签错误为0；这不能覆盖PatientHub真实终态错误。IMCS各360/360场编码完成，原始失败尝试与语义风险仍存在。生成异常run主分析保留n=5，并有原报告的排除整run敏感性，不能按分数择优删样。

许芳华219次APIConnectionError缺usage，赵明远5次、林若宁1次生成调用费用未知；已知费用是下界，不是完整总成本。费用表只提供审计凭证，不用于方法效率比较，不包含本地GPU折算和全部历史/前序尝试。本次不作费用图。

`quality_summary.csv`中四个 `imcs_semantic_gate=unreviewed` 原样来自底层分析summary，不能机械解读为四批均无人审阅。它也不表示专业校准已完成：林若宁有47项/38场目的性复核；周远航完成固定18场及高阶等风险复核；许芳华另有最终reviewed报告和语义审阅；赵明远当前报告明确固定抽查0/18场，无完成的语义复核记录。前三批这些阅读检查均不是独立专家gold或总体错误率估计；赵明远需要后续补审阅。

## 5. 方法和环境限制

- PatientHub沿用v1.2.0九项rubric、完整会谈与病例T0 profile、三类请求、至多两次尝试；PTC/Valence的history分别6/4条消息。DeepSeek no-think、temperature=0、thinking.disabled及响应模型身份按原报告审计。同名API模型/fingerprint不能冻结跨日期服务商权重。
- 周远航和许芳华小镇仿真记录Qwen3-8B FP16、32768上下文；baseline是65536上下文、YaRN factor2/original32768、FP8 per-token/head KV、Triton attention、eager。赵明远最终baseline进一步使用tensor-parallel-size=2、KV内存3GiB。权重路径相同不代表数值推理条件相同；跨批次差异不能单独归因人设。DoctorAdapter与小镇Doctor、开场角色、披露机会也不同。
- IMCS是 `imcs_classic_2011_v1.1.0` 的LLM辅助探索性编码。问题叙事由同run完整12场生成后冻结；逐场编码直接提供当前/前一场与冻结叙事。全疗程叙事可能间接含后续信息，故不是严格未来信息盲化或前瞻预测。
- IMCS正式future Action为0部分由本地资格门槛造成，不表示模型理解风险消除；高阶稀少不等于不存在真实高阶改变。患者开场/医生开场与词数分母影响salience和自发来源。
- 旧IMCS维护文档存在已披露的历史引用hash漂移；本次不改旧manifest或期望哈希，不声称全部历史文档hash均通过。source_manifest.csv证明的是本次所选表/凭证的当前字节哈希，不替代原实验全源校验。

## 6. 新增苏晴岚时的衔接

新实验应保持独立study ID，先冻结对应苏晴岚T0病例与真实来源，保留5种baseline各5独立run及seed、Doctor/患者环境、错误/NA、费用和完成证据。再分别纳入40run/480场的前三项与30run/360场的IMCS；参考标签继续按预定协议使用，不能因排序改变参考或窗口。补齐表时使用新的analysis ID，不改当前四病例的冻结交接包；补足语义抽查后更新状态说明。

## 7. 本次没有打包的内容

原始会谈、请求/响应、API缓存、向量数据库、模型权重和完整恢复镜像留在服务器，通过source_manifest.csv及小manifest精确回源。交接表足以复核已报告均值和主要图，不足以独立重评Judge或恢复患者生成。未生成逐run/逐场图库（汇报价值低）、重复指标与总分雷达（重复或构念不可加）、临床因果/人群显著性图（设计不支持）和音频/真实心理状态图（字段未测量）。
