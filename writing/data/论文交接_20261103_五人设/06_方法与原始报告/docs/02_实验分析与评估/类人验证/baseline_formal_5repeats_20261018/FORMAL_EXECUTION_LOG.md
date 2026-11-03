# 正式5 repeats执行记录

2026-10-18用户授权启动5 baselines×5 repeats，使用三个Qwen；确认开跑后结束对话，生成结束后等待用户通知再开展评价。

北京时间 **13:30:40** 启动独立后台托管器 **PID2291165**。配置为`experiments/config/humanlike_validation/baseline_formal5_generation_20261018.json`；25独立run、repeat01–05、seed42–46、最多12场/run，总生成并发5。

本次仅将部署上限扩为`qwen_replicas=3`（旧配置缺省2）；实际Qwen GPU **0/3/6**，端口 **18000/18002/18004**，BGE GPU **7**、端口18001。Doctor/患者函数级轮询池只含本次端点。Roleplay check保持默认已验证no-think policy，其他方法/模型采样不变。针对性离线回归通过；DeepSeek生成预检13:30:41返回200，固定非敏感请求，非Judge。

**13:31:31已通过本地服务/函数轮调/BGE预检并进入generation_running**，首批五法repeat01已启动，实际本地native调用与API生成正在写回执。后续不主动修改参与生成的实现/设置；后台独立继续。

启动命令（已经执行，勿重复启动）：

```bash
PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=/tmp/baseline_r02_client_extra_20261015:/tmp/patient_adapter_deps_20261013:/tmp/baseline_client_recovery_extra_20261014 \
  /data/zyli/conda/envs/llm-depression/bin/python -u \
  runshells/simulation/run_baseline_r02_services.py \
  --config experiments/config/humanlike_validation/baseline_formal5_generation_20261018.json \
  --execute
```

产物目录：`humanlike_outputs/doctor_adapter/baseline_r02_formal5_20261018/`。

| 文件 | 读取方法 |
|---|---|
| `pipeline_status.json` | 当前部署/生成/清理阶段及owner PID |
| `generation_progress.json` | 生成后约每5秒更新，active_runs/completed/pending/expected_jobs=25 |
| `experiment_manifest.json` | 各run的状态及路径；场次细节在对应sessions目录 |
| `generation_supervisor.log` | 托管日志；service_logs为部署日志，logs为逐run日志 |
| **`GENERATION_COMPLETE_AND_RELEASED.json`** | **成功交接标志：25run全部通过完成检查，status=completed且cleanup_verified=true，自有GPU已释放** |
| `GENERATION_FAILED_AND_RELEASED.json` | 异常中止但清理通过，不是成功 |
| `RESOURCE_RELEASE_FAILED.json` | 清理未验证，需要查看cleanup_result.json |

GPU空闲不能单独作为成功依据。正常/失败均清理自有服务，不停止他人任务。完成后不自动调用Judge、ESC重标或辅助评价；等待用户通知再审查、评分、汇总。

若中断，不覆盖accepted原话，也不直接套用仅适用于原五个repeat02的旧恢复器；按具体run的checkpoint/原回执检查后接续。历史R02/0929评分保留。

## 2026-10-18故障修复与续跑（北京时间）

首批13:33:30因PatientAct首场D5的Response连续5次`empty patient API content`退出；13:33:35自有GPU/端口均清理通过。原托管器随后停止健康worker，因此其余四法留下未完成首场；这不是模型部署失败或Roleplay check失败。没有一个run完成12场，首场原accepted患者回复共20条（PSI6、Roleplay1、Anna3、PatientAct4、Mind6）。

修复范围：

- PatientAct普通入口接入R02已验证的RecoveryPatientRuntime：空JSON后仅在原每次调用最多5次重试内加入格式纠正，模型、thinking/high、temperature、schema、信任/memory算法不改；完整实际wire写`api_cost/<run_id>/recovery_transport_calls.jsonl`。原失败5次全部保留，人工续跑会重新执行未接受的D5链，其未接受辅助调用可重算，不伪称整个跨恢复过程总共只有5次尝试。
- 新增`resume_baseline_formal.py`，按run ID处理首场尚无baseline_checkpoint的情况。仅用原回执离线重放native代码/RNG，逐请求匹配prompt/schema、逐条匹配accepted原话及原生状态；Anna重用记录到的原query/hits，不用新embedding补造旧检索；Mind最后一条已进入Doctor、尚未flush的P6由原回执恢复事件。五run离线核对通过，恢复accepted前缀的新模型请求为0。
- Patient-Ψ原native_state引用可变history列表，旧trace的较早事件会携带最后flush时的整段history；恢复在同一flush边界核对完整事件，并逐请求核对原输入，未改写旧快照。
- 新增`recover_baseline_formal_services.py`：原5run接续＋20个未启动任务。用户进一步指定**15个worker**，正式配置改为parallel15，原frozen/conditions.json中的parallel5保持原记录，恢复attempt单独登记并发修订。三个Qwen不变；正常/失败退出仍自动释放。
- 修正初始托管器和新恢复器的失败隔离：单run异常只记录，不再取消健康worker和后续队列；等其他任务处理完才报告整个批次是否全通过。全局服务故障/超时仍安全清理。

