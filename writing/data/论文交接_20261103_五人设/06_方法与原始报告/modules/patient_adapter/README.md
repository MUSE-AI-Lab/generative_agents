# 独立患者 baseline 接入

五个患者和一个独立 DoctorAdapter 闭环。原仿真保持；生成入口不会被 `start.py` 加载。R01 后独立 Doctor v2 和 PTC/Longitudinal 工程契约修复见下方记录，Static/State 评分定义保持。

| baseline_id | 身份 | 每场生命周期 |
| --- | --- | --- |
| `patient_psi` | 官方 Web prompt 的 Python/中文适配，plain | 固定CCD/profile，本场history重建 |
| `roleplaydoh` | PSI-Bench重实现，输入修复版 | draft→check→critique/refine，固定principles、本场history重建 |
| `anna_base` | 官方公开部分动态base实现的显式依赖适配 | emotion/complaint/检索；下场重建动态对象，自己的真实旧场/报告/LanceDB持续 |
| `patientact` | 官方核心类移植，稀疏病例/中文适配 | topic/reaction/behavior/条件resistance/response/trust；每场trust回2.5 |
| `mindvoyager` | PatientHub重实现，hard | masked CCD/openness/metacognition/response后mediator；每场mask和计数归初始 |

源代码版本/选择性移植hash见 [compat/SOURCE_MAP.json](compat/SOURCE_MAP.json)，许可证副本保存在同目录。运行时拒绝来源或移植代码未审阅的漂移。PatientAct/MindVoyager核心方法体与源代码AST等价性有测试；宿主/config/transport改到主项目，不需要启动PatientHub/Hydra/LiteLLM/instructor。Anna的client/registry/RNG通过ContextVar在本run绑定，不修改上游全局registry，不加载缺失事件CSV。

## 环境和离线检查

2026-10-14最小修复：RoleplayDoh恢复25组112条原则，6条病例实例适配逐条记录于 `data/prompts/patient_adapter/roleplay_doh_principles_source_mapping.json`；critique遵循reference的questions，extra_questions只留trace。PatientAct恢复原行为节奏/信任规则，reaction/resistance/response不展开blocked原文。Patient-Ψ、Anna、MindVoyager核心生成保持。详细 [修复记录](../../docs/02_实验分析与评估/类人验证/baseline_first_round_20261014/BASELINE_MINIMAL_REPAIR_AND_GPT_BUNDLE_20261014.md) 与 [真实记忆审计](../../docs/02_实验分析与评估/类人验证/baseline_first_round_20261014/R01_MEMORY_AUDIT.md)；新版本不恢复旧R01。

客户端环境需要 [requirements.txt](requirements.txt)，其中LanceDB用于Anna原生检索，json-repair用于RoleplayDoh原有解析修复。建议在独立环境安装，避免升级原仿真依赖。客户端不依赖PyTorch/vLLM。既有`llm-depression`环境已具备大多数客户端依赖，LanceDB相关依赖需要补齐；实现验证时只安装到独立`/tmp`测试目录，没有改该Conda环境。

```bash
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider \
  tests/patient_adapter/test_patient_adapter_boundary.py \
  tests/patient_adapter/test_patient_adapter_routing.py \
  tests/patient_adapter/test_patient_adapter_native_flow.py \
  tests/patient_adapter/test_baseline_multi_session_driver.py \
  tests/humanlike_validation/test_baseline_evaluation_inputs.py \
  tests/patient_adapter/test_patient_adapter_lance_memory.py

python runshells/simulation/run_patient_baseline_study.py \
  --baseline all --mode scripted --experiment-id baseline_plumbing_demo \
  --max-meetings 12
```

`scripted`执行实际患者机制、医生控制与持久化，但模型输出和Anna向量替代均为fixture。不能当正式baseline数据或临床评分；准备输入时必须显式`--allow-test-data`。默认不会自动开始真实API实验或启动GPU服务。

## 真实闭环

