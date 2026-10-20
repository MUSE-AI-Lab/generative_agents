# 外部开源参考仓库

本目录统一存放外部开源项目的 Git checkout，用于方法核对、机制借鉴和实现比较。

| 本地目录 | 上游仓库 | 参考用途 |
| --- | --- | --- |
| `Agentopia/` | [Neph0s/Agentopia](https://github.com/Neph0s/Agentopia) | Agent 机制与提示词设计 |
| `PSI-Bench/` | [nguyenkhoihoang/PSI-Bench](https://github.com/nguyenkhoihoang/PSI-Bench) | 患者模拟的离线评估方法 |
| `TheraMind/` | [Emo-gml/TheraMind](https://github.com/Emo-gml/TheraMind) | 心理咨询 Agent 实现 |
| `patient-psi/` | [ruiyiw/patient-psi](https://github.com/ruiyiw/patient-psi) | 患者模拟与认知概念化图 |
| `PatientHub/` | [Sahandfer/PatientHub](https://github.com/Sahandfer/PatientHub) | 患者模拟与评估资料 |
| `PatientSim/` | [dek924/PatientSim](https://github.com/dek924/PatientSim) | 论文作者的急诊患者模拟与官方 evaluation 代码；2026-10-12 审查固定 `9c262e692bd94305d922654d05bd1741c4d97433`，未下载外部数据集 |
| `AnnoMI/` | [uccollab/AnnoMI](https://github.com/uccollab/AnnoMI) | 带标注的 MI 会谈参考数据；离线验证读取 `AnnoMI-simple.csv` |
| `KokoroChat/` | [UEC-InabaLab/KokoroChat](https://github.com/UEC-InabaLab/KokoroChat) | 日语咨询会谈参考数据；离线验证读取 `kokorochat_dialogues/` |
| `ConsistentMIClientSimulator/` | [IzzetYoung/ConsistentMIClientSimulator](https://github.com/IzzetYoung/ConsistentMIClientSimulator) | 完整检出；与 `humanlike_baselines/` 内同提交的稀疏归档分别保留 |
| `GenPT/` | [sci-m-wang/GenPT](https://github.com/sci-m-wang/GenPT) | 纵向心理状态方法的源码与资料核查 |
| `Graph2Counsel/` | [UKPLab/arxiv2026-graph2counsel](https://github.com/UKPLab/arxiv2026-graph2counsel) | 咨询方法、生成与评估实现参考 |
| `PsyDyBench/` | [sumervaid/PsyDyBench](https://github.com/sumervaid/PsyDyBench) | Psychological Dynamics 官方源码与随附语料参考 |
| `realcbt-dataset/` | [xiaoyi.wang/realcbt-dataset](https://gitlab.com/xiaoyi.wang/realcbt-dataset) | CBT 会谈资料与可获取性核查 |

新增外部开源 checkout 放到 `references/<上游仓库名>/`，并更新本索引。2026-10-20 起，现有 23 个独立仓库统一登记为 Git submodule；主仓库通过 `.gitmodules` 保存路径和上游地址，通过 gitlink 保存固定提交，不将第三方文件展开合入主项目。登记时保持已有 HEAD、文件内容与稀疏检出范围。Windows 下各子仓库本地设置 `core.filemode=false`，避免文件系统执行位差异被当成源码修改；此设置不修改上游提交。

2026-10-20：将原 `third_party/` 的七个 Git checkout 统一迁入本目录，保留 `.git`、HEAD、检出范围与文件内容，并同步 AnnoMI/KokoroChat 数据读取路径。ConsistentMI 的完整检出以根层目录为入口，`humanlike_baselines/ConsistentMIClientSimulator/` 保留原七文件稀疏归档及其独立 Git 元数据；未合并或删除这两个检出。旧位置映射与固定提交见 [迁移记录](path_migrations_20261020.json)。旧实验产物中的路径与冻结哈希保留原值，按迁移表定位。

APES/IMCS 的论文、网页、Word 附件及来源清单归入 [参考资料区](../docs/04_参考资料/APES_IMCS/README.md)，原始档案文件内容未改写。目录迁移记录与随后的 submodule 登记分别保留，见 [子模块版本和检出范围](submodules.lock.json)。

## 子模块使用

新克隆建议先普通 `git clone <主项目地址>`，再从项目根目录运行以下命令。脚本默认只预览；加 `--execute` 才获取缺失仓库，并按主仓库固定提交恢复原有稀疏范围。它跳过版本正确的已有 checkout，遇到已有 checkout 版本不符会停止，不自动覆盖本地工作。

```bash
python runshells/maintenance/init_reference_submodules.py
python runshells/maintenance/init_reference_submodules.py --execute
# 也可以只获取一个来源：
python runshells/maintenance/init_reference_submodules.py --execute --path references/PatientHub
git submodule status
```

标准 `git clone --recurse-submodules <主项目地址>` 或 `git submodule update --init --recursive` 也能初始化子模块，但不会自动采用本项目的稀疏归档范围，可能额外取得完整上游数据与文件。需要保持现有资源排除策略时使用上面的脚本。脚本跳过 Git LFS 自动下载，不自动初始化上游内部的子模块或安装依赖。

主项目提交 `.gitmodules`、各子模块的 gitlink、`submodules.lock.json`、本说明和初始化脚本。子仓库未提交的修改不包含在 gitlink 中；需要分享自有修改时，先在自己的 fork 提交并推送，再更新 `.gitmodules` 的地址、主项目 gitlink 与锁定清单。仅保存上游版本时不需要向上游推送。

有意升级一个来源时，先在该子仓库中获取并检出目标提交，审查后同步锁定清单中的 `commit`；在主项目执行 `git add <子模块路径> references/submodules.lock.json` 并提交。`git submodule update --remote` 会追踪远端版本，不用于复现实验的日常初始化。

这些参考项目各自使用自己的 README、依赖和配置。除非任务明确涉及参考仓库，不要把它们当成主项目运行入口或修改目标。主仿真实现在 `modules/`，本项目的离线类人验证实现在 `humanlike_validation/`。

PatientSim 与 PSYCHE 的官方来源、完整评价流程、当前实现差异和后续方案见 [官方协议对齐审查](../docs/02_实验分析与评估/类人验证/方法调研/OFFICIAL_HUMANLIKENESS_PROTOCOL_ALIGNMENT.md)。PatientHub 的 PSYCHE client/generator 是第三方参考，不能作为 PSYCHE 作者官方 evaluation code。

CARS 官方代码的来源核查记录见 [CARS_SOURCE_STATUS.md](CARS_SOURCE_STATUS.md)。

2026-10-12 的患者 baseline 选型按本轮任务要求，将新增作者来源仓库集中放在 [`humanlike_baselines/`](humanlike_baselines/README.md)，已存在的 checkout 保持原位置。该组归档 AnnaAgent、ClientCAST、Eeyore、CARE-Bench、ConsistentMIClientSimulator、CAMI、SimPatient、TalkDep、PsyCLIENT、Deprofile 的稀疏代码/说明；部分库仅有材料或占位，不能将 10 个仓库称为 10 个可运行患者系统。官方身份、完整性、许可、固定 hash、资源排除及归档过程例外见 [来源清单](humanlike_baselines/SOURCE_MANIFEST.json)；推荐与四类评价矩阵见 [选型审查](../docs/02_实验分析与评估/类人验证/方法调研/PATIENT_SIMULATOR_BASELINE_SELECTION_REVIEW_20261012.md)。

2026-10-07：将根目录的 `Agentopia/`、`PSI-Bench/`、`TheraMind/`、`patient-psi/` 迁入本目录；`PatientHub/` 保持原位置。历史归档文档中的旧路径保留为当时记录，当前入口和方法文档使用迁移后的路径。
