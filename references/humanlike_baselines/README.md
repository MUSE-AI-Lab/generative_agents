# 类人验证 patient-simulator 参考代码归档

2026-10-12（北京时间）。用于源码核查和后续患者侧适配；本轮没有安装依赖、运行模型、修改 evaluator 或执行实验。

选型报告：[论文主实验 baseline 选型与官方代码审查](../../docs/02_实验分析与评估/类人验证/方法调研/PATIENT_SIMULATOR_BASELINE_SELECTION_REVIEW_20261012.md)。机器可读来源与版本：[SOURCE_MANIFEST.json](SOURCE_MANIFEST.json)。

主推荐是 Patient-Ψ、RoleplayDoh、AnnaAgent-base、PatientAct、MindVoyager；候补是 CARS、ClientCAST。RoleplayDoh 和 MindVoyager 的拟运行来源为第三方重实现，CARS 还缺原论文的一部分流程。归档仓库数不表示可运行患者系统数或推荐 baseline 数。

五个主方法的[复现与数据生成方案](../../docs/02_实验分析与评估/类人验证/方法调研/PATIENT_SIMULATOR_BASELINE_REPRODUCTION_DATA_PLAN_20261012.md)已进一步核查源码入口、0929配置/trace/API账本、医生私有状态依赖、离线输出及跨场reset。四个已有checkout覆盖全部选定代码，本轮没有重复clone或下载资源；运行仍需病例/API/Doctor与评价输入adapter，五个主baseline均建议重新生成共同条件数据。

## 新归档的作者来源仓库

| Checkout | 上游 | 身份与主要代码 | 固定 HEAD |
| --- | --- | --- | --- |
| [AnnaAgent](AnnaAgent/README.md) | [sci-m-wang/AnnaAgent](https://github.com/sci-m-wang/AnnaAgent) | 官方公开部分实现；base 模式、主诉/情绪与 LanceDB 记忆；事件 CSV 未取 | `e5db8f7eacc34f569777e82022166b7e0bf51a4d` |
| [ClientCAST](ClientCAST/README.md) | [wangjs9/ClientCAST](https://github.com/wangjs9/ClientCAST) | 官方单场患者类、画像/症状/参考会谈 prompt；参考对话和画像输出集合未保留 | `bb43dd52668281bc909b3cf714c62ebc4a167698` |
| [Eeyore](Eeyore/README.md) | [MichiganNLP/Eeyore](https://github.com/MichiganNLP/Eeyore) | 官方训练/部署/评价代码；作者患者权重未取，当前不是可运行 Eeyore 模型 | `39c817f843f3c6fc10a35620136567eac2f210d6` |
| [CARE-Bench](CARE-Bench/README.md) | [Syx1030/CARE-Bench](https://github.com/Syx1030/CARE-Bench) | 官方材料库；远端 profiles/principles 集合未取；本地仅说明，无 patient driver | `0535dc0964430c902102af2c2f8647a15094cb82` |
| [ConsistentMIClientSimulator](ConsistentMIClientSimulator/README.md) | [IzzetYoung/ConsistentMIClientSimulator](https://github.com/IzzetYoung/ConsistentMIClientSimulator) | 官方患者 state/action/reply；topic/Wikipedia/reranker 资源未取 | `5c78af2de8430a4c3067f0c4cdf9973791baa395` |
| [CAMI](CAMI/README.md) | [IzzetYoung/CAMI](https://github.com/IzzetYoung/CAMI) | 原 ConsistentMI README 指向的官方后继（旧名 MICounselorAgent）；有 client，整体是 counselor 系统，不另计患者方法 | `831954a206865eed6ffadd140c3bb34316d4b24a` |
| [SimPatient](SimPatient/README.md) | [IanSteenstra/SimPatient](https://github.com/IanSteenstra/SimPatient) | 官方部分实现；6 个 C# 模块和 prompt，非完整 Unity 工程；非 PatientSim | `b37be9e143ed88b314150ca75e44742231bf2e23` |
| [TalkDep](TalkDep/README.md) | [Anxo06/TalkDep](https://github.com/Anxo06/TalkDep) | 官方患者/筛查 prompt 和评价代码；缺统一在线患者 driver，画像/生成对话集合未保留 | `d31f780f06954df8bea5c2b09bfa264bcc610b31` |
| [PsyCLIENT](PsyCLIENT/README.md) | [qiuhuachuan/PsyCLIENT](https://github.com/qiuhuachuan/PsyCLIENT) | 作者占位库；仅 README/LICENSE/.gitignore，缺生成代码/轨迹 | `67638c8603ae76fee99690e138e128ed6cb60d47` |
| [Deprofile](Deprofile/Readme.md) | [Baihan-12/Deprofile](https://github.com/Baihan-12/Deprofile) | 本轮确认作者官方配对、CoC、患者 prompt、QA 与 webchat；最终不保留 DEPROFILE/timeline 数据 | `6515b86ee66ac5feeb4e3b9ce2ac1e6b6a729d5a` |

没有项目专用适配代码写入这些上游目录。10 个 checkout 均为 clean，保存独立 `.git`。许可与生成器完整性、运行条件见来源清单；没有统一假定所有仓库都是 MIT。

## 已存在的来源：复用原位置，未重复 clone

| 方法/来源 | 本地入口 | 使用身份 |
| --- | --- | --- |
| Patient-Ψ | [../patient-psi](../patient-psi/README.md) | 作者官方代码；当前固定 LICENSE 为 MIT，README Apache 徽章不作为许可依据 |
| PatientAct / PatientHub | [../PatientHub](../PatientHub/README.md) | PatientAct 作者官方 client；其他论文方法的 clients 须标第三方 |
| PatientSim | [../PatientSim](../PatientSim/README.md) | 作者官方急诊生成与评价；非原生长期 CBT |
| PSI-Bench / RoleplayDoh | [../PSI-Bench](../PSI-Bench/README.md) | 框架官方；RoleplayDoh 相对原方法作者是 reimplementation |
| TheraMind、Agentopia | [总索引](../README.md) | 已有咨询师/社会机制参考；不加入患者主表；原有本地修改保留 |

未确认 MindVoyager、CARS、PSYCHE-SP 或 RoleplayDoh 作者可运行 simulator 仓库；没有用同名非作者项目补位。ResistClient 有匿名发布声明，本轮不能访问/核验，不归档身份或内容未核实的代码。

## 稀疏归档范围与运行边界

新 checkout 使用 `--depth 1 --filter=blob:none --no-checkout` 后显式非 cone sparse 路径，禁用 LFS smudge；不初始化 submodules、安装依赖或调用下载脚本。已归档源文件与排除数量、实际 HEAD、关键文件 SHA-256 记录在 `SOURCE_MANIFEST.json`。查看原项目完整文件清单可用 `git ls-tree -r --name-only HEAD`；这不会取得被排除的 blob。不要直接执行会扩展 sparse 范围、拉 dataset 或 weights 的操作。

当前所有目录都没有通过本项目运行验证。源码完整不代表依赖、模型 endpoint、共同病例、参考材料及跨场持久化已经就绪；CARE-Bench 和 PsyCLIENT 尤其没有运行 driver。

首次 Deprofile 归档的过滤规则漏排约 212.36 MB 时间线等文件；本轮已删除该新建 clean checkout **及其 Git 对象**，按代码范围重新 clone。最终工作树仅 100 个文件、919,121 字节，7,213 个资源文件未 checkout。没有训练或使用误取数据，最终归档不保留它们。未下载模型权重/checkpoint，也未另取 MIMIC/PhysioNet 或 Hugging Face dataset。此过程例外同时保存在报告及来源清单。
