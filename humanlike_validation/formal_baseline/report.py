"""Complete run and human-likeness reports from frozen sources and real Judges."""
from collections import Counter,defaultdict
from datetime import datetime,timezone
import csv
import json
from pathlib import Path
from statistics import mean

from .prepare import DEFAULT,ROOT,EXPERIMENT,GROUPS,NAMES,OLD_HUB,OLD_AUX,read,save,sha
from .analysis import build_data,stats
from .run import verify_sources
from humanlike_validation import patienthub_eval as hub
from humanlike_validation.patienthub_analysis import LABELS as HUB_LABELS
from humanlike_validation.auxiliary_v3 import protocol

OUT=ROOT/'docs/02_实验分析与评估/类人验证/baseline_formal_5repeats_20261018'


def fmt(x,d=3):return 'NA' if x is None else f'{x:.{d}f}'
def pct(x):return 'NA' if x is None else f'{x:.1%}'
def ci(s):return 'NA' if s['mean'] is None else fmt(s['mean'])+(' ['+fmt(s['ci_low'])+', '+fmt(s['ci_high'])+']' if s['ci_low'] is not None else '')+(f" (n={s['n_outer_runs']})" if s['n_outer_runs']<5 else '')
def table(headers,rows):
    return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |',
        *['| '+' | '.join(str(v).replace('|','\\|').replace('\n','<br>') for v in row)+' |' for row in rows]])


def emit(out,name,rows):
    save(out/(name+'.json'),rows)
    if not rows:return
    keys=list(dict.fromkeys(k for r in rows for k in r))
    with (out/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.DictWriter(stream,fieldnames=keys);writer.writeheader()
        for r in rows:writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()})


FIGURES=[('runtime.png','生成会谈剂量与实际API费用，含失败重试'),
    ('patienthub_main.png','七项主要PatientHub构念及方法重复差异'),
    ('patienthub_observability.png','可观察性、NA、错误与事实coverage分别呈现'),
    ('ptc_valence_js.png','首8轮JS与Eeyore/HOPE参考依赖'),
    ('valence_trajectory.png','每个条件的逐位置效价分布与固定Eeyore参照'),
    ('valence_phases.png','early/middle/late效价组成'),
    ('valence_shift_variability.png','正负效价变化与相邻轮波动'),
    ('position_coverage.png','逐位置实际有效会谈数，避免后段存活偏差')]
OMITTED=[{'figure':'by_repeat/逐run和逐session整套图','reason':'汇报价值低，全部25run与300session原表保留，图只汇总条件'},
    {'figure':'额外总分柱图、雷达排名和重复JS图','reason':'构念不能合成总分，与已有图表重复'},
    {'figure':'因果优越性/临床疗效显著性和真人患者CI','reason':'历史生成环境不同，参考单位是发布片段且仅一个病例，不满足该设计'},
    {'figure':'新Static/State/Common-Case及量表疗效图','reason':'本轮未请求对应评分或没有同口径输入，不据此补造结果'}]


