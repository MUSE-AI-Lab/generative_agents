# 1024 · 周远航：五方法 baseline 的生成、检查与分析过程

## 1. 研究问题、实验身份与纳入边界

本实验的问题是：固定同一病例初始状态和公共 CBT Doctor，替换患者模拟器后，能否生成可持续到十二次会谈的行为轨迹，其类人程度、语言行为分布和过程动力学有什么差异。这里的 baseline 是用于对照本项目生成机制的五种外部患者方法，并不等于“未经治疗组”；所有方法都接受同一类 Doctor 交互。它与原小镇仿真存在环境和方法差异，不能解释成只替换一个开关的严格消融。

生成ID：`baseline_zyh_1024_formal5_20261025`；评估study：`zyh_1024_formal5_20261025`；病例：`zyh_t0_1024_v1`。正式规模为 **5 方法 × 5 seed（42–46）× 12 物理会谈 = 25 run / 300 会谈**。统计独立单元是 run；同一 run 的十二次会谈和多轮发言是重复测量。每个人设各方法 n=5，不能把三百会谈当作三百个独立样本，也不能把不同方法同 seed 自动当成配对样本。

该批将 1024 周远航存档的 T0 状态投影到 schema v2。病例是 34 岁男性，以家庭开支和居住空间压力为情境，但具体职业、婚姻状况和家庭成员身份/数量未提供；不能由“家人”自行补成特定配偶或子女。患者输入、Doctor public intake 和评估真值分成三种视图，后续治疗会谈不回灌到初始病例。原协议记录仿真本地上下文 32768、baseline 为 65536；baseline 服务采用 FP16、YaRN factor 2（original 32768）、FP8 per-token/head KV、Triton/eager。该差异会影响运行预算，不能据当前运行耗时宣称与小镇仿真公平等算力。

## 2. T0 如何成为五种患者输入，Doctor 实际看到了什么

冻结病例年龄 34，背景为“家庭居住空间的持续压力让他把暂时无法改善条件看成自己没有尽到责任。”，核心信念为“没能立刻给家人更好的条件，就说明我不够可靠。”。病例原文明确列出的未知项是：具体职业、婚姻状况、家庭成员身份和数量、依恋类型、创伤与既往医疗史、真实量表分数。这些字段的空缺是一项输入约束，不允许为了让病例更丰满补写。

生成前先将共同病例投影为五方法的原生输入：Patient-Ψ 的 CCD/profile、Roleplay-doh 的病例与原则检查输入、Anna 的动态患者背景、PatientAct 的稀疏病例和信任机制输入，以及 MindVoyager 的受掩码 CCD。五方法各自的生命周期差异保留，统一病例不等于强制统一所有内部状态。共享说明 [五方法实现与生成协议](00_五方法实现与生成协议.md) 给出逐方法步骤、官方实现/重实现身份和记忆差异。

Doctor 只接收 public intake 与患者真实公开回复，之后可从自身的既往咨询记录检索。它没有评估真值、患者私有 complaint chain、trust、开放度或遮蔽 CCD。患者只接收 Doctor 的真实话语和公开会谈时间，不获得 Doctor 隐藏的阶段计划、进展判断和内部摘要。评分使用最终接受对话，而非模型尝试输出或中途被拒绝的 JSON。做论文例子时应从 accepted transcript 取原文并说明会谈 ordinal，不能把内部诊断、标签或报错补进真实对话。

## 3. 一次 run 的执行顺序、结束与恢复规则

按冻结清单建立 method/case/repeat 的独立 run，R01–R05 对应 seed 42–46。初始化独立患者对象和 Doctor 状态，按三天间隔安排十二次物理会谈。每次会谈开始执行该方法的原生重置：除 Anna 保留本 run 真实完成会谈及报告的原生记忆外，其余四法均不自动获得跨会谈患者历史；PatientAct 的 trust 回到 2.5，MindVoyager 的掩码和 turn count 重置。全部方法仍可在当前会谈内使用已发生的对话。

Doctor 每轮规划/选择策略并输出公开话语，患者用自身机制回复，Doctor 更新五维可观测状态与结束判断。Doctor 配置允许至多 60 轮、至少 2 轮；文字长度估计的目标时长 60 分钟、最早收尾 40 分钟不等于真实程序运行时长。患者请求停止、医生终止、进展门控和异常路径可能改变结束原因。会谈结束后保存接受转录、会谈状态、患者和 Doctor 检查点；下一次可以 `stay` 在原 CBT 子阶段，因此第 k 次物理会谈不一定等于第 k 个治疗子阶段。

