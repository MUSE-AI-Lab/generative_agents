# 周远航 1024 四项方法与来源独立审阅

本记录属于 `zyh_1024_formal5_20261025/a20261025_01`；协议与来源审阅于 2026-10-26 完成。只读取已授权的本批输入、历史协议及本地证据，不生成患者、不调用 API、不改写旧报告、标签、manifest 或冻结评分代码。新标签固定样本的语义抽查已完成，见同目录SEMANTIC_REVIEW.md；下列历史问题仍只作为审阅问题，不冒充本批新发现。

**前三项为 G1/G4/G7 各五 run＋五 baseline 各五 run，共 40 个独立 outer runs／480 场；IMCS v1.1 主集为 G1 五 run＋五 baseline 各五 run，共 30 runs／360 场。两套分母不能混写。** 每方法真实 n=5，重复同一病例不等于五位真人患者。

## 1. 历史锚点与代际差异

主历史锚点是 [正式 5×5 三项报告](/home/zyli/generative_agents-2/docs/02_实验分析与评估/类人验证/baseline_formal_5repeats_20261018/HUMANLIKENESS_COMPARISON_REPORT.md)（2026-10-19），其八条件各五 run、共480场。2026-10-17 的 [Emotional Dynamics 方法报告](/home/zyli/generative_agents-2/docs/02_实验分析与评估/类人验证/emotional_dynamics_20261017/EMOTIONAL_DYNAMICS_ANALYSIS_20261017.md)中 R02 每 baseline 仅一个 run，只用于核对计算定义，不能当正式五重复结果。2026-10-16 旧四套报告使用九情绪和52片段 ESC，不可与最新 direct-Valence 三分类／固定1/5参考直接混算。

0929 为林若宁，1024 为周远航；PatientHub profile 与 IMCS 问题叙事必须分别来自对应病例。跨日期、跨病例结果仅作描述性复现，不能将差异单独归因人设。1024 存档 Qwen 总上下文为32768，而新 baseline 为65536、YaRN factor2/original32768、动态逐token/head FP8 KV、Triton attention、eager，模型权重仍为原 Qwen3-8B FP16；这些数值推理与环境差异必须公开。baseline 的 seeds42–46 与存档未记录 seed 的 run 不构成严格配对；同名模型/API fingerprint 也不能冻结服务端未公开的权重版本。

## 2. 方法对照矩阵

| 项目 | 本次输入与历史协议 | 汇报图表与统计单位 | 解释边界 |
| --- | --- | --- | --- |
| PatientHub | 40run/480场完整会谈；统一周远航profile；v1.2.0九项rubric、三类请求、至多两次尝试、DeepSeek no-think/T=0；synthetic全部新评分 | 七项主要构念run均值与run-bootstrap区间；可观察性/NA/错误与披露coverage；另列两项教学效用 | 不建立总分；NA不填0；事实披露coverage、已披露事实一致性与Judge偏好分开；引文可定位不代表语义判断正确，五分不等于真人水平 |
| PTC | 同40run中≥8患者turn会谈，纳入eligible会谈全部患者turn；P/T/C/F，history6消息；固定ESC177/HOPE58/AnnoMI31共266片段参考复用 | first1–8自然log sqrt(JS)为主；9–16轨迹附每位置会谈数与贡献run数，full会谈分布补充；会谈→outerrun等权 | supplementary interaction-style diagnostic；对医生策略/提问/CBT协议敏感；分布接近不等于总类人性或心理改善 |
| Emotional Dynamics | 同一批新direct-Valence三类标签，history4消息；不重新抽参考，不混旧九情绪 | 1–16三类轨迹与coverage；每场实际长度三等分phase；early→late变化、相邻转移、entropy、Eeyore/HOPE敏感性；会谈→run等权 | phase用u=(i−0.5)/T，不拼跨场；后段risk set变化不是同一批患者持续恢复；negative→neutral不等于康复；variability与transition rate为同一指标，不重复计证据 |
| IMCS v1.1 | 30run/360场；每run全新问题叙事先冻结、再逐场新编码；不复用林若宁叙事或标签 | 主salience分母为整场医患词数；12场→五run等权；类型趋势、run散点、物理早中后、高阶原文、字/患者/来源/长度与实际共同阶段敏感性 | 仅IMCS-based LLM-assisted exploratory evaluation；零IM不是零心理变化；高salience不证明临床获益；本批共同CBT阶段必须按真实序列求交集，不能套旧六阶段 |

JS距离方向与PatientHub分数方向不同，不合成类人总排名；所有错误、NA及终态失败保留。置信区间只描述五个独立运行的差异，不覆盖病例人群、Judge系统误差或参考来源不确定性。真人发布片段/source簇不冒充独立患者。

