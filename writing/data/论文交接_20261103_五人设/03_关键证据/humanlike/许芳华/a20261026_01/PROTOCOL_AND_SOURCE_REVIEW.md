# 许芳华1025：协议、来源与评价边界复核

记录日期：2026-10-27（北京时间）。研究 `xfh_1025_formal5_20261026`；预先固定分析ID `a20261026_01`，实际执行与报告在10月27日。本文不改评分、会谈、旧manifest或hash；原文抽查明细另见同目录SEMANTIC_REVIEW.md。

## 来源与独立重复

baseline已于2026-10-27 16:39:11北京时间结束：25/25真实live run、每run12个医生/患者共同committed会谈，共300场。原生严格读者检查standardized会谈与医生accepted ledger逐条一致、patient状态closed且未failed、Doctor结果顺序等于共同提交边界；不是只看complete标记或目录名。每方法有5个独立目录、患者seed42–46，没有新增repeat、替换失败会谈或把复测当独立运行。

1025 G1/G4/G7各5run均72步、12场医生咨询、完整量表复评并归档；180场与25baseline的300场在前三项统一重新评分。15个存档run及其endpoint、咨询记录与T0病例配置的227项来源hash已于准备阶段冻结，并在正式评分前复核。1025总矩阵最终40/40仿真及复评、8/8verified归档；G6历史网络失败/恢复链保留，但G6不进入本轮四项评价。

许芳华病例只由1025 protocol/frozen起点资产通过case_builder和JSON spec构建，11个JSON pointer、原值及来源SHA逐条保留。患者/公共接诊/评价三视图共享同一病例；公共接诊不暴露核心信念。没有从治疗终点构造病例，没有把林若宁或周远航的事实换名字复用。职业、是否退休、婚姻、家属人数、独居原因及既往医疗史缺失保留未知，不从年龄或独居推断。

病例bundle SHA `cd179411803d885fe087cd35ab36d8f90806c19600d3f52f915fb6543b2506f4`，spec SHA `426ec2aabde779c37838ad69324b6f3e0b39cd90ce72f9b91e4c6e6d4d6a1ee2`。原林若宁及周远航病例/配置保留不变。初始量表分数、动态情绪、治疗后信念与行动计划不成为永久静态事实。Archive的患者seed未明确记录，不事后补成42–46，不做严格跨方法配对检验。

## 生成质量、费用与异常保留

独立审计见baseline原生generation_final_audit_20261027.json：25个process outcome均rc0，共300场提交会谈。patient method_fallback=0、accepted Doctor fallback=0，所有患者response trace为ok；34次历史validationfailed原样保留，患者重试上限耗尽0。0协议违规不等于0运行异常。

Patient-Ψ `patient_psi_r02` 的meeting_011记录一次公共Doctor state_tracker错误：`observable tracker must return exactly five D fields`。主分析仍保留每法n=5及全部已接受原文，单列排除此整run的Patient-Ψ n=4描述性敏感性，不按标签分数或该场表现删样，不补跑新run。该异常不自动等于患者方法本身有错误。

12个run到达12场预算时treatment_completed=false（PatientAct全部5、RoleplayDoh全部5、MindVoyager r03、Patient-Ψ r05）；12个物理会谈不等于完成12个CBT阶段，更不等于临床康复。物理S1–4/S5–8/S9–12与实际CBT阶段分别保留。

原始生成账本48,184个始末回执严格配对，无pending或丢失；已知生成费用¥140.10757028，219次APIConnectionError没有usage而费用未知，不能填0或用账户余额差归因。生成实际超过此前¥80–120工作估计，原先已披露没有程序级总费用硬上限。新Judge费用另按原始usage/开始北京时间/缓存命中/每attempt计算，与生成费用分开列示，不将当前在途预留当终态未知费用。

## 四项评价构念与计数

PatientHub：8条件各n=5，40run/480场，1440类别请求、4320构念结果；完整会谈+相同T0 profile，九项单列。不可观察NA与error均不当低分；教学两项不并入主要类人指标，事实覆盖是Judge提出的披露coverage，不是独立NLI事实确认。

PTC及direct-Valence：480场原6409患者turn，438场/6152turn符合≥8患者turn的原准入规则，12304个新逐turn任务。PTC P/T/C/F、history6；Valence positive/negative/neutral、history4；原两次尝试上限、strict validator及采用attempt不改。PTC是辅助互动风格诊断，direct-Valence用于Emotional Dynamics；不混旧九情绪标签。

仅复用固定真人参考266发布片段、3796患者turn、253个source:id簇（ESC177、HOPE58、AnnoMI31），不扩大抽样、不重标真人、不复用0929/1024 synthetic标签。原bundle的1398候选coverage不是本轮有效人类参考样本量。发布片段不是独立临床患者，HOPE-only敏感性独立报告。

