# R02 方法版本正式5 repeats：生成与比较定稿建议

日期：2026-10-18。更新状态：按用户要求收窄范围，已修改Roleplay check默认配置及25任务托管入口，并完成离线核查；没有启动新生成或Judge，不覆盖已有R02 pilot。这里的“正式”指同一设置/实现版本的数据批次，不表示已有指标获得真人效度验证。

> 执行更新：用户随后已授权启动，2026-10-18 13:30:40启动后台托管器，13:31:31进入generation_running。本批使用3Qwen+BGE；本文“未启动”等为此前审查记录，当前状态和成功/失败标志见[执行记录](FORMAL_EXECUTION_LOG.md)。生成后释放GPU并等用户通知，不自动评价。

## 建议结论

生成配置与批量入口已具备运行5方法×5个独立outer run、最多300场的条件。其余四法在R02中均最终完成12场，核心机制/记忆审查通过，本轮不改它们的算法或传输实现；“最终完成”不代表当时全程没有中断/恢复。不需要把baseline分数、披露量或State覆盖调高才能生成。评价工程修复可与数据生成分开，但主指标和适用范围应在查看正式评分前登记。

既有R02为pilot，尤其RoleplayDoh中途修改预算/check后端，不纳入正式5次中的任何一次。另建实验`baseline_r02_formal5_20261018`，repeat01–05，禁止写入原R02目录。

## 本轮已完成的小范围修改

| 项目 | 当前代码证据 | 最小调整及验收 |
|---|---|---|
| 托管器支持25任务 | 原入口写死repeat02×1 | 已改为baseline×repeat队列，第一波五法各一次；逐run日志/结果，25项精确完成检查；旧R02目录仍受保护，不能追加正式批次 |
| Roleplay check默认配置 | 原来需要额外CLI参数才启用已验证后端 | `roleplaydoh.json`新增显式`check_backend_policy`，普通启动自动生效；draft保持Qwen，check固定DeepSeek no-think/.5/8192/原3次，refine保持原thinking/high；保留25组112原则及原pipeline节奏 |
| Roleplay政策校验/记录 | 原显式政策与实际wire审计已有实现 | 沿用相同政策，严格校验，记录effective policy；兼容旧配置缺少该字段时的历史行为，不给旧产物偷偷加新默认；恢复不覆盖已有政策记录 |
| GPU与其他四法 | R02最终运行与审查通过 | 保留原两Qwen+BGE、40960上下文、最多5生成worker、API先预检及正常/失败释放自有GPU；其余四法不做额外重构 |

这些是实验工程一致性修复，不是根据评分优化患者方法。不要为了提高披露让Doctor强制问GT，不为满足first8强留患者，不统一五法原生跨场记忆，不把未知病例事实补进生成画像。

## 本批保持一致的设置（不冻结整个项目）

仅固定本批的病例映射、方法链/提示词、模型路由和采样/预算/重试、Doctor协议及repeat设计，并记录实际使用的版本/配置。无需整个仓库clean，也不要求冻结所有文件；无关文档、前端、绘图和独立评价代码可继续工作。运行中避免修改正在参与生成的实现/提示词，不能在同一批里无记录地改变方法。现有run相关身份校验保留，用来防止错误恢复，不扩大成全项目锁。

