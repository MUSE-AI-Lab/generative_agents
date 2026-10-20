# 1/5 Reference 与可读 Common-Case 提示词

2026-10-17最终状态：PTC / direct-Valence各6195项全部完成。后续论文固定为 **Valence主辅助指标：Emotional Distribution & Dynamics；PTC仅supplementary interaction-style distribution diagnostic**，不以PTC排序改reference/窗口/标签。零API离线动态分析见[Emotional Dynamics报告](../../docs/02_实验分析与评估/类人验证/emotional_dynamics_20261017/EMOTIONAL_DYNAMICS_ANALYSIS_20261017.md)，复现：`python -m humanlike_validation.emotional_dynamics`。覆盖的是synthetic全部eligible会谈＋固定1/5 human eligible片段的全部turn，不是所有原始会谈。以下为原准备/执行流程的历史说明。

这是用户在2026-10-17费用审查后指定的新准备版本。原`auxiliary_v2/`代码、冻结全池包、费用报告和示例均原样保留；v3使用单独目录，未发真实API请求。固定病例命题不变，13项旧短编号改为可读事实名，`legacy_id`保存旧映射。

## Reference 抽样

在原Eeyore三源、合并患者turn≥8准入之后，按ESC/HOPE/AnnoMI分层。每层用固定seed=20261017和发布行ID的SHA排名，取前round(n/5)个发布会谈片段。实际抽取ESC177、HOPE58、AnnoMI31，共266/1332个合格片段。不是抽1/5的turn，不截掉片段内部turn；选中会谈仍标全部患者turn。

`reference_sampling.json`冻结完整规则和所选来源行；`private/coverage.json`保存全池与selected_for_annotation，未抽中行也保留。SHA固定排名支持未来嵌套扩量；同一片段的匿名ID与每turn任务ID不随fraction变化。HOPE sensitivity只用本次抽中的58个HOPE片段，无额外调用。

source:id_source簇保留在审计中；抽样单位是发布片段，不假装独立患者，不报告方法层显著性。所有结果明确属于这个固定1/5探索参考，不能称为全池结果。后续是否扩量依据格式/证据标注质量、覆盖、语言适配与费用，不以JS更小、方法排名更好为理由换样本或改规则。当前不给全池自动启动权限。

## 提示词与证据

PTC与直接Valence规则保持v2逐字不变，不复用旧标签。Common-Case改为自然语言分段说明：任务、如何判断、治疗变化、证据、输出字段、病例事实、近期对话、本轮患者回复；不再发送整个机器JSON Schema。

`fact_id`等输出字段中的值直接填写中文事实名称，例如`反复删改消息`，不再要求记PP01/BC01等编号；dimension也使用中文名称。三组facts仍全部传入，每轮一次判断，主Coverage固定7项，背景和补充独立统计。

证据改为`quotes`数组：同一患者turn内1–3个短片段，可来自不同句子，按原文顺序列出。允许空白、全角半角和标点差异；数字小数点、符号与数字分隔符保留，不能把1.8匹配成18。不使用模糊语义相似度或自动改写修补引文。否定、条件、时间和关键用词不能改变，空泛附和不算病例证据。

程序把每个片段定位回当前患者原文，保存原始起止字符、真实片段及exact/typography_normalized匹配类型到transport的evidence_alignment。找不到来源属于处理错误，不算患者矛盾；GT、历史、医生单方面说的话均不能代替本轮证据。片段能定位不等于语义蕴含正确，仍需独立人工盲核验。

## 离线准备、预算和后续执行

```bash
export PYTHONPATH=/tmp/baseline_vllm_overlay_20261014:.
PY=/data/zyli/conda/envs/llm-depression/bin/python
ENTRY=runshells/humanlike_validation/auxiliary_v3/run_auxiliary_pilot.py
"$PY" "$ENTRY" prepare                  # 当前已准备，重复会拒绝覆盖
"$PY" "$ENTRY" budget
"$PY" "$ENTRY" run                      # 只预览，无API
# 新预算确认后，设置DEEPSEEK_API_KEY与BUDGET为本批共享总上限：
"$PY" "$ENTRY" run --kinds ptc valence --execute --budget-cny "$BUDGET"
"$PY" "$ENTRY" run --kinds common_case --execute --budget-cny "$BUDGET"
"$PY" "$ENTRY" report
```

默认包`humanlike_outputs/auxiliary_v3/0929_r02_reference_fifth_20261017/`；仍为DeepSeek no-think、temperature=0，单owner、最多8并发、每任务至多2次尝试，保存完整请求/响应/usage/cache/费用与未知费用预留。

离线回归：`python -m pytest -q tests/humanlike_validation/test_auxiliary_v2.py tests/humanlike_validation/test_auxiliary_v3.py`。覆盖固定分层抽样、嵌套扩量、未选行保留、不补轮、沉默NA、GT命题不变、多片段、排版差异、数字/否定/时间错误、虚构/历史引文拒绝、模拟API账本和断点续跑。这里的模拟API不产生真实调用费用。
