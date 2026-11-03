# 正式 baseline 5×5：完整运行报告

报告日期：2026-10-19。完成时间（北京时间）：2026-10-19T13:21:29.746234+08:00。
**25/25 个独立 run 全部完成，300 场物理会谈、4,187 条患者 accepted 回复；自有 GPU 清理验证通过。**

数据：`humanlike_outputs/doctor_adapter/baseline_r02_formal5_20261018`。本报告全部从最终manifest、accepted transcript、逐调用费用回执及原生状态复算；未生成新对话。

## 1. 设计、实现与版本边界

五方法各5个独立run，患者原生RNG种子42–46，固定同一林若宁起点病例、公共DoctorAdapter、最多12场物理会谈。该seed并不等于API承诺token级确定性；实际LLM采样参数以wire为准。12场完成不等于CBT十二阶段全部完成；是否推进仍按progress audit。Doctor公共实现/病例/患者核心源码身份一致；每种方法内部5次重复的路由/预算一致，允许RoleplayDoh方法本身的8192输出预算与专用check政策不同于其他方法。

正式批次最初5 worker，按用户要求提升到15，使用3个Qwen端口18000/18002/18004按函数轮调及独立BGE端口18001；第二次恢复只接续5个PatientAct。Qwen3-8B为BF16、40960上下文，BGE-m3独立部署；权重、冻结配置、实际GPU卡号均在原conditions/deployment/attempt记录。Qwen/BGE是本地调用，不计API费。

RoleplayDoh从本批起统一完整25组112原则与已验证专用DeepSeek no-think check；draft仍本地Qwen，refine仍原DeepSeek thinking。PatientAct最初/首次恢复的JSON模式空白导致中断，10月19日仅Response传输改为官方beta JSON前缀v4，保持模型/thinking/high、原schema和5次上限。保留所有已接受前缀，故PatientAct存在明确的传输版本边界；不能描述为全批从首轮起使用单一JSON传输。具体时间、失败回执及诊断见[执行日志](FORMAL_EXECUTION_LOG.md)。

## 2. 工作量与实际费用

| 方法 | runs/会谈 | 患者/医生回复 | DeepSeek调用 | 本地调用 | API费用¥ | API input/output tokens |
| --- | --- | --- | --- | --- | --- | --- |
| Patient-Ψ | 5/60 | 643/703 | 2051 | 3646 | 5.3499 | 3447286/867774  |
| RoleplayDoh | 5/60 | 858/918 | 3563 | 5851 | 57.7681 | 14314028/12582084  |
| AnnaAgent-base | 5/60 | 717/777 | 2342 | 7016 | 8.5419 | 5766471/1275078  |
| PatientAct | 5/60 | 1030/1090 | 3298 | 9785 | 9.9019 | 5533616/980308  |
| MindVoyager | 5/60 | 939/999 | 2943 | 5922 | 7.4656 | 5511661/1175735  |

正式生成已知费用合计 **¥89.027380**；包括该run账本中的失败、重试和恢复调用，不把它们当新增患者样本。诊断probe与本轮后评价另有独立账本，不混入生成费用。费用未知调用1，无回执的已开始调用4；这些情况不能假装费用为零。

具体费用缺口：最初整批被取消时留下2个本地请求、2个DeepSeek请求（MindVoyager R01医生生成、Roleplay R01 refine）无最终回执，另MindVoyager R03的医生Judge有1次API失败且usage未知。¥89.027380是账本已知金额，无法据此声称与服务商最终账单精确相等。上述请求均未被当成新accepted患者样本。

逐run/session详表保留真实回执数、API/本地tokens、校验失败、重试及计时标记。累计flow时间是并行worker片段，不能相加当批次wall time；中断到人工恢复之间的等待也不能当推理时间。原process_outcomes对恢复run可能只含最后一次接续时长，因此不将该字段当完整run成本。

| 方法 | 观测flow片段累计均值h/run | 五run范围h | 过程校验失败 | 最终Doctor module errors |
| --- | --- | --- | --- | --- |
| Patient-Ψ | 1.052 | 0.887–1.207 | 1 | 0 |
| RoleplayDoh | 4.227 | 3.664–4.998 | 9 | 0 |
| AnnaAgent-base | 1.696 | 1.423–2.019 | 10 | 0 |
| PatientAct | 1.847 | 1.302–2.315 | 88 | 0 |
| MindVoyager | 1.638 | 1.441–1.809 | 3 | 1 |

首批启动为10月18日13:30，经历两次失败/人工恢复后，10月19日13:21释放GPU；跨日wall跨度包含等待和人工排障，不能当成连续占用GPU或API推理约24小时。各实际GPU部署/释放边界见执行日志和每次attempt的cleanup_result。RoleplayDoh约占已知生成费用64.9%，其完整原则check/refine链的输出量显著高于其他方法；`generation_cost_by_purpose.csv`给出actor/purpose、cache hit/miss、input/output/reasoning明细。

## 3. 终止与阶段覆盖

| 方法 | 正常Doctor结束 | 患者要求停止 | 累计gate兜底 | stay场数 | 治疗阶段完成run |
| --- | --- | --- | --- | --- | --- |
| Patient-Ψ | 45 | 15 | 0 | 5 | 0 |
| RoleplayDoh | 36 | 24 | 0 | 6 | 0 |
| AnnaAgent-base | 39 | 21 | 0 | 6 | 1 |
| PatientAct | 23 | 33 | 4 | 22 | 0 |
| MindVoyager | 49 | 11 | 0 | 1 | 4 |

