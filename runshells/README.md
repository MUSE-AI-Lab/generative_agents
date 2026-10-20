# 运行脚本目录

| 位置 | 用途 |
| --- | --- |
| 根层 `run_batch_then_repeat_eval.sh`、`run_resume_batch_then_repeat_eval.sh` | 当前批量实验与恢复入口 |
| `services/vllm/`、`services/ollama/`、`services/network/` | 模型服务、下载、安装、连通性检查和代理 |
| `simulation/` | 单次/批量实验编排、独立 baseline、状态查看与回放，见 [分类索引](simulation/README.md) |
| `simulation/common/` | CBT 实验配置、人设变体、产物摘要等共享模块 |
| `simulation/scales/` | 量表答题/评分 worker、重复评估、补评、恢复、校验与上下文消融 |
| `simulation/recovery/` | 稀疏 checkpoint 恢复、forced LLM 回退检测与模型路由刷新 |
| `simulation/followup/` | 仿真后无干预回访、等待回访结束并接续复评 |
| `humanlike_validation/<方法>/` | 仿真后类人验证的 shell 配置与独立离线入口，见 [分类索引](humanlike_validation/README.md) |
| `maintenance/` | 项目/结果同步、费用回填与 judge 主诉图回填 |
| `legacy/`、`legacy/rendering/` | 历史 G1/G2 入口、指定批次补跑/监控和日期固定的绘图脚本 |

常用命令从仓库根目录执行，例如 `python runshells/simulation/run_one_experiment.py --help`、`bash runshells/services/vllm/vllm_services.sh start`、`bash runshells/simulation/sim_status.sh <名称>`、`bash runshells/humanlike_validation/ptc_emotion/run_psi_bench_eval.sh <存档目录>`。根层只保留本说明和两个当前批量 shell 入口，Python 文件按用途进入子目录。跨目录模块使用 `runshells.<分类>.<模块>` 完整导入，子进程使用仓库根目录相对路径；入口按自身深度定位根目录，二级目录使用 `parents[2]` / `../..`，三级目录使用 `parents[3]` / `../../..`。

量表 worker 的现行位置为 `simulation/scales/`。配置文件仅同步 `staged_eval.worker_script` 路径；实验参数保持原值。旧 checkpoint 中的原始 worker 路径由 `StagedEvalManager` 在执行时映射到新位置，不改写历史 checkpoint。日期固定的绘图脚本保留原有默认输出和图表选择，本次整理没有重新生成图表。Qwen 探针的离线测试统一位于 `tests/tooling/test_qwen_quick_probe.py`。

PatientHub-style 0929 完整 CBT 会谈评价入口：`python runshells/humanlike_validation/patienthub/run_patienthub_0929.py --mode smoke --output humanlike_outputs/patienthub/smoke/patienthub_0929_smoke`；九项冻结中文规则、API/本地权重运行和续跑说明见 [PatientHub 运行与复现说明](../docs/02_实验分析与评估/类人验证/patienthub/PATIENTHUB_README.md)。

PatientHub 全量多 GPU 入口：`run_patienthub_0929_full.py`；统一来源审计、outer-run 统计、六张正式图及汇报报告：`analyze_patienthub_0929.py`（均位于 `humanlike_validation/patienthub/` 子目录）。

独立患者 baseline：`simulation/run_patient_baseline_study.py`（`--parallel` 默认 1），首轮服务与五方法 R01 编排为 `simulation/run_baseline_first_round.py`，资源采样为 `simulation/monitor_baseline_first_round.py`。首轮脚本固定使用本机 Qwen GPU 2/3、BGE GPU 4 和已验证的临时依赖 overlay；它是本轮复现入口，重跑前需核对空闲端口、显存及输出 experiment-id。

四套评价准备/运行：`humanlike_validation/baseline/run_patient_baseline_evaluation.py`；生成后接续并释放自有服务：`humanlike_validation/baseline/follow_baseline_first_round.py`；冻结历史正式结果和只汇总既有状态判断：`humanlike_validation/baseline/prepare_baseline_historical_reference.py`；报告：`humanlike_validation/baseline/report_baseline_first_round.py`。全部从仓库根目录运行；`--hold-for-evaluation` 必须配合 follower 或最终 `release_services` 标记，清理仅针对脚本自己创建的进程组。

本轮宿主重启的精确接续使用 `simulation/resume_baseline_first_round.py`，由 `simulation/recover_baseline_first_round_services.py` 部署 easysteer 同款服务并编排；它校验冻结哈希和 accepted 前缀，只恢复原 R01 末场，不是通用重跑或追加 repeats 入口。`humanlike_validation/baseline/finish_baseline_first_round_evaluation.py` 负责独立评价并释放自有 Qwen；`--state-only` 仅生成 `state_v3`、保留另外三项 `judge_v2` 结果。复评是数据适配修正，不能计作患者生成 repeat。

后续 R02 使用独立 DeepSeek no-think Judge：`humanlike_validation/deepseek_judge/manage_deepseek_judge.py`，先准备、后显式 `run --execute`。`simulation/run_baseline_r02.py` 默认只打印生成命令，用户确认后才加 `--execute`。旧 `gpt_judge/` 包保留为 R01 档案，不再正式评价 R01。配置、预算与完整顺序见 [R02 配置与预算审查](../docs/02_实验分析与评估/类人验证/baseline_r02_20261015/R02_DEEPSEEK_CONFIG_AND_BUDGET_20261015.md)。

R02自有服务托管：`simulation/run_baseline_r02_services.py --execute`，按实时空闲GPU最多部署两个Qwen与一个BGE，冻结实际端点并进行函数级轮调预检；仅运行五个R02，完成/失败自动释放自有资源。成功标志 `GENERATION_COMPLETE_AND_RELEASED.json`，生成后等用户通知再评价。