宿主PatientAdapter回归 **136 passed**；包括五法首场精确恢复、缺回执/篡改原话/状态时拒绝恢复、空JSON修复、25任务中某个失败时其余仍全部执行，以及资源清理。未修改modules内Doctor/患者实现或放宽validator；旧实现身份核验通过。

**14:25:29**启动新后台owner **PID2522372**，attempt=`formal_recovery_20261018T062530`。DeepSeek生成预检再次通过后部署；本次实际Qwen GPU **3/5/0**，BGE GPU **6**，仍为端口18000/18002/18004及18001，同权重/BF16/40960。

```bash
python runshells/simulation/recover_baseline_formal_services.py \
  --experiment humanlike_outputs/doctor_adapter/baseline_r02_formal5_20261018 \
  --parallel 15 --execute
```

运行环境同原客户端/overlay，独立后台运行。原失败状态/marker、manifest和accepted前缀保存在`recovery/formal_recovery_20261018T062530/`；根目录旧失败marker归档后移除，防止误读成当前状态。恢复脚本及实际传输修复源码另存executed_sources。原frozen配置、run ID和已接受原话保持；后续仍不启动Judge。

继续看同一目录的`pipeline_status.json`、`generation_progress.json`和`generation_status.json`（新增每run已完成场数）。托管日志改看`recovery_supervisor.log`，逐run日志在本次attempt的logs。最终成功仍仅认`GENERATION_COMPLETE_AND_RELEASED.json`，中途GPU释放或单run结束不等于全部完成。

## 2026-10-19 PatientAct 二次修复与接续（北京时间）

上次托管最终于10月18日20:08:13结束并验证自有GPU已释放：其余四法共20run全部完成12场；PatientAct五run均因`Response: retries exhausted`中断（repeat01已闭合1场，其余尚无闭合场）。原15worker失败隔离已生效，没有取消其他方法。上次仅加入空JSON格式纠正不足以解决故障，本次修复其结构化传输。

