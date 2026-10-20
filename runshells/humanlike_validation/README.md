# 类人验证运行入口

TAPCT正式更新：用户随后已批准并完成140模型请求、¥7.115882，A120场有效、B原0/10有效；零API保守恢复9/10只作诊断。完整报告与3图见[本批结果](../../docs/02_实验分析与评估/类人验证/Theme-Anchored心理变化追踪/05_正式实验完整结果分析.md)。当前只读复算用`python -m humanlike_validation.tapct_results`，不重复运行已耗尽任务；下方待批准文案为历史准备记录。

TAPCT入口：`therapy_process/run_tapct.py prepare/verify/mock/run/report`；`run`默认仅预览，`run --execute --budget-cny 30 --workers 4`仅供用户另行批准后使用。本轮仅代码/离线/mock，120场核验全部通过、专项42/含回归83测试通过，未调用付费API。有效准备包后缀`_r1`，见[TAPCT方法与预算](../../docs/02_实验分析与评估/类人验证/Theme-Anchored心理变化追踪/README.md)。

正式5×5入口：`baseline/run_formal_baseline_validation.py`（或`python -m humanlike_validation.formal_baseline.run`）提供prepare/budget/audit/run/report。本轮2026-10-19用户已授权PatientHub、PTC和最新direct-Valence，25run/300场；复用0929 G1/G4/G7与固定1/5真人标签，评分规则保持，产物与旧R02分离。命令、预算及成功标志见[运行说明](../../humanlike_validation/formal_baseline/README.md)。

`psychological_dynamics/run_psychological_dynamics.py`：冻结准备、零API量表分析、断点推理和校验入口；2026-10-19用户已批准并完成120场正式观察，114有效/6终态错误，¥2.120230。当前只读报告用 `python -m humanlike_validation.psychological_dynamics_results`，见[实验A与六方法综合报告](../../docs/02_实验分析与评估/类人验证/Psychological_Dynamics纵向验证/05_实验A与六方法纵向验证综合结果.md)。不重复prepare或重抽两次耗尽错误；旧report保留为离线阶段复刻入口。

0929＋R02五baseline的PatientHub DeepSeek全量已完成，入口与报告见[运行说明](../../docs/02_实验分析与评估/类人验证/patienthub/PATIENTHUB_README.md)。`python -m humanlike_validation.patienthub_deepseek_report`只读重建完整报告，不调用模型；新传输独立于旧Qwen入口与四套DeepSeek任务包，不要改旧URL绕过保护。240场2160项中保留48NA与1错误，不需要重抽已评分数据。

0929 G1/G4/G7 ×5 的同R02冻结协议重评见[完整报告](../../docs/02_实验分析与评估/类人验证/0929_vs_r02_20261016/HUMANLIKENESS_COMPARISON_REPORT.md)。档案准备模块为 `python -m humanlike_validation.archive_0929`（只读输入，拒绝覆盖已发布包）；本次已完成，勿重建新包。只读重建报告用 `python -m humanlike_validation.archive_0929_report`，不调用API。评分接续复用 `deepseek_judge/run_r02_evaluation.py --bundle humanlike_outputs/deepseek_judge/0929_g1_g4_g7_20261016/bundle --execute --workers 8`；完成后无pending，不会重抽答案，不生成baseline。

按评价方法分类；命令从仓库根目录执行。分析实现仍位于根层 `humanlike_validation/`。