## 3. IMCS v1.1 历史语义风险仅作为检查问题

参考 [v1.1完整结果](/home/zyli/generative_agents-2/docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/v1.1/02_v1.1全量实验结果.md)、[版本审查](/home/zyli/generative_agents-2/docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/v1.1/03_v1.0_vs_v1.1对比分析.md) 与 [论文使用边界](/home/zyli/generative_agents-2/docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/v1.1/04_论文可用性与后续建议.md)。历史v1.1仍存在计划/Action混淆、Reflection漏报、医生segments漏列、来源与高阶定义不稳定；正式future Action为0主要由本地资格保护，不说明Judge已修复。旧版47项38场的目的性原文审阅没有专业gold，不是准确率估计。这些历史计数不会写成本批错误率或新发现。

同一360场的v1.0/v1.1可按同run描述编码差异，但两版本差同时包含Prompt、新叙事与Judge编码变化，不能只归因某个修复。新批不改规则改善排名、不把排除的future Action机械改为Reflection，也不机械填充医生段。来源标签须核对真实触发关系与开场协议；物理S1–4/S5–8/S9–12不等于相同CBT阶段暴露。低信息、患者发言占比和医生长分母也会改变可观察性。

## 4. 1024 目录迁移与源哈希证据

实体已集中于 `results/archive/1024/`。G1/G4/G7三个旧archive父入口仍为兼容symlink；旧绝对路径继续可读，不重写冻结manifest或来源索引。当前 `private/archive_source_index.json` 与迁移前维护快照逐字相同；本次实读核对 **227/227** 个来源SHA256匹配、共249,791,455 bytes、缺失/不匹配0。详情、索引自身SHA和旧→新解析路径在同目录 `PROTOCOL_AND_SOURCE_REVIEW.json`。

该核验只证明列入本批冻结索引的来源字节稳定，不声称所有历史结果或所有真实模型续跑都已验证。 **历史IMCS保全需另行披露：**本次独立读取发现，旧preservation记录中的维护文档 `docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/01_IMCS实现与Prompt.md` 期望SHA `355f1677aef5961e78612a29db828669ee475847411749b14f14454a6ec8ac4d`、现值 `1eebda0a8c48a7e824ca0c29c9e69d488bf8dcb6fd3973c118e9cede4d02dbf8` 不符；旧pilot_document_snapshot同名副本期望/现值均为 `87d4e7a51ff97983364f86bee6be8d159597f74945a69e78921bca3b58dc9f46`。因此不能声称旧IMCS整个v1.0保全仍全部通过；该文档差异不等于已证实旧响应或标签被改动。本审阅不修改旧文档、不改期望hash，也不借此绕过本批新输入与评分源码的独立校验。解析后的真实路径用于识别同一物理文件，来源预期hash仍逐文件严格核验，不能用路径兼容为理由删除hash检查。

## 5. 新结果固定抽样与后续检查计划

在查看新评分结果前固定：PatientHub/PTC/Valence取八条件的repeat01、物理第2/6/10场，共24场；IMCS取同规则但仅G1与五baseline，共18场。逐项方法/repeat/session选择写入JSON。PTC/Valence仅对已准入的样本核对患者turn1/4/8；不足8轮的场按原准入规则记录未标，不替换为更长或更高分会谈。PatientHub核对事实证据、自然度、情绪深度与无自我治愈理由，并核对NA是否来自原观察条件。IMCS查看这些场的完整患者与相关医生原文，逐一核对原始候选、实际segments、本地资格及编码说明，不改标签。

另外可对本批高阶标签及风险flag作明确标记的目的性审阅，保持原始标签、资格后主统计和人工阅读判断三者分开。任何补充样本都记录选择原因和分母，不冒充随机频率或专业金标准；不将旧IMCS已知反例复制为新发现。结果检查包括run/场/turn/任务/attempt/费用分母一致性、实际模型/no-think回执、NA/error、原文哈希、图表与文字结论相符。

目前状态：协议、来源与固定样本语义审阅均已完成；前三项96个PatientHub项与102个PTC/Valence标签、IMCS固定18场及全部2个高阶事件的具体证据已独立落盘。图表按研究问题精选，不默认生成by_repeat图库、总分雷达图或缺乏配对依据的显著性图，缺图原因应在最终报告说明。

## 6. 本轮运行异常补记

新baseline `mindvoyager_r03` 的第4场公共Doctor `generate_chat_forced` 耗尽重试，doctor_module_error_count=1；保留主n=5并另列n=4描述性敏感性。该真实run与旧林若宁MindR05/R016不同，不移植旧别名排除规则。来源见本轮analysis/runtime_by_run.json及doctor_module_error_sensitivity.json；IMCS按自身私有映射识别同一真实run。