最终审计覆盖25run/300场，协议/原生机制违规 **0**。逐accepted回复核对真实source、合法结构化输出、Selector策略枚举、非空turn_goal、停止信号、终止后不再请求患者及所需原生调用；过程内被拒绝的非法候选单独计数，不误当已接受非法行为。预算耗尽/模块异常是否存在以逐run/session表和原trace为准，不因分数高低判断fidelity。

该“0违规”不表示过程中没有错误。最终有 **1次公共Doctor module error**：MindVoyager R05第1场的state_tracker未返回恰好五个D字段（`observable tracker must return exactly five D fields`）。原错误/配置内处理结果保留，该run也保留在主分析，不伪称25run都满足无异常的主生成条件；附带仅离线排除此run的敏感性，既不重跑也不择优取样。所有run的accepted_doctor_fallbacks及patient method_fallback_turns均为0。

## 4. Doctor记忆链：真实取回与最终prompt注入

| 方法 | gate调用/true | 非空召回 | 非空摘要 | 实际注入 | 记忆错误 |
| --- | --- | --- | --- | --- | --- |
| Patient-Ψ | 643/451 | 429 | 429 | 429 | 0 |
| RoleplayDoh | 858/759 | 700 | 700 | 700 | 0 |
| AnnaAgent-base | 717/606 | 556 | 556 | 556 | 0 |
| PatientAct | 1030/283 | 278 | 278 | 278 | 0 |
| MindVoyager | 940/578 | 556 | 556 | 556 | 0 |

逐条验证保存会谈与当前run身份、召回Session严格早于当前、返回record等于本run持久化记录，摘要实际出现在对应最终Doctor prompt。不是只检查历史文件存在。详见`protocol_and_memory_audit.json`的25个run和逐history seq证据。

| 方法 | 后续Session数 | 至少一次实际召回 | 至少一次实际注入 | 开场即有历史摘要 |
| --- | --- | --- | --- | --- |
| Patient-Ψ | 55 | 55 | 55 | 0 |
| RoleplayDoh | 55 | 55 | 55 | 0 |
| AnnaAgent-base | 55 | 55 | 55 | 0 |
| PatientAct | 55 | 48 | 48 | 0 |
| MindVoyager | 55 | 54 | 54 | 0 |

gate计数包括真实记录的恢复前尝试，因此MindVoyager为940次gate而939条患者原话，不能将额外一次尝试当新增样本。Anna五run共产生60个真实逐字report，684次response召回有记录，其中615次含更早的真实Session；响应prompt内逐条命中内容已核对。

历史存储有1处首尾空白差异：PatientAct R04第6场一条原话末尾空格被history formatter strip，文本内容仍完整，原accepted transcript未改写；不把该排版差异误判事实丢失。

## 5. 五个baseline复现核查

| 方法 | 状态 | 最终链路证据 |
| --- | --- | --- |
| Patient-Ψ | 复现可信 | 原生患者生成和每场reset；无原生跨场记忆继续保持，不因披露少而人为添加。 |
| RoleplayDoh | 复现可信；须说明后端适配 | 完整25组112原则，draft→check→refine；5次重复同一预算/check配置，原生有限pipeline和fallback保持。 |
| AnnaAgent-base | 复现可信 | 真实会谈→逐字report→LanceDB→后续旧场召回→实际response prompt，五run独立核对。 |
| PatientAct | 核心机制可信；披露传输修订 | 原行为节奏、信任更新、blocked只提示存在、不泄露原文；恢复原状态和accepted前缀，仅JSON封装/传输变化。 |
| MindVoyager | 患者复现可信；1run公共Doctor异常 | 逐场turn_count与可见mask reset；原生动态mask生命周期保持，不额外统一跨场memory。R05公共state_tracker异常另列敏感性。 |

Anna旧场召回计数、60个真实report与逐response证据见memory_summary及完整审计。上述判断限于最终trace与既有reference-port审查，不是重新实现上游全部训练/数据条件，也不等同输出本身类人。

## 6. 审计、复算与未生成图

本轮离线适配只修复两个汇总工程问题：不同方法的路由hash应在方法内重复间比较；多repeat memory audit需按run保存，避免同名方法覆盖前四次。评分prompt、标签、阈值、历史窗口、NLI和原validator均未修改。

运行图见[工作量与费用](analysis_20261019/figures/runtime.png)，全部run、session、memory和费用统计见analysis_20261019的JSON/CSV；后评价报告见[类人验证分析](HUMANLIKENESS_COMPARISON_REPORT.md)。

| 未生成图 | 原因 |
| --- | --- |
| by_repeat/逐run和逐session整套图 | 汇报价值低，全部25run与300session原表保留，图只汇总条件 |
| 额外总分柱图、雷达排名和重复JS图 | 构念不能合成总分，与已有图表重复 |
| 因果优越性/临床疗效显著性和真人患者CI | 历史生成环境不同，参考单位是发布片段且仅一个病例，不满足该设计 |
| 新Static/State/Common-Case及量表疗效图 | 本轮未请求对应评分或没有同口径输入，不据此补造结果 |