**证据与诊断**：PatientAct失败回执为HTTP成功、`finish_reason=stop`，但最终`content`只有空白，私有`reasoning_content`仍有内容；不是GPU故障、超时或重试次数不足。[DeepSeek官方JSON文档](https://api-docs.deepseek.com/guides/json_mode/)也列出了JSON模式可能返回空内容的情况。原患者system“只说实际患者话语/不输出推理”和Response封装要求有歧义，但该歧义并非已证明的唯一根因：只增加字段范围说明（v2）原失败输入仍5/5空白；取消JSON模式（v3）有普通话语不能通过原严格JSON校验。以上两种诊断不进入正式对话，完整保留于`diagnostics/`。

最终采用`patientact_response_json_prefix_v4`，仅PatientAct的API `Response`生效：

- 使用官方[前缀续写接口](https://api-docs.deepseek.com/guides/chat_prefix_completion/)，实际endpoint=`https://api.deepseek.com/beta`；原`deepseek-flash`、thinking enabled/high、temperature、输出预算及每次调用最多5次尝试保留。
- 原逻辑messages/schema保持，用于原回执核对；实际wire在原system补充说明：原角色话语约束适用于JSON.content，reasoning仍是私有字段。末尾固定assistant前缀仅为`{"reasoning":`，`prefix=true`；去掉服务端`json_object`约束，避免已复现的空白响应。
- API当前仅返回前缀之后的续写；客户端只补回已发送的固定语法，不填造字段/取值、不从API reasoning生成患者话语，不把普通文本“修成”JSON；原strict_json、原schema和原Response验证器继续决定接受。非stop、缺字段、普通文本、非法enum仍拒绝，最多原5次尝试。
- `recovery_transport_calls.jsonl`分别保留实际beta endpoint、完整wire、原始API续写、已发送前缀、拼回的native JSON、usage和实际response model。native logical ledger仍记录原逻辑输入；查看实际请求须以wire为准。此为明确登记的传输修订，不伪称frozen JSON配置本身已改变。
- 对五个当前原失败输入各测两次：**10/10均首试通过原Response校验**。诊断manifest为`diagnostics/patientact_json_prefix_v4_20261019/manifest.json`，不作患者样本或评价输入。新增准入核对：必须提供本政策、当前失败call ID及两个cycle均成功的manifest，旧/失败诊断不得启动恢复。

**恢复与验证**：五个中断run的当前未闭合场共35条accepted患者原话、原生信任/memory/RNG状态离线核对通过，恢复前缀新增模型调用为0；repeat01已完成首场继续保留。其余20个完成run的2,838个原文件预存SHA256，另存于诊断目录`completed_run_files_before_resume.json`；托管最终还会检查所有既有闭合transcript和accepted前缀不变。未修改modules内Doctor/患者方法、病例、冻结模型路由、validator或任何Judge。相关完整回归 **151 passed**。

**11:10:45**后台启动续跑owner **PID2843616**。worker上限仍15，本次仅5个PatientAct待执行，不重跑其余20个；沿用原3个Qwen端口池＋独立BGE，由空闲GPU选择，结束自动释放自有服务。

```bash
python runshells/simulation/recover_baseline_formal_services.py \
  --experiment humanlike_outputs/doctor_adapter/baseline_r02_formal5_20261018 \
  --parallel 15 \
  --transport-probe humanlike_outputs/doctor_adapter/baseline_r02_formal5_20261018/diagnostics/patientact_json_prefix_v4_20261019/manifest.json \
  --execute
```

独立后台环境沿用上文客户端/overlay；原始20法run、PatientAct已接受前缀及旧失败attempt不覆盖。仍查看同一目录的`generation_progress.json`、`generation_status.json`、`pipeline_status.json`及`recovery_supervisor.log`；成功仍仅认`GENERATION_COMPLETE_AND_RELEASED.json`。本次传输边界和诊断失败均需在后续数据审查中披露，不据此筛选患者表现或优化分数；不自动启动Judge/ESC重标。

**14:29:33 续跑实测确认**：15个worker同时运行、10个任务待执行，尚无worker退出；原五run的已接受transcript前缀逐字核对保持。PatientAct首场已接受患者回复从4条增长到至少8条，越过原D5故障点；实际wire已有空JSON格式纠正后成功的非空DeepSeek回复（模型仍deepseek-flash），并继续执行TrustUpdate。其他四法也均已生成新患者回复。此为启动/恢复确认，不是25run完成结论。

**11:13:08 接续实测确认**：phase=generation_running，5个PatientAct worker均已产生原中断点之后的新增accepted回复，当前无worker退出；原20完成run的2,838个文件SHA256逐一复核无变化，25个run的既有accepted transcript前缀均不变。三Qwen实际GPU1/3/4、BGE5；本次attempt=`formal_recovery_20261019T031046`。最终回归151 passed；执行源码快照反映启动当时版本，启动后另补测了“新任务无历史失败回执时无需准入诊断”，不影响本次仅5个resume任务。此处仅确认正确接续，不代表已完成。


## 2026-10-19 生成完成及用户授权后评价

13:21:29（北京时间）本批25/25run完成、300场/4187条患者accepted回复，原marker验证自有GPU已释放。用户随后明确授权PatientHub、PTC及Emotion（按最新文档为direct-Valence）分析并与0929相关存档比较。没有启动新生成、Static、Longitudinal或State评分。

后评价独立产物：`humanlike_outputs/formal_baseline/formal5_20261019/`。DeepSeek no-think原rubric/prompt/enum/窗口/validator保持：PatientHub300场2700项=2611ok/89NA/0error，906请求含6次原有界重试；≥8准入264场/3988turn，PTC/Valence各3988项均ok，7976请求。合计**8882次请求、¥18.81066784**，全量实际model/no-think核验通过，未知费用0，不涉及GPU。此前口头8876为正常请求工作量；实际回执另有6次重试，已在报告列清。

0929 G1/G4/G7与固定1/5真人参考直接复用，不重标；24787旧hash无改动、310历史指标按1e-12容差复算一致。新旧Judge参数/实际model指纹一致，API未冻结权重版本的限制仍公开。多repeat读取器修正路由hash在方法内比较，memory审计按run存储；报告元数据兼容修复只影响历史group/source字段读取，无新API或改分。新增及原评分回归34 passed。

最终运行审计覆盖25run，停止/非法enum/原生链/memory违规0；仍有1次真实公共Doctor module error（MindVoyager R05首场tracker），主分析保留并附n4敏感性。PatientAct的JSON前缀v4中途传输边界、原始失败和所有accepted前缀保留。生成费用**已知¥89.02738036**，两个API孤立请求及一次API失败缺usage，不能当作精确完整账单。后评价也保留3条源文事实评分的披露量偏好疑点，不重新评分。

完整结果：[运行报告](BASELINE_RUNTIME_REPORT.md)、[PatientHub/PTC/Emotion分析](HUMANLIKENESS_COMPARISON_REPORT.md)。8张canonical图、逐run/session/构念CSV与原文依据在`analysis_20261019/`，不生成by_repeat、总分排名或缺乏设计支持的因果/临床疗效图。最终成功标志为后评价目录`REPORTS_COMPLETE.json`；只读复算`python -m humanlike_validation.formal_baseline.run report`。全部任务结束，本轮不自动开展其他实验。