先准备同一医生配置的Qwen chat与BGE embedding服务、有效DeepSeek账户，以及Anna的LanceDB依赖。GPU服务由用户/服务层管理，生成CLI不启动或停止进程。真实患者生成按固定purpose表选择本地/API客户端；显式JSON schema是原tools/response models的transport适配，不删患者步骤、不静默换底座。配额/认证等永久错误立即停止，瞬时错误和结构校验继续按冻结retry处理。

```bash
python runshells/simulation/run_patient_baseline_study.py \
  --baseline all --mode live --experiment-id five_baselines_0929_observable \
  --repeats 5 --max-meetings 12
```

默认病例为已审阅LRN T0投影。[配置目录](../../experiments/config/patient_adapter/)保存共同病例三视图、source witnesses和五个患者配置。每个repeat的seed为`--seed + repeat - 1`，API没有假设支持可重复seed。主医生预算保持60loop，最多12次真实meeting；实际CBT stage由医生审计决定，stay不强行跳提纲。论文原模型/环境/长期记忆没有被声称完全复现。

### 按 JSON 切换人设（离线准备）

周远航1024起点病例为 `experiments/config/patient_adapter/common_case_zyh_1024_v1.json`；对应 `.spec.json` 包含实际1024 G1 T0来源的路径、SHA-256、JSON pointer及原值，和患者、公共接诊、评价三视图的明确投影。新病例使用schema v2，纵向/Static/PatientHub事实表统一在bundle中，并校验来源及catalog hash。原林若宁schema v1文件与患者/投影身份保持不变；历史投影参数单独固定在 `legacy_lrn_projection_v1.json`，源码校验其hash。

```bash
python -m modules.patient_adapter.case_builder \
  --spec experiments/config/patient_adapter/common_case_zyh_1024_v1.spec.json \
  --output experiments/config/patient_adapter/common_case_zyh_1024_v1.json --check
```

未来人设复制并修改spec JSON，换`case_id`、`catalog_version`、来源witness、患者/接诊与事实条目，再指定新output并省略`--check`生成；已有文件拒绝覆盖。builder不调用模型、不读后期会谈，也不推断未知职业或家庭成员。生成时用 `--case <新bundle>` 显式选择。`patient.projection_config`集中定义Anna职业/婚姻投影、PatientAct人口信息/信念主题控制和逐字段检索标签，避免沿用其他病例的校园设定。披露层级、原生机制和不同方法的记忆生命周期保持原实现；这些投影控制不宣称临床GT。病例之外仍需在study配置选择相同人设存档和评价范围。

端口不同用`--doctor-config /path/to/independent.json`；同步其think/embedding的load_balancing ports。Anna单独的embedding endpoint在`anna_base.json`或`--patient-config`中显式覆盖，不能只改医生embedding端口却漏改患者。`--patient-config`用于单个baseline，`--baseline all`按各自配置顺序启动独立子进程。不会继承当前`data/config.json`来改运行参数。

`patient-live-smoke`使用患者真实本地/API混合链，医生是scripted/lexical；输出明确不是正式共同医生实验，不能代替live闭环。少于12次预算的pilot同样标为非正式条件。

默认配置现在使用 `native_lifecycle_hybrid_cost_v1`，保留原 Session 生命周期，启用固定 `hybrid_cost_v1` 模型路由：

| 方法 | DeepSeek purpose | 其他已登记 LLM 步骤 |
| --- | --- | --- |
| Patient-Ψ | `patientpsi.response` | 无 |
| RoleplayDoh | `roleplaydoh.refine` | 本地 Qwen |
| AnnaAgent-base | `anna.generate_complaint_chain`、`anna.response` | 本地 Qwen |
| PatientAct | `patientact.Response` | 本地 Qwen |
| MindVoyager | `mindvoyager.response` | 本地 Qwen |

API 保持 DeepSeek/temperature=0.5/thinking enabled/high；本地默认 Qwen3-8B、18000、temperature=0.5、`enable_thinking=false`。Anna embedding 仍为本地 BGE。未知用途、扩大 API allowlist 或让本地失败升级 API 均不允许。每次请求保存 route/endpoint/model/参数/用途及配置 hash；旧全 API 配置不能直接恢复到新路由。

