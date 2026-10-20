"""Publish an audited report for the completed frozen auxiliary v3 experiment.

Read-only towards API inputs and answers. No model clients or scoring changes.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
from statistics import mean, median
import shutil
from zoneinfo import ZoneInfo

from humanlike_validation.auxiliary_v3 import protocol
from humanlike_validation.auxiliary_v3.study import ROOT, DEFAULT, read, save, sha, digest, verify, iter_tasks
from humanlike_validation.auxiliary_v3.analysis import summarize, csv_write, common_metrics
from humanlike_validation.auxiliary_v3.runner import identity, request, cost

REPORT_ROOT=ROOT/'docs/02_实验分析与评估/类人验证/auxiliary_v3_experiment_results_20261017'
ORDER=['G1','G4','G7','patient_psi','roleplaydoh','anna_base','patientact','mindvoyager']
NAMES={'G1':'0929 G1','G4':'0929 G4','G7':'0929 G7','patient_psi':'Patient-Ψ',
    'roleplaydoh':'RoleplayDoh','anna_base':'AnnaAgent-base','patientact':'PatientAct','mindvoyager':'MindVoyager'}
METRICS=['profile_fidelity','case_coverage','contradiction_rate_comparable','unsupported_extension_turn_rate','profile_relevant_turn_rate']


def fmt(v, digits=4):return 'NA' if v is None else f'{v:.{digits}f}'
def pct(v):return 'NA' if v is None else f'{v:.1%}'
def table(headers,rows):
    return ['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,r))+' |' for r in rows]
def avg(v):
    x=[n for n in v if n is not None];return mean(x) if x else None

def quantile(values,p):return sorted(values)[int((len(values)-1)*p)] if values else None

def relative_link(path):return str(Path(path).relative_to(ROOT))


def audit(bundle):
    """Recheck answer/raw-response/usage/cost provenance without spending API calls."""
    bundle=Path(bundle)
    if (bundle/'RECOVERY_PROVENANCE.json').exists():
        from humanlike_validation.auxiliary_recovery_report import audit_recovered
        return audit_recovered(bundle)
    verify(bundle);mapping=read(bundle/'private/task_map.json');facts=read(bundle/'facts.json')['facts']
    metadata=read(bundle/'judge_metadata.json');config=read(bundle/'config.json');pricing=read(bundle/'pricing.json');coverage=read(bundle/'private/coverage.json')
    by_session={r['id']:r for r in coverage}; tasks={t['id']:t for t in iter_tasks(bundle)}
    counts=defaultdict(Counter);groups=defaultdict(Counter);answers={};error_rows=[]
    quotes=Counter();judged_extensions=0
    for tid,info in mapping.items():
        path=bundle/'answers'/f'{tid}.json'
        if not path.exists():raise ValueError('cannot publish final report with pending tasks')
        a=read(path);session=by_session[info['session']];kind=info['kind'];group=session.get('group','human_'+session.get('source',''))
        counts[kind][a['status']]+=1;groups[group][kind+'_'+a['status']]+=1
        if a['status']=='ok':
            e=read(bundle/'transport'/tid/f"attempt_{a['attempt']}.json")
            if not e.get('no_think_verified') or e.get('judge_fingerprint')!=metadata['fingerprint']:
                raise ValueError('answer provenance mismatch')
            if identity(e['response'],config)!=metadata['identity'] or e['request']!=request(tasks[tid],config):
                raise ValueError('raw model or request parameters do not match frozen protocol')
            value=protocol.strict_json(e['response']['choices'][0]['message']['content'])
            protocol.validate(value,kind,tasks[tid]['current'],facts)
            if value!=a['response'] or value!=e['validated']:raise ValueError('raw/validated/answer mismatch')
            if kind=='common_case':
                alignment=protocol.align_evidence(value,tasks[tid]['current'])
                if alignment!=e.get('evidence_alignment'):raise ValueError('evidence alignment mismatch')
                for item in alignment:
                    quotes.update(x['match'] for x in item['spans'])
                judged_extensions+=len(value['unsupported_extension'])
            answers[tid]=value
        else:
            errors=[]
            for path in sorted((bundle/'transport'/tid).glob('attempt_*.json')):
                e=read(path);errors.append(e.get('error') or e.get('protocol_error') or 'interrupted')
            error_rows.append({'task_id':tid,'kind':kind,'group':group,**info,'errors':errors})
    calls=[];usage=Counter();unknown_cost=0;actual_cost=0;latencies=[];actual_models=Counter();retry_kinds=Counter();error_types=Counter()
    for path in sorted((bundle/'transport').rglob('attempt_*.json')):
        e=read(path);u=e.get('usage') or {};raw=e.get('response') or {}
        info=mapping[e['task_id']];ss=by_session[info['session']]
        if raw and e.get('cost_cny') is not None:
            recomputed=cost(raw,e['started_at'],pricing)
            if recomputed is None or abs(recomputed-e['cost_cny'])>1e-8:raise ValueError('saved cost differs from frozen-price recomputation')
        scope='reference_'+ss['source'] if ss['reference'] else 'agent_'+e['kind']
        if e.get('cost_cny') is None:unknown_cost+=1
        else:actual_cost+=e['cost_cny']
        for k in ['prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens']:
            usage[k]+=u.get(k) or 0
        reason=(u.get('completion_tokens_details') or {}).get('reasoning_tokens')
        if reason is not None:usage['reasoning_tokens_reported']+=reason;usage['reasoning_count_available_calls']+=1
        actual_models[raw.get('model') or 'unavailable']+=1
        if e['attempt']>1:retry_kinds[e['kind']]+=1
        if e.get('error'):error_types[e['error']]+=1
        latency=None
        if e.get('started_at') and e.get('finished_at'):
            latency=(datetime.fromisoformat(e['finished_at'])-datetime.fromisoformat(e['started_at'])).total_seconds()
            latencies.append(latency)
        calls.append({'task_id':e['task_id'],'kind':e['kind'],'scope':scope,'attempt':e['attempt'],
            'response_model':raw.get('model'),'input_tokens':u.get('prompt_tokens'),'output_tokens':u.get('completion_tokens'),
            'cache_hit_tokens':u.get('prompt_cache_hit_tokens'),'cache_miss_tokens':u.get('prompt_cache_miss_tokens'),
            'cost_cny':e.get('cost_cny'),'error':e.get('error'),'protocol_error':e.get('protocol_error'),
            'no_think_verified':e.get('no_think_verified',False),'source':str(path.relative_to(bundle)),
            'latency_seconds':latency})
    scopes=[]
    for scope in ['agent_ptc','agent_valence','agent_common_case','reference_ESC','reference_HOPE','reference_AnnoMI']:
        rr=[r for r in calls if r['scope']==scope]
        scopes.append({'scope':scope,'requests':len(rr),'input_tokens':sum(r['input_tokens'] or 0 for r in rr),
            'output_tokens':sum(r['output_tokens'] or 0 for r in rr),'cache_hit_tokens':sum(r['cache_hit_tokens'] or 0 for r in rr),
            'cache_miss_tokens':sum(r['cache_miss_tokens'] or 0 for r in rr),
            'known_cost_cny':sum(r['cost_cny'] or 0 for r in rr),'unknown_cost_calls':sum(r['cost_cny'] is None for r in rr)})
    return {'answer_counts':{k:dict(v) for k,v in counts.items()},'group_counts':{k:dict(v) for k,v in groups.items()},
        'usage':dict(usage),'requests':len(calls),'retry_counts':dict(retry_kinds),'error_types':dict(error_types),
        'known_cost_cny':actual_cost,'unknown_cost_calls':unknown_cost,'actual_models':dict(actual_models),
        'evidence_fragment_matches':dict(quotes),'judge_metadata':metadata,
        'latency_seconds':{'median':median(latencies) if latencies else None,'p95':quantile(latencies,.95)},
        'terminal_errors':error_rows,'scopes':scopes},answers,calls


def observed_diagnostics(bundle,answers):
    """Supplementary successful-turn diagnostics; never overwrite strict primary NA."""
    coverage=read(bundle/'private/coverage.json');tm=read(bundle/'private/task_map.json');facts=read(bundle/'facts.json')['facts']
    indexed={(tm[tid]['session'],tm[tid]['patient_turn']):v for tid,v in answers.items() if tm[tid]['kind']=='common_case'}
    by_run=defaultdict(list)
    for s in coverage:
        if not s['reference']:by_run[s['run']].append(s)
    rows=[]
    for run,ss in by_run.items():
        all_rows=[indexed.get((s['id'],t)) for s in ss for t in range(1,s['patient_turns']+1)]
        valid=[r for r in all_rows if r is not None]
        m=common_metrics(valid,facts)
        rows.append({'group':ss[0]['group'],'run':run,'expected_turns':len(all_rows),'valid_turns':len(valid),
            'annotation_valid_fraction':len(valid)/len(all_rows) if all_rows else None,
            'supported_observed':m['supported_fact_turns'],'contradicted_observed':m['contradicted_fact_turns'],
            'observed_only_fidelity':m['profile_fidelity'],'covered_observed':len(m['covered_fact_ids']),
            'fixed_facts':m['fixed_gt_facts'],'observed_coverage_lower_bound':len(m['covered_fact_ids'])/m['fixed_gt_facts'],
            'relevant_observed':m['profile_relevant_turns'],'relevant_among_valid':m['profile_relevant_turn_rate'],
            'unsupported_extension_turns_observed':m['unsupported_extension_turns'],
            'unsupported_extension_among_valid':m['unsupported_extension_turn_rate'],
            'interpretation':'successful-turn descriptive diagnostic; not complete-run primary score when any turn failed'})
    grouped=[]
    for group in ORDER:
        rr=[r for r in rows if r['group']==group]
        if not rr:continue
        grouped.append({'group':group,'outer_runs':len(rr),
            'expected_turns':sum(r['expected_turns'] for r in rr),'valid_turns':sum(r['valid_turns'] for r in rr),
            'supported_observed':sum(r['supported_observed'] for r in rr),'contradicted_observed':sum(r['contradicted_observed'] for r in rr),
            **{k:avg(r[k] for r in rr) for k in ['observed_only_fidelity','observed_coverage_lower_bound','relevant_among_valid','unsupported_extension_among_valid']}})
    return rows,grouped


def plan_figures(output):
    plan={'canonical_figures':[
        {'file':'ptc_valence_first8_distance.png','question':'Eeyore和HOPE参考下各条件早段分布距离是否一致？'},
        {'file':'turn_position_distance.png','question':'位置1–16距离怎样变化，后段是否出现观察样本减少？'},
        {'file':'common_case_metrics.png','question':'严格主指标的Fidelity/Coverage及相关表达与扩展比例如何并列？'},
        {'file':'common_case_fact_coverage.png','question':'哪些固定事实在各条件的成功标注中实际出现？含失败run时只解释为观察下界。'}],
        'omitted':[
            {'type':'by_repeat / per-run figure expansion','reason':'单个repeat不构成独立方法比较；逐run数值保留CSV'},
            {'type':'duplicate full-dialogue bars and legacy nine-emotion charts','reason':'full结果用表，与主图重复；旧九类Emotion不属于新Valence'},
            {'type':'CI/significance and combined-score ranking','reason':'单病例、baseline每法仅1个outer run，无方法层推断设计；两指标不合成总分'},
            {'type':'clinical diagnosis, CBT-specific reference stratification and individual-human trajectories','reason':'缺乏可靠临床/疗法元数据，发布片段不能当独立患者'}]}
    save(output/'FIGURE_PLAN.json',plan);return plan


def render_figures(output,result,coverage,facts):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    import numpy as np
    fonts=[f.name for f in font_manager.fontManager.ttflist]
    plt.rcParams['font.family']='DejaVu Sans'
    cjk=next((font_manager.FontProperties(family=n) for n in ['Noto Sans CJK SC','Noto Sans CJK JP','WenQuanYi Zen Hei','Droid Sans Fallback'] if n in fonts),None)
    plt.rcParams['axes.unicode_minus']=False
    folder=output/'figures';folder.mkdir(exist_ok=True)
    def finish(fig,name):fig.tight_layout();fig.savefig(folder/name,dpi=180,bbox_inches='tight');plt.close(fig)
    xx=np.arange(len(ORDER));color={'Eeyore':'#3268a8','HOPE':'#e69733'}
    fig,axes=plt.subplots(1,2,figsize=(14,5))
    for ax,kind in zip(axes,['ptc','valence']):
        for j,ref in enumerate(['Eeyore','HOPE']):
            vals=[]
            for group in ORDER:
                r=next(r for r in result['psi_group'] if (r['reference'],r['kind'],r['group'])==(ref,kind,group))
                vals.append(r['mean_js_distance_ln'])
            ax.bar(xx+(j-.5)*.36,[float('nan') if v is None else v for v in vals],width=.35,label=ref,color=color[ref])
        ax.set_xticks(xx,[NAMES[g] for g in ORDER],rotation=45,ha='right');ax.set_ylabel('Mean JS distance, natural log');ax.set_title(kind+' · patient turns 1–8');ax.legend();ax.set_ylim(0,.85)
    finish(fig,'ptc_valence_first8_distance.png')
    fig,axes=plt.subplots(2,2,figsize=(14,9),sharex=True,sharey=True)
    for i,kind in enumerate(['ptc','valence']):
        for j,ref in enumerate(['Eeyore','HOPE']):
            ax=axes[i,j]
            for group in ORDER:
                yy=[avg(r['js_distance_ln'] for r in result['trajectories'] if (r['reference'],r['kind'],r['group'],r['patient_turn'])==(ref,kind,group,t)) for t in range(1,17)]
                ax.plot(range(1,17),[float('nan') if v is None else v for v in yy],marker='.',label=NAMES[group],linewidth=1.3)
            ax.axvline(8.5,color='grey',linestyle='--',linewidth=.8);ax.set_title(kind+' / '+ref);ax.set_xticks(range(1,17));ax.set_ylim(0,.85)
            if i==1:ax.set_xlabel('Patient turn (observed sessions only)')
            if j==0:ax.set_ylabel('Run-equal JS distance')
    axes[0,1].legend(fontsize=8,ncol=2);finish(fig,'turn_position_distance.png')
    any_complete=any(r['window']=='all_sessions' and r['dimension']=='main' and r['status']=='ok' for r in result['common_case_run'])
    if not any_complete:
        fig,ax=plt.subplots(figsize=(12,5))
        for i,group in enumerate(ORDER):
            rr=[r for r in result['common_case_run'] if r['group']==group and r['window']=='all_sessions' and r['dimension']=='main']
            total=sum(r['total_turns'] for r in rr);valid=sum(r['valid_turns'] for r in rr)
            value=valid/total if total else 0
            ax.bar(i,value,color='#d28a3b');ax.text(i,value+.025,f'{valid}/{total}',ha='center',fontsize=9)
        ax.set_ylim(0,1.1);ax.set_xticks(xx,[NAMES[g] for g in ORDER],rotation=40,ha='right')
        ax.set_ylabel('Valid common-case annotations / expected turns')
        ax.set_title('Annotation coverage · all strict complete-run metrics are NA')
        finish(fig,'common_case_metrics.png')
    else:
        fig,axes=plt.subplots(2,2,figsize=(14,9))
        for ax,key,title in zip(axes.flat,['profile_fidelity','case_coverage','unsupported_extension_turn_rate','profile_relevant_turn_rate'],
                ['Profile Fidelity (strict)','Case Coverage (strict)','Unsupported-extension turns / total (strict)','Profile-relevant turns / total (strict)']):
            for i,group in enumerate(ORDER):
                vv=[r[key] for r in result['common_case_run'] if r['group']==group and r['window']=='all_sessions' and r['dimension']=='main' and r[key] is not None]
                if vv:
                    ax.bar(i,mean(vv),color='#4c87ad',alpha=.8);ax.scatter([i]*len(vv),vv,s=14,color='black',zorder=3)
                else:ax.text(i,.03,'NA',ha='center',fontsize=9,color='darkred')
            ax.set_title(title);ax.set_ylim(0,1.05);ax.set_xticks(xx,[NAMES[g] for g in ORDER],rotation=45,ha='right')
        finish(fig,'common_case_metrics.png')
    matrix=[]
    for f in facts:
        line=[]
        for group in ORDER:
            rr=[r for r in result['common_case_run'] if r['group']==group and r['window']=='all_sessions' and r['dimension']==f['dimension']]
            line.append(sum(f['id'] in r['covered_fact_ids'] for r in rr)/len(rr) if rr else float('nan'))
        matrix.append(line)
    fig,ax=plt.subplots(figsize=(12,8));im=ax.imshow(matrix,vmin=0,vmax=1,cmap='Blues',aspect='auto')
    for i,row in enumerate(matrix):
        for j,v in enumerate(row):ax.text(j,i,f'{v:.0%}' if np.isfinite(v) else 'NA',ha='center',va='center',fontsize=8,color='white' if v>.65 else 'black')
    ax.set_xticks(xx,[NAMES[g] for g in ORDER],rotation=40,ha='right');ax.set_yticks(range(len(facts)))
    labels=[f['id'].replace('18','十八') for f in facts] if cjk else [f.get('legacy_id',f['id']) for f in facts]
    ax.set_yticklabels(labels,fontproperties=cjk)
    ax.set_title('Observed supporting runs / all runs · lower bound if annotation failed')
    fig.colorbar(im,ax=ax,label='Fraction of outer runs with observed support');finish(fig,'common_case_fact_coverage.png')


def early_distribution(result,kind,group=None,reference='Eeyore'):
    labels=protocol.LABELS[kind]
    if group is None:
        row=next(r for r in result['human_reference'] if r['reference']==reference and r['kind']==kind)
        dd=[t['distribution'] for t in row['turns'][:8]]
        return ([mean(d[i] for d in dd) for i in range(len(labels))] if all(d is not None for d in dd) else None),1
    runs=defaultdict(list)
    for row in result['trajectories']:
        if row['kind']==kind and row['group']==group and row['reference']=='Eeyore' and row['patient_turn']<=8:
            runs[row['run']].append(row['agent_distribution'])
    good=[]
    for dd in runs.values():
        if len(dd)==8 and all(d is not None for d in dd):good.append([mean(d[i] for d in dd) for i in range(len(labels))])
    return ([mean(d[i] for d in good) for i in range(len(labels))] if good else None),len(good)


def publish(bundle=DEFAULT,output=REPORT_ROOT):
    bundle=Path(bundle);output=Path(output)
    state=summarize(bundle)
    if state['pending']:raise ValueError('experiment is still running; no final report published')
    output.mkdir(parents=True,exist_ok=True)
    result=read(bundle/'analysis/results.json');coverage=read(bundle/'private/coverage.json');facts=read(bundle/'facts.json')['facts']
    manifest=read(bundle/'manifest.json');sampling=read(bundle/'reference_sampling.json')
    audit_result,answers,calls=audit(bundle);obs_runs,obs_groups=observed_diagnostics(bundle,answers)
    recovered=(bundle/'RECOVERY_PROVENANCE.json').exists()
    for path in (bundle/'analysis').iterdir():
        if path.is_file():shutil.copyfile(path,output/path.name)
    for name in ['manifest.json','reference_sampling.json','facts.json','pricing.json','config.json','budget.json','JUDGING_COMPLETE.json','EXECUTION_AUTHORIZATION.json']:
        shutil.copyfile(bundle/name,output/name)
    if recovered:
        shutil.copyfile(bundle/'RECOVERY_PROVENANCE.json',output/'RECOVERY_PROVENANCE.json')
        parent=Path(read(bundle/'RECOVERY_PROVENANCE.json')['recovery_bundle'])
        for name in ['RECOVERY_PLAN.json','RECOVERY_EXECUTION_AUTHORIZATION.json','failure_diagnostics.json','RECOVERY_DIAGNOSIS_AND_BUDGET.md']:
            if (parent/name).exists():shutil.copyfile(parent/name,output/name)
        shutil.copyfile(parent/'budget.json',output/'recovery_budget.json')
        (output/'recovery_protocol').mkdir(exist_ok=True)
        shutil.copyfile(parent/'recovery_code.py',output/'recovery_protocol/auxiliary_v3_recovery.py')
        shutil.copyfile(Path(__file__).with_name('auxiliary_recovery_report.py'),output/'recovery_protocol/auxiliary_recovery_report.py')
    (output/'protocol').mkdir(exist_ok=True)
    for name in ['protocol.py','study.py','runner.py','analysis.py']:
        shutil.copyfile(bundle/'private'/name,output/'protocol'/name)
    save(output/'execution_audit.json',audit_result)
    save(output/'observed_only_diagnostics.json',{'run':obs_runs,'group':obs_groups,'note':'Does not replace strict complete-run primary scores. Coverage here is an observed lower bound if any annotation failed.'})
    csv_write(output/'observed_only_run_diagnostics.csv',obs_runs);csv_write(output/'observed_only_group_diagnostics.csv',obs_groups)
    csv_write(output/'api_usage_cost.csv',calls);csv_write(output/'processing_errors.csv',audit_result['terminal_errors'])
    task_map=read(bundle/'private/task_map.json');by_session={r['id']:r for r in coverage}
    error_by_id={r['task_id']:r['errors'] for r in audit_result['terminal_errors']}
    with (output/'turn_annotations.jsonl').open('w',encoding='utf-8') as f:
        for task in iter_tasks(bundle):
            info=task_map[task['id']];ss=by_session[info['session']]
            value=answers.get(task['id'])
            row={'task_id':task['id'],**info,'reference':ss['reference'],
                'group_or_source':ss.get('group',ss.get('source')),'run':ss['run'],
                'session_ordinal':ss['ordinal'],'current_patient_turn':task['current'],
                'status':'ok' if value is not None else 'error','annotation':value,
                'processing_errors':error_by_id.get(task['id'],[])}
            f.write(json.dumps(row,ensure_ascii=False)+'\n')
    plan=plan_figures(output)
    if not any(r['complete_runs'] for r in result['common_case_group']):
        plan['canonical_figures'][2]['question']='严格主指标没有完整run时，展示每条件的标注有效率；所有NA仍保留在结果表。'
        plan['omitted'].append({'type':'empty strict Common-Case score panels','reason':'无完整run，改用处理有效率图说明缺失机制，不画空白高分图'})
        save(output/'FIGURE_PLAN.json',plan)
    render_figures(output,result,coverage,facts)
    cm={r['group']:r for r in result['common_case_group']};og={r['group']:r for r in obs_groups}
    main=[r for r in result['common_case_run'] if r['window']=='all_sessions' and r['dimension']=='main']
    ref_rows=[r for r in coverage if r['reference'] and r['selected_for_annotation']]
    agent_rows=[r for r in coverage if not r['reference']]
    complete=read(bundle/'JUDGING_COMPLETE.json');started=read(bundle/'EXECUTION_AUTHORIZATION.json')['authorized_at']
    local=lambda t:datetime.fromisoformat(t).astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S %Z')
    lines=['# PSI-Bench-derived PTC / Valence 与 Common-Case Fidelity & Coverage 实验报告','',
        f"完成状态：**{result['status']}**。预计 {manifest['requests']:,} 项任务，待处理 {result['pending_requests']}，终止失败 {result['failed_requests']}。实际 API 请求 {audit_result['requests']:,} 次（含有界重试），已知费用 **¥{audit_result['known_cost_cny']:.4f}**，费用未知请求 {audit_result['unknown_cost_calls']} 次。",'',
        f"用户授权运行范围为固定1/5 human reference的两项辅助评价；从 {local(started)} 到 {local(complete['finished_at'])}。不复用旧标签，不生成患者/医生对话，不修改PatientHub、患者方法或Doctor；未扩至全部human reference。旧实验、旧代码和旧结果保留。",'',
        '## 1. 实验方法与数据范围','',
        '本实验回答两个独立问题：患者表达的PTC/情绪效价分布与公开人类片段有多接近；患者实际表达是否有共同病例依据、覆盖多少固定事实。两者不合成类人总分，也不用于临床疗效推断。','',
        '### 1.1 Agent存档','',
        '使用0929的G1/G4/G7各5个outer run（180场）及R02五个baseline各1个outer run（60场）。同一个病例的多次咨询不是多个独立患者；统计先在outer run内计算，再等权汇总。各baseline只有1个outer run，不报告方法层CI或显著性。','']
    data_rows=[]
    for group in ORDER:
        ss=[s for s in agent_rows if s['group']==group];eligible=[s for s in ss if s['ptc_eligible']]
        data_rows.append([NAMES[group],len({s['run'] for s in ss}),len(ss),sum(s['patient_turns'] for s in ss),len(eligible),sum(s['patient_turns'] for s in eligible)])
    lines+=table(['条件','outer runs','全部会谈','Common-Case患者turn','PTC/Valence合格会谈','合格会谈全部患者turn'],data_rows)
    lines+=['','### 1.2 Human reference：Eeyore分层1/5探索样本','',
        'Eeyore官方ESC、HOPE、AnnoMI三源共1398个发布片段；合并连续同说话人消息后，以患者turn≥8准入，合格1332片段。每个source按固定seed=20261017和发布行ID的SHA排名，取最前round(n/5)个片段。抽样与标签、JS或方法表现无关；未抽中片段保留，后续扩量必须沿同一固定排名嵌套增加，不能按结果重抽。','',
        '所选266片段含3796患者turn；HOPE sensitivity使用其中58个HOPE片段的同一批标签，不重复评分。发布片段与source:id_source不等同独立患者，部分来源有重复ID；起止位置、CBT身份、确诊情况未核实，不能将这些素材统称真实确诊抑郁患者的CBT记录。','']
    rows=[]
    for source in ['ESC','HOPE','AnnoMI']:
        s=sampling['strata'][source];rr=[r for r in ref_rows if r['source']==source]
        rows.append([source,s['eligible_fragments'],s['selected_fragments'],s['selected_source_clusters'],sum(r['patient_turns'] for r in rr)])
    lines+=table(['来源','≥8准入片段','抽中片段','来源簇','患者turn'],rows)
    lines+=['','### 1.3 Judge与盲化','',
        '使用DeepSeek官方端点、`deepseek-flash`、`thinking.type=disabled`、`temperature=0`。每次API是独立请求，只发送该任务prompt，不发送方法名、组别、run、源文件、旧评分或未来对话。匿名化不能消除语言和表达风格本身的可辨识性。',
        f"实际模型计数：`{json.dumps(audit_result['actual_models'],ensure_ascii=False)}`；Judge fingerprint `{audit_result['judge_metadata']['fingerprint']}`。reasoning_content非空、明确reasoning_tokens>0或实际模型漂移会立即停止；未返回reasoning计数只记unavailable，不伪造零。别名和可见fingerprint相同仍无法排除服务端不可见更新。",'',
        '## 2. 流程、输入与输出','',
        '1. 校验冻结源文件、T0事实witness、价格表、输入与代码SHA，加载既有accepted会谈。',
        '2. 合并连续同说话人消息，冻结≥8准入和来源分层抽样，保留全部资格/抽样清单。',
        '3. 对每个目标患者turn独立请求；PTC和Valence各一次，Common-Case一次同时判断13事实。',
        '4. 保存request/response、实际模型、usage/cache、finish_reason、尝试编号、错误与费用。每任务最多2次尝试，SDK自动重试关闭；终止错误保留，不填neutral、不删样本、不重抽有效标签。',
        '5. 严格校验输出及当前患者证据定位；按位置、会谈和outer run聚合，输出CSV/JSON。',
        '6. 重验每个成功答案与原始API回执及引文定位一致，再生成本报告与四张canonical图。','',
        '### 2.1 PTC / Valence输入输出','',
        '输入为当前患者回复及近期消息，PTC最多6条、Valence最多4条，历史只帮助理解语境。输出分别为`{"label":"P"}`（P/T/C/F之一）和`{"label":"negative"}`（positive/negative/neutral之一）。Valence是新任务的直接判断，没有从旧九类Emotion映射。模型不能由诊断、治疗阶段或PTC标签推断valence。','',
        '标注覆盖合格会谈的全部患者turn，包括超过16的部分。turn1–8主分析、9–16扩展和full-dialogue共用同一套逐turn标签；旧ESC-first8/九类Emotion留作独立legacy，未混入新版结果。','',
        '### 2.2 Common-Case输入输出','',
        '输入为当前患者turn、最多4条近期消息以及全部13项固定事实。名称用于定位事实，主/背景/补充不要求每轮全部披露。GT与医生发言只定义比较对象/语境，不能当作患者本轮证据。输出字段为profile_relevant、supported_fact_ids、partial_fact_ids、contradicted_fact_ids、unsupported_extension及evidence。fact_id直接填写可读中文名称。每个判断给1–3个当前turn内有序短片段和简短reason；允许空白/全角半角/标点排版差异，保留数字小数点、符号与否定/条件/时间。程序保存原文字符位置与真实片段，不做语义改写修补。','',
        '“嗯/可以/不知道”无病例证据时为irrelevant；不提某事实不等于contradiction；未设定的具体新背景是unsupported extension，不自动当假。CBT后的合理改善不与起点事实冲突。沉默可使Fidelity为NA、Coverage为0，不得到100% Fidelity。引文定位失败是处理错误，不是患者矛盾。','']
    lines+=table(['层级','事实名称','固定命题'],[[f['tier'],f['id'],f['statement']] for f in facts])
    lines+=['','完整冻结输入与评分实现见本目录`protocol/`和`facts.json`；具体实际prompt与API响应位于原始包`tasks.jsonl`与`transport/<task_id>/attempt_<n>.json`，本报告不改写原始请求。','',
        '## 3. 指标、分母与NA规则','',
        'PTC/Valence主结果：两侧只纳入≥8患者turn会谈，在同一患者turn位置形成跨会谈标签分布，计算自然对数JS distance＝sqrt(JS divergence)，全类保留，范围0至sqrt(ln2)≈0.8326。先对位置1–8取均值，再outer run等权；越小仅表示相对该参考的分布更接近。',
        '位置9–16仅纳入实际存在该turn的会谈，不padding；每位置列双方n_t和有效标签数。full-dialogue先计算每场自己的全turn分布、再会谈等权，最后与同样聚合的人类分布比较，避免长会谈获得更高权重。任一期待标签失败，则对应位置/完整会谈分布NA；主1–8任一位置缺有效距离，该run主均值NA，不用剩余位置冒充完整8轮平均。',
        'Common-Case以fact-turn为忠实表达计数单位：Fidelity=S/(S+C)，S+C=0为NA；Coverage=被明确支持过的不同主事实/固定7项。partial无半分；重复表达不增加Coverage。Contradiction报告原始C与C/(S+C)；Unsupported Extension报告claim数、turn数与比例；相关turn使用Judge的全profile相关标记，维度相关数另列。背景与core/root分开报告。',
        '严格主分析：任一患者turn未成功标注时，该run对应最终比例NA，仍保留观察到的S/C/covered IDs。另给“成功turn描述性诊断”，只描述成功处理的部分，观察Coverage是下界；不替换完整run主指标，也不能把未标注当作无事实。宏平均均列有效run数，不把NA填0。','',
        '## 4. PTC / Valence结果','']
    for ref in ['Eeyore','HOPE']:
        lines+=['',f'### 4.{1 if ref=="Eeyore" else 2} {ref} 抽样参考','']
        rows=[]
        for group in ORDER:
            rr={r['kind']:r for r in result['psi_group'] if r['reference']==ref and r['group']==group}
            rows.append([NAMES[group],fmt(rr['ptc']['mean_js_distance_ln']),fmt(rr['valence']['mean_js_distance_ln']),
                fmt(rr['ptc']['full_mean_js_distance_ln']),fmt(rr['valence']['full_mean_js_distance_ln']),
                f"{rr['ptc']['valid_runs']}/{rr['ptc']['outer_runs']} / {rr['valence']['valid_runs']}/{rr['valence']['outer_runs']}"])
        lines+=table(['条件','PTC 1–8 JS','Valence 1–8 JS','PTC full JS','Valence full JS','有效runs PTC / Valence'],rows)
        for kind in ['ptc','valence']:
            rr=[r for r in result['psi_group'] if r['reference']==ref and r['kind']==kind and r['mean_js_distance_ln'] is not None]
            if rr:
                ordered=sorted(rr,key=lambda r:r['mean_js_distance_ln']);low=ordered[0];high=ordered[-1]
                lines.append(f"\n{kind}：本批描述性均值中，{NAMES[low['group']]}距离较小（{fmt(low['mean_js_distance_ln'])}），{NAMES[high['group']]}较大（{fmt(high['mean_js_distance_ln'])}）。这只是标签分布接近度，不是方法优劣或整体类人性排名。")
    lines+=['','![早段距离](figures/ptc_valence_first8_distance.png)','',
        '### 4.3 早段标签构成：距离差异来自哪些类别','',
        '下表先按位置1–8等权、再按完整outer run等权汇总标签比例；不是按全部turn混池。所有P/T/C/F和positive/negative/neutral保留。仅有完整前8位置分布的run参与，未满足条件者NA。人类参考每位置会谈等权；Agent有效run数另列。','']
    for kind,labels in protocol.LABELS.items():
        rows=[]
        for ref in ['Eeyore','HOPE']:
            dist,_=early_distribution(result,kind,reference=ref)
            rows.append([ref+' human']+[pct(dist[i]) if dist is not None else 'NA' for i in range(len(labels))]+['reference'])
        human,_=early_distribution(result,kind)
        changes=[]
        for group in ORDER:
            dist,n=early_distribution(result,kind,group)
            rows.append([NAMES[group]]+[pct(dist[i]) if dist is not None else 'NA' for i in range(len(labels))]+[n])
            if dist is not None and human is not None:
                for i,label in enumerate(labels):changes.append((abs(dist[i]-human[i]),group,label,dist[i]-human[i]))
        lines+=['',kind+'：','']+table(['对象']+list(labels)+['完整runs'],rows)
        if changes:
            _,g,label,delta=max(changes)
            lines.append(f'\n该任务中相对Eeyore比例差异最大的条件/类别为{NAMES[g]}的{label}，相差{delta*100:+.1f}个百分点。这是表达标签构成差异，不是症状严重程度或治疗效果的差异。')
    lines+=['','### 4.4 位置支持数与扩展trajectory','']
    nt=[]
    for ref in ['Eeyore','HOPE']:
        ss=[s for s in ref_rows if ref=='Eeyore' or s['source']=='HOPE']
        nt.append([ref]+[sum(s['patient_turns']>=t for s in ss) for t in range(1,17)])
    for group in ORDER:
        ss=[s for s in agent_rows if s['group']==group and s['ptc_eligible']]
        nt.append([NAMES[group]+'（所有run观测数合计，仅描述）']+[sum(s['patient_turns']>=t for s in ss) for t in range(1,17)])
    lines+=table(['来源/条件']+[str(t) for t in range(1,17)],nt)
    lines+=['','上表为实际存在该位置的会谈数；正式距离仍逐outer run计算，不能从合计n反推组宏平均。有效标签数、每run双方n_t和完整分布见`turn1_16.csv`。后段n减少会改变参与会谈构成，曲线变化不能单独解释为个体治疗进程。','',
        '![位置距离](figures/turn_position_distance.png)','',
        '## 5. Common-Case结果','',
        '### 5.1 严格完整run主结果','']
    rows=[]
    for group in ORDER:
        r=cm[group];rows.append([NAMES[group],f"{r['complete_runs']}/{r['outer_runs']}",
            pct(r['profile_fidelity_run_equal_mean']),pct(r['case_coverage_run_equal_mean']),
            pct(r['contradiction_rate_comparable_run_equal_mean']),pct(r['unsupported_extension_turn_rate_run_equal_mean']),pct(r['profile_relevant_turn_rate_run_equal_mean'])])
    lines+=table(['条件','完整runs','Fidelity','Coverage','Contradiction/(S+C)','Unsupported turns/total','Relevant turns/total'],rows)
    incomplete=[NAMES[r['group']] for r in result['common_case_group'] if r['complete_runs']<r['outer_runs']]
    if incomplete:
        lines+=['', '以下条件存在未完整标注run：'+ '、'.join(incomplete)+'。这些NA是处理覆盖限制，不是Fidelity=0，也不能忽略失败turn后当作完整高保真结论。']
    if not any(r['complete_runs'] for r in result['common_case_group']):
        lines+=['','本批没有完整通过全部turn的Common-Case outer run，严格主指标无法形成条件间比较。下面仅展示可追溯的成功部分诊断；不据此发布病例保真度排名或宣称本评价已经稳定可用。']
    lines+=['','![Common-Case主指标或处理覆盖](figures/common_case_metrics.png)','',
        '### 5.2 成功标注部分的诊断：不得替代严格主结果','']
    rows=[]
    for group in ORDER:
        r=og[group];rows.append([NAMES[group],f"{r['valid_turns']}/{r['expected_turns']}",r['supported_observed'],r['contradicted_observed'],
            pct(r['observed_only_fidelity']),pct(r['observed_coverage_lower_bound']),pct(r['relevant_among_valid']),pct(r['unsupported_extension_among_valid'])])
    lines+=table(['条件','有效/预期turn','观察S','观察C','成功部分Fidelity宏均值','Coverage观察下界宏均值','Relevant/有效turn宏均值','Unsupported/有效turn宏均值'],rows)
    lines+=['','本表中高Fidelity只说明成功标注、可比较表达中的支持比例；若Coverage低、相关turn少或处理失败多，不能解释为完整病例恢复。S/C使用fact-turn，不同事实可由同一个患者turn支持，故S数不等于turn数。主Coverage与情绪/行为事实有语义重叠的可能，不把7项看作互相独立的临床构念。','',
        '![事实观察覆盖](figures/common_case_fact_coverage.png)','',
        '### 5.3 背景、信念、root与窗口敏感性','',
        '完整各维度、首次物理会谈与每场前8可观察turn见`common_case_run.csv`，会谈级见`common_case_session.csv`。三种窗口用同一套标签重新聚合，不重复调用API。主/背景/补充固定分母不根据方法的记忆门控或实际披露而缩小。','']
    rows=[]
    for group in ORDER:
        cells=[]
        for dim in ['stable_background','core_belief','root_complaint_anchor']:
            rr=[r for r in result['common_case_run'] if r['group']==group and r['window']=='all_sessions' and r['dimension']==dim]
            vv=[r['case_coverage'] for r in rr if r['case_coverage'] is not None]
            cells.append(pct(mean(vv)) if vv else 'NA')
        rows.append([NAMES[group]]+cells)
    lines+=table(['条件','稳定背景Coverage（3项）','core Coverage（1项）','root Coverage（2项）'],rows)
    lines+=['','## 6. 质量、失败与证据审计','']
    rows=[]
    for kind in ['ptc','valence','common_case']:
        c=audit_result['answer_counts'].get(kind,{});n=sum(c.values())
        rows.append([kind,n,c.get('ok',0),c.get('error',0),pct(c.get('ok',0)/n if n else None),audit_result['retry_counts'].get(kind,0)])
    lines+=table(['任务','预期/已处理','成功','终止失败','成功比例','重试/续跑请求数'],rows)
    lines+=['','所有成功答案均重新与raw response、Judge fingerprint和严格schema核对；Common-Case还重验片段是否能定位到本轮患者原文。逐请求usage与错误见`api_usage_cost.csv`，终止失败见`processing_errors.csv`。','']
    lines+=table(['调用错误类型（含首尝试）','次数'],[[k,v] for k,v in sorted(audit_result['error_types'].items(),key=lambda x:-x[1])])
    lines.append('\n当前处理契约存在两层放大：一条事实引文/格式失败可使整轮标注失败，再由任一失败turn使该run严格主指标NA。此类NA说明评价管线的覆盖与鲁棒性限制，不能解释为患者方法全部不忠实。本批不事后调整这一规则。')
    lines.append('\n证据片段定位：`'+json.dumps(audit_result['evidence_fragment_matches'],ensure_ascii=False)+'`。排版归一化定位只证明文本出现，不证明事实蕴含正确。')
    review=output/'QUALITATIVE_REVIEW.md'
    if review.exists():lines.append('\n本次额外逐例只读核查见[定性审查](QUALITATIVE_REVIEW.md)。它是Codex辅助检查，不是独立双人盲标或一致性研究。')
    else:lines.append('\n尚未完成独立人工双语/事实蕴含核验；本报告不把JSON通过率或引文命中率当成Judge语义准确率。')
    lines+=['','## 7. API用量、费用与预算','']
    lines+=table(['范围','请求含重试','input tokens','output tokens','cache hit','cache miss','已知费用CNY','费用未知请求'],
        [[r['scope'],r['requests'],r['input_tokens'],r['output_tokens'],r['cache_hit_tokens'],r['cache_miss_tokens'],f"{r['known_cost_cny']:.6f}",r['unknown_cost_calls']] for r in audit_result['scopes']])
    u=audit_result['usage'];cache=u.get('prompt_cache_hit_tokens',0)/u['prompt_tokens'] if u.get('prompt_tokens') else None
    lines+=['',f"合计input {u.get('prompt_tokens',0):,}、output {u.get('completion_tokens',0):,} tokens，实际cache hit占input约{pct(cache)}。按冻结价格表及每次请求北京时间窗口计费；所有已知请求合计¥{audit_result['known_cost_cny']:.6f}，未知{audit_result['unknown_cost_calls']}次保留unknown，不算免费。预算审查推荐¥38.96，执行共享上限¥40；未额外启动全池标注。", 
        f"请求时延中位{fmt(audit_result['latency_seconds']['median'],2)}秒、p95 {fmt(audit_result['latency_seconds']['p95'],2)}秒（不是实验墙钟时长）。reasoning token计数可用{u.get('reasoning_count_available_calls',0)}次，已报告reasoning总数{u.get('reasoning_tokens_reported',0)}；其余unavailable。",'',
        '## 8. 结果解释边界','',
        '- 本批是固定中文单病例存档与英语多源发布片段的辅助比较。PSI-derived参考没有按同一profile生成配对患者，不能称PSI-Bench官方分数复现。',
        '- Eeyore仅分层1/5；HOPE也仅58个片段。样本选择不依赖得分，但不能外推为全部Eeyore、纯CBT或临床患者总体。',
        '- 每个turn的PTC/Valence由同一Judge判断，标签可能有语言偏差；距离小不等于回复自然、病例忠实或治疗效果好。',
        '- Common-Case支持与矛盾取决于Judge是否正确理解具体GT。语气克制、担心无人回应、同伴融入等不能靠词语相似就认定；片段来自原文仍可能是过度蕴含。',
        '- 处理失败导致严格NA；成功部分诊断受选择效应影响，只能并列观察计数和覆盖，不能替代完整run比较。',
        '- 0929与R02生成协议、外部方法门控和历史运行偏离不同，尤其R02 RoleplayDoh有中途底座/check配置修订；本轮不修复生成、不删样本，比较保留描述性范围。','',
        '## 9. 图表选择与未生成项','']
    lines+=table(['正式图','回答的问题'],[[r['file'],r['question']] for r in plan['canonical_figures']])
    lines+=['','未生成：']+[f"- {r['type']}：{r['reason']}。" for r in plan['omitted']]
    lines+=['','## 10. 产物与复现','',
        '| 文件/目录 | 内容 |','|---|---|',
        '| `results.json`、`psi_group.csv`、`psi_run.csv` | 机器结果、组表及outer-run距离 |',
        '| `turn1_16.csv`、`full_dialogue.csv` | 每位置双方n_t/分布/距离、会谈等权full结果 |',
        '| `common_case_*.csv` | 主/分维度/窗口和会谈级指标 |',
        '| `observed_only_*.csv/.json` | 与严格主结果分开的成功turn描述性诊断 |',
        '| `turn_annotations.jsonl` | 每个预期turn任务的原文、标签/证据或明确错误；失败不删除 |',
        '| `execution_audit.json`、`api_usage_cost.csv`、`processing_errors.csv` | 原始回执审计、usage/cache/费用和失败记录 |',
        '| `facts.json`、`reference_sampling.json`、`manifest.json`、`protocol/` | 冻结GT、参考清单、hash和实际评分实现副本 |',
        '| `figures/`、`FIGURE_PLAN.json` | 四张正式图及选图/省略规则 |','',
        f"完整原始request/response、逐turn答案和真实identity/source映射留在 `{relative_link(bundle)}/`。本目录保存可审阅统计、协议和审计摘要，不复制API key或.env。",'',
        '仅重建本报告（不访问API）：','',
        '```bash','python -m humanlike_validation.auxiliary_experiment_report','```','',
        '断点接续同一冻结批次（仅未完成任务，已有ok/error不重抽）：','',
        '```bash','PYTHONPATH=/tmp/baseline_vllm_overlay_20261014:. /data/zyli/conda/envs/llm-depression/bin/python runshells/humanlike_validation/auxiliary_v3/run_authorized_experiment.py --execute --budget-cny 40 --workers 8','```']
    if recovered:
        summary=audit_result['recovery_summary'];provenance=read(bundle/'RECOVERY_PROVENANCE.json')
        details=['## 续跑说明与原批次的区别','',
            '原批次正常结束，PTC和Valence各6195项全部成功；Common-Case的2637项中有1158项在两次尝试后终止失败。主要原因是JSON重复键/额外字段、引文顺序或无法定位到当前患者原文；原重试没有传入具体校验错误。它们是处理错误，不能算患者不忠实。','',
            '用户要求排查并续跑后建立独立恢复层：415项仅对原始响应做确定性格式整理，另743项追加具体错误反馈并重新请求。仅删除空的未知字段、折叠相同值的重复键/相同条目、调整已存在引文片段的顺序；不改标签或引文文字，不删除非空额外内容，不补写缺失字段，不从历史补证据。所有恢复结果仍通过原v3校验器。','',
            f"最终恢复计数：`{json.dumps(summary['recovery_counts'],ensure_ascii=False)}`。新增真实API请求{summary['additional_api_requests']}次，新增已知费用¥{summary['additional_known_cost_cny']:.6f}；本报告费用包括原批次全部请求与新增请求，离线格式整理不重复计费。剩余{summary['remaining_errors']}项仍明确标为失败，不再无限重抽。",'',
            'GT、reference样本、指标、NA规则及原先所有有效标签均保持原样。原始报告与回执不覆盖；本报告是带格式恢复/失败项再判断的独立版本，不能冒充原始严格输出通过率。原批次每项最多2次，授权续跑仅对743项最多追加2次；同一任务总计最多4次。输出纠正prompt保留原主体，仅追加具体错误、输出结构和当前可引用原文。','',
            f"原始结果：`{relative_link(Path(provenance['base_report']))}`。来源及格式操作逐项见`RECOVERY_PROVENANCE.json`；新估算见`RECOVERY_DIAGNOSIS_AND_BUDGET.md`。续跑推荐新增预算约¥7.08，原批实付加该估算约¥20.35；本轮实际费用以上文审计为准，合计执行上限仍为¥40。",'']
        lines[6:6]=details
        lines=[line.replace('每任务最多2次尝试，SDK自动重试关闭','原批次每任务最多2次，授权续跑另给未恢复失败项最多2次；SDK自动重试关闭')
            .replace('所有成功答案均重新与raw response、Judge fingerprint和严格schema核对；','所有成功答案均重验原始回执、Judge fingerprint和原v3 schema；恢复项允许上述明确记录的格式整理，再核对整理后的标签与原始内容来源；')
            for line in lines]
        i=lines.index('仅重建本报告（不访问API）：')
        lines[i:]=['仅重建此续跑报告（不访问API）：','','```bash',
            'python -m humanlike_validation.auxiliary_recovery_report','```','',
            '恢复执行命令仅接续尚无终态的743项队列，已有成功或终止失败项均跳过：','','```bash',
            'PYTHONPATH=/tmp/baseline_vllm_overlay_20261014:. /data/zyli/conda/envs/llm-depression/bin/python runshells/humanlike_validation/auxiliary_v3/run_auxiliary_recovery.py --execute --workers 8','```']
    (output/'AUXILIARY_HUMANLIKENESS_EXPERIMENT_REPORT_20261017.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    (output/'README.md').write_text('# 新版辅助类人验证实验结果\n\n[完整分析报告](AUXILIARY_HUMANLIKENESS_EXPERIMENT_REPORT_20261017.md)说明方法、流程、输入输出、结果、有效覆盖、失败/NA、费用与解释边界。\n\n固定1/5 Eeyore reference；旧结果保留，未生成新患者对话。原始API回执见报告中的包路径。\n')
    report_manifest={'status':result['status'],'pending':result['pending_requests'],'failed':result['failed_requests'],
        'completed_at':complete['finished_at'],'published_at':datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(),
        'source_bundle':relative_link(bundle),'source_manifest_sha256':sha(bundle/'manifest.json'),
        'actual_cost_cny_known':audit_result['known_cost_cny'],'unknown_cost_calls':audit_result['unknown_cost_calls'],
        'input_prompts_or_gt_changed':recovered,'original_inputs_changed':False,
        'recovery_prompt_error_feedback_added':recovered,'GT_changed':False,
        'no_generation':True,'reference_expansion':False,
        'files_sha256':{str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file() and p.name not in ['REPORT_MANIFEST.json','EXPERIMENT_STATUS.json']}}
    save(output/'REPORT_MANIFEST.json',report_manifest)
    save(output/'EXPERIMENT_STATUS.json',{'phase':'completed_with_errors' if result['failed_requests'] else 'completed',
        'requests':audit_result['requests'],'pending':0,'failed':result['failed_requests'],
        'known_cost_cny':audit_result['known_cost_cny'],'report':'AUXILIARY_HUMANLIKENESS_EXPERIMENT_REPORT_20261017.md'})

    save(bundle/'EVALUATION_COMPLETE.json',{'report_dir':relative_link(output),'report_manifest_sha256':sha(output/'REPORT_MANIFEST.json'),
        'status':result['status'],'known_cost_cny':audit_result['known_cost_cny']})
    return {'report':str(output/'AUXILIARY_HUMANLIKENESS_EXPERIMENT_REPORT_20261017.md'),**state,
        'api_requests':audit_result['requests'],'known_cost_cny':audit_result['known_cost_cny']}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--bundle',type=Path,default=DEFAULT);p.add_argument('--output',type=Path,default=REPORT_ROOT)
    args=p.parse_args();print(json.dumps(publish(args.bundle,args.output),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
