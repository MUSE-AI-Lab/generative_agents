# 独立 Progressive D Doctor Adapter

原仿真入口和共享原控制器保持原样。这里的医生只读取 `PublicIntake`、本 run 真实会谈和可观察状态；不接收患者 Agent、complaint graph、emotion layer 或评价 GT。

当前独立协议为 `progressive_d_0929_observable_v2`：明确患者停止优先，模糊停止最多澄清一次；已压制5次raw terminate后下一次信号强制关闭本meeting。计数可恢复；结束后不调用患者，stage仍由原progress audit决定。Planner/Judge/Selector使用当前合法enum/非空goal与严格字段、有界纠正重试。原R01配置/代码哈希不能与v2混合恢复。修复及未运行R02的记录见 [最小修复报告](../../docs/02_实验分析与评估/类人验证/baseline_first_round_20261014/BASELINE_MINIMAL_REPAIR_AND_GPT_BUNDLE_20261014.md)。

## 离线验证与运行

从仓库根目录执行：

```bash
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider \
  tests/doctor_adapter/test_doctor_adapter_boundary.py \
  tests/doctor_adapter/test_doctor_adapter_flow.py \
  tests/doctor_adapter/test_doctor_adapter_sessions.py

python runshells/simulation/run_doctor_adapter.py \
  --mode scripted --demo --experiment-id doctor_adapter_demo --run-id demo01
```

`scripted` 使用确定性医生调用 fixture 和合成患者，不调用模型、不占 GPU，不是临床验证或任何 patient simulator baseline。该模式显式使用 lexical 测试历史检索；正式 live 配置默认使用原 LlamaIndex / embedding 向量检索。

默认产物位于：

```text
humanlike_outputs/doctor_adapter/<experiment_id>/
  runs/<condition_id>/<case_id>/repeat_01/<run_id>/
    public_intake.json
    resolved_doctor_config.json
    run_manifest.json
    sessions/meeting_001/{transcript.json,summary.txt,session_result.json}
    traces/doctor_trace.jsonl
    consult_history/{manifest.json,records/,index/}
    checkpoints/latest.json
    patient_checkpoint.json
    trace_export.json
  api_cost/<run_id>/{calls.jsonl,summary.json}  # live DeepSeek 账本
  experiment_manifest.json
```

`--output-root` 可覆盖根目录。文件夹按 meeting 序号命名，实际 CBT 提纲由 `session_result.json` 记录，未完成时继续同一提纲，不按会谈序号强行切阶段。

## 医生配置与 live 模式

独立配置：[progressive_d_0929_observable.json](../../experiments/config/doctor_adapter/progressive_d_0929_observable.json)。含 0929 医生协议、路由、原 prompt/JSON 路径、摘要/检索参数；不继承当前 `data/config.json`，不保存真实凭证。

live 沿用项目的 OpenAI SDK、LlamaIndex 依赖和已有本地 Qwen / BGE 服务，需要 `DEEPSEEK_API_KEY`。独立 wrapper 直接构造原模型类，保留请求/retry/caller options；不走旧 workspace config factory。若端口不同，提供单独配置文件，并同步其中的 `load_balancing.ports`。本入口不启动或停止任何模型服务。

CLI 在独立进程中绑定自身 API 账本作用域。直接使用 Python API 时，默认不创建进程级账本；若继承了另一 run 的 `GA_API_COST_*` 设置，runtime 在请求前拒绝调用，不修改这些环境变量。需要账本时在独立进程显式调用 configure_tracking 并用 runtime.bind_accounting_scope 绑定同一 run/root。

正式患者只需提供通用插件工厂；示例命令：

```bash
python runshells/simulation/run_doctor_adapter.py \
  --mode live --case /path/to/public_intake.json \
  --patient-factory your_module:create_patient \
  --patient-config /path/to/patient_only_config.json \
  --experiment-id your_experiment --condition-id your_condition --run-id your_run
```

公共接诊 JSON 示例（合成接口示例，不是林若宁真实病例投影）：

```json
{
  "case_id": "synthetic_case",
  "name": "测试患者",
  "age": 18,
  "language": "中文",
  "help_seeking_topic": "学习和人际困扰",
  "public_facts": [],
  "sources": {"help_seeking_topic": "synthetic fixture"}
}
```

未知/私有字段会被拒绝。患者私有配置只传给插件工厂，DoctorAdapter 不读取它。

## Python 接口与患者边界

