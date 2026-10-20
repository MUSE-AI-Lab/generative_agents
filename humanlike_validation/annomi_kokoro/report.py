"""Read-only result audit, compact canonical figures and Chinese reports."""
from collections import Counter, defaultdict
import json
from pathlib import Path

from humanlike_validation.patienthub_eval import save
from humanlike_validation.patienthub_deepseek import cost_of
from . import protocol
from .analysis import analyze, mean
from .study import DEFAULT, DOCS, GROUPS, LABELS, read, sha, write_csv


def number(v, digits=3):
    return 'NA' if v is None else f'{v:.{digits}f}'


def percent(v):
    return 'NA' if v is None else f'{100*v:.1f}%'


def table(headers, rows):
    clean=lambda v:str(v).replace('|','\\|').replace('\n',' ')
    return '\n'.join(['| '+' | '.join(map(clean,headers))+' |','| '+' | '.join(['---']*len(headers))+' |']+
                     ['| '+' | '.join(map(clean,r))+' |' for r in rows])


def figure(output):
    from experiment_eval.charts.shared.plotting import plt, save_figure
    # This host has a CJK-only Droid fallback and an older Matplotlib without
    # per-glyph fallback. English figure labels keep all glyphs readable.
    plt.rcParams['font.sans-serif']=['DejaVu Sans']
    folder=output/'figures';folder.mkdir(exist_ok=True)
    labels={**LABELS,'AnnoMI_high':'AnnoMI high','AnnoMI_low':'AnnoMI low','KokoroChat':'KokoroChat (ja)'}
    groups=['AnnoMI_high','AnnoMI_low','KokoroChat']+list(GROUPS)
    p0=read(output/'p0/summary.json')
    fig,axes=plt.subplots(1,2,figsize=(13,6),constrained_layout=True)
    for rep,marker,delta in [('raw','o',-.12),('merged','s',.12)]:
        rs=[next(r for r in p0 if r['group']==g and r['representation']==rep) for g in groups]
        axes[0].scatter([r['patient_turns_median'] for r in rs],[i+delta for i in range(len(groups))],marker=marker,label=rep)
        axes[1].scatter([r['patient_doctor_text_ratio_mean'] for r in rs],[i+delta for i in range(len(groups))],marker=marker,label=rep)
    for ax in axes:
        ax.set_yticks(range(len(groups)),[labels[g] for g in groups]);ax.invert_yaxis();ax.grid(axis='x',alpha=.2);ax.legend()
    axes[0].set_xlabel('Patient turns / session (median)');axes[1].set_xlabel('Patient / therapist text ratio (session -> run equal)')
    fig.suptitle('P0 conversation dose and speaker text ratio: descriptive structure audit');save_figure(fig,folder/'p0_dose.png')
    curves=read(output/'p0/relative_length_summary.json');fig,axes=plt.subplots(1,2,figsize=(12,4.5),constrained_layout=True)
    for ax,part in zip(axes,[groups[:3],list(GROUPS)]):
        for g in part:
            values=[next(r['relative_length'] for r in curves if r['group']==g and r['representation']=='merged' and r['phase']==p) for p in ('early','middle','late')]
            ax.plot(range(3),values,marker='o',label=labels[g])
        ax.axhline(1,color='gray',ls=':');ax.set_xticks(range(3),['early','middle','late']);ax.set_ylabel('Reply length / within-session patient mean');ax.legend(fontsize=8);ax.grid(alpha=.2)
    fig.suptitle('P0 relative reply length (merged); single reply assigned to middle');save_figure(fig,folder/'p0_relative_length.png')
    groups=list(GROUPS)+['AnnoMI_high','AnnoMI_low'];colors=['#3b8c77','#a9afb6','#d98a4c']
    rows=read(output/'p1/distributions.json');fig,ax=plt.subplots(figsize=(11,5),constrained_layout=True)
    left=[0.0]*len(groups)
    for c,color in zip(protocol.CLIENT,colors):
        vals=[(next(r for r in rows if r['group']==g)['distribution'] or {}).get(c,0) for g in groups]
        ax.barh(range(len(groups)),vals,left=left,label=c,color=color);left=[a+b for a,b in zip(left,vals)]
    ax.set_yticks(range(len(groups)),[labels[g] for g in groups]);ax.invert_yaxis();ax.set_xlim(0,1);ax.legend(ncol=3)
    ax.set_xlabel('Classifiable client talk-type (session -> run equal)');ax.set_title('P1 accepted-label subset; G1: 5 runs; other simulation methods: 1 run each')
    save_figure(fig,folder/'p1_distributions.png')
    distances=read(output/'p1/jsd_by_behavior.json');fig,axes=plt.subplots(1,2,figsize=(12,5),constrained_layout=True)
    for ax,ref in zip(axes,['AnnoMI_high','AnnoMI_low']):
        data=[[next(r['jsd_bits'] for r in distances if r['group']==g and r['behavior']==b and r['reference']==ref) for b in protocol.BEHAVIOR] for g in GROUPS]
        import numpy as np
        arr=np.array([[float('nan') if v is None else v for v in row] for row in data])
        im=ax.imshow(arr,vmin=0,vmax=1,cmap='YlOrRd',aspect='auto')
        for i,row in enumerate(data):
            for j,v in enumerate(row):ax.text(j,i,number(v),ha='center',va='center',fontsize=9)
        ax.set_xticks(range(4),protocol.BEHAVIOR,rotation=30,ha='right');ax.set_yticks(range(6),[labels[g] for g in GROUPS]);ax.set_title('reference: '+labels[ref])
    fig.colorbar(im,ax=axes,label='JSD (log2 bits; 0-1)');fig.suptitle('P1 accepted-label subset: behavior-conditional JSD; missing cells not imputed')
    save_figure(fig,folder/'p1_conditional_jsd.png')
    phase_rows=read(output/'p1/within_session.json');fig,axes=plt.subplots(2,4,figsize=(15,7),constrained_layout=True)
    for ax,g in zip(axes.flat,groups):
        for c,color in zip(protocol.CLIENT,colors):
            values=[(next(r for r in phase_rows if r['group']==g and r['phase']==p)['distribution'] or {}).get(c,float('nan')) for p in ('early','middle','late')]
            ax.plot(range(3),values,marker='o',label=c,color=color)
        ax.set_title(labels[g]);ax.set_xticks(range(3),['early','middle','late']);ax.set_ylim(0,1);ax.grid(alpha=.2)
    axes[0,0].legend(fontsize=8);fig.suptitle('P1 accepted-label subset: within-session phase distributions (session -> run equal)')
    save_figure(fig,folder/'p1_within_session.png')
    cal=read(output/'p1/calibration.json');fig,axes=plt.subplots(1,2,figsize=(15,4.5),constrained_layout=True)
    for ax,label,classes in zip(axes,['client_talk_type','therapist_behavior'],[protocol.CLIENT,protocol.BEHAVIOR]):
        r=cal[label];columns=r['columns'];arr=[[r['confusion'][g][p] for p in columns] for g in classes]
        ax.imshow(arr,cmap='Blues',aspect='auto')
        for i,row in enumerate(arr):
            for j,v in enumerate(row):ax.text(j,i,str(v),ha='center',va='center',fontsize=8)
        ax.set_yticks(range(len(classes)),classes);ax.set_xticks(range(len(columns)),columns,rotation=40,ha='right')
        ax.set_xlabel('predicted');ax.set_ylabel('official gold');ax.set_title(label+' macro-F1='+number(r['macro_f1']))
    fig.suptitle('Fixed 200 AnnoMI calibration pairs; abstentions / errors count as false negatives');save_figure(fig,folder/'calibration_confusion.png')
    save(output/'figure_manifest.json',{'canonical_pngs':[str(p.relative_to(output)) for p in sorted(folder.glob('*.png'))],
         'selection':read(output/'figure_plan.json'),'no_by_repeat':True})