`status=completed` 表示 run 达到计划物理会谈数；`treatment_completed` 才表示 CBT 阶段流程终点，二者都不能等同临床治愈。API 普通路由 retry 5，本地普通路由 retry 3；Roleplay 检查有独立后端/重试配置。失败请求保留计费与异常记录，重试不增加独立 run。通常从双方共同提交的检查点恢复；林若宁历史中断另有严格按原回执逐请求核对的离线恢复特例，须保留核验凭据，不能凭空重建半场状态。正式集合由冻结 experiment_manifest 的 25 个 run 决定；重试是同一 run 内的调用恢复，不增加独立重复数。该批已知 API 费用没有 unknown-cost 调用，但这只表示已记录生成调用的计费可统计，不能外推为没有任何系统时间成本。一个 MindVoyager run 的 Doctor 强制结构化生成耗尽重试后使用了接受的医生 fallback，必须留在主分析并给出排除此 run 的敏感性分析，不能只在脚注写“全部完成”。

模型为 DeepSeek API `deepseek-flash` 与本地 `qwen3-8b-vllm` 混合路由，温度均 0.5；大部分 API 生成启用 thinking/high，本地关闭 thinking，Roleplay 检查有 no-think 例外，BGE-m3 用于检索。实际冻结的每方法配置和 run resolved 配置随包保留；论文应引用冻结版本，不能拿当前代码默认值替代。各方法生成链与调用次数不同，这是模型方法本身及接入方案共同造成的条件。

## 4. 从原始输出到本卡的可复核计算

先由 experiment_manifest 确定正式 25 个身份，再对齐 run_manifest、已提交 sessions 和标准化转录，检查会谈数、真实患者/医生发言数、完成状态及异常。run 级生成记录整理为 [100run逐项表](../../02_数据表/humanlike/baseline_runs.csv)，过滤 `persona=周远航` 即本实验；方法汇总见 [方法统计](../../02_数据表/humanlike/baseline_methods.csv)。逐会谈过程见 [1200会谈明细](../../02_数据表/process/baseline_session.csv)，可依本 study/run_id 排序复核 `ordinal → cbt_session_id → status → reason → transition_action`，由此解释停留、终止和阶段推进，而不是只看均值图。

下面患者/医生发言数是接受文本计数，失败调用不计入发言；API 费用来自已有计费收据求和，unknown 单列。进程耗时是各 run 记录的 process_seconds 除以 3600，再按方法求均值和最小/最大；恢复后片段、并行调度、缓存、模型配置和 API 峰谷价格都可能影响这个数，不能把它作为公平算力效率排名，也不能把二十五个进程时长之和称作实验墙钟时长。

| 方法 | 完成run/会谈 | 患者/医生发言 | CBT流程完成run | 进程时长均值h（范围） | 已知API费用¥ | 未知成本调用 | 传输/校验失败 |
|---|---:|---:|---:|---:|---:|---:|---:|
|Patient-Ψ|5/5；60|561/621|0/5|1.006（0.958–1.117）|4.4718|0|0/0|
|Roleplay-doh|5/5；60|808/868|1/5|4.547（4.116–5.652）|53.5461|0|0/20|
|AnnaAgent-base|5/5；60|548/608|0/5|1.341（1.110–1.470）|6.4136|0|0/2|
|PatientAct|5/5；60|997/1057|0/5|1.993（1.360–2.374）|6.8332|0|0/0|
|MindVoyager|5/5；60|921/981|3/5|1.827（1.662–1.990）|7.4514|0|0/7|

该病例合计患者发言 **3835**，已知生成费用 **¥78.716090**，未知成本调用 **0**。此费用不含本地 GPU 折算和后续四项评估费用；unknown 也不是金额上界。回合较长、费用较高只能描述该方法在此配置下的生成行为，不能直接解释为治疗更好或更像真人。

## 5. 真实异常 run 的演算与敏感性

保留的异常例子是 `mindvoyager_r03`（MindVoyager，R03）。它已完成 12 会谈，接受患者发言 190 次、医生发言 202 次，`treatment_completed=true`。公开 Doctor 错误发生于 `mindvoyager_r03_meeting_004`，角色 `doctor`，原错误为 `generate_chat_forced: retries exhausted with no valid response`；接受的患者方法 fallback=0，接受的 Doctor fallback=1。所以“生成完成”与“完全遵循预设生成条件”必须分别呈现。

主结果保留所有五个计划 run，敏感性结果排除此一个异常 run 后重算，不能只展示更有利的那个版本。以下值来自原分析的敏感性 JSON；PatientHub 评审维度的均值越高表示该维度评分越高，PTC/Valence 的 JS 越低仅表示更接近指定参考分布，不是临床量表改善。

