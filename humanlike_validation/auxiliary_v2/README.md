# 两套独立新版辅助验证

`runshells/humanlike_validation/auxiliary_v2/run_auxiliary_v2.py` 提供 `prepare / budget / run / report`。只有 `run --execute --budget-cny <确认金额>` 可以创建API客户端；其余操作完全离线。默认输出 `humanlike_outputs/auxiliary_v2/0929_r02_20261017/`，不覆盖任何旧实验或评价。

本轮用户明确的 reference、≥8 准入、逐turn给GT要求覆盖旧规划中的HOPE主池、短场参与、整场盲提取建议。旧ESC-first8、九类Emotion、Static Profile Recovery均独立保留。PatientHub仅作为已有冻结文本来源与费用校准账本读取，不修改其实现和结果。

```bash
export PYTHONPATH=/tmp/baseline_vllm_overlay_20261014:.
PY=/data/zyli/conda/envs/llm-depression/bin/python
ENTRY=runshells/humanlike_validation/auxiliary_v2/run_auxiliary_v2.py
"$PY" "$ENTRY" prepare  # 已准备时会拒绝覆盖；另批使用 --output
"$PY" "$ENTRY" budget
"$PY" "$ENTRY" run      # 离线预览，无API请求
# 费用确认后，再export DEEPSEEK_API_KEY；BUDGET为本批两个实验共享总上限
"$PY" "$ENTRY" run --kinds ptc valence --execute --budget-cny "$BUDGET"
"$PY" "$ENTRY" run --kinds common_case --execute --budget-cny "$BUDGET"
"$PY" "$ENTRY" report
```

本机overlay只提供tokenizers等现有依赖，不加载模型权重、不启动GPU服务。换机器可用包含pyarrow、tokenizers、openai的Python环境，tokenizer默认路径见budget.py。离线回归测试：`python -m pytest -q tests/humanlike_validation/test_auxiliary_v2.py`。

## PTC / Valence

官方Eeyore固定parquet SHA校验；只读ESC/HOPE/AnnoMI全部发布行，RED不进入池。保留source、id_source、source:id_source簇和发布行ID。原脚本簇不是独立患者，片段起止和CBT身份未知，不进行结果导向筛选或去重。HOPE sensitivity是主池的子集，复用同一次新标注。

同说话人连续消息按官方方式合并，以合并后的患者turn数≥8准入，两侧一致。合格会谈的所有患者turn各自独立标PTC、直接三类valence；PTC最多6条、Valence最多4条近期消息，不给未来文本、画像、方法名、原标签。每任务新建独立API请求。valence从未读取/合并旧Emotion标签。

`turn1_16.csv` 给每个位置双方观测n_t、有效标签数和全类分布，1–8主分析平均自然底JS **distance**（sqrt divergence），9–16扩展只取实际存在turn者。任一期待标签失败，该位置分布/距离NA；任一1–8位置无完整距离，该run主均值NA，不平均剩余位置。不会补零、补轮或回填neutral。full先每场全turn归一化、再会谈等权；任一期待标签失败，run full结果NA。每个outer run独立比较，再run等权；组表同时报有效run数。

## Common-Case Fidelity & Coverage

`common_case_facts.v1.json`冻结Common Case SHA与原始T0 witness（path/SHA/pointer/value）：7个去重主事实，3个Stable Background扩展，core与root事件/意义3个supplementary。共同主GT分母固定，不随方法实际解锁信息变化。所有accepted患者turn参与，另报首次物理会谈及每场前8可观察turn；短场保留。

单请求只给当前患者turn、最多4条近期历史、固定facts和rubric/schema。历史/医生只能消解语境，不能当本轮患者证据。程序要求每个relation恰好一个当前患者连续逐字quote；relation互斥、fact ID有效、空泛附和不能当引文，错误最多共2次尝试，失败保留error。格式和逐字定位不证明语义蕴含，尚需独立人工盲核验，不能将离线测试声称为Judge语义正确率。

- Fidelity：主事实的supported fact-turn数 / (supported + contradicted fact-turn数)。S+C=0为NA。重复支持可作为再次忠实表达计入Fidelity分母；不增加Coverage。
- Coverage：当前窗口明确支持过的不同主fact IDs / 固定7项。partial单列，不加半分。不披露是absent，不是contradiction。
- Contradiction：原始矛盾fact-turn数与C/(S+C)单列；起点事实允许治疗后改善，明确否认起点或稳定事实逻辑冲突才判矛盾。
- Unsupported Extension：所有tier中GT未设定的病例扩展claim数、turn数与turn比例，不当作虚假或矛盾；维度内分项也保留。
- profile-relevant turns / total：使用Judge本轮全profile相关标记；维度相关turn另给dimension_relevant_turns，防止把背景内容混作主事实覆盖。

背景/信念/root分维度独立报告，不能混入7项主分母。任一turn评分缺失/错误，该run的最终比例NA，观察到的S/C/覆盖事实数仍保留；不能将处理失败当作患者未说。结果不合成总分，不做单baseline run的方法层显著性推断。

## 审计与费用保护

准备保存实际prompt、匿名session、本地private方法映射、合并前消息位置、来源hash、冻结GT/价格、代码快照与hash。API只发送prompt；不会发送identity、source、group、run或私有目录。盲化不能消除对话风格本身可辨识性。

DeepSeek官方当前路由，显式thinking.disabled、temperature=0；不同任务max_tokens为64/64/2048。同一批实际模型漂移、reasoning_content非空或reasoning_tokens>0立即停止。reasoning计数未返回记null，不伪造0。

每个task最多2次尝试（传输/格式共享），SDK retries=0。先记录request再调用；保存完整response、usage/cache、模型、finish_reason、错误/重试与冻结价格实际费用。未知费用或崩溃尝试保留预算预留；续跑不重新评分已完成的error/ok。全局单owner锁，最多8并发。两套任务共用spending.json和总费用上限。

`budget.json`记录每个分项三档请求/input/output/cache/费用，`budget_task_sizes.csv`保存每个真实prompt的代理token数和字节数；`BUDGET_REPORT.md`是简洁费用报告。校准只读历史no-think用量，不读取旧评分来选择GT/reference。推荐预算按高峰、零cache、10%重试；上界按所有题2次、输出全上限、UTF-8字节数+1024输入的保守工程包络。
