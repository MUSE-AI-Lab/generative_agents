# 类人验证运行入口

按评价方法分类；命令从仓库根目录执行。分析实现仍位于根层 `humanlike_validation/`。

| 子目录 | 入口与用途 |
| --- | --- |
| `ptc_emotion/` | `run_psi_bench_eval.py` / `.sh`、`compare_psi_ptc_emotion.py`、`compare_psi_ptc_emotion_0929.py`；shell 同时提供共享 Judge 配置 |
| `static_profile_recovery/` | `run_static_profile_recovery.py` / `.sh`、`run_static_profile_v6_0929.py`；shell 读取 PTC/Emotion 共享配置 |
| `session_domain_evidence_audit/` | `run_session_domain_evidence_audit.py`，Session × Domain 证据审计 |
| `transition_evidence_audit/` | `run_state_transition_evidence_audit.py`，状态转移证据审计 |
| `longitudinal_case_fidelity/` | `run_longitudinal_case_fidelity.py` 单次评价；`run_longitudinal_0929_batch.py` 批量评价；`apply_0929_source_audit.py` 源文本复核 |
| `psyche_state_expression/` | `run_psyche_state_expression_0929_g1.py` 状态—表达符合度评价 |

例如：

```bash
python runshells/humanlike_validation/longitudinal_case_fidelity/run_longitudinal_case_fidelity.py --help
bash runshells/humanlike_validation/ptc_emotion/run_psi_bench_eval.sh <存档目录>
```

这里的入口距仓库根目录三级：Python 使用 `Path(__file__).resolve().parents[3]`，shell 使用自身目录的 `../../..`。跨脚本调用使用仓库根目录相对路径。

Python 与 shell 入口均归入对应方法目录；跨方法共用的 Judge CLI 参数从 `runshells.humanlike_validation.ptc_emotion.run_psi_bench_eval` 导入。仿真生成脚本见 [上级目录说明](../README.md)，产物分类见 [humanlike_outputs/README.md](../../humanlike_outputs/README.md)。
