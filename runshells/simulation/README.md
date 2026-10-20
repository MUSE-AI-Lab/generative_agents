# 仿真与配套评估脚本

从仓库根目录运行。根层放当前实验入口和已有状态/回放 shell，配套工具进入功能子目录。

| 位置 | 入口与用途 |
| --- | --- |
| `run_one_experiment.py`、`run_batch_experiment.py` | 单次/批量小镇实验及后处理 |
| `run_patient_baseline_study.py`、`run_doctor_adapter.py` | 独立患者 baseline 与医生适配器 |
| `run_baseline_first_round.py`、`monitor_baseline_first_round.py`、`resume_baseline_first_round.py` | R01 五方法实验、资源监控和精确恢复 |
| `run_baseline_r02.py`、`run_baseline_r02_services.py` | R02 预览/生成与自有服务托管；继续遵守各入口原有执行边界 |
| `recover_baseline_r02_services.py`、`resume_baseline_r02.py` | 仅恢复已有 R02；核对冻结 identity、保留已完成会谈，按真实 trace/回执恢复活动会谈；不启动评价 |
| `baseline_recovery_transport.py` | R02恢复专用客户端：JSON流式接收/usage、空API JSON格式纠正、显式RoleplayDoh本地8192输出预算、截断拒绝及wire审计；原方法/schema/retry保持 |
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

RoleplayDoh check的有界后端验证用`probe_roleplay_check_backend.py`（默认preview，显式`--execute`最多6次／¥1，不是类人Judge）。`roleplay_check_backend.py`提供独立版本的DeepSeek no-think check、原schema验证与实际API计费。用户授权的R02接续显式传`recover_baseline_r02_services.py --check-backend-policy experiments/config/patient_adapter/roleplaydoh_deepseek_check_v1.json`；fresh单法通过`run_patient_baseline_study.py --roleplay-check-backend-policy`选择，同样不影响Doctor/draft/refine。实际激活prefix见run内`effective_check_backend_policy.json`，本轮混合后端只能作为pilot披露。
