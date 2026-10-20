# 仿真与配套评估脚本

从仓库根目录运行。根层放当前实验入口和已有状态/回放 shell，配套工具进入功能子目录。

| 位置 | 入口与用途 |
| --- | --- |
| `run_one_experiment.py`、`run_batch_experiment.py` | 单次/批量小镇实验及后处理 |
| `common/` | `cbt_experiment_config.py`、`kabuda_variant_runtime.py`、`artifact_digest.py` 共享模块 |
| `scales/` | 量表评估及 worker，见下表 |
| `recovery/` | `prepare_sparse_checkpoint_resume.py`、`detect_forced_llm_rollback.py`、`refresh_resume_model_routing.py` |
| `followup/` | `run_post_sim_followup.py`、`watch_followup_then_repeat_eval.py` |

量表入口：

| `scales/` 中的文件 | 用途 |
| --- | --- |
| `run_scale_worker.py`、`run_score_worker.py`、`run_staged_eval_worker.py` | 独立答题、评分和阶段量表 worker |
| `run_t0_repeat_eval.py` | T0 画像重复量表 |
| `run_archived_repeat_scale_eval.py`、`run_immediate_repeat_scale_eval.py` | 存档/即时重复量表 |
| `run_extra_scale_eval.py`、`run_extra_scale_compare.py` | 治疗后补评与量表对比 |
| `run_frozen_scale_context_ablation.py`、`run_frozen_scale_context_ablation_worker.py` | 冻结 checkpoint 上下文消融与 worker |
| `recover_frozen_scale_context_ablation_phq9.py`、`recover_staged_eval_scores.py` | 已有量表评分恢复 |
| `validate_scale_score_results.py`、`scale_protocol.py` | 结果校验与共享量表协议 |

例如：

```bash
python runshells/simulation/run_batch_experiment.py --condition Counsel-KBD2-G1-MILD --dry-run
python runshells/simulation/scales/run_archived_repeat_scale_eval.py --help
python runshells/simulation/recovery/prepare_sparse_checkpoint_resume.py --help
```

跨目录导入使用完整包名，如 `runshells.simulation.common.cbt_experiment_config`。独立 CLI 在直接执行时添加仓库根目录，因此也支持从其他工作目录以绝对路径调用。两个当前批量 shell 入口留在上级目录，见 [运行脚本索引](../README.md)。