| 排除异常run后指标 | 原5run | 余4run均值 | 余4run 95%区间 |
|---|---:|---:|---:|
|factual_consistency|4.2650|4.2375|[4.1250, 4.4062]|
|naturalness|4.9000|4.8958|[4.8542, 4.9167]|
|emotional_depth|4.6833|4.6667|[4.5833, 4.7708]|
|ptc Eeyore turn1–8 JS|0.3471|0.3448|[0.3341, 0.3538]|
|valence Eeyore turn1–8 JS|0.2537|0.2468|[0.2102, 0.2866]|

敏感性 n=4 是不平衡的探索性结果；它可以展示结论受异常影响的方向和幅度，不能证明异常毫无影响。区间由原报告按 run 聚合后的重采样结果提供。本包不新增模型评分，也不伪造缺失评审。

## 6. 如何连到四项验证、图表与论文结论

同一正式接受对话依 study/run_id 进入四项验证：PatientHub 九维（7 项类人构念 + 2 项教学辅助）用于有证据的会谈级评分；PTC 比较患者话语类型分布；Emotional Dynamics 分析情绪轨迹、变化与持续性（含 Valence 参考距离）；IMCS 描述跨阶段治疗交互/变化模式。PTC 和 Valence 参考距离应一起报告早期 turn1–8 的覆盖率，后段仅对实际存在回合计算，不能用缺失补零。PatientHub factual consistency 的 NA 是该会谈没有可评分事实或证据不足等缺失状态，需要和 error 区分。IMCS 语义审阅门槛由对应验证卡单独说明，不能因有图即当成已完成人工语义验证。

写作顺序建议为：先用本卡交代病例T0与五方法、种子及原生记忆条件，再用方法表交代生成完成与偏离，随后用 [PatientHub结果](../../02_数据表/humanlike/patienthub_group.csv)、[PTC/Valence结果](../../02_数据表/humanlike/alignment_group.csv) 和 [run级动力学](../../02_数据表/humanlike/run_dynamics.csv) 连接验证结论；最后披露 n=5、单病例、共用 Doctor、模型路由和未知成本的限制。可以写“在固定初始病例和当前 Doctor 配置下比较五种患者模拟器”，不能写“真实患者疗效验证”或“全流程无异常”。苏晴岚尚无 baseline，不应填成零分或额外对照。

## 7. 随包原证据和回源边界

以下小文件保留协议、身份和完整报告，足以追踪分析计算与生成条件；每方法 R01 的 resolved config、投影视图与异常 run 的 manifest 同样列入证据清单。全量模型尝试、逐 token 日志、向量库和大检查点不复制，若复核患者完整生成链或逐字引用接受对话，请回源正式 generation ID 的 runs 目录；本包逐会谈表与 manifest 给出了明确定位键。

[正式run清单](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/experiment_manifest.json)

[冻结T0病例](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/cases/zyh_t0_1024_v1/common_case.json)

[冻结 doctor_config.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/doctor_config.json)

[冻结 patient_psi.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/patient_psi.json)

[冻结 roleplaydoh.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/roleplaydoh.json)

[冻结 anna_base.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/anna_base.json)

[冻结 patientact.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/patientact.json)

[冻结 mindvoyager.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/mindvoyager.json)

[冻结 deepseek_pricing.v1.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/deepseek_pricing.v1.json)

[冻结 generation_config.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/generation_config.json)

[冻结 services.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/services.json)

[冻结 conditions.json](../../06_方法与原始报告/results/humanlike/doctor_adapter/baseline_zyh_1024_formal5_20261025/frozen/conditions.json)

[BASELINE_RUNTIME_REPORT.md](../../06_方法与原始报告/results/reports/zyh_1024_formal5_20261025/a20261025_01/BASELINE_RUNTIME_REPORT.md)

[HUMANLIKENESS_COMPARISON_REPORT.md](../../06_方法与原始报告/results/reports/zyh_1024_formal5_20261025/a20261025_01/HUMANLIKENESS_COMPARISON_REPORT.md)

[PROTOCOL_AND_SOURCE_REVIEW.md](../../06_方法与原始报告/results/reports/zyh_1024_formal5_20261025/a20261025_01/PROTOCOL_AND_SOURCE_REVIEW.md)

[SEMANTIC_REVIEW.md](../../06_方法与原始报告/results/reports/zyh_1024_formal5_20261025/a20261025_01/SEMANTIC_REVIEW.md)

[原始敏感性结果](../../06_方法与原始报告/results/analysis/zyh_1024_formal5_20261025/a20261025_01/doctor_module_error_sensitivity.json)