def plots(data,out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib import font_manager
    font=Path('/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf')
    if font.exists():font_manager.fontManager.addfont(str(font));plt.rcParams['font.family']=['DejaVu Sans',font_manager.FontProperties(fname=str(font)).get_name()]
    plt.rcParams.update({'axes.unicode_minus':False,'font.size':9})
    figures=out/'figures';figures.mkdir(exist_ok=True)
    save(out/'figure_manifest.json',{'canonical':[{'file':f,'question':q} for f,q in FIGURES],'omitted':OMITTED,
        'unit':'independent outer run; n=5 each synthetic condition; fixed published human fragments'})
    def finish(fig,name):fig.tight_layout();fig.savefig(figures/name,dpi=180,bbox_inches='tight');plt.close(fig)
    formal=GROUPS[3:];rr=data['runtime_runs']
    fig,axes=plt.subplots(1,2,figsize=(13,4))
    for ax,key,title in [(axes[0],'patient_turns','Accepted patient turns / 5 runs'),(axes[1],'cost_cny','Generation API CNY, including failed attempts')]:
        vals=[sum(r[key] for r in rr if r['baseline_id']==g) for g in formal]
        ax.bar([NAMES[g] for g in formal],vals,color='#5489ab');ax.tick_params(axis='x',rotation=15);ax.set_title(title)
    finish(fig,'runtime.png')
    ph=data['patienthub'];index={(r['group'],r['aspect']):r for r in ph['groups']}
    fig,ax=plt.subplots(figsize=(13,6));matrix=np.array([[index[g,a]['mean'] or np.nan for a in hub.ASPECT_IDS[:7]] for g in GROUPS])
    im=ax.imshow(matrix,vmin=1,vmax=5,cmap='YlGnBu',aspect='auto')
    for i in range(8):
        for j in range(7):ax.text(j,i,fmt(matrix[i,j],2) if np.isfinite(matrix[i,j]) else 'NA',ha='center',va='center',color='white' if matrix[i,j]>3.5 else 'black')
    ax.set_xticks(range(7),[HUB_LABELS[a] for a in hub.ASPECT_IDS[:7]],rotation=15,ha='right');ax.set_yticks(range(8),[NAMES[g]+' n=5' for g in GROUPS]);fig.colorbar(im,ax=ax,label='Session then outer-run equal mean; 1–5')
    finish(fig,'patienthub_main.png')
    fig,axes=plt.subplots(1,2,figsize=(13,5));names=[NAMES[g] for g in GROUPS]
    for ax,key,title in [(axes[0],'observable','Factual consistency: session outcome'),(axes[1],'coverage','Proposed fact coverage / 4 facts, run equal')]:
        if key=='coverage':ax.barh(names,[index[g,'factual_consistency']['mean_factual_coverage'] for g in GROUPS],color='#5489ab')
        else:
            left=np.zeros(8)
            for status,color in [('ok','#4e9b80'),('na','#b7b7b7'),('error','#c65b5b')]:
                vals=np.array([index[g,'factual_consistency'].get(status,0)/index[g,'factual_consistency']['sessions'] for g in GROUPS]);ax.barh(names,vals,left=left,color=color,label=status);left+=vals
            ax.legend()
        ax.set_xlim(0,1.03);ax.invert_yaxis();ax.set_title(title)
    finish(fig,'patienthub_observability.png')
    la=data['label_analysis'];align={(r['group'],r['kind'],r['reference']):r for r in la['alignment_groups']}
    fig,axes=plt.subplots(1,2,figsize=(14,5))
    for ax,kind in zip(axes,['ptc','valence']):
        for ref,offset,color in [('Eeyore',-.12,'#367aa8'),('HOPE',.12,'#b2733f')]:
            for i,g in enumerate(GROUPS):
                s=align[g,kind,ref]['turn1_8_js'];points=[r['turn1_8_js'] for r in la['alignment_run'] if r['group']==g and r['kind']==kind and r['reference']==ref]
                ax.scatter([i+offset]*len(points),points,s=12,alpha=.4,color=color)
                if s['mean'] is not None:
                    ax.errorbar(i+offset,s['mean'],yerr=[[s['mean']-s['ci_low']],[s['ci_high']-s['mean']]] if s['ci_low'] is not None else None,fmt='o',color=color,capsize=3,label=ref if i==0 else None)
        ax.set_xticks(range(8),[NAMES[g] for g in GROUPS],rotation=40,ha='right');ax.set_ylabel('Mean positional JS distance, natural log');ax.set_title('PTC supplementary' if kind=='ptc' else 'Direct Valence');ax.legend()
    finish(fig,'ptc_valence_js.png')
    colors={'positive':'#3b9e6b','neutral':'#999999','negative':'#ce6262'}
    trajectory=la['trajectory_groups']
    def prob(row,label):
        d=row['distribution'];return d[protocol.LABELS['valence'].index(label)] if d else np.nan
    fig,axes=plt.subplots(2,4,figsize=(17,7),sharey=True)
    for ax,g in zip(axes.flat,GROUPS):
        for label in ['positive','neutral','negative']:
            rows=[r for r in trajectory if r['group']==g and r['kind']=='valence'];ref=[r for r in trajectory if r['group']=='Eeyore' and r['kind']=='valence']
            ax.plot([r['patient_turn'] for r in rows],[prob(r,label) for r in rows],color=colors[label],label=label)
            ax.plot([r['patient_turn'] for r in ref],[prob(r,label) for r in ref],color=colors[label],ls='--',alpha=.5)
        ax.axvspan(8.5,16.5,alpha=.06,color='black');ax.set_title(NAMES[g]);ax.set_xlim(1,16);ax.set_ylim(0,1);ax.set_xlabel('Patient position')
    axes[0,0].legend(fontsize=8);finish(fig,'valence_trajectory.png')
    dynamics={r['group']:r for r in la['group_dynamics']};order=GROUPS+['Eeyore','HOPE']
    fig,axes=plt.subplots(1,3,figsize=(15,7),sharey=True)
    for ax,p in zip(axes,['early','middle','late']):
        left=np.zeros(len(order))
        for label in ['positive','neutral','negative']:
            vals=np.array([dynamics[g][p+'_'+label]['mean'] or 0 for g in order]);ax.barh([NAMES.get(g,g) for g in order],vals,left=left,color=colors[label],label=label);left+=vals
        ax.set_xlim(0,1);ax.set_title(p);ax.invert_yaxis()
    axes[0].legend();finish(fig,'valence_phases.png')
    fig,axes=plt.subplots(1,2,figsize=(14,5))
    for gidx,g in enumerate(GROUPS):
        for key,offset,color in [('delta_positive',-.1,colors['positive']),('delta_negative',.1,colors['negative'])]:
            if dynamics[g][key]['mean'] is not None:axes[0].scatter(gidx+offset,100*dynamics[g][key]['mean'],color=color,label=key if gidx==0 else None)
        for r in la['run_dynamics']:
            if r['group']==g and r.get('transition_rate') is not None:axes[1].scatter(gidx,r['transition_rate'],s=15,alpha=.5,color='#367aa8')
        if dynamics[g]['transition_rate']['mean'] is not None:axes[1].scatter(gidx,dynamics[g]['transition_rate']['mean'],s=45,color='#174967')
    axes[0].axhline(0,color='#777',lw=.6);axes[0].set_ylabel('Late − early (percentage points)');axes[0].legend()
    for ref,color in [('Eeyore','#3b9e6b'),('HOPE','#b2733f')]:axes[1].axhline(dynamics[ref]['transition_rate']['mean'],ls='--',label=ref,color=color)
    axes[1].set_ylabel('Adjacent valence label change rate');axes[1].legend()
    for ax in axes:ax.set_xticks(range(8),[NAMES[g] for g in GROUPS],rotation=40,ha='right')
    finish(fig,'valence_shift_variability.png')
    fig,ax=plt.subplots(figsize=(13,5));matrix=np.array([[next(r['n_t'] for r in trajectory if r['group']==g and r['kind']=='valence' and r['patient_turn']==t) for t in range(1,17)] for g in order]);im=ax.imshow(matrix,aspect='auto',cmap='Blues')
    for i in range(len(order)):
        for j in range(16):ax.text(j,i,str(matrix[i,j]),ha='center',va='center',fontsize=7,color='white' if matrix[i,j]>matrix.max()*.55 else 'black')
    ax.set_xticks(range(16),range(1,17));ax.set_yticks(range(len(order)),[NAMES.get(g,g) for g in order]);ax.set_xlabel('Patient position; pooled exposure counts, not independent samples');fig.colorbar(im,ax=ax);finish(fig,'position_coverage.png')


def runtime_report(data,audit,output,docs):
    runs=data['runtime_runs'];sessions=data['runtime_sessions'];experiment=Path(read(output/'manifest.json')['experiment'])
    rows=[];memory=[]
    for g in GROUPS[3:]:
        rr=[r for r in runs if r['baseline_id']==g];ss=[s for s in sessions if s['baseline_id']==g]
        reasons=Counter(s['reason'] for s in ss)
        rows.append({'baseline':g,'runs':len(rr),'sessions':len(ss),'patient_turns':sum(r['patient_turns'] for r in rr),
            'doctor_turns':sum(r['doctor_turns'] for r in rr),'api_calls':sum(r['api_calls'] for r in rr),'local_calls':sum(r['local_calls'] for r in rr),
            'cost_cny':sum(r['cost_cny'] for r in rr),'api_input_tokens':sum(r['api_tokens']['prompt'] for r in rr),
            'api_output_tokens':sum(r['api_tokens']['completion'] for r in rr),'validation_failures':sum(r['validation_failures'] for r in rr),
            'pending_attempts':sum(r['pending_attempts'] for r in rr),'unknown_cost_calls':sum(r['unknown_cost_calls'] for r in rr),
            'doctor_module_errors':sum(r['doctor_module_error_count'] for r in rr),
            'mean_flow_hours':mean(r['flow_seconds']/3600 for r in rr),'close_reasons':dict(reasons),
            'stay_meetings':sum(r['stay'] for r in rr),'treatment_completed_runs':sum(bool(r['treatment_completed']) for r in rr)})
        dd=[r for r in audit['memory']['doctor'].values() if r['baseline_id']==g]
        mm={'baseline':g,**{k:sum(r['totals'][k] for r in dd) for k in ['gate_calls','gate_true','retrieval_nonempty','summary_nonempty','injected','errors']}}
        followup=[s for r in dd for s in r['sessions'] if s['ordinal']>1]
        mm.update(followup_sessions=len(followup),followup_with_retrieval=sum(s.get('retrieval_nonempty',0)>0 for s in followup),
                  followup_with_injection=sum(s.get('injected',0)>0 for s in followup),followup_opener_injected=sum(s['opener_history_injected'] for s in followup))
        if g=='anna_base':
            pp=[r for r in audit['memory']['patient'].values() if r['baseline_id']==g]
            mm.update(patient_reports=sum(len(r['reports']) for r in pp),patient_response_recall=sum(r['response_recall'] for r in pp),
                      patient_old_session_recall=sum(r['response_old_session_recall'] for r in pp))
        memory.append(mm)
    emit(docs,'runtime_by_method',rows);emit(docs,'runtime_by_run',runs);emit(docs,'runtime_by_session',sessions);emit(docs,'memory_summary',memory)
    if 'generation_cost_by_purpose' in data:emit(docs,'generation_cost_by_purpose',data['generation_cost_by_purpose'])
    badge=read(experiment/'GENERATION_COMPLETE_AND_RELEASED.json');local_end=datetime.fromisoformat(badge['at']).astimezone(__import__('zoneinfo').ZoneInfo('Asia/Shanghai')).isoformat()
    text=['# 正式 baseline 5×5：完整运行报告','',f'报告日期：2026-10-19。完成时间（北京时间）：{local_end}。',
        '**25/25 个独立 run 全部完成，300 场物理会谈、4,187 条患者 accepted 回复；自有 GPU 清理验证通过。**',
        '',f'数据：`{experiment.relative_to(ROOT)}`。本报告全部从最终manifest、accepted transcript、逐调用费用回执及原生状态复算；未生成新对话。',
        '', '## 1. 设计、实现与版本边界','',
        '五方法各5个独立run，患者原生RNG种子42–46，固定同一林若宁起点病例、公共DoctorAdapter、最多12场物理会谈。该seed并不等于API承诺token级确定性；实际LLM采样参数以wire为准。12场完成不等于CBT十二阶段全部完成；是否推进仍按progress audit。Doctor公共实现/病例/患者核心源码身份一致；每种方法内部5次重复的路由/预算一致，允许RoleplayDoh方法本身的8192输出预算与专用check政策不同于其他方法。',
        '', '正式批次最初5 worker，按用户要求提升到15，使用3个Qwen端口18000/18002/18004按函数轮调及独立BGE端口18001；第二次恢复只接续5个PatientAct。Qwen3-8B为BF16、40960上下文，BGE-m3独立部署；权重、冻结配置、实际GPU卡号均在原conditions/deployment/attempt记录。Qwen/BGE是本地调用，不计API费。',
        '', 'RoleplayDoh从本批起统一完整25组112原则与已验证专用DeepSeek no-think check；draft仍本地Qwen，refine仍原DeepSeek thinking。PatientAct最初/首次恢复的JSON模式空白导致中断，10月19日仅Response传输改为官方beta JSON前缀v4，保持模型/thinking/high、原schema和5次上限。保留所有已接受前缀，故PatientAct存在明确的传输版本边界；不能描述为全批从首轮起使用单一JSON传输。具体时间、失败回执及诊断见[执行日志](FORMAL_EXECUTION_LOG.md)。',
        '', '## 2. 工作量与实际费用','',
        table(['方法','runs/会谈','患者/医生回复','DeepSeek调用','本地调用','API费用¥','API input/output tokens'],
          [[NAMES[r['baseline']],f"{r['runs']}/{r['sessions']}",f"{r['patient_turns']}/{r['doctor_turns']}",r['api_calls'],r['local_calls'],fmt(r['cost_cny'],4),f"{r['api_input_tokens']}/{r['api_output_tokens']} "] for r in rows]),
        '', f"正式生成已知费用合计 **¥{sum(r['cost_cny'] for r in rows):.6f}**；包括该run账本中的失败、重试和恢复调用，不把它们当新增患者样本。诊断probe与本轮后评价另有独立账本，不混入生成费用。费用未知调用{sum(r['unknown_cost_calls'] for r in rows)}，无回执的已开始调用{sum(r['pending_attempts'] for r in rows)}；这些情况不能假装费用为零。", 
        '', '具体费用缺口：最初整批被取消时留下2个本地请求、2个DeepSeek请求（MindVoyager R01医生生成、Roleplay R01 refine）无最终回执，另MindVoyager R03的医生Judge有1次API失败且usage未知。¥89.027380是账本已知金额，无法据此声称与服务商最终账单精确相等。上述请求均未被当成新accepted患者样本。',
        '', '逐run/session详表保留真实回执数、API/本地tokens、校验失败、重试及计时标记。累计flow时间是并行worker片段，不能相加当批次wall time；中断到人工恢复之间的等待也不能当推理时间。原process_outcomes对恢复run可能只含最后一次接续时长，因此不将该字段当完整run成本。',
        '',table(['方法','观测flow片段累计均值h/run','五run范围h','过程校验失败','最终Doctor module errors'],[[NAMES[g],fmt(mean(r['flow_seconds']/3600 for r in runs if r['baseline_id']==g)),f"{min(r['flow_seconds']/3600 for r in runs if r['baseline_id']==g):.3f}–{max(r['flow_seconds']/3600 for r in runs if r['baseline_id']==g):.3f}",sum(r['validation_failures'] for r in runs if r['baseline_id']==g),sum(r['doctor_module_error_count'] for r in runs if r['baseline_id']==g)] for g in GROUPS[3:]]),
        '', '首批启动为10月18日13:30，经历两次失败/人工恢复后，10月19日13:21释放GPU；跨日wall跨度包含等待和人工排障，不能当成连续占用GPU或API推理约24小时。各实际GPU部署/释放边界见执行日志和每次attempt的cleanup_result。RoleplayDoh约占已知生成费用64.9%，其完整原则check/refine链的输出量显著高于其他方法；`generation_cost_by_purpose.csv`给出actor/purpose、cache hit/miss、input/output/reasoning明细。',
        '', '## 3. 终止与阶段覆盖','',
        table(['方法','正常Doctor结束','患者要求停止','累计gate兜底','stay场数','治疗阶段完成run'],[[NAMES[r['baseline']],r['close_reasons'].get('doctor_terminate_after_utterance',0),r['close_reasons'].get('patient_requested_stop',0),r['close_reasons'].get('termination_gate_limit',0),r['stay_meetings'],r['treatment_completed_runs']] for r in rows]),
        '',f"最终审计覆盖25run/300场，协议/原生机制违规 **{len(audit['violations'])}**。逐accepted回复核对真实source、合法结构化输出、Selector策略枚举、非空turn_goal、停止信号、终止后不再请求患者及所需原生调用；过程内被拒绝的非法候选单独计数，不误当已接受非法行为。预算耗尽/模块异常是否存在以逐run/session表和原trace为准，不因分数高低判断fidelity。",
        '', '该“0违规”不表示过程中没有错误。最终有 **1次公共Doctor module error**：MindVoyager R05第1场的state_tracker未返回恰好五个D字段（`observable tracker must return exactly five D fields`）。原错误/配置内处理结果保留，该run也保留在主分析，不伪称25run都满足无异常的主生成条件；附带仅离线排除此run的敏感性，既不重跑也不择优取样。所有run的accepted_doctor_fallbacks及patient method_fallback_turns均为0。',
        '', '## 4. Doctor记忆链：真实取回与最终prompt注入','',
        table(['方法','gate调用/true','非空召回','非空摘要','实际注入','记忆错误'],[[NAMES[r['baseline']],f"{r['gate_calls']}/{r['gate_true']}",r['retrieval_nonempty'],r['summary_nonempty'],r['injected'],r['errors']] for r in memory]),
        '', '逐条验证保存会谈与当前run身份、召回Session严格早于当前、返回record等于本run持久化记录，摘要实际出现在对应最终Doctor prompt。不是只检查历史文件存在。详见`protocol_and_memory_audit.json`的25个run和逐history seq证据。',
        '',table(['方法','后续Session数','至少一次实际召回','至少一次实际注入','开场即有历史摘要'],[[NAMES[r['baseline']],r['followup_sessions'],r['followup_with_retrieval'],r['followup_with_injection'],r['followup_opener_injected']] for r in memory]),
        '', 'gate计数包括真实记录的恢复前尝试，因此MindVoyager为940次gate而939条患者原话，不能将额外一次尝试当新增样本。Anna五run共产生60个真实逐字report，684次response召回有记录，其中615次含更早的真实Session；响应prompt内逐条命中内容已核对。',
        '',f"历史存储有{len(audit['memory'].get('formatting_differences',[]))}处首尾空白差异：PatientAct R04第6场一条原话末尾空格被history formatter strip，文本内容仍完整，原accepted transcript未改写；不把该排版差异误判事实丢失。", 
        '', '## 5. 五个baseline复现核查','',
        table(['方法','状态','最终链路证据'],[
          ['Patient-Ψ','复现可信','原生患者生成和每场reset；无原生跨场记忆继续保持，不因披露少而人为添加。'],
          ['RoleplayDoh','复现可信；须说明后端适配','完整25组112原则，draft→check→refine；5次重复同一预算/check配置，原生有限pipeline和fallback保持。'],
          ['AnnaAgent-base','复现可信','真实会谈→逐字report→LanceDB→后续旧场召回→实际response prompt，五run独立核对。'],
          ['PatientAct','核心机制可信；披露传输修订','原行为节奏、信任更新、blocked只提示存在、不泄露原文；恢复原状态和accepted前缀，仅JSON封装/传输变化。'],
          ['MindVoyager','患者复现可信；1run公共Doctor异常','逐场turn_count与可见mask reset；原生动态mask生命周期保持，不额外统一跨场memory。R05公共state_tracker异常另列敏感性。']]),
        '', 'Anna旧场召回计数、60个真实report与逐response证据见memory_summary及完整审计。上述判断限于最终trace与既有reference-port审查，不是重新实现上游全部训练/数据条件，也不等同输出本身类人。',
        '', '## 6. 审计、复算与未生成图','',
        '本轮离线适配只修复两个汇总工程问题：不同方法的路由hash应在方法内重复间比较；多repeat memory audit需按run保存，避免同名方法覆盖前四次。评分prompt、标签、阈值、历史窗口、NLI和原validator均未修改。',
        '', '运行图见[工作量与费用](analysis_20261019/figures/runtime.png)，全部run、session、memory和费用统计见analysis_20261019的JSON/CSV；后评价报告见[类人验证分析](HUMANLIKENESS_COMPARISON_REPORT.md)。',
        '', table(['未生成图','原因'],[[x['figure'],x['reason']] for x in OMITTED])]
    return '\n'.join(text)+'\n'


def human_report(data,output,docs):
    ph=data['patienthub'];la=data['label_analysis'];cov=data['coverage'];m=read(output/'manifest.json')
    pindex={(r['group'],r['aspect']):r for r in ph['groups']};align={(r['group'],r['kind'],r['reference']):r for r in la['alignment_groups']};dyn={r['group']:r for r in la['group_dynamics']}
    new_ph=[r for r in ph['attempts'] if r['cohort']=='formal5'];new_labels=[r for r in data['label_attempts'] if r['cohort']=='formal5']
    actual=sum(r['cost_cny'] or 0 for r in new_ph+new_labels);counts=Counter(r['status'] for r in ph['summary']['session_aspects'] if r['group'] in GROUPS[3:])
    semantic=read(output/'source_semantic_review.json')
    save(docs/'source_semantic_review.json',semantic)
    coverage_rows=[]
    for g in GROUPS:
        cc=[c for c in cov if not c['reference'] and c['group']==g];elig=[c for c in cc if c['ptc_eligible']]
        coverage_rows.append({'group':g,'outer_runs':len({c['run'] for c in cc}),'raw_sessions':len(cc),'raw_turns':sum(c['patient_turns'] for c in cc),
            'eligible_sessions':len(elig),'eligible_turns':sum(c['patient_turns'] for c in elig),
            'excluded_sessions':len(cc)-len(elig),'excluded_turns':sum(c['patient_turns'] for c in cc if not c['ptc_eligible'])})
    emit(docs,'coverage',coverage_rows)
    contrasts=[];examples=[]
    for g in GROUPS[3:]:
        row={'group':g}
        for aid in hub.ASPECT_IDS:
            aa=pindex[g,aid]['mean'];bb=pindex['G1',aid]['mean']
            row['delta_G1_'+aid]=aa-bb if aa is not None and bb is not None else None
        for kind in ['ptc','valence']:
            a=align[g,kind,'Eeyore']['turn1_8_js']['mean'];b=align['G1',kind,'Eeyore']['turn1_8_js']['mean']
            row['delta_G1_'+kind+'_Eeyore_first8']=a-b if a is not None and b is not None else None
        contrasts.append(row)
    for g in GROUPS:
        for aspect in ['naturalness','emotional_depth']:
            candidates=[e for e in ph['evidence'] if e['group']==g and e['aspect']==aspect and e['status']=='ok']
            if candidates:examples.append(min(candidates,key=lambda e:(e['score'],e['session'])))
    emit(docs,'descriptive_contrasts_to_G1',contrasts);emit(docs,'review_examples_lowest_by_construct',examples)
    affected={r['run_id'] for r in data['runtime_runs'] if r['doctor_module_error_count']}
    sensitivity=[]
    for g in GROUPS[3:]:
        if not any(r['baseline_id']==g and r['run_id'] in affected for r in data['runtime_runs']):continue
        for aid in hub.ASPECT_IDS[:7]:
            values=[r['score_mean'] for r in ph['summary']['outer_run_aspects'] if r['group']==g and r['aspect']==aid and r['outer_run'] not in affected]
            sensitivity.append({'group':g,'kind':'patienthub','metric':aid,'main_all5':pindex[g,aid]['mean'],'sensitivity':stats(values)})
        for kind in ['ptc','valence']:
            for ref in ['Eeyore','HOPE']:
                values=[r['turn1_8_js'] for r in la['alignment_run'] if r['group']==g and r['kind']==kind and r['reference']==ref and r['run'] not in affected]
                sensitivity.append({'group':g,'kind':kind,'metric':ref+'_first8_js','main_all5':align[g,kind,ref]['turn1_8_js']['mean'],'sensitivity':stats(values)})
    emit(docs,'doctor_module_error_sensitivity',sensitivity)
    for name,rows in [('patienthub_group',ph['groups']),('patienthub_phase',ph['phases']),('patienthub_score_distribution',ph['score_distributions']),
        ('patienthub_session',ph['summary']['session_aspects']),('patienthub_run',ph['summary']['outer_run_aspects']),
        ('patienthub_evidence',ph['evidence']),('patienthub_attempt',ph['attempts']),('label_provenance',data['label_provenance']),
        ('label_errors',data['label_errors']),('label_attempt',data['label_attempts']),*la.items()]:emit(docs,name,rows)
    text=['# 正式5×5 baseline：PatientHub、PTC与Emotion类人验证分析','',
        '日期：2026-10-19。正式五baseline各5个outer runs，与0929 G1/G4/G7各5个存档run比较；不混旧pilot作为正式重复。',
        '', '**按最新方法：Emotion采用direct-Valence（三分类）与Emotional Distribution & Dynamics，PTC仅作supplementary互动风格分布；PatientHub九项分开报告，不建立类人总分。**',
        '', f"PatientHub的本轮Judge均值呈现明确的维度差异：MindVoyager自然度为{fmt(pindex['mindvoyager','naturalness']['mean'])}，0929三组为{min(pindex[g,'naturalness']['mean'] for g in GROUPS[:3]):.3f}–{max(pindex[g,'naturalness']['mean'] for g in GROUPS[:3]):.3f}；PatientAct自然度为{fmt(pindex['patientact','naturalness']['mean'])}、情绪深度为{fmt(pindex['patientact','emotional_depth']['mean'])}。这组会谈评分与下面的表达分布/动态是不同证据，需结合可观察性和Judge偏好解释。",
        '', f"**PTC与Emotion给出了不同方向的均值结果。** 对固定Eeyore参考，五baseline的PTC首8轮JS均值为{min(align[g,'ptc','Eeyore']['turn1_8_js']['mean'] for g in GROUPS[3:]):.3f}–{max(align[g,'ptc','Eeyore']['turn1_8_js']['mean'] for g in GROUPS[3:]):.3f}，0929三组为{min(align[g,'ptc','Eeyore']['turn1_8_js']['mean'] for g in GROUPS[:3]):.3f}–{max(align[g,'ptc','Eeyore']['turn1_8_js']['mean'] for g in GROUPS[:3]):.3f}；direct-Valence则分别为{min(align[g,'valence','Eeyore']['turn1_8_js']['mean'] for g in GROUPS[3:]):.3f}–{max(align[g,'valence','Eeyore']['turn1_8_js']['mean'] for g in GROUPS[3:]):.3f}与{min(align[g,'valence','Eeyore']['turn1_8_js']['mean'] for g in GROUPS[:3]):.3f}–{max(align[g,'valence','Eeyore']['turn1_8_js']['mean'] for g in GROUPS[:3]):.3f}。这里是本病例的点估计比较，不能将其解释为所有种子/患者上的显著优越性。",
        '', f"PatientAct的PTC距离为{fmt(align['patientact','ptc','Eeyore']['turn1_8_js']['mean'])}，同时full neutral为{pct(dyn['patientact']['full_neutral']['mean'])}、positive仅{pct(dyn['patientact']['full_positive']['mean'])}；RoleplayDoh full negative为{pct(dyn['roleplaydoh']['full_negative']['mean'])}。因此，PTC风格分布较近不能替代情绪表现和会谈自然度证据。",
        '', '## 1. 数据、Judge与统计单位','',
        f"新评分覆盖PatientHub 300场/2700项，PTC和Valence各{m['eligible_patient_turns']}条；0929已有180场PatientHub评分与最新PTC/Valence标签直接复用。真人参考保持原固定1/5分层抽样：ESC177、HOPE58、AnnoMI31，共266片段/3796患者turn（253个source:id_source簇），HOPE-only为58片段/1079turn。不重抽、不扩池、不重标，也不把该探索参考的结果称为整个Eeyore池的结果。", 
        '', 'PatientHub原v1.2.0九项rubric、按Consistency/Realism/教学效用三类请求、原完整会谈与画像、严格原文证据校验和每类至多2次尝试保持。PTC为P/T/C/F；直接Valence为positive/negative/neutral，原6/4条消息history窗口、≥8准入、eligible会谈全部患者turn标注、每任务至多2次尝试保持。',
        '', f"DeepSeek no-think明确发送thinking.disabled、temperature=0；每个原始响应核对实际model、reasoning_content及reasoning_tokens，异常则停止混用。新旧PatientHub fingerprint=`{ph['judge_fingerprint']}`，PTC/Valence fingerprint=`{data['label_judge_fingerprint']}`一致。它们代表请求/响应model别名与参数一致，API未提供可冻结权重版本，不能据此保证跨日期模型权重绝对不漂移。",
        '', '统计独立单位是outer run，每个synthetic条件真实n=5；先会谈等权，再run等权。均值区间用run bootstrap（20,000次，分析seed=20261019），不是把300场或4187条话语当独立患者。reference按固定发布片段等权，只作描述；source:id_source簇不等于独立患者。CI只反映这五个种子的运行差异，不含Judge系统误差或病例总体不确定性。',
        '', '## 主要发现与逐方法解释','',
        '各构念显示不同侧面，不能得出一个稳定的“总类人性冠军”。下表把五baseline相对0929 G1的差直接列出；PatientHub差值正向表示分数更高，JS差值负向表示该分布更接近固定参考，二者方向不同。这里只描述差异，不宣称因果或临床优越性。',
        '',table(['方法','Δ自然度','Δ情绪深度','Δ适当阻抗','ΔPTC JS','ΔValence JS'],[[NAMES[r['group']],fmt(r['delta_G1_naturalness']),fmt(r['delta_G1_emotional_depth']),fmt(r['delta_G1_appropriate_resistance']),fmt(r['delta_G1_ptc_Eeyore_first8']),fmt(r['delta_G1_valence_Eeyore_first8'])] for r in contrasts]),
        '', *[f"- **{NAMES[g]}**：PatientHub自然度{fmt(pindex[g,'naturalness']['mean'])}、情绪深度{fmt(pindex[g,'emotional_depth']['mean'])}；Eeyore Valence首8轮JS为{fmt(align[g,'valence','Eeyore']['turn1_8_js']['mean'])}，HOPE为{fmt(align[g,'valence','HOPE']['turn1_8_js']['mean'])}。全会谈negative比例{pct(dyn[g]['full_negative']['mean'])}、positive比例{pct(dyn[g]['full_positive']['mean'])}，early→late positive变化{fmt(100*dyn[g]['delta_positive']['mean']) if dyn[g]['delta_positive']['mean'] is not None else 'NA'} pp。应结合参考依赖、可观察性和原生行为解释这些维度，不用单一均值推断复现失败。" for g in GROUPS[3:]],
        '', 'PatientHub中的低情绪深度可以来自回避、简短或泛化表达，必须区分原方法本身的克制/阻抗和Judge对披露多寡的偏好；“更积极”与“变化更多”也不天然更类人。原生链核对与类人评分回答不同问题，本轮不会按分数回改患者机制。',
        '', '## 2. 覆盖与终态错误','',
        table(['条件','outer runs','原始场/turn','eligible场/turn','短会谈排除场/turn'],[[NAMES[r['group']],r['outer_runs'],f"{r['raw_sessions']}/{r['raw_turns']}",f"{r['eligible_sessions']}/{r['eligible_turns']}",f"{r['excluded_sessions']}/{r['excluded_turns']}"] for r in coverage_rows]),
        '', f"新PatientHub：ok={counts['ok']}、NA={counts['na']}、error={counts['error']}。新PTC/Valence终态错误共{sum(r['cohort']=='formal5' for r in data['label_errors'])}项，全部保留为NA，不增加尝试、不择优重抽、不以低分或离群值剔除。任何缺标签会使原要求完整的对应run/位置/全会谈距离保持NA；动态指标也不悄悄删掉失败会谈。", 
        '',table(['PatientHub构念','0929有效/NA/error','正式baseline有效/NA/error'],[[HUB_LABELS[a],*['/'.join(str(sum(pindex[g,a].get(status,0) for g in groups)) for status in ['ok','na','error']) for groups in [GROUPS[:3],GROUPS[3:]]]] for a in hub.ASPECT_IDS]),
        '', '## 3. PatientHub九项结果','',
        '表中为outer-run均值 [95% bootstrap区间]；前七项属于不同类人构念，后两项是辅助教学效用，不能相加。完整逐场/逐run状态、原文证据与采用attempt已导出。',
        '',table(['条件',*[HUB_LABELS[a] for a in hub.ASPECT_IDS[:7]]],[[NAMES[g],*[ci(pindex[g,a]) for a in hub.ASPECT_IDS[:7]]] for g in GROUPS]),
        '',table(['条件',*[HUB_LABELS[a] for a in hub.ASPECT_IDS[7:]]],[[NAMES[g],*[ci(pindex[g,a]) for a in hub.ASPECT_IDS[7:]]] for g in GROUPS]),
        '', '![PatientHub七项](analysis_20261019/figures/patienthub_main.png)',
        '',table(['条件','事实一致性ok/NA/error','提议事实coverage','七主项满分比例范围'],[[NAMES[g],f"{pindex[g,'factual_consistency'].get('ok',0)}/{pindex[g,'factual_consistency'].get('na',0)}/{pindex[g,'factual_consistency'].get('error',0)}",pct(pindex[g,'factual_consistency']['mean_factual_coverage']),f"{min(pindex[g,a]['score5_fraction'] or 0 for a in hub.ASPECT_IDS[:7]):.1%}–{max(pindex[g,a]['score5_fraction'] or 0 for a in hub.ASPECT_IDS[:7]):.1%}"] for g in GROUPS]),
        '', '事实coverage是原Judge对四条背景事实的提议披露覆盖，不是新增NLI确认；高分须结合可观察性和证据检查，NA是不可观察而非低分。满分集中也可能反映Judge的宽松/偏好与量表天花板，不能把五分等同真人水平。',
        '', f"例如Patient-Ψ与MindVoyager的提议事实coverage分别为{pct(pindex['patient_psi','factual_consistency']['mean_factual_coverage'])}、{pct(pindex['mindvoyager','factual_consistency']['mean_factual_coverage'])}，0929 G1/G7分别为{pct(pindex['G1','factual_consistency']['mean_factual_coverage'])}、{pct(pindex['G7','factual_consistency']['mean_factual_coverage'])}，但历史组的事实一致性均分更高。披露覆盖、已披露事实质量和Judge偏好必须分别讨论。",
        '', '原文核验材料按“每条件自然度/情绪深度最低有效分、并列按会谈ID”固定规则选取，不代表总体频率，也不改分。下表仅截短显示，完整原句、Judge理由和采用attempt在`review_examples_lowest_by_construct.csv`与逐aspect证据表。存在可定位引文并不自动证明Judge语义判断正确。',
        '',table(['条件/构念','会谈/分数','Judge采用的原文片段'],[[NAMES[e['group']]+'/'+HUB_LABELS[e['aspect']],e['session']+'/'+str(e['score']),('；'.join(v['quote'] for v in e['evidence'])[:120]+'…') if e['evidence'] else '无'] for e in examples]),
        '', '**语义有效性核查发现真实风险，原分数保持。** 原rubric明确“只披露一项也可5分、披露数量不影响分数”，但源文抽查中有以下理由把未写明的学校/同学细节或披露较少作为4分依据。这些不是程序引文错误，却可能混淆fidelity与coverage。因此不能仅凭历史组较高的事实一致性均值证明其更守病例。此为Codex按原文的定点复核，不是独立临床专家校准，也不能估计错误发生率。',
        '',table(['条件/会谈','保留分数','待校准的问题'],[[NAMES[e['group']]+'/'+e['session'],e['score_retained'],e['issue']] for e in semantic['factual_score_flags']]),
        '', '对照核查：MindVoyager R01第5场自然度理由提到英文“afterwards”，已确认它确实存在于患者m0012，不是Judge杜撰。PatientAct的模板开头和稀少情绪词也可在原文定位，但这仍不能替代对“合理克制”与“浅层表达”的独立语义校准。',
        '', '## 4. PTC与direct-Valence分布距离','',
        '距离为sqrt(JS divergence)，自然对数、无平滑；先每个患者位置分布比较，1–8位置距离等权平均为主，9–16仅实际risk set的观察性延伸，full先每会谈归一化再会谈等权。不是把所有turn汇池。距离小只说明该构念在此参考与窗口更接近，不是总类人性排名。',
        '',table(['条件','PTC Eeyore 1–8','PTC HOPE 1–8','Valence Eeyore 1–8','Valence HOPE 1–8'],[[NAMES[g],*[ci(align[g,k,r]['turn1_8_js']) for k in ['ptc','valence'] for r in ['Eeyore','HOPE']]] for g in GROUPS]),
        '',table(['条件','PTC Eeyore full','PTC HOPE full','Valence Eeyore full','Valence HOPE full'],[[NAMES[g],*[ci(align[g,k,r]['full_js']) for k in ['ptc','valence'] for r in ['Eeyore','HOPE']]] for g in GROUPS]),
        '', '![固定参考敏感性](analysis_20261019/figures/ptc_valence_js.png)',
        '', 'PTC是对Doctor提问、任务安排、CBT策略敏感的互动风格标签。C中的计划/新视角不等于positive情绪。旧ESC-first8和九类Emotion属于另一套历史协议，不拼入本次新版分数；旧0929同名目录的Qwen标签也未混用。',
        '', '## 5. Emotion：分布、会谈内变化与波动','',
        'early/middle/late按每场真实患者turn归一化中点三等分，不按CBT阶段，不跨场拼接；表格效价顺序为positive / neutral / negative。变化是表达标签变化，不是症状缓解。',
        '',table(['条件','early P/U/N','middle P/U/N','late P/U/N','Δpositive pp','Δnegative pp','相邻变化率','entropy bits'],[[NAMES.get(g,g),*[' / '.join(pct(dyn[g][p+'_'+l]['mean']) for l in ['positive','neutral','negative']) for p in ['early','middle','late']],fmt(100*dyn[g]['delta_positive']['mean']) if dyn[g]['delta_positive']['mean'] is not None else 'NA',fmt(100*dyn[g]['delta_negative']['mean']) if dyn[g]['delta_negative']['mean'] is not None else 'NA',pct(dyn[g]['transition_rate']['mean']),fmt(dyn[g]['entropy_bits']['mean'])] for g in GROUPS+['Eeyore','HOPE']]),
        '',table(['条件','前8轮直接N→P会谈率','早期持续转正','全negative会谈率','任意单标签会谈率'],[[NAMES.get(g,g),*[pct(dyn[g][k]['mean']) for k in ['first8_np','early_sustained_positive','all_negative','constant_label']]] for g in GROUPS+['Eeyore','HOPE']]),
        '', '![Valence轨迹](analysis_20261019/figures/valence_trajectory.png)',
        '', '![early/middle/late](analysis_20261019/figures/valence_phases.png)',
        '', '![实际risk set](analysis_20261019/figures/position_coverage.png)',
        '', '后段n_t下降会改变贡献会谈/贡献run组成；不补零、不复制前值，不将后段曲线解释成同一批患者的长期康复。相邻变化率与transition rate为同一指标，不重复计证据；entropy只反映标签分布丰富度，不包含顺序。快速转正诊断沿用既有规则，不因本次结果调整阈值。',
        '', '## 6. 运行条件与可解释边界','',
        '这是同一冻结病例下的描述性生成环境比较：0929 G1小镇CBT、G4咨询室CBT、G7去记忆条件与独立DoctorAdapter的五个患者方法有共同点，也有Doctor流程、环境和披露机会差异。n=5提升了本病例种子稳定性证据，不能代表多患者泛化，也不能把差异全部归因于患者方法或小镇机制。',
        '', 'Eeyore/HOPE参考跨语言、跨求助主题与咨询场景，并非同病例中文12阶段CBT匹配对照；固定抽样避免事后换参考，但不能消除域差异。严格JSON、引文定位和同Judge fingerprint是工程可追溯性，不是人工语义准确率或独立专家一致性验证。',
        '', 'PatientAct保留中断前accepted话语并在原run续接，JSON前缀v4是公开登记的传输修订；RoleplayDoh本批使用统一新check配置，原R02混合后端pilot未作为重复加入。本轮未按表现重新生成baseline、放宽Judge、改变标签/参考/窗口或事后筛除低分。',
        '', '**公共Doctor工程质量敏感性**：MindVoyager R05第1场出现1次state_tracker module error；主结果始终保留该run（n=5）。仅以预先存在的工程错误标记作为依据，附带排除此run后的n=4只读敏感性，不按评分高低决定排除。它不能替代主结果，也不能证明消除了全部历史协议差异。',
        '',table(['条件/指标','主结果n=5','排除有module error run后'],[[NAMES[r['group']]+'/'+(HUB_LABELS.get(r['metric'],r['metric'])),fmt(r['main_all5']),ci(r['sensitivity'])] for r in sensitivity]),
        '', '## 7. 实际请求与费用','',
        table(['新增评价','请求数（含重试）','input/output tokens','已知费用¥','no-think核验'],[
            ['PatientHub',len(new_ph),f"{sum(r['prompt_tokens'] or 0 for r in new_ph)}/{sum(r['completion_tokens'] or 0 for r in new_ph)}",fmt(sum(r['cost_cny'] or 0 for r in new_ph),6),sum(r['no_think_verified'] for r in new_ph)],
            *[[k,len([r for r in new_labels if r['kind']==k]),f"{sum(r['prompt_tokens'] or 0 for r in new_labels if r['kind']==k)}/{sum(r['completion_tokens'] or 0 for r in new_labels if r['kind']==k)}",fmt(sum(r['cost_cny'] or 0 for r in new_labels if r['kind']==k),6),sum(r['no_think_verified'] for r in new_labels if r['kind']==k)] for k in ['ptc','valence']]]),
        '',f"本轮新增评价已知费用合计 **¥{actual:.6f}**；历史0929/真人标签复用新增请求0、费用0。费用按原价格表区分cache hit/miss、input/output与请求时段；未知usage/费用保留预算预留，不按0处理。总硬上限¥50，实际请求/响应与费用回执位于独立输出目录。", 
        '', '## 8. 复算、原始证据与图表取舍','',
        f"评价产物：`{output.relative_to(ROOT)}`；本报告全部表格为`analysis_20261019/`的CSV/JSON，原文依据在PatientHub evidence与逐标签provenance；完整运行报告见[BASELINE_RUNTIME_REPORT.md](BASELINE_RUNTIME_REPORT.md)。",
        '', '只读重建：`python -m humanlike_validation.formal_baseline.run report`；原始文件hash与采用attempt会再次核对，不调用API、不改变原评分。',
        '',table(['未生成图','原因'],[[x['figure'],x['reason']] for x in OMITTED])]
    return '\n'.join(text)+'\n'


def build(output=DEFAULT):
    output=Path(output);data=build_data(output);OUT.mkdir(parents=True,exist_ok=True);docs=OUT/'analysis_20261019';docs.mkdir(exist_ok=True)
    audit=read(output/'protocol_and_memory_audit.json')
    plots(data,docs)
    run_text=runtime_report(data,audit,output,docs);human_text=human_report(data,output,docs)
    (OUT/'BASELINE_RUNTIME_REPORT.md').write_text(run_text,encoding='utf-8')
    (OUT/'HUMANLIKENESS_COMPARISON_REPORT.md').write_text(human_text,encoding='utf-8')
    for path,expected in read(output/'private/label_source_hashes.json').items():
        if sha(Path(path))!=expected:raise ValueError('adopted label/source changed during reporting')
    verify_sources(output)
    result={'at':datetime.now(timezone.utc).isoformat(),'runtime_report':str(OUT/'BASELINE_RUNTIME_REPORT.md'),
        'humanlikeness_report':str(OUT/'HUMANLIKENESS_COMPARISON_REPORT.md'),'figures':len(FIGURES),
        'protocol_violations':len(audit['violations']),'label_terminal_errors':len(data['label_errors']),
        'new_generation_calls':0,'source_hash_checks':'passed'}
    fresh=[r for r in data['patienthub']['attempts'] if r['cohort']=='formal5']+[r for r in data['label_attempts'] if r['cohort']=='formal5']
    manifest={**result,'groups':GROUPS,'independent_runs_per_synthetic_group':5,'patienthub_sessions':480,
        'new_judge_requests':len(fresh),'verified_no_think_requests':sum(r['no_think_verified'] for r in fresh),
        'known_new_judge_cost_cny':sum(r['cost_cny'] or 0 for r in fresh),'unknown_cost_requests':sum(r['cost_cny'] is None for r in fresh),
        'generation_manifest_sha256':sha(EXPERIMENT/'experiment_manifest.json'),
        'analysis_code_sha256':{str(p.relative_to(ROOT)):sha(p) for p in Path(__file__).parent.glob('*.py')},
        'report_sha256':{p.name:sha(p) for p in [OUT/'BASELINE_RUNTIME_REPORT.md',OUT/'HUMANLIKENESS_COMPARISON_REPORT.md']},
        'figure_sha256':{p.name:sha(p) for p in (docs/'figures').glob('*.png')},
        'limitations':['single frozen case; different historical generation environments','unversioned remote Judge model alias',
            'PatientAct JSON-prefix transport revision','one retained MindVoyager Doctor tracker error; n4 sensitivity',
            'source-only semantic flags; no independent expert calibration','fixed source-stratified fifth reference; fragments are not patients']}
    save(docs/'report_manifest.json',manifest)
    save(output/'REPORTS_COMPLETE.json',result);save(output/'pipeline_status.json',{'phase':'reports_complete',**result})
    return result