如需使用临时本地服务，只覆盖 `llm.routes.local.base_url`；修改的是独立患者配置副本，不修改 `data/config.json`。DoctorAdapter 的既有路由保持不变。RoleplayDoh 的原 draft fallback 保留且标记 `method_fallback`；使用该 fallback 的 run 不算满足正式混合路由条件。

最新路由与测试状态见 [审查及修正报告](../../docs/01_系统设计与实现/cbt_refactor/PATIENT_ADAPTER_LLM_ROUTING_COST_AUDIT_20261013.md)。首次实现记录见 [实施报告](../../docs/01_系统设计与实现/cbt_refactor/PATIENT_ADAPTER_MULTI_SESSION_BASELINE_IMPLEMENTATION_REPORT_20261013.md)。

## 数据和恢复

```text
humanlike_outputs/doctor_adapter/<experiment>/
  experiment_manifest.json
  cases/<case>/common_case.json
  runs/<baseline>/<case>/repeat_01/<run>/
    run_manifest.json                         # 原医生，保持其格式
    baseline_run_manifest.json                # 患者/variant/repeat/来源/质量
    patient_projection.json
    sessions/meeting_001/
      transcript.json                         # 原医生已接受话语
      standardized_transcript.json            # 公共评分源，与原话逐条核对
      patient_state_start.json
      patient_state_end.json
      patient_session_result.json
    traces/patient_trace.jsonl
    traces/patient_readable_history.jsonl
    patient_memory/anna/                      # Anna自己的run库
    checkpoints/latest.json                   # 原医生状态
    baseline_checkpoint.json                  # 两端已提交meeting和患者边界状态
  api_cost/<run>/patient_calls.jsonl           # 实际wire选项/response model/usage
```

完整transcript保存不等于患者获得所有旧场记忆。患者只收到医生实际话语和公开calendar；场末只收到公共transcript和结束原因，不接医生prompt/CBT stage/summary/progress。医生只接PublicIntake与实际患者话语；私有chain/trust/mask/GT均分开。

恢复只支持两端都提交的会谈边界：单baseline/单repeat、原run ID加`--resume`、配置/病例/代码hash相同。患者/医生meeting、history和commit不一致时拒绝恢复，不能重播随机链重造中场状态。失败保存`aborted_transcript.json`、trace和interrupted标识，不推进/补完整会谈。

医生与患者的实际请求统一写入 `<experiment>/api_cost/<run>/calls.jsonl`，记录 actor、purpose、函数、case/baseline/repeat/meeting、模型、endpoint、参数、原始 usage、缓存命中/未命中、输出/推理 tokens、价格和费用。收到 API 响应后立即计价，之后解析失败/重试仍保留该次费用。`patient_calls.jsonl` 是含提示与输出的患者 trace，以 `cost_event_id` 引用费用记录，不能重复加入费用合计。

`attempts_started.jsonl`/`validation.jsonl` 按 event ID 补充请求和解析状态；未收到 usage 的失败或中断费用显式未知。本地 LLM API 费用记 0，不估 CPU/GPU/embedding 成本。`summary.json` 汇总当前 run，两端共用一份；`api_cost/experiment_summary.json` 汇总所有 baseline/repeat/run。CLI 正常、失败和每次会谈提交时均刷新汇总。financial journal 不记录患者原文/私有状态/密钥；完整内容保留在原有隔离 trace 中。医生 CBT stage 只在医生费用事件中记录，患者不新增读取该信息的能力。

## 四套既有评价

本轮真实实验要求的四项可显式选择：

```bash
python runshells/humanlike_validation/baseline/run_patient_baseline_evaluation.py evaluate \
  --inputs <experiment>/evaluation_inputs/baseline_v1 \
  --output <experiment>/evaluation/judge_v1 \
  --evaluators static ptc longitudinal state --workers 4 \
  --ptc-reference-rows <experiment>/historical_reference/esc_reference_rows.jsonl
```

