# 正式5×5：PatientHub / PTC / direct-Valence

入口针对已完成的`baseline_r02_formal5_20261018`，不生成患者对话、不部署GPU。2026-10-19用户已授权这三种评价及0929比较，不扩大到Static/State/Common-Case或新真人参考抽样。

评分复用`patienthub_deepseek.py`与`auxiliary_v3/runner.py`原实现，不改rubric、label、窗口、阈值、validator或两次尝试上限。PatientHub用完整会谈＋冻结profile；PTC为P/T/C/F，Emotion按最新方法采用positive/negative/neutral直接Valence。≥8患者turn准入，标全部eligible turn；复用原1/5 Eeyore/HOPE与0929 G1/G4/G7标签，不混旧九情绪结果。

本轮：300场/4187患者turn；264场/3988turn准入，共7976个PTC/Valence任务；PatientHub900类别请求/2700aspect。DeepSeek no-think显式发送thinking.disabled，检查实际model和私有reasoning；两runner各4并发、全局8。PatientHub与PTC/Valence各封顶¥25，合计¥50，含未知和在途预留。

产物`humanlike_outputs/formal_baseline/formal5_20261019/`：

- `patienthub/`：盲化输入、原rubric、实际请求/响应、采用attempt及NA/error。
- `ptc_valence/`：盲化逐turn任务、原始传输、合法enum校验、答案及费用账本。private不发送给Judge。
- `private/`：真实身份和source hash；历史排名不进入新请求。
- `pipeline_status.json`：实时进度；`EVALUATION_TASKS_COMPLETE.json`代表所有任务终态（可含NA/error），`REPORTS_COMPLETE.json`代表完整报告及校验通过。
- `protocol_and_memory_audit.json`：25run逐条证据，保留真实module error和排版差异。
- `source_semantic_review.json`：源文定点复核，不是独立专家校准、不改分。

从仓库根执行，API key仅从环境/`.env`读取：

```bash
PY=/data/zyli/conda/envs/llm-depression/bin/python
export PYTHONPATH=/tmp/baseline_vllm_overlay_20261014:/tmp/baseline_r02_client_extra_20261015:/tmp/patient_adapter_deps_20261013:/tmp/baseline_client_recovery_extra_20261014
"$PY" -m humanlike_validation.formal_baseline.run prepare  # 已准备；重复拒绝覆盖
"$PY" -m humanlike_validation.formal_baseline.run budget   # 实际prompt与历史token校准
"$PY" -m humanlike_validation.formal_baseline.run audit    # 无API
"$PY" -m humanlike_validation.formal_baseline.run run      # 只预览
"$PY" -m humanlike_validation.formal_baseline.run run --execute
"$PY" -m humanlike_validation.formal_baseline.run report   # 只读重建，无API
```

不覆盖0929/旧R02，不重抽终态任务。保留会谈/run等权及自然对数JS，run为统计单位；bootstrap只反映五种子差异。PatientAct中途传输v4和MindVoyager R05公共Doctor tracker错误公开报告；主分析保留25run，后者另附n=4敏感性。

结果在`docs/02_实验分析与评估/类人验证/baseline_formal_5repeats_20261018/`的`BASELINE_RUNTIME_REPORT.md`与`HUMANLIKENESS_COMPARISON_REPORT.md`；CSV/JSON/8张canonical图在`analysis_20261019/`，不生成by_repeat或类人总排名。