| 子目录 | 入口与用途 |
| --- | --- |
| `annomi_kokoro/` | `run_annomi_kokoro.py prepare/run/analyze/report`；P0结构审计、固定200对校准及1389条P1标注，预算上限¥15；[实验说明](../../docs/02_实验分析与评估/类人验证/AnnoMI_KokoroChat过程类人验证/README.md) |
| `baseline/` | `run_patient_baseline_evaluation.py` 准备/评价；`follow_baseline_first_round.py` 接续；`finish_baseline_first_round_evaluation.py` 完成评价；`prepare_baseline_historical_reference.py` 冻结历史参考；`report_baseline_first_round.py` 汇报 |
| `gpt_judge/` | 既有文件式 GPT 包导出器；R01 档案保留，不再正式重评 |
| `deepseek_judge/` | `manage_deepseek_judge.py` 冻结ESC/新包/no-think/同Judge JS；`run_r02_evaluation.py` 单owner接续，最多8请求并发；`report_r02.py` 仅读已有产物汇报，不调用模型 |
| `ptc_emotion/` | `run_psi_bench_eval.py` / `.sh`、`compare_psi_ptc_emotion.py`、`compare_psi_ptc_emotion_0929.py`；shell 同时提供共享 Judge 配置 |
| `static_profile_recovery/` | `run_static_profile_recovery.py` / `.sh`、`run_static_profile_v6_0929.py`；shell 读取 PTC/Emotion 共享配置 |
| `session_domain_evidence_audit/` | `run_session_domain_evidence_audit.py`，Session × Domain 证据审计 |
| `transition_evidence_audit/` | `run_state_transition_evidence_audit.py`，状态转移证据审计 |
| `longitudinal_case_fidelity/` | `run_longitudinal_case_fidelity.py` 单次评价；`run_longitudinal_0929_batch.py` 批量评价；`apply_0929_source_audit.py` 源文本复核 |
| `psyche_state_expression/` | `run_psyche_state_expression_0929_g1.py` 状态—表达符合度评价 |
| `patienthub/` | `run_patienthub_0929.py` 单次评价；`run_patienthub_0929_full.py` 全量编排；`repair_patienthub_0929_errors.py` 格式修复；`analyze_patienthub_0929.py` 统计与汇报 |

例如：

```bash
python runshells/humanlike_validation/baseline/run_patient_baseline_evaluation.py --help
python runshells/humanlike_validation/patienthub/run_patienthub_0929.py --mode smoke --output humanlike_outputs/patienthub/smoke/patienthub_0929_smoke
```

这里的入口距仓库根目录三级：Python 使用 `Path(__file__).resolve().parents[3]`，shell 使用自身目录的 `../../..`。跨脚本调用使用仓库根目录相对路径。

Python 与 shell 入口均归入对应方法目录；跨方法共用的 Judge CLI 参数从 `runshells.humanlike_validation.ptc_emotion.run_psi_bench_eval` 导入。仿真生成脚本见 [上级目录说明](../README.md)，产物分类见 [humanlike_outputs/README.md](../../humanlike_outputs/README.md)。

R02 先生成，再审查 Doctor / baseline fidelity / memory，审查通过才准备 DeepSeek 四套评价与同 Judge ESC。配置为 `experiments/config/humanlike_validation/deepseek_no_think_v1.json`；费用、命令和用户确认边界见 [本轮审查报告](../../docs/02_实验分析与评估/类人验证/baseline_r02_20261015/R02_DEEPSEEK_CONFIG_AND_BUDGET_20261015.md)。原 local-Qwen / PatientHub 历史入口保留；后续五 baseline 的四项正式评价使用新入口。

新版独立辅助实验入口：`auxiliary_v2/run_auxiliary_v2.py`（`prepare / budget / run / report`），默认`run`仅离线预览；只有费用确认后才使用`--execute --budget-cny`。两套实验、冻结GT、turn/会谈/run等权规则与命令见[实现说明](../../humanlike_validation/auxiliary_v2/README.md)。本轮只准备0929＋R02存档，保留旧PTC/Emotion与Static结果。

当前用户选择的辅助评价入口为`auxiliary_v3/run_auxiliary_pilot.py`：固定来源分层1/5 reference与可读Common-Case prompt；默认仍是离线预览，正式运行需要新预算确认和`--execute --budget-cny`。命令与引文定位规则见[v3说明](../../humanlike_validation/auxiliary_v3/README.md)。v2全池版本原样保留，不自动执行。