| 条目 | 建议值 |
|---|---|
| 方法 | Patient-Ψ / RoleplayDoh / AnnaAgent-base / PatientAct / MindVoyager |
| 批次 | 独立`baseline_r02_formal5_20261018`；repeat01–05，不混既有pilot |
| 起点病例 | `common_case_lrn_0929_v1.json`，林若宁同一T0；保存内容SHA |
| Doctor | 当前修复后的observable v2；停止意愿优先、gate累计兜底、schema/合法ID/非空goal保持 |
| 场数/阶段 | 每run最多12场，原stage audit决定推进；原流程提前treatment_completed则如实结束，不强补300场或12个不同stage |
| 随机性 | base_seed=42；沿现有公式repeat01–05对应患者本地seed42–46，各法用相同seed列表；保存实际采样参数。不是与0929的逐run配对，也不承诺API完全确定复现 |
| 模型路由 | 沿已验证最终hybrid版本；Roleplay check默认显式policy。原`llm.purpose_routes`保留历史兼容，由专用check后端覆盖，不能直接改成共享thinking API路由。实际请求为no-think，refine仍thinking/high |
| GPU调度 | 本次用户授权最多3个Qwen+1个BGE（旧配置缺省2副本）；生成进程总并发上限5，不是25；函数级端点轮询保持，池只含实际部署端口 |
| 隔离 | 各run独立Doctor history、Anna LanceDB/report、PatientAct memory/trust、Mind mask及RNG；run内各方法按原生生命周期运行 |
| 产物 | accepted transcript、完整trace、实际wire、pre-response state及来源、原生状态快照、history gate/hit/summary/final prompt、终止/stage审计、usage/费用/错误/版本hash |

新批次配置：`experiments/config/humanlike_validation/baseline_formal5_generation_20261018.json`。只预览（已核对25项、seed42–46、Roleplay默认政策，无模型/API）：

```bash
PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=/tmp/baseline_r02_client_extra_20261015:/tmp/patient_adapter_deps_20261013:/tmp/baseline_client_recovery_extra_20261014 \
  /data/zyli/conda/envs/llm-depression/bin/python \
  runshells/simulation/run_baseline_r02_services.py \
  --config experiments/config/humanlike_validation/baseline_formal5_generation_20261018.json
```

实际启动在同一命令末尾加`--execute`；本轮未执行。启动仍按当时GPU余量、端口、依赖及DeepSeek真实可用性预检，不以离线测试保证未来外部服务可用。生成结束自动释放后等待用户再开展评价。

恢复边界：新批次不会被重复启动覆盖；中断时保留accepted内容并释放资源。旧`recover_baseline_r02_services.py`仍只面向原5个repeat02，不能直接用于25run；如新批次中断，需要按具体run检查checkpoint/原回执再接续，不宣称本轮已实现25run全自动恢复。

## 本轮复核结论

- 宿主环境全部PatientAdapter回归：**125 passed**，包括真实CPU LanceDB隔离/检索、原生链、跨场/边界恢复、Roleplay默认check及25任务托管成功/失败清理。沙箱内LanceDB connect曾等待；宿主相同代码/依赖通过，未为此修改Anna实现。
- 正式配置预览为25个唯一任务、repeat01–05、患者本地seed42–46；第一波五方法，check请求显式thinking disabled，refine仍thinking/high。
- 只读硬件/环境核对：GPU0/3/6/7当时空闲余量各约24GB，具备两Qwen和独立BGE的部署条件；18000/18002/18001空闲，模型config/客户端依赖路径存在，DeepSeek环境凭据已配置。启动时仍会重新检查，不固定GPU编号。
- **可以进行正式repeat数据生成的初次启动。** 本轮API请求0、模型部署0，正式实验目录尚未创建；外部DeepSeek可用性由执行时预检确认。评价侧既有失败/NA不作为改患者或阻止生成的分数门槛。

## 最小验收与执行次序

1. 已做离线/模拟回归：25项队列与命令、seed/日志隔离、Roleplay默认check请求、政策校验、其他四法不变，以及正常/失败的完整托管循环与自有资源释放。不需要为此次配置修改再做完整5×1。
2. 正式运行时观察第一波的真实wire、停止与跨场记忆审计，原生链不变；本次托管不设置“评分好才继续”或每两场人工审批门槛。正常门控不召回不是失败。
3. 若出现需更改生成语义/路由的错误，保留该版本设置和原产物，明确新版本及批次边界；不能无记录地将修改前后拼成同一正式repeat。
4. 完成25run或明确失败记录→释放GPU→逐run协议/fidelity/memory审查→准备盲化Judge批次→评价与统一参考→按outer run统计比较。

验收检查协议执行，不设“分数提高/claims够多/必须八回合”等患者表现门槛。失败样本不按得分替换；真实提前完成与异常中断分开标记。