def receipts(output):
    tasks={t['id']:t for t in read(output/'tasks.json')};pricing=read(output/'pricing.json');rows=[]
    for path in sorted((output/'transport').glob('*/attempt_*.json')):
        e=read(path);t=tasks[path.parent.name]
        if e['request']!=protocol.request(t):raise ValueError('saved wire request differs from frozen prompt')
        raw=e.get('response');cost=cost_of(raw,e['started_at'],pricing) if raw else None
        if e.get('cost_cny')!=cost:raise ValueError('usage cost replay mismatch')
        u=e.get('usage') or {}
        rows.append({'task_id':t['id'],'scope':t['scope'],'group':t['group'],'attempt':e['attempt'],
            'parse_status':e['parse_status'],'error':e.get('error'),'no_think_verified':e.get('no_think_verified',False),
            'prompt_tokens':u.get('prompt_tokens',0),'completion_tokens':u.get('completion_tokens',0),
            'prompt_cache_hit_tokens':u.get('prompt_cache_hit_tokens',0),
            'prompt_cache_miss_tokens':u.get('prompt_cache_miss_tokens',0),'cost_cny':cost,
            'path':str(path.relative_to(output))})
    for t in tasks.values():
        p=output/'answers'/f"{t['id']}.json"
        if not p.exists():continue
        a=read(p)
        if a['parse_status']=='ok':
            event=read(output/a['attempt_source'])
            if protocol.validate(event['validated'],t)!=a['labels']:raise ValueError('accepted labels differ from attempt')
    state=read(output/'budget_state.json') if (output/'budget_state.json').exists() else {}
    result={'attempts':len(rows),'known_cost_cny':sum(r['cost_cny'] or 0 for r in rows),
            'unknown_cost_attempts':sum(r['cost_cny'] is None for r in rows),
            'prompt_tokens':sum(r['prompt_tokens'] for r in rows),'completion_tokens':sum(r['completion_tokens'] for r in rows),
            'cache_hit_tokens':sum(r['prompt_cache_hit_tokens'] for r in rows),
            'cache_miss_tokens':sum(r['prompt_cache_miss_tokens'] for r in rows),
            'settled_including_unknown_reserves_cny':state.get('settled_cny',0), 'budget_cap_cny':15,
            'all_requests_replayed':True,'accepted_labels_match_attempts':True,
            'no_think_verified_attempts':sum(r['no_think_verified'] for r in rows)}
    write_csv(output/'usage_cost/attempts.csv',rows);save(output/'usage_cost/summary.json',result)
    write_csv(output/'usage_cost/by_group.csv',[{'group':g,'attempts':len(rs),
        'cost_cny':sum(r['cost_cny'] or 0 for r in rs),'prompt_tokens':sum(r['prompt_tokens'] for r in rs),
        'completion_tokens':sum(r['completion_tokens'] for r in rs)}
        for g in sorted({r['group'] for r in rows}) if (rs:=[r for r in rows if r['group']==g])])
    return result