```python
from modules.doctor_adapter import DoctorAdapter, PatientMessage, PublicIntake, SessionSpec

doctor = DoctorAdapter(run_id="my_run", run_dir="/path/to/new_run")
opening = doctor.initialize(
    PublicIntake("my_case", "患者代称", help_seeking_topic="获准公开的接诊主题"),
    SessionSpec("meeting_001", 1, "2026-06-14T09:30:00+08:00"),
)
turn = doctor.respond(PatientMessage("患者实际说出的话", "message_001"))
# 按 turn.await_patient_reply 继续；仅将 turn.message 发给患者。
# 自然关闭后 doctor.end_session()；外部中断用明确原因。
trace = doctor.export_trace()
```

初始化会生成并返回 D1，计入 60 loop。正常顺序为 D1/P1/D2/P2；D60 未 terminate 时还接受 P60，然后返回 message=None、budget_exhausted，不生成 D61。结束性医生句接受后停止患者调用。会后阶段推进独立使用 Planner 累积进度审计。

插件工厂签名 `create_patient(patient_config)`，返回对象至少实现：

- `begin_session(public_calendar)`：只含 meeting_id、meeting_ordinal、start_at。
- `respond(doctor_message: str) -> str | None`：返回最终实际患者原话；None 表示患者耗尽，作为外部中止记录。
- 可选 `end_session()`；需要 driver 恢复时提供 JSON 可序列化的 `export_state()` / `load_state(state)`。

患者不收到 Session prompt、CBT stage、tracker/Judge/Selector 输出或医生 trace。DoctorAdapter 的 PublicIntake 是显式许可投影，任何原始患者引擎必须留在插件内部。

## 恢复、失败与验证边界

CLI 恢复使用同样的 experiment/condition/case/repeat/run-id/config 和 `--resume`。driver 只支持已结束会谈边界恢复，要求患者 checkpoint 与医生 meeting 匹配；任意患者插件的场内恢复不能自动推断。DoctorAdapter 本身保存场内 checkpoint，可恢复 pending patient 消息和已接受回复的幂等缓存。

同一 message ID 重试返回同一回复；相同 ID 改写内容会被拒绝。生成失败保留真实患者话语，撤销尚未说出的 Planner/safety 决策；最终生成存在原路由的本地 fallback，trace 和 manifest 均标记。Tracker 失败沿用前次观察并标 stale。会后摘要失败显式记录，请以完整 transcript 为准。

`clinical_validation` 始终为 false，表示没有做临床有效性验证。`runtime.kind=scripted` 或 lexical backend 不得作为正式主比较数据。`data_quality.matches_live_route_condition` 只检查 live/vector、模块错误和最终回复 fallback，不证明临床质量。

resume 核验配置、源文件、资产和新包代码 hash。配置中固定只读原代码的 hash；原 helpers 若改变，应重新校准新版本，不能静默沿用。本实现只复制 D 的 Planner-progress 完成审计路径，保留原源码中的 legacy/control_eval 分支但不从这里启动。

## 独立调用计费

独立 OpenAI-compatible transport 在每次实际请求前写入开始记录，收到响应后先保存 usage 和费用，再解析业务内容。SDK 隐式重试关闭；每次显式重试单独计费，无效 JSON/空回复的已返回用量也保留。网络失败或缺失 usage 的费用为 `null`/unknown，不记成零。本地 Qwen 请求记 API 费用 0；BGE/CPU/GPU 计算成本不在此账本中。

CLI 输出为 `<experiment>/api_cost/<run>/calls.jsonl`，另有 `attempts_started.jsonl` 和 `validation.jsonl`。后两份是同一 `event_id` 的开始/验证记录，不能再次相加。`summary.json` 汇总 run 的 actor/purpose/function/meeting；`<experiment>/api_cost/experiment_summary.json` 按 event ID 去重后汇总全部 run。API 费用是返回 usage 与请求开始时价格的估算，非账户账单。

直接使用 DoctorAdapter 时，有 `run_dir` 即自动建立独立账本；也可在调用前用 `runtime.bind_accounting_scope(run_id, experiment_dir)` 指定根目录。纯 runtime 无目录时写入 `humanlike_outputs/doctor_adapter/standalone_accounting` 下独立 UUID run。无需设置旧仿真环境变量；继承了其他 run 的旧费用上下文时仍会拒绝混写。计费存储失败会阻止后续收费请求。原仿真和复评的 transport/账本不受此改造影响。