## 评价侧：哪些会影响正式比较

- **Static工程问题必须先解决后才适合作正式评分。** R02有60项错误，其中40项Root引用格式错误。现后端仅发原prompt，response_schema未随请求传递。最小方向是明确传递既有格式契约及原长度限制，schema失败后有界格式纠正；不放宽validator、不静默改引用、不改变原评分。冻结新评价版本，用事先固定输入验证格式遵从，不按得分选择版本。若Judge消息/纠正协议改变，0929相关任务需按同版重评，不能混旧结果。
- **Longitudinal不能靠扩大repeat消除覆盖限制。** R02为226候选→40claims；保留raw candidates/过滤原因，按原文区分话题边界和实际漏检。确认工程漏检后才做版本化修复，两侧一致重提取/评分。低披露或低覆盖本身不是重生成理由。
- **State保留为适用方法的补充指标。** 其余三法原生动态前态缺失为NA；R02 PatientAct无observable，Anna唯一可比较负控为平局。不能要求五法都有分、不能制造state或据此作统一主排名。
- **10月17日辅助v3另行处理。** PTC/direct Valence与旧Emotion9是不同定义，Eeyore/HOPE分层1/5参考与旧ESC52场也不同，分开汇报。Common-Case2637turn中1158终止失败，所有run严格主指标NA；不能直接将此实现作为正式唯一主指标。先做格式/证据定位工程审查；本轮不修改其冻结数据/规则、不补标签，也不把成功turn诊断替代主结果。

这些评价限制不要求改baseline生成器。完整保留原话及真实生成前态后，可以离线改进评价工程；在查看正式分数前预先固定评价定义/版本与NA处理。

## 与0929怎么比较

已存在10月16日G1/G4/G7各5run的同DeepSeek四套重评及10月17日辅助v3结果，不能当作尚未评分，更不能直接回用旧Qwen分数。

建议主比较仍为五baseline各5run与0929 G1/G4/G7各5run，仅取双方完整CBT accepted会谈；小镇居民对话不混入主输入。每项先算run级，再等run汇总；报告有效run、场/turn数、NA、披露/observable覆盖及真实stage。25个baseline run不是25名患者；同为repeat01也不构成历史配对样本。

PTC/Emotion全部条件对**同一份冻结原文、同一套Judge标签**的ESC计算距离。不需要因为多了5 repeats就更换ESC样本；相同协议且实际Judge版本可接受时可用同一参考标签。若重标，则各组统一使用新标签重聚合，不混两版距离；若实际模型或评价消息协议发生变化，对受影响的agent/历史/reference任务一致评分，记录可见模型/fingerprint及其不能保证隐藏版本不变的限制。

若采用新版辅助PTC/Valence，继续固定已抽1/5 human reference及来源分层，不因结果扩量重抽，与旧四套独立成表。只有明确修改对应评价版本时才重评相关0929输入，不一概重复所有存档调用。

0929与新baseline的Doctor运行时、环境及停止协议并不相同。统一Judge及5个run只改善评分/重复数可比性；本设计仍是**历史系统对比**，不能归因成纯患者算法效应。若论文需要严格的患者算法对照，应另设计“本方法也接相同DoctorAdapter”的对照，那是额外实验，不自动并入本25run计划。

## 依据

- [R02协议/fidelity/memory审查](../baseline_r02_20261015/R02_PRE_JUDGE_REVIEW_AND_MEMORY_AUDIT.md)
- [R02四套结果与限制](../baseline_r02_20261015/HUMANLIKENESS_COMPARISON_REPORT.md)
- [0929同Judge历史比较](../0929_vs_r02_20261016/HUMANLIKENESS_COMPARISON_REPORT.md)
- [辅助v3实际结果与错误](../auxiliary_v3_experiment_results_20261017/AUXILIARY_HUMANLIKENESS_EXPERIMENT_REPORT_20261017.md)

本轮仅调整Roleplay默认check配置/接入和批量调度；其他四法、Doctor算法、Judge与历史产物保持。未部署模型、未调用真实API、未启动repeat或评价。