def report(output=DEFAULT, docs=DOCS):
    output,docs=Path(output),Path(docs);docs.mkdir(parents=True,exist_ok=True)
    checks=analyze(output);usage=receipts(output);figure(output)
    p0=read(output/'p0/summary.json');stages=read(output/'p0/stage_coverage.json')
    cal=read(output/'p1/calibration.json');coverage=read(output/'p1/coverage.json')
    errors=read(output/'p1/error_diagnostics.json')
    distributions=read(output/'p1/distributions.json');conditional=read(output/'p1/conditional.json')
    distances=read(output/'p1/jsd_by_behavior.json');weighted=read(output/'p1/weighted_distances.json')
    phases=read(output/'p1/within_session.json');status=read(output/'pipeline_status.json')
    relative='../../../../humanlike_outputs/annomi_kokoro/'+output.name
    label=lambda g:LABELS.get(g,g)
    distrow=lambda r:[label(r['group'])]+[percent((r['distribution'] or {}).get(c)) for c in protocol.CLIENT]+[r['n_sessions'],r['n_utterances'],r['n_runs']]
    reliability=f"固定校准patient/therapist macro-F1={number(cal['client_talk_type']['macro_f1'])}/{number(cal['therapist_behavior']['macro_f1'])}，200条中{cal['client_talk_type']['abstention_counts']['parsing_error']}条联合输出未通过严格校验。有效输出的类别选择偏差明显；P1分布与JSD仅描述通过校验的子集，不足以支持方法更接近人类示范或方法优越性的结论。"
    def write(name,text):(docs/name).write_text(text.strip()+'\n',encoding='utf-8')
    write('README.md',f'''# AnnoMI / KokoroChat 补充过程类人验证

本实验比较现有模拟对话与 human reference 的对话结构及 counseling-process behavior 分布。完整执行 P0 与 P1，跳过单独 pilot；没有重生成小镇或 baseline。

**主要结论：{reliability}**

状态：**{status['status']}**；P1 已产生 {checks['answered']}/1589 个终态结果，pending {checks['pending']}。实际API已知费用 **¥{usage['known_cost_cny']:.4f}**；含未知费用保留额 ¥{usage['settled_including_unknown_reserves_cny']:.4f}，共享上限 ¥15。校准不是用于调参的 pilot，结果不用于重写 Prompt 或重抽校准集。

- [01 实现说明](01_实现说明.md)：数据、统一turn、Prompt、缓存、费用和聚合。
- [02 P0结构审计结果](02_P0结构审计结果.md)：AnnoMI 133场、KokoroChat 6589场、六模拟条件120场。
- [03 P1过程验证结果](03_P1_AnnoMI过程验证结果.md)：固定200对校准、1389条模拟患者标签、条件分布/JSD/覆盖。
- [04 论文结论与局限](04_论文结论与局限.md)：可引用结论和推论边界。
- [完整原始产物]({relative}/)：JSON/CSV、请求响应缓存、usage、六张canonical图及60条人工抽查材料。

源数据和分母遵循[已审查调研](../方法调研/AnnoMI_ConsistentMI_KokoroChat_适用性调研.md)。复用PatientHub冻结输入、source_map、Budget/cost_of及统一绘图保存工具。数据来源：[AnnoMI官方](https://github.com/uccollab/AnnoMI)、[KokoroChat官方](https://github.com/UEC-InabaLab/KokoroChat)；单价于2026-10-17只读核验[DeepSeek官方人民币页](https://api-docs.deepseek.com/zh-cn/quick_start/pricing)，与冻结pricing相符。

运行（仓库根目录；prepare只能用于新目录；run默认preview，显式--execute发送API）：

```bash
python runshells/humanlike_validation/annomi_kokoro/run_annomi_kokoro.py prepare
/data/zyli/conda/envs/llm-depression/bin/python runshells/humanlike_validation/annomi_kokoro/run_annomi_kokoro.py run --execute
/data/zyli/conda/envs/llm-depression/bin/python runshells/humanlike_validation/annomi_kokoro/run_annomi_kokoro.py report
```

已有目录直接run断点续跑；终态error保留，最多两次固定请求，禁止通过重试无限改分。analyze/report均零API。密钥从环境或项目.env读取，不写入产物。

本次未生成：by_repeat/旧全图集（汇报价值低）、重复箱线/小提琴图（信息重复）、方法级显著性/单run baseline置信区间（设计不足）、跨系统响应延迟及临床疗效图（字段缺失），以及跨语言绝对字符长度排名（不可等值）。
''')
    write('01_实现说明.md',f'''# 实现说明

## 数据与冻结

只读取PatientHub已冻结的G1与五R02条件；逐源SHA256与source_map核对，共120场、1389条患者、1461条医生、1341个可见前置医生→患者pair。48条场首G1患者无医生上下文，保留总体talk-type，禁止补上下文或未来信息。输入原文件SHA256：`4916419328ecfdfc5dc2cfe8a4126a221f486b03cef9ad9058f4f07f5134da6e`。AnnoMI使用simple唯一话语9699行，不把full重复annotator记录当独立样本。high/low分开；KokoroChat使用本地日语原文6589场，不下载译本或权重。

实现位于`humanlike_validation/annomi_kokoro/`，入口位于`runshells/humanlike_validation/annomi_kokoro/`；manifest冻结Prompt/config/task/source/code哈希。原始数据没有改写，缓存和输出位于[本次产物]({relative}/)。

## P0规则

raw保留源消息；merged仅合并同session连续同角色消息，换行连接并保留source_message_ids，不按标点切分。角色统一client/therapist。字符数排除空白；绝对字符阈值≤5/≤10仅作各语料描述，不用于跨语言质量排名。相对短回复为≤本session患者均长的1/4。重复率按NFKC、去标点空白、大小写归一后完全相同文本的超额份额；12字符公共前缀仅是词面模板提示，不能判为语义模板。长度轨迹先除以本session患者均长，再按session、run等权。

位置为i/(n−1)，early<1/3、middle<2/3、其余late；仅1条患者的session归middle并记录single_turn_phase。短场定义患者turn<8，仅报告、不排除。真实baseline termination直接读取源字段，G1和human reference没有同构termination字段记unavailable，末条角色不能替代真实停止原因。实际CBT阶段按源记录，重复不删，缺失不补；共同阶段敏感性为所有10个run实际阶段集合交集。

## P1冻结协议

`{protocol.VERSION}`，DeepSeek `deepseek-flash`、thinking disabled、temperature=0、max_tokens=512、8 workers；无SDK隐式重试，最多2次完全相同请求。固定system Prompt保存在[prompt.txt]({relative}/prompt.txt)。输入为首2条加最近6条既往raw消息，重叠去重，所有选中消息原文完整；current患者单独提供，不含未来，不发送条件名、run身份、人工gold、reference质量或topic标签。该有限可见上下文可能遗漏较远的改变目标，需由NA/ambiguous和校准反映，不能声称完整目标识别。

输出therapist_behavior、client_talk_type、target、三个独立status、逐角色原文evidence、reason、parse_status。target/ambiguous/NA分离；neutral允许没有明确目标，change/sustain必须有可见目标。医生主类取主导语用功能；症状/悲伤不自动算sustain，附和/积极情绪不自动算change。evidence必须是当前医生/患者原文子串，最长100字符。无前置医生强制医生NA，但不强制患者NA。语法、类别、状态一致性或引文失败为error，不偷偷转换neutral。

联合JSON任一必需字段未通过校验则整条不采纳，因此校准中两个标签任务均计该条为parsing_error；这同时测量标签与联合输出协议的可靠性，不能把低F1完全解释为语义分类错误。被拒绝提案原样另存，仅供人工审查，不进入主统计；每个输出行仍保留全部统一字段，失败标签为null。

校准seed=20261017：high/low×change/neutral/sustain六层round-robin，每层SHA顺序，每transcript≤10，固定200对。覆盖{read(output/'calibration_selection.json')['transcripts']}个transcript；抽样先于调用且不依赖预测。macro/per-class F1用全200分母，拒判/错误也计false negatives；混淆矩阵保留NA/ambiguous/parsing_error/pending列。分层校准类别比例不替代自然reference分布。未按结果修改Prompt、重抽样或重跑调参。

## 聚合与距离

先在session内、每医生行为格内取患者有效标签比例，再在run内对有该格的session等权，最后对G1的5个run等权；baseline各1run。reference按transcript等权。无效标签剔除概率分母但单独报告，绝不能用全部1389当有效pair分母。相对阶段同样逐session/run聚合。完整物理场保留，阶段交集另报。

JSD使用log2（0–1 bits），high/low两套reference独立给出。固定总体权重只由AnnoMI high的各transcript前置医生行为比例均值得到。汇总距离预先门槛：四行为格均≥3有效session、≥10有效pair，且每格覆盖全部计划run；缺格不插补、不重归一。逐行为结果不因门槛而删除，单独显示小样本。

本设计没有方法级p值：G1真实outer run n=5，其余各n=1，12个重复session是同一个run中的疗程记录。G1分run概率与每格n全部保存，不把1389个utterance当独立方法重复。

## 缓存、预算与审计

复用PatientHub Budget与cost_of/calculate_cost；API之前持久化请求和按UTF-8字节+1024开销估算的高峰上界预留，按真实usage结算。未知费用保留完整预留，崩溃残留inflight同样保守结算；新请求若使已结算+inflight+本次上界>¥15，停止并保留pending。每次请求响应、actual model、thinking核验、usage、费用和结果来源完整归档；model/thinking漂移停止。断点恢复不重付已缓存有效结果，失败attempt消耗全局两次额度。报告器重放请求与冻结Prompt、usage费用、采纳结果的一致性。

实际{usage['attempts']}次请求，input {usage['prompt_tokens']:,} / output {usage['completion_tokens']:,} tokens，cache hit {usage['cache_hit_tokens']:,}；已知费用¥{usage['known_cost_cny']:.6f}，未知费用attempt {usage['unknown_cost_attempts']}。费用为按官方usage重建的API费用，不包含人工/工程费用。

启动前已用本地Qwen3-8B tokenizer对全部冻结请求离线分词，合计2,081,220 proxy input tokens（均值1310、最大2810）；该tokenizer不等于DeepSeek计费分词器。按250 output tokens先验、不假设缓存，估算高峰¥7.34/闲时¥3.67；实际只按API usage结算。完整离线预算见[offline_token_budget.json]({relative}/offline_token_budget.json)。
''')
    p0rows=[]
    for r in p0:
        p0rows.append([label(r['group']),r['representation'],r['sessions'],r['patient_turns_total'],r['doctor_turns_total'],
            f"{number(r['patient_turns_median'],1)} [{r['patient_turns_min']}–{r['patient_turns_max']}]",
            number(r['patient_doctor_text_ratio_mean']),r['short_sessions_lt8'],
            percent(r['relative_short_le_quarter_mean_fraction_mean']),percent(r['exact_repeat_excess_fraction_mean'])])
    stage_rows=[[label(r['group']),r['run'],r['unique_stages'],percent(r['coverage']),', '.join(r['missing_stages']) or '无',
                 json.dumps(r['repeated_stages'],ensure_ascii=False),json.dumps(r['termination_reasons'],ensure_ascii=False)] for r in stages['runs']]
    write('02_P0结构审计结果.md',f'''# P0 human-reference conversation-structure / dose audit

**零API完成6842场结构比较。结构差异表明咨询剂量、媒介和停止协议不同，不能构造成类人总分。** AnnoMI high/low保留分层；日语KokoroChat比短场中文模拟有明显不同的消息切分与会谈准入。

合并后患者turn中位数：AnnoMI high 26、low 11、KokoroChat 34，模拟六法10–16；六模拟条件完全相同患者回复的超额份额均为0，而reference约8%–11%，主要包括真人短促附和的重复。相对短回复（≤场内均长1/4）在reference约15%–30%，模拟条件为0%–1.6%。这支持“模拟会谈更短、回复长度更齐整”的结构描述；语言/媒介/准入规则差异阻止将其直接归因于患者质量。

{table(['条件','表示','场数','患者turn总数','医生turn总数','患者turn/场 中位[范围]','患者/医生文本比¹','短场<8','相对短回复¹','完全重复超额¹'],p0rows)}

¹比率按session→run等权，G1为5run等权；中位/范围为物理session描述；相对短回复≤本session均长1/4。重复归一化方法见实现说明。raw/merged均完整保存。中日英绝对字符阈值没有共同语义，不据此排序。

## 相对位置与简单模板提示

![session相对回复长度]({relative}/figures/p0_relative_length.png)

每条回复除以本session患者均长后，early/middle/late按观察session与run等权。患者/医生turn剂量和角色比见[结构图]({relative}/figures/p0_dose.png)；详细CV、≤5/≤10字符份额、相邻患者重复、重复12字符前缀和最高频前缀见[p0 CSV]({relative}/p0/)。词面重复是结构信号，不能独立推断不自然或模板语义。

## 真实停止、短场和阶段coverage

{table(['条件','run别名','不同阶段数','12阶段覆盖','缺失阶段','重复阶段','源termination reason'],stage_rows)}

G1源hist只发布transcript/session元数据，没有与baseline同构的termination reason，记unavailable；reference同样不补造停止原因。所有源reason/status/transition_action/treatment_completed保存在session_metrics与stage_coverage；短场照实保留。不同方法第12个物理session不能一概称疗程末期。

所有run共同可观察CBT阶段：`{', '.join(stages['common_stages'])}`。P1另给该交集敏感性；这是既有轨迹的描述，不重新对齐生成。

**解释：** KokoroChat连续同角色消息合并减少消息切分偏差；模拟数据基本按accepted回复给出整段话。即使合并后turn数或长度比接近，也不证明临床真实性。KokoroChat是受训咨询者角色扮演，且原研究有长度准入；AnnoMI是英语MI教学示范，本项目是同一中文CBT病例，媒介/语言/目标均有差异。
''')
    covrows=[[label(r['group']),f"{r['effective_sessions']}/{r['planned_sessions']}",r['outer_runs'],
              f"{r['valid_client_utterances']}/{r['utterances']}",f"{r['valid_pairs']}/{r['available_pairs']}",
              r['client_NA'],r['client_ambiguous'],r['therapist_NA'],r['therapist_ambiguous'],r['parsing_error'],r['pending'],percent(r['pair_coverage'])] for r in coverage]
    f1rows=[[label_name,c,number(v['precision']),number(v['recall']),number(v['f1']),v['support']]
            for label_name in ('client_talk_type','therapist_behavior') for c,v in cal[label_name]['per_class'].items()]
    condrows=[[label(r['group']),r['behavior']]+distrow(r)[1:] for r in conditional]
    jsdrows=[]
    for g in GROUPS:
        for b in protocol.BEHAVIOR:
            ds=[next(r for r in distances if r['group']==g and r['behavior']==b and r['reference']==ref) for ref in ('AnnoMI_high','AnnoMI_low')]
            jsdrows.append([label(g),b,number(ds[0]['jsd_bits']),number(ds[1]['jsd_bits']),ds[0]['n_sessions'],ds[0]['n_pairs'],f"{ds[0]['n_runs']}/{ds[0]['planned_runs']}"])
    weightedrows=[[label(r['group']),r['reference'],number(r['distance']),r['coverage_sufficient']] for r in weighted]
    phaserows=[[label(r['group']),r['phase']]+distrow(r)[1:] for r in phases]
    write('03_P1_AnnoMI过程验证结果.md',f'''# P1 AnnoMI human-referenced counseling-process fidelity

本结果只解释为 **counseling-process behavior 与 human-performed MI demonstration reference 的分布接近程度**。不构成真实临床CBT fidelity或治疗效果验证。

**主要结论：{reliability}**

## 固定评委校准

200个官方therapist→client对，固定分层样本，覆盖{read(output/'calibration_selection.json')['transcripts']}个transcript，Prompt与正式实验完全相同。patient talk-type macro-F1 **{number(cal['client_talk_type']['macro_f1'])}**；therapist behavior macro-F1 **{number(cal['therapist_behavior']['macro_f1'])}**。

{table(['标签任务','类别','precision','recall','F1','gold n'],f1rows)}

拒判/错误统计：client `{json.dumps(cal['client_talk_type']['abstention_counts'],ensure_ascii=False)}`；therapist `{json.dumps(cal['therapist_behavior']['abstention_counts'],ensure_ascii=False)}`。全200分母包含拒判、错误和pending，未通过丢弃难例提高F1。high/low分别校准见[calibration.json]({relative}/p1/calibration.json)。完整混淆矩阵保留在[CSV]({relative}/p1/calibration_confusion.csv)。

这里的parsing_error包含JSON语法、schema/status一致性和逐字evidence校验失败，不只指无法解析JSON。校准按官方患者类别的有效输出覆盖如下；因此不能把有效子集当作原参考自然分布。所有终态错误原因见[error_diagnostics.json]({relative}/p1/error_diagnostics.json)，被拒绝的原始自动提案仍保存在labels与抽查材料中，但没有进入任何概率/JSD。

{table(['quality','gold client','固定抽样n','有效输出n','终态错误n'],[[r['quality'],r['gold_client'],r['total'],r['valid'],r['terminal_error']] for r in errors['calibration_selection_bias']])}

![固定校准混淆矩阵]({relative}/figures/calibration_confusion.png)

上述数值只评估英语AnnoMI域内的分类可靠性；六组60条中文人工抽查材料已导出，尚未人工标注，不能声称已完成跨语言可靠性验证。未按校准结果改Prompt或重抽校准集。

## 有效分母、NA与coverage

{table(['条件','有效/计划session','outer run','有效/全部client','有效/可见pair','client NA','client ambiguous','医生NA','医生ambiguous','error','pending','pair覆盖'],covrows)}

G1另外有48条no_visible_therapist_context，医生NA不等于API解析错误；总体client分布可包含这些首条。完整target_NA/ambiguous、有效pair session数与分run格子见[coverage]({relative}/p1/coverage.csv)及[conditional]({relative}/p1/conditional.json)。reference直接使用官方标签：4817条client、4785个pair，其中high 4367、low 418；自然话语总数为change 1174、neutral 3102、sustain 541，下面概率按transcript等权，故不等于全局池化计数比例。

reference内部的run=`reference`是计算占位符，表中run=1不表示“只有一个人类样本”；人类reference的聚合单位是独立transcript。G1全局分布按5run等权；行为/位置格若缺少某run，仅描述可观察run子集并显示n/计划n，不填补缺格，也不给完整固定权重距离。

## 各方法change / neutral / sustain

{table(['条件','change','neutral','sustain','有效session','有效client','有效run'],[distrow(r) for r in distributions])}

![talk-type分布]({relative}/figures/p1_distributions.png)

## P(client talk type | preceding therapist behavior)

{table(['条件','前置医生主行为','change','neutral','sustain','有效session','有效pair','有效run'],condrows)}

## 与high / low reference的逐行为JSD

{table(['条件','医生行为','JSD high','JSD low','有效session','有效pair','有效/计划run'],jsdrows)}

JSD单位为log2 bits；0表示所观察条件分布相同，不代表治疗更好。稀疏格保留并显示n，缺失格不插值，不以自身医生行为占比加权掩盖协议差异。

![逐行为JSD]({relative}/figures/p1_conditional_jsd.png)

固定AnnoMI high behavior权重：`{json.dumps(read(output/'p1/fixed_behavior_weights.json')['weights'],ensure_ascii=False)}`。仅四格均达到≥3 session、≥10 pair且覆盖全部计划run时给描述性汇总；否则NA，未将剩余格重归一。

{table(['条件','reference','固定权重描述性距离','四格coverage足够'],weightedrows)}

## session内early / middle / late

{table(['条件','位置段','change','neutral','sustain','有效session','有效client','有效run'],phaserows)}

![session内语言变化]({relative}/figures/p1_within_session.png)

这是每场内部相对位置，不是疗程第几场，不把不同真实CBT阶段混同。两回复短场只落early/late；一回复场归middle；每阶段实际分母在表内。

共同CBT阶段敏感性保存在[common_stage_sensitivity.json]({relative}/p1/common_stage_sensitivity.json)，保留各行为分布/距离和覆盖，不用事后有利阶段替换主结果。

## 费用与人工材料

本次固定任务1589个，已回答{checks['answered']}，pending {checks['pending']}；共{usage['attempts']}次真实请求，已知费用¥{usage['known_cost_cny']:.6f}，未知费用attempt {usage['unknown_cost_attempts']}，总预算¥15。完整usage与重试保存在[费用目录]({relative}/usage_cost/)，所有原始API返回与采纳来源均可追溯。

六模拟条件各10条固定抽查，包含医生/患者原话、自动标签、目标与evidence：[Markdown]({relative}/spotcheck/samples.md)、[CSV]({relative}/spotcheck/samples.csv)。只生成材料，没有等待人工标注，也没有把待审核材料当作人工一致性证据。
''')
    g1=next(r for r in distributions if r['group']=='G1');high=next(r for r in distributions if r['group']=='AnnoMI_high');low=next(r for r in distributions if r['group']=='AnnoMI_low')
    write('04_论文结论与局限.md',f'''# 论文结论与局限

**主要结论：{reliability}**

## 可报告的结果

我们在不重新生成对话的条件下，完成了AnnoMI 133场、KokoroChat 6589场与六个模拟条件120场的结构/剂量审计，并对1389条模拟患者话语做固定DeepSeek非思考离线联合标注；1341条具有可见前置治疗师话语，另48条单独记录上下文缺失。AnnoMI high/low均保留为独立人类示范reference，没有混成唯一真人GT。

固定200对英语AnnoMI人工标签校准得到患者talk-type macro-F1={number(cal['client_talk_type']['macro_f1'])}、治疗师主行为macro-F1={number(cal['therapist_behavior']['macro_f1'])}。这是分类器可靠性测量；不等于中文CBT标签已经过人工验证。Prompt和样本在运行前冻结，没有按结果调参。

按session→run等权，G1的change/neutral/sustain为{' / '.join(percent((g1['distribution'] or {}).get(c)) for c in protocol.CLIENT)}；AnnoMI high为{' / '.join(percent((high['distribution'] or {}).get(c)) for c in protocol.CLIENT)}，low为{' / '.join(percent((low['distribution'] or {}).get(c)) for c in protocol.CLIENT)}。完整逐行为JSD、NA及coverage见P1报告。概率接近程度依赖前置治疗师行为、标签可靠性和有效样本覆盖，不能仅凭总体change更高/更低评定患者更像人。

建议论文表述：**“本分析提供模拟咨询过程行为与human-performed MI demonstration reference的描述性分布比较。经前置治疗师行为条件化后，逐行为JSD量化所观察到的change/neutral/sustain分布差异；该结果不能解释为真实临床CBT fidelity或治疗效果。”**

## 必须保留的局限

1. **reference身份与domain gap。** AnnoMI是人类MI教学示范；KokoroChat是受训咨询者角色扮演且有长度准入，不是真实抑郁患者CBT疗程。英语口语、日语线上消息、中文模型整段回复在媒介/语言/长度上不等值；本次未另取译本来扩大n。
2. **分类器误差与目标可见性。** 四类医生行为为主导类，混合行为可能不稳定；改变目标只来自固定有限上下文，远处目标可能遗漏。情绪/症状/附和不等于改变意愿；NA/ambiguous保留。英语校准不能替代中文独立双人标注。60条中文抽查尚未人工完成，中文迁移结论仍属探索性。
3. **重复与不确定性。** G1有5个outer run并等权；每个baseline仅1个R02 run，其12场是同一run内记录，不能用于方法级显著性或独立n=12。所有条件来自同一个病例，未验证其他患者分布。没有方法级p值或baseline伪置信区间。
4. **阶段与停止机制。** 保留短场、重复CBT阶段和缺失stage。相对位置late只指本场末尾，不是疗程完成；baseline真实停止字段直接保留，G1缺少同构原因时不推断。共同阶段敏感性只是可观察交集，不是随机配对试验。
5. **距离的描述性。** JSD对label误差和小格样本敏感；reference high/low质量不是患者类人程度/疗效等级。汇总距离只有预设coverage足够才给出，不重归一缺格，不把它命名为类人总分。
6. **既有baseline限制。** 本实验复用既有R02原文和source_map；RoleplayDoh运行中预算/check配置调整等历史限制继承已有R02报告。本次不通过筛场或重新生成修饰这些问题。

本次真实API已知费用¥{usage['known_cost_cny']:.4f}，pending {checks['pending']}。未扩展MR@20、state/action、receptivity或KokoroChat feedback prediction。没有下载权重、启动GPU服务或修改仿真默认参数。

## 未生成的图及原因

逐run/by_repeat和旧全图集汇报价值低；重复箱线/小提琴图与canonical图信息重复；方法级显著性及单run baseline置信区间不符合重复设计；跨系统时延与临床疗效缺少可比字段；跨语言绝对字符排名缺少等值性。六张canonical PNG回答剂量、相对回复长度、整体talk-type、条件JSD、session内部变化和校准误差六个不同问题。
''')
    return {'docs':str(docs),'checks':checks,'usage':usage,'canonical_figures':6,'spotcheck_samples':60}