`state` 在 `baseline_inputs/state_expression.py` 中适配 accepted message 到实际最终 response 请求，
复用原 `psyche_state_expression.py` 的命题化、四类判定、引文复核和聚合。
只评价原生当前心理前态：Anna 的当前情绪/主诉 reminder（排除旧疗程检索内容）、PatientAct 的当前 reaction。
Patient-Ψ/RoleplayDoh 的固定 T0 画像及 MindVoyager 的 mask/可见 T0 CCD 保留来源和话语覆盖，动态状态评分为 NA，
不改造成固定画像表达代理指标、不用医生 tracker 或 post-state 补源。PatientHub 仍是可选原协议，未被这项替代。
`--workers` 只并行独立样本或独立 run；纵向 prior 在各 run 内保持严格串行。

生成入口支持 `--parallel 5 --repeats 1`，每个 baseline/repeat 为独立进程，共享登记加锁，
每场原生初始化到边界提交的墙钟耗时写入 `run_timing.json`，独立进程日志和总耗时写入实验 `logs/` 与 `process_outcomes/`。
一次性分卡启动、首轮跟随评价和历史正式结果冻结分别见
`runshells/simulation/run_baseline_first_round.py`、
`runshells/humanlike_validation/baseline/follow_baseline_first_round.py`、
`runshells/humanlike_validation/baseline/prepare_baseline_historical_reference.py`。
这些入口不自动启动后续 repeats；GPU 监督进程在 release marker 或失败后仅回收自有进程组。

```bash
python runshells/humanlike_validation/baseline/run_patient_baseline_evaluation.py prepare \
  --experiment humanlike_outputs/doctor_adapter/five_baselines_0929_observable

python runshells/humanlike_validation/baseline/run_patient_baseline_evaluation.py evaluate \
  --inputs humanlike_outputs/doctor_adapter/five_baselines_0929_observable/evaluation_inputs/baseline_v1 \
  --output humanlike_outputs/doctor_adapter/five_baselines_0929_observable/evaluation/judge_v1 \
  --base-url http://127.0.0.1:18000/v1 --model qwen3-8b-vllm
```

`prepare`不调用Judge；产物为PatientHub完整本场样本、Static v6两字段四选一、PTC全场与eligible前8患者turn、纵向有序patient turns/catalog。评分使用原函数/prompt/引用检查，外层汇总支持真实baseline名称，不伪装G1/G4/G7，不造小镇checkpoint。

PTC history=6/Emotion history=4指之前message数。少于8个患者turn的场对first8比较不eligible，不补话语。要复用ESC分布统计，提供冻结已标注`--ptc-reference-rows`；可提供`--ptc-external-baseline name=path.jsonl`复用原外部对齐设计，外部session IDs必须对应。五个新baseline始终放generated conditions。`evaluate --resume`校验输入/Judge/协议hash。

PatientHub七主类人指标与两教学辅助分开；Static披露与恢复分开；PTC是表达分布；长期复用原事实/NLI逻辑，prior只取同run较早患者命题。咨询专用数据的cbt↔resident指标为NA，四套分母不合并，不产生未经验证的总分。

## 本地Qwen多副本（R02）

五方法配置 `llm.routes.local.load_balancing` 复用仿真 `modules/model/endpoint_pool.py`，当前启用 `[18000,18002,18004,18006]`，主机和 `/v1` 路径取自local的base_url。每次实际请求/有界重试轮到下一个端点；SDK按端点缓存，患者trace与费用ledger记录实际base_url。Doctor原think路由也已启用同样端口，同run同模型/端点序列共用进程内counter；不同run不共享全局调度。

四个服务须为相同Qwen权重和参数的副本。可将 `enabled` 设为false恢复单base_url；新增pool严格限制为合法不重复整数端口，只允许local，不改变DeepSeek API allowlist或thinking参数。旧R01冻结配置不改写，不用新pool强行resume旧run。

R02 wrapper配置并行五个独立run（原为3），方法原生链/对话轮次/记忆仍串行，不能把单run延迟除以副本数。独立baseline显式读取自己的JSON配置，不自动继承data/config.json。`python runshells/simulation/run_baseline_r02.py`只预览；确认后才加 `--execute`，脚本不会自动部署服务。