PTC/Valence的≥8turn子集不能推广到被排除短会谈；PatientHub仍覆盖480场，IMCS仍按本项全360场。主first8距离为自然对数sqrt(JS)；9–16位置仅作风险集变化的扩展，必须保留贡献场/有效run及n_t。情绪会谈内三等分使用u=(i−0.5)/T，不是12场疗程分期；transition和variability含同一变化信息，不能重复当两条证据。

IMCS v1.1：仅G1与五baseline各n=5，共30run/360场，30条新全疗程叙事于全部逐场编码前冻结，经典五主类型/Reflection与Protest I/II不改。salience以医患总词数为分母，原中文jieba HMM=False/原offset定位、类型资格及优先级互斥保持；先场等权再run等权，零IM与不可观察/错误NA有别。字符分母、仅患者分母、共同实际阶段、Action时态及医生边界上界均作为敏感性，不回填主要segments。

IMCS叙事由同run完整12场提炼，即使在编码前冻结，也可能间接含该场之后的信息。逐场编码仅直接接收当前/前一场和冻结叙事，不构成逐场未来信息盲化。因此IMCS是后验、探索性过程评价，不是前瞻预测、因果改变或临床疗效证据。IMCS30run是前三项40run中的子集，不能相加为70个独立样本。

所有统计以outer run为独立单位，先场等权再run等权，固定bootstrap seed20261019。单病例、不同时期模型别名、短会谈选择及未校准LLM Judge限制多患者外推；不将本病例与林若宁/周远航合并为更大的同质患者n，不绘制总分排名或因果显著性。

## 运行环境及资源

1025小镇仿真使用Qwen3-8B FP16、32768上下文及原默认数值设置；新baseline使用65536、YaRN factor2/original32768、FP8 per-token/head KV、Triton attention、eager、每副本16 sequences。权重路径相同不代表数值推理条件完全相同；DoctorAdapter与小镇Doctor流程、开场角色及患者披露机会也不同，不能纯归因为患者算法。

baseline实际以25独立worker同时生成，RoleplayDoh五重复全并行，每run原生记忆链和会谈串行；没有通过改Prompt、thinking/refine或缩短原生流程提速。客户端llm-depression Python3.10.20及原有pinned overlays；Anna真实LanceDB+BGE已通过宿主离线检查。

四项评价仅访问https://api.deepseek.com（deepseek-flash、temp0、显式thinking.disabled），总调度PatientHub4+PTC/Valence8+IMCS4=16；预算硬cap25+25+50=100，未知及在途预留照原策略计入。原峰值actual-prompt建议为前三项¥47.374138、IMCS含25%余量¥30.96019；当前闲时半价且缓存命中会降低实际费用，硬cap不提高。价格以[DeepSeek官方模型与价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)及保留的每request回执计价。远端别名不能冻结供应商权重，实际响应身份/no-reasoning单独核对。

评价只在CPU读取本地Qwen tokenizer文件，不需要Qwen/BGE在线服务。按用户资源指令，已于2026-10-27 19:06释放Qwen18000/18002和BGE18003/18005，四个原PID及端口退出核验通过，GPU2/4显存由约23GB降为18MiB。保留Qwen18004与默认BGE18001一组，因为Linux用户yfyuan（UID22631）的持久Web应用明确配置使用18004，且该UID环境不可读，不能擅自中断其依赖。原六服务清单备份及release_two_pairs_20261027.json保留；没有停止其他应用。

## 固定原文审查与完成条件

在新评分前固定：前三项8条件repeat01物理S2/S6/S10共24场，PatientHub事实/自然度/情绪深度/无自我治愈96项，并核对NA的原观察条件。PTC/Valence仅对固定场中已准入者患者turn1/4/8核对，不足8turn保持未标，不换更长/更高分会谈。IMCS同规则6条件18场查看完整患者与相关医生原文，并定向核查全部高阶、Action时态、原始候选/segments及医生边界风险。

审查逐项保存source/result SHA、原文定位、采用attempt、理由和确定性，原标签不改；理论资格或召回歧义明确待专家，固定抽样不是专业gold或总体错误率估计。两份SEMANTIC_REVIEW与机器可读review完成后才将四项整体称为完成。

初步报告存在模板中前批次费用/1024 seed文案时，应以实际本轮budget、source_map、execution receipt及总览勘误为准，不为修正文案而修改已冻结评分源码、旧manifest或hash期望。每项评分终态、费用重放、NA/error表、原文复核和最终报告都需验证，complete不是零错误。旧IMCS历史保全引用中的维护文档hash漂移沿前次披露，不据此修改旧期望hash；本批新来源和评分源码单独严格核验。

精选图沿1024：前三项8张+IMCS5张，保留sourceSHA和figure_selection；不默认by_repeat或legacy全图库，不生成总分雷达、重复指标图、病例因果显著性及缺字段的音频/时间salience图。最终实际状态和计数见FOUR_EXPERIMENTS_OVERVIEW。
