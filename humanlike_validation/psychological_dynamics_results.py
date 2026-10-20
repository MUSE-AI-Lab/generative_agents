"""Read-only formal-run audit and integrated A/B reporting, outside frozen scorer.

This module never imports an API client or changes frozen observer inputs/code.
Run with: python -m humanlike_validation.psychological_dynamics_results
"""
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean
import argparse
import hashlib
import json
import math
import os
import random
from zoneinfo import ZoneInfo

import numpy as np

from humanlike_validation.deepseek_judge import read, save, sha
from humanlike_validation.annomi_kokoro.study import GROUPS, LABELS, write_csv
from humanlike_validation.psychological_dynamics.study import DEFAULT, DOCS, verify
from humanlike_validation.psychological_dynamics.observer import DOMAINS, request_for
from humanlike_validation.psychological_dynamics.comparison import analyze, extract_rows, adjacent_summary, SYMPTOMS
from humanlike_validation.psychological_dynamics.runner import checked_cache
from humanlike_validation.psychological_dynamics.scales import DEP, ANX, SCALES, time_value, correlation, residuals
from humanlike_validation.patienthub_deepseek import cost_of
from humanlike_validation.patienthub_eval import CBT_STAGES


DOMAIN_ZH = dict(zip(DOMAINS, ('低落/空虚','兴趣愉悦','睡眠','精力','食欲','自我价值/自责','注意/决策','精神运动','死亡/自伤','功能干扰')))
REPORT_NAME = '05_实验A与六方法纵向验证综合结果.md'


def number(value, digits=3):
    return 'NA' if value is None else f'{value:.{digits}f}'


def table(headers, rows):
    def cell(value):return str(value).replace('|','／').replace('\n',' ')
    return '| '+' | '.join(headers)+' |\n| '+' | '.join(['---']*len(headers))+' |\n'+''.join('| '+' | '.join(cell(v) for v in row)+' |\n' for row in rows)


def receipt_audit(output, manifest, tasks):
    """Revalidate every raw response and reconcile paid/failed attempts, no retry."""
    output=Path(output);pricing=read(output/'pricing.json');budget=read(output/'budget_state.json')
    receipts=[];results={};sources={};canonical=read(output/'requests.json')
    for task in tasks:
        request=request_for(task,manifest['settings'])
        if request!=canonical[task['id']]:raise ValueError('wire request differs from frozen payload')
        attempts=sorted((output/'cache'/task['id']).glob('attempt_*.json'))
        if not 1<=len(attempts)<=manifest['settings']['max_attempts']:raise ValueError('missing/excess attempts')
        chosen=None
        for path in attempts:
            event=read(path);sources[str(path)]=sha(path)
            checked=checked_cache(output,event,task,request)
            raw=event.get('response')
            expected_cost=cost_of(raw,event['started_at'],pricing) if raw else None
            if expected_cost!=event.get('cost_cny'):raise ValueError('stored cost differs from shared calculator')
            usage=(raw or {}).get('usage') or {}
            choice=((raw or {}).get('choices') or [{}])[0]
            receipts.append({'task_id':task['id'],'attempt':path.name,'status':checked['status'],
                             'error':checked.get('error'),'started_at':event['started_at'],'finished_at':event.get('finished_at'),
                             'cost_cny':event.get('cost_cny'),'model':(raw or {}).get('model'),
                             'prompt_tokens':usage.get('prompt_tokens'),'cache_hit_tokens':usage.get('prompt_cache_hit_tokens'),
                             'cache_miss_tokens':usage.get('prompt_cache_miss_tokens'),'completion_tokens':usage.get('completion_tokens'),
                             'reasoning_tokens':(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
                             'finish_reason':choice.get('finish_reason'),'raw_response_present':raw is not None})
            if checked['status']=='ok' and chosen is None:chosen={**checked,'source_attempt':path.name}
        if chosen is None:chosen=checked
        stored=read(output/'cache'/task['id']/'result.json')
        if stored['status']!=chosen['status'] or stored.get('domains')!=chosen.get('domains'):
            raise ValueError('cached accepted annotation differs from raw-response validation')
        results[task['id']]=chosen
    known=sum(r['cost_cny'] for r in receipts if r['cost_cny'] is not None)
    if not math.isclose(known,budget['known_cost_cny'],abs_tol=1e-9):raise ValueError('ledger sum mismatch')
    if budget['inflight']:raise ValueError('requests remain inflight; wait for completion')
    start=min(datetime.fromisoformat(r['started_at']) for r in receipts)
    finish=max(datetime.fromisoformat(r['finished_at']) for r in receipts)
    totals={k:sum(r[k] or 0 for r in receipts) for k in ('prompt_tokens','cache_hit_tokens','cache_miss_tokens','completion_tokens')}
    result={'requests':len(receipts),'session_status':dict(Counter(r['status'] for r in results.values())),
            'attempt_status':dict(Counter(r['status'] for r in receipts)),
            'attempt_error_counts':dict(Counter(r['error'] for r in receipts if r['status']=='error')),
            'final_error_counts':dict(Counter(r.get('error') for r in results.values() if r['status']=='error')),
            'two_attempt_sessions':sum(len(list((output/'cache'/t['id']).glob('attempt_*.json')))==2 for t in tasks),
            'known_cost_cny':known,'settled_budget_cny':budget['settled_cny'],
            'unknown_cost_attempts':budget['unknown_cost_attempts'],'hard_cap_cny':manifest['settings']['budget_cny'],
            'started_at':start.isoformat(),'finished_at':finish.isoformat(),'wall_seconds':(finish-start).total_seconds(),
            'actual_models':sorted({r['model'] for r in receipts if r['model']}),'usage':totals,
            'reasoning_count_unavailable':sum(r['reasoning_tokens'] is None for r in receipts),
            'sources':sources,'request_payload_match':True,'source_and_code_verification':'passed'}
    return result,results,receipts


def coverage_summary(rows):
    cells=[]
    for group in GROUPS:
        group_rows=[r for r in rows if r['group']==group]
        for ordinal in sorted({r['ordinal'] for r in group_rows}):
            for domain in DOMAINS:
                part=[r for r in group_rows if r['ordinal']==ordinal and r['domain']==domain]
                valid=[r for r in part if r['intensity'] is not None]
                cells.append({'group':group,'ordinal':ordinal,'domain':domain,'n_outer_runs':len(part),
                              'n_observed_runs':len(valid),'n_ok_runs':sum(r['annotation_status']=='ok' for r in part),
                              'n_error_runs':sum(r['annotation_status']=='error' for r in part),
                              'n_insufficient_runs':sum(r['state']=='insufficient' for r in part),
                              'mean_observed':mean(r['intensity'] for r in valid) if valid else None,
                              'present_runs':sum(r['state']=='present' for r in part),'denied_runs':sum(r['state']=='denied' for r in part)})
    return cells


def stage_diagnostics(stage_cells, shared_stages):
    """Reuse the frozen strict repeated-stage observability rule and dynamics."""
    order=[s for s in CBT_STAGES if s in shared_stages];results=[]
    for run in sorted({r['run'] for r in stage_cells}):
        rr=[r for r in stage_cells if r['run']==run]
        for domain in DOMAINS:
            cells={r['stage']:r for r in rr if r['domain']==domain}
            points=[{'ordinal':i,'intensity':cells[s]['mean'] if cells[s]['all_repeated_stage_sessions_observed'] else None}
                    for i,s in enumerate(order,1)]
            first,last=points[0]['intensity'],points[-1]['intensity']
            results.append({'group':rr[0]['group'],'run':run,'domain':domain,'n_common_stages':len(order),
                            'observed_stages':sum(p['intensity'] is not None for p in points),
                            'first_last_change':last-first if first is not None and last is not None else None,
                            **adjacent_summary(points)})
    return results


def equal_run_stat(rows, field):
    # Each input row must already be one run × one domain.
    values=[r[field] for r in rows if r.get(field) is not None]
    return {'n_runs':len(values),'mean':mean(values) if values else None,
            'min':min(values) if values else None,'max':max(values) if values else None}


def domain_convergence(rows, mappings, scale_nodes):
    """Explicit post-hoc, domain-specific diagnostic, separate from fixed primary."""
    diagnostics=[]
    for run in sorted({r['run'] for r in rows if r['group']=='G1'}):
        original=next(m['original_run'] for m in mappings.values() if m['run_alias']==run)
        nodes=sorted([n for n in scale_nodes if n['run']==original and n['scale']==DEP],key=lambda n:n['session'])
        for domain in ('depressed_mood','self_worth','functional_interference'):
            aligned=[]
            for node in nodes:
                point=next(r for r in rows if r['run']==run and r['ordinal']==node['session'] and r['domain']==domain)
                if point['intensity'] is None or time_value(point['started_at'])!=time_value(node['sim_time']):continue
                aligned.append((node,point))
            x=[n['mean'] for n,_ in aligned];y=[p['intensity'] for _,p in aligned]
            days=[(time_value(n['sim_time'])-time_value(aligned[0][0]['sim_time'])).total_seconds()/86400 for n,_ in aligned]
            diagnostics.append({'run':run,'domain':domain,'aligned_observed_nodes':len(aligned),
                                'pearson_r':correlation(x,y),'detrended_r':correlation(residuals(days,x),residuals(days,y)) if len(x)>=4 else None,
                                'detrend_eligibility':'at least 4 observed nodes; 3-node residual correlation is geometrically degenerate',
                                'scope':'post-hoc descriptive; no replacement of pre-specified >=3 fixed-domain primary convergence'})
    return diagnostics


def review_sample(results, mappings):
    """Fixed-seed evidence sample. Export only; never call it a human reference."""
    pool=[]
    for tid,result in results.items():
        if result['status']!='ok':continue
        for domain,item in result['domains'].items():
            pool.append({'task_id':tid,'group':mappings[tid]['group'],'run':mappings[tid]['run_alias'],
                         'ordinal':mappings[tid]['ordinal'],'domain':domain,**item})
    chosen=[];rng=random.Random(20261019)
    for group in GROUPS:
        for state,count in (('present',3),('denied',1),('insufficient',2)):
            candidates=sorted([r for r in pool if r['group']==group and r['state']==state],key=lambda r:(r['task_id'],r['domain']))
            chosen.extend(rng.sample(candidates,min(count,len(candidates))))
    return chosen


def semantic_review_flags(results):
    """Assistant qualitative flags from the fixed sample, never score corrections."""
    definitions=[
        ('B005_S02','self_worth','否定/时间边界：引文“不是立刻觉得自己差”“没有马上…归到失败”被编码present=1，是否足以证实当前症状需复核。'),
        ('B006_S02','psychomotor','紧张性手抖被归入psychomotor；焦虑躯体动作不必然符合本域的精神运动迟缓/激越构念。'),
        ('B006_S11','psychomotor','发送键前手指停住可能只是行动犹豫，不足以直接推断精神运动迟缓；与冻结rubric排除一般停顿的边界有关。'),
        ('B007_S04','self_worth','患者引用并修正医生的“不值得被理/多余”表述，rationale需避免忽略否定和改写的边界。'),
    ]
    flags=[]
    for tid,domain,issue in definitions:
        result=results.get(tid)
        if not result or result['status']!='ok':continue
        item=result['domains'][domain]
        flags.append({'task_id':tid,'domain':domain,'original_state':item['state'],'original_intensity':item['intensity'],
                      'evidence':item['evidence'],'issue_for_review':issue,
                      'reviewer':'assistant qualitative spot-check; not a clinical human-reference label',
                      'action':'retain original score; no retry or relabeling'})
    return flags


def formal_plots(output, cells, rows):
    from experiment_eval.charts.shared.plotting import plt, configure_simplified_chinese_font, save_figure
    family=configure_simplified_chinese_font();plt.rcParams['font.family']=['DejaVu Sans',family]
    names=['05_六方法可观察症状表达轨迹.png','06_六方法症状证据覆盖.png']
    save(output/'formal_run/figure_selection.json',{'selected':names,
         'questions':['低落/自我价值/独立功能干扰如何变化，哪些点和贡献run不可观察？','方法差异是否伴随全部症状域证据coverage不同？'],
         'reused':['01_G1_变化与测量噪声.png','02_短量表实际时间轨迹.png','03_八条件分量表变化.png','04_六方法阶段覆盖.png'],
         'not_generated':{'low_value':'无by_repeat展开','duplicate':'不再画同统计柱图/箱图或重复格式',
                          'design':'无人际ICC、AR拟合、显著性排行榜或临床疗效排名',
                          'missing':'无人类常模/baseline自评轨迹；primary收敛不可用时不画伪相关图'}})
    colors=dict(zip(GROUPS,('#2563eb','#ea580c','#16a34a','#9333ea','#dc2626','#0891b2')))
    # Show clinically central mood plus the two usable expression/impact channels.
    # The full nine-domain inventory, including all-NA domains, remains in figure 06.
    selected=('depressed_mood','self_worth','functional_interference')
    fig,axes=plt.subplots(1,3,figsize=(17,5.5),constrained_layout=True)
    for ax,domain in zip(axes.flat,selected):
        for group in GROUPS:
            part=sorted([c for c in cells if c['group']==group and c['domain']==domain],key=lambda c:c['ordinal'])
            y=[p['mean_observed'] if p['mean_observed'] is not None else np.nan for p in part]
            ax.plot([p['ordinal'] for p in part],y,'o' if group=='G1' else 'o-',color=colors[group],label=LABELS[group]+(' (n≤5)' if group=='G1' else ' (n≤1)'),ms=4 if group=='G1' else 3,lw=1,alpha=.9)
            if group=='G1':
                for run in sorted({r['run'] for r in rows if r['group']==group}):
                    rr=sorted([r for r in rows if r['run']==run and r['domain']==domain],key=lambda r:r['ordinal'])
                    ax.plot([r['ordinal'] for r in rr],[r['intensity'] if r['intensity'] is not None else np.nan for r in rr],
                            color=colors[group],lw=.8,alpha=.2)
                for p in part:
                    if 0<p['n_observed_runs']<p['n_outer_runs']:
                        ax.annotate(f"n{p['n_observed_runs']}",(p['ordinal'],p['mean_observed']),xytext=(0,5),textcoords='offset points',fontsize=6,color=colors[group])
        ax.set_title(DOMAIN_ZH[domain]);ax.set_ylim(-.15,3.4);ax.set_xlim(.7,12.3);ax.set_xticks((1,4,8,12));ax.set_xlabel('Session');ax.set_ylabel('可观察表达强度 0–3')
    axes.flat[0].legend(fontsize=7,ncol=2)
    fig.suptitle('统一观察器：G1散点为有效run均值，淡线为原run；均值不跨成员变化连线，NA不填0',fontsize=12)
    save_figure(fig,output/'figures'/names[0])
    matrix=[];counts=[]
    for group in GROUPS:
        rates=[];count=[]
        for domain in DOMAINS:
            part=[r for r in rows if r['group']==group and r['domain']==domain]
            valid=sum(r['intensity'] is not None for r in part);n=len(part)
            rates.append(valid/n if n else np.nan);count.append((valid,n))
        matrix.append(rates);counts.append(count)
    fig,ax=plt.subplots(figsize=(14,5),constrained_layout=True)
    im=ax.imshow(matrix,vmin=0,vmax=1,cmap='YlGnBu')
    for i,row in enumerate(counts):
        for j,(valid,n) in enumerate(row):
            ax.text(j,i,f'{valid}/{n}',ha='center',va='center',fontsize=9,color='white' if matrix[i][j]>.6 else 'black')
    ax.set_yticks(range(6),[LABELS[g]+(' (outer n=5)' if g=='G1' else ' (outer n=1)') for g in GROUPS])
    ax.set_xticks(range(10),list(DOMAIN_ZH.values()),rotation=30,ha='right')
    ax.set_title('症状证据coverage：可观察场数／计划场数（包含annotation error的分母）；未提及≠无症状')
    fig.colorbar(im,ax=ax,label='可观察比例');save_figure(fig,output/'figures'/names[1])
    return names


def build(output=DEFAULT, docs=DOCS):
    output,docs=Path(output),Path(docs);manifest=verify(output);docs.mkdir(parents=True,exist_ok=True)
    tasks=read(output/'tasks.json');mappings=read(output/'private/source_map.json')
    audit,results,receipts=receipt_audit(output,manifest,tasks)
    started_bjt=datetime.fromisoformat(audit['started_at']).astimezone(ZoneInfo('Asia/Shanghai')).isoformat(timespec='seconds')
    finished_bjt=datetime.fromisoformat(audit['finished_at']).astimezone(ZoneInfo('Asia/Shanghai')).isoformat(timespec='seconds')
    # Reuse the frozen analysis exactly. New reporting lives outside its hash boundary.
    b=analyze(output);a=read(output/'scale_analysis.json');rows=extract_rows(tasks,mappings,results)
    cells=coverage_summary(rows);stage_runs=stage_diagnostics(b['common_stage_cells'],manifest['shared_stages'])
    convergence=domain_convergence(rows,mappings,a['nodes']);sample=review_sample(results,mappings)
    semantic_flags=semantic_review_flags(results)
    folder=output/'formal_run';folder.mkdir(parents=True,exist_ok=True)
    save(folder/'receipt_audit.json',audit);write_csv(folder/'requests_and_usage.csv',receipts)
    for name,values in [('session_domain_coverage',cells),('common_stage_run_dynamics',stage_runs),
                        ('g1_posthoc_domain_convergence',convergence),('evidence_review_sample',sample),
                        ('evidence_semantic_flags',semantic_flags)]:
        save(folder/f'{name}.json',values);write_csv(folder/f'{name}.csv',values)
    method_rows=[];coverage_rows=[];dynamics_rows=[];phase_rows=[]
    metrics=[]
    for group in GROUPS:
        tids=[t['id'] for t in tasks if mappings[t['id']]['group']==group]
        n_ok=sum(results[tid]['status']=='ok' for tid in tids)
        clinical=[r for r in rows if r['group']==group and r['domain'] in SYMPTOMS]
        states=Counter(r['state'] for r in clinical if r['annotation_status']=='ok')
        rs=[r for r in receipts if r['task_id'] in tids]
        method_rows.append([LABELS[group],5 if group=='G1' else 1,len(tids),n_ok,len(tids)-n_ok,len(rs),number(sum(r['cost_cny'] or 0 for r in rs),6)])
        coverage_rows.append([LABELS[group],states['present'],states['denied'],states['insufficient'],9*(len(tids)-n_ok),f"{states['present']+states['denied']}/{9*len(tids)}"])
        for domain in ('depressed_mood','self_worth','functional_interference'):
            full=[r for r in b['domain_runs'] if r['group']==group and r['domain']==domain]
            phase=[r for r in stage_runs if r['group']==group and r['domain']==domain]
            vals={key:equal_run_stat(full,key) for key in ('first_last_change','mean_absolute_adjacent_change','fraction_flat','fraction_improving','max_contiguous_rebound')}
            phased={key:equal_run_stat(phase,key) for key in ('first_last_change','mean_absolute_adjacent_change','fraction_flat')}
            metrics.append({'group':group,'domain':domain,'full':vals,'common_stages':phased})
            dynamics_rows.append([LABELS[group],DOMAIN_ZH[domain],sum(r['eligible_adjacent_pairs'] for r in full),
                                  f"{number(vals['mean_absolute_adjacent_change']['mean'])} (n={vals['mean_absolute_adjacent_change']['n_runs']})",
                                  number(vals['fraction_flat']['mean']),number(vals['fraction_improving']['mean']),
                                  f"{number(vals['first_last_change']['mean'])} (n={vals['first_last_change']['n_runs']})",number(vals['max_contiguous_rebound']['mean'])])
            phase_rows.append([LABELS[group],DOMAIN_ZH[domain],sum(r['eligible_adjacent_pairs'] for r in phase),
                               f"{number(phased['mean_absolute_adjacent_change']['mean'])} (n={phased['mean_absolute_adjacent_change']['n_runs']})",
                               f"{number(phased['first_last_change']['mean'])} (n={phased['first_last_change']['n_runs']})"])
    save(folder/'method_dynamics_summary.json',metrics)
    figures=formal_plots(output,cells,rows)
    all_figures=['01_G1_变化与测量噪声.png','02_短量表实际时间轨迹.png','03_八条件分量表变化.png','04_六方法阶段覆盖.png']+figures
    save(folder/'figure_manifest.json',{'canonical_figures':all_figures,'n':len(all_figures),
         'sha256':{name:sha(output/'figures'/name) for name in all_figures},
         'trajectory_domains':['depressed_mood','self_worth','functional_interference'],
         'all_nine_domains_preserved_in_coverage_and_csv':True,'G1_mean_connected':False})
    rel=os.path.relpath(output,docs).replace(os.sep,'/')+'/'
    a_table=[]
    for group in sorted({g['group'] for g in a['groups']}):
        gs=[next(g for g in a['groups'] if g['group']==group and g['scale']==s) for s in SCALES]
        a_table.append([group]+[number(g['endpoint_change']['mean']) for g in gs]+[f"{gs[2]['n_runs_decreasing']}/5",f"{gs[3]['n_runs_decreasing']}/5"])
    g1_cross=[r for r in a['cross_scale'] if r['group']=='G1']
    long_agree=sum(r['long_delta_direction_agrees'] for r in g1_cross)
    primary=b['g1_scale_convergence'];eligible=sum(c['eligible'] for c in primary)
    p_table=[[c['run'],c['aligned_nodes'],','.join(DOMAIN_ZH[d] for d in c['fixed_observed_domains']) or '无',c['eligible'],number(c['pearson_r']),number(c['detrended_r'])] for c in primary]
    notes=read(output/'private/native_run_audit.json')
    stage_table=[]
    for group in GROUPS:
        covered=set(manifest['stages_by_group'][group]);nr=next((v for v in notes.values() if v['baseline_id']==group),None)
        stage_table.append([LABELS[group],len(covered),','.join(s for s in CBT_STAGES if s not in covered) or '无',str(nr['treatment_completed']) if nr else '历史协议单列'])
    final_errors=[[tid,LABELS[mappings[tid]['group']],mappings[tid]['ordinal'],r.get('error')] for tid,r in results.items() if r['status']=='error']
    statuses=Counter(r['annotation_status'] for r in rows)
    clinical_states=Counter(r['state'] for r in rows if r['domain'] in SYMPTOMS and r['annotation_status']=='ok')
    clinical_errors=sum(r['annotation_status']=='error' for r in rows if r['domain'] in SYMPTOMS)
    analysis={'audit':audit,'methods':metrics,'domain_status_counts':dict(statuses),
              'primary_g1_convergence_eligible_runs':eligible,'stage_sensitivity_shared_stages':manifest['shared_stages'],
              'strict_nine_domain_eligible_session_pairs':sum(r['strict_nine_domain_mean_change'] is not None for r in b['adjacent_sessions']),
              'exploratory_three_domain_eligible_session_pairs':sum(r['paired_domain_mean_change_exploratory'] is not None for r in b['adjacent_sessions']),
              'clinical_domain_states':dict(clinical_states),'clinical_domain_errors':clinical_errors,
              'assistant_semantic_review_flags':len(semantic_flags),
              'figures':figures,'new_api_calls_by_reporting':0,'new_simulation':False,'report_name':REPORT_NAME}
    save(folder/'integrated_analysis.json',analysis)
    text=f'''# Psychological Dynamics-inspired：实验A与六方法纵向验证综合结果

完成日期：2026-10-19（北京时间）。**本文件为实验A与正式实验B的统一阅读入口。** 用户本日明确授权后运行既有120场对话观察器；未启动新患者仿真，未修改患者Agent、CBT、原量表、冻结Prompt或评分验证规则。

## 重要结论

1. **自评量表存在有限、非单调的响应。** G1抑郁/焦虑短量表S2→S10平均变化−1.04/−1.00；只有4/20、5/20个相邻间隔超出重测均值噪声，不能把每个起伏当潜在状态改变。G1 PHQ-9/BDI-II首尾变化−1.76/−3.18，五run方向一致，但不足以证明真人临床改善。
2. **统一对话观察器完成全部120场任务，保留{audit['session_status'].get('ok',0)}场有效和{audit['session_status'].get('error',0)}场终态错误。** 共{audit['requests']}次请求，已知费用¥{audit['known_cost_cny']:.6f}，预算上限¥15；错误不改分、不补成0、不超过两次重抽。
3. **对话表达的coverage不足以构成完整抑郁病程。** 1080个九症状计划格中仅{clinical_states['present']+clinical_states['denied']}格可观察，{clinical_states['insufficient']}格证据不足、{clinical_errors}格因整场错误缺失；没有明确否认症状的denied格。证据主要集中在自我价值与独立功能干扰，不能用总分把“少披露”变成“更健康”。
4. **G1自评与对话观察是不同测量。** 预设的五节点至少三个固定可观察症状域收敛分析，实际合格{eligible}/5 run；不因结果稀疏降低门槛。{('因此当前不能检验预设的综合症状表达与自评收敛。' if eligible==0 else '仅合格run提供描述性收敛结果，不作显著性或临床真值判断。')}
5. **六方法差异只作描述。** G1有五outer run，五baseline各仅一个R02 run；有共同阶段敏感性分析，但场景、医生、停止规则与路由混杂仍在，不能给“谁更像真人/疗效更好”的统计排名。
6. **共同阶段分析改变部分表面结论。** MindVoyager功能干扰S12−S1为−1，但共同首末阶段变化为0；G1虽在少数可观察端点下降，端点资格只有1/5 run（共同阶段为2–3/5）。不能把幸存可观察样本的均值下降当成全方法改善。
7. **格式通过不等于语义有效。** 抽查发现否定/时间边界、把紧张手抖或发送前犹豫归入精神运动症状等需复核案例；保留原标签和证据，不事后改分。临床有效性仍需独立人工校准。

## 1. 两种测量与统计单位

实验A为 **0929 self-reported scale trajectory**：8条件×5 outer run，同一病例40条生成路径，560量表节点、3600次整表重测。每节点重复只估计测量波动，不是新患者。

实验B为 **dialogue-observed symptom trajectory**：G1五run60场＋五R02方法各一run12场，合计10条路径、120场。统一观察器只读当前doctor/patient原文和同run上一场原文，不读方法名、内部状态、profile、最终量表或未来对话。九症状域使用present/denied/insufficient；功能干扰另列。强度0–3是表达编码，**不是PHQ-9真值或两周频率分数**。

原始量表与manifest保存在[raw归档]({rel}raw/scale_sources.zip)，transcript任务、请求、source_map、回执和统计CSV均在[产物目录]({rel}manifest.json)。本项目是Psychological Dynamics的抑郁领域改编，不声称完整复现官方PsyDyBench。

## 2. 实验A：0929零API纵向动力学

下表为各量表各自的末次−首次，负值为该测量原分下降。长量表是T0→S12；短量表是S2→S10。**不同量纲与不同时间段不拼接、不直接比较数值大小。** 每组outer n=5。

{table(['条件','ΔPHQ-9','ΔBDI-II','Δ抑郁短表','Δ焦虑短表','抑郁下降run','焦虑下降run'],a_table)}

G1抑郁短表单次重测噪声SD约0.812，焦虑约0.810；4/5、5/5条路径不满足单调不增，末次相对最低点的平均反弹0.84/0.48分。该反弹是观测分数现象，部分可能落在测量噪声范围内，不能全部认定为心理反弹。均值差的Welch区间只刻画冻结状态Monte Carlo测量误差，不是治疗p值，也不代表临床最小重要变化。

Within-person指标先在run内计算：按实际模拟天和Session顺序分别求趋势，另有变化幅度、去趋势RMS、相邻步长、反转和反弹。粗略扣除节点均值误差后的SD仅作探索诊断，不等于已识别的潜在状态过程；五节点不拟合AR或复杂动态网络。

条件响应未支持G1全面优于所有控制：G4短表下降同样明显，G7均值接近平坦，G9短表均值上升，而部分长表仍下降。不同条件有真实暴露与测量时间差，G2/G3/G5/G9虚拟Session节点不等同CBT场次。不能把图推进或阶段推进当临床改善。

G1首尾PHQ-9/BDI-II方向一致{long_agree}/5；抑郁/焦虑短表首末方向一致{sum(r['short_delta_direction_agrees'] for r in g1_cross)}/5。五run内中心化相关为{', '.join(number(r['short_within_run_centered_r']) for r in g1_cross)}；去实际时间趋势后为{', '.join(number(r['short_detrended_r']) for r in g1_cross)}。同源自评、重叠一周回顾窗、单病例及仅五节点使这些数字只能支持有限收敛。

原始scored与既有reviewed汇总有53处差异，已全部留档，继续使用已有reviewed规则；它不表示独立临床人工真值。PHQ第10个功能附加回答不计入PHQ-9九题总分。

![G1变化与噪声]({rel}figures/01_G1_变化与测量噪声.png)

![自评实际时间轨迹]({rel}figures/02_短量表实际时间轨迹.png)

![八条件各量表变化]({rel}figures/03_八条件分量表变化.png)

## 3. 实验B：正式执行、缺失与费用

{table(['方法','outer run','计划Session','有效Session','终态错误','实际请求','已知费用¥'],method_rows)}

请求起止时间（北京时间）：{started_bjt} 至 {finished_bjt}，墙钟{audit['wall_seconds']/60:.2f}分钟，最多4并发；原UTC时间保留在回执。实际返回模型：{', '.join(audit['actual_models'])}，温度0，thinking disabled，max_tokens4096。同一返回别名不保证底层权重永不更新。

输入总tokens {audit['usage']['prompt_tokens']:,}，其中cache hit {audit['usage']['cache_hit_tokens']:,}、miss {audit['usage']['cache_miss_tokens']:,}；输出{audit['usage']['completion_tokens']:,}。使用冻结价格及共享计价器逐回执重算，known费用与ledger一致；未知费用attempt数{audit['unknown_cost_attempts']}。{audit['reasoning_count_unavailable']}次回执未给reasoning token计数，不能伪造实测0；原始响应未发现非空reasoning_content，显式no-think门禁通过。2026-10-19再次核对[官方价表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)，与冻结费率一致。缓存命中影响费用，不是标注有效性的证据。

本批{audit['two_attempt_sessions']}场使用两次尝试；attempt失败原因：{json.dumps(audit['attempt_error_counts'],ensure_ascii=False)}。格式/精确引文校验失败是annotation error，与模型成功输出的insufficient严格分开；整场验证失败时不拼接未通过输出中的部分domain。未更改Prompt、放松引文或挑选有利结果。完整原request/response/usage留在cache，审计表见[requests_and_usage.csv]({rel}formal_run/requests_and_usage.csv)。

### 3.1 九症状域证据coverage

以下计数是9×Session的标注格，不是独立患者数；功能干扰不混入九域。present表示有证据，denied为明确否认，insufficient不记0；error表示整场标注失败。

{table(['方法','present','denied','insufficient','error','可观察／计划格'],coverage_rows)}

本批睡眠、食欲、死亡/自伤均无可观察症状证据，兴趣愉悦只有1格；**这是未满足观测条件，不是这些症状不存在**。G1的自我价值32/60场、功能干扰31/60场可观察；低落只有4/60场，而且没有同一G1 run相邻两场均可观察低落的有效对。PatientAct九症状可观察格仅3/108，不能把它解释成最轻或改善最快。

![症状域证据覆盖]({rel}figures/{figures[1]})

每点真实有效run数n_t、annotation error与insufficient分别保存在[session_domain_coverage.csv]({rel}formal_run/session_domain_coverage.csv)。轨迹图聚焦低落、自我价值及独立功能干扰，全部九症状域仍在覆盖图和CSV中保留。G1散点是可观察run均值，淡线是同一run，均值不连接成一条“个人曲线”；NA不填零、不跨缺失点连线。曲线平坦也可能来自0–3粗编码与窄会谈主题，不能自动判为病程稳定或机械。

![可观察表达与功能干扰轨迹]({rel}figures/{figures[0]})

### 3.2 相邻变化、平滑与反弹

预设按domain分析，下面集中展示低落、自我价值及独立功能干扰；全部10域run级原始统计仍在 `observer_domain_runs.csv`。步长/平坦率先在各run内计算，再对有资格的run等权平均；n为真正贡献run数。只比较相邻且同域都有证据的Session，不跨NA计算步长。S12−S1要求两个端点都可观察。

{table(['方法','域','有效相邻对','平均绝对步长（run n）','平坦比例','下降比例','S12−S1（run n）','连续可观察段最大反弹均值'],dynamics_rows)}

具体可支持的描述如下：

- **G1**：自我价值、功能干扰的可观察相邻对仅18/55、16/55；平均绝对步长0.480/0.647，平坦比例0.520/0.353，说明有效子集存在波动。S12−S1均为−1但只有1/5 run有端点资格。自我价值均值从S1的2（5个run）到S12的1（1个run）伴随贡献run大幅减少，不能直接解释成五run都改善。
- **Patient-Ψ**：自我价值12场均为2，11个相邻对全部平坦；功能干扰有短暂下降后回升，S12−S1为0。它表现为局部表达编码稳定，并不是获得真人动力学等效证据。
- **RoleplayDoh**：自我价值S12−S1为0，功能干扰+1，局部有下降和回升；S5/S6因标注错误不可观察。不能把缺失连接成改善曲线，也不能把+1当架构导致恶化的因果效应。
- **AnnaAgent-base**：自我价值和功能干扰有效相邻对均10个，平坦比例0.80/0.70，后段有1分上下变动。S1是annotation error，因此不能估S12−S1，而不是基线症状为0。
- **PatientAct**：自我价值仅2场、功能干扰7场可观察，平坦比例1.00分别只来自1个/4个有效相邻对。现象更接近低披露与有限编码变化，不能说它稳定康复或机械改善。
- **MindVoyager**：功能干扰首末下降1分，但有中间上升/回落；自我价值有缺失，首末变化不可估。它与G1不是同等重复数，不能比较均值后宣称优于G1。

严格九域共同可观察的相邻Session对为{analysis['strict_nine_domain_eligible_session_pairs']}/110；至少三个共同域的探索性对为{analysis['exploratory_three_domain_eligible_session_pairs']}/110。后者每对domain集合可能不同，不能串成统一总症状曲线，更不能拿方法间均值给健康排名。九域聚合不可用是coverage结论，不是零症状。

本批没有任一域-run触发“三个连续等幅负步长”的机械改善诊断。该简单标志与表达编码的取值范围有关，既不证明没有机械行为，也不证明像人。波动同时可能包含文本披露差异和观察器误差；B每场只有一次采纳标注，没有单独重测observer噪声，不能把A的量表测量噪声当B的标注误差。恒定下降步长、向上步、反转和最大反弹均为描述性诊断，不使用虚构的人类阈值。

## 4. 共同CBT阶段敏感性

{table(['方法','已覆盖阶段数','缺失阶段','原生treatment_completed'],stage_table)}

全部方法的共同阶段是{', '.join(s for s in CBT_STAGES if s in manifest['shared_stages'])}。重复阶段先在run内按domain汇总，要求该阶段每个重复场都有证据才纳入严格敏感性；保留真实重复/停留，不用Session序号冒充CBT阶段。

下表对齐共同阶段，最多9个相邻阶段对/run；最后变化为共同首阶段session1→末阶段session4.2，**不再是S12−S1**，不能直接当同一效应值相减。完整结果见[common_stage_run_dynamics.csv]({rel}formal_run/common_stage_run_dynamics.csv)。

{table(['方法','域','有效阶段相邻对','平均绝对步长（run n）','共同首末阶段变化（run n）'],phase_rows)}

敏感性分析保留了Patient-Ψ自我价值平坦、PatientAct少量可观察对平坦的描述，但不足以给人类效度判断。AnnaAgent-base自我价值的平均绝对步长从全Session的0.200降为共同阶段的0，说明后期覆盖会改变波动比较；MindVoyager功能干扰全Session端点−1变为共同阶段端点0。RoleplayDoh功能端点从+1变为+0.5，部分来自重复首阶段的run内平均。G1自我价值和功能共同阶段端点均−1，但仅2/5、3/5 run有资格，仍不是完整面板疗效。

![实际阶段coverage]({rel}figures/04_六方法阶段覆盖.png)

共同阶段只能减轻进度覆盖差异；无法消除医生协议、场景、路由、停止规则或单run问题。RoleplayDoh第4场起check后端有历史修订；它是混合后端路径，不能给架构净效应结论。baseline中只有MindVoyager原生标记treatment_completed=true，其余未完成；治疗流程的完成标志不等于症状康复。

## 5. G1对话观察与既有自评是否收敛

冻结主分析要求S2/4/6/8/10真实时间严格匹配，并在五点都可观察的相同至少三个九症状域上计算关系。功能干扰独立，不用于凑足九症状域数量；annotation error也不能当insufficient或症状0。

{table(['G1 run','时间对齐节点','五点固定可观察症状域','主分析资格','相关r','去趋势r'],p_table)}

主分析实际合格{eligible}/5，不能靠换域、删节点或放松门槛得到“通过”。这与A的抑郁/焦虑短表相关是不同问题，二者不能混报。

为解释证据缺口，另输出明确标为**事后描述性**的单域诊断：低落、自我价值、独立功能干扰分别与抑郁短表在有证据的匹配节点对照。常量序列r=NA，不记为r=0或高度一致；只有3节点时不报去趋势相关，因为扣线性趋势后残差只有一维，相关可被几何关系强迫为±1。至少4节点也仍很不稳，不替代主分析、不作多次显著性检验。详见[g1_posthoc_domain_convergence.csv]({rel}formal_run/g1_posthoc_domain_convergence.csv)。

## 6. 证据质量、终态错误与解释边界

所有采纳结果均通过当前患者原话逐字引用、role、时间类型、JSON schema和全局Judge身份校验；这保证出处与格式，不保证症状语义或强度正确。固定seed20261019按方法及present/denied/insufficient抽取{len(sample)}条证据审查材料，见[evidence_review_sample.csv]({rel}formal_run/evidence_review_sample.csv)。**该表是待临床/独立人工复核材料，不是human reference，不虚构准确率。**

助手对固定样本作了定性阅读，标记{len(semantic_flags)}例需独立复核的边界问题（原标签全部保留）：

{table(['任务','域','原编码','需复核问题'],[[r['task_id'],DOMAIN_ZH[r['domain']],str(r['original_state'])+' '+str(r['original_intensity']),r['issue_for_review']] for r in semantic_flags])}

这些案例显示观察器可能将一般社交担忧或焦虑动作扩大解释为症状，也可能忽略患者否定/修正的语义边界。此处不是独立临床裁决，不按4/30给错误率，更不能凭格式通过声称临床准确。完整引文见[evidence_semantic_flags.csv]({rel}formal_run/evidence_semantic_flags.csv)。以下六个终态错误则是另一个层面的格式/出处校验失败：

{table(['任务','方法','Session','终态原因'],final_errors) if final_errors else '无终态错误。'}

各方法会谈主题和披露机会不同：未问睡眠/食欲不等于这些症状已经消失。患者同意医生建议、愿意尝试作业、叙事/主诉图推进或积极一句话都不能直接转换成改善。结果支持的是当前文本症状表达的有限可追踪性，不能推断完整潜在抑郁状态。

单病例、G1五路径与baseline单路径、协议/阶段不完全一致、LLM观察器缺独立语义校准及人类参照，是本实验的解释上限。不做Session当患者的显著性检验，不报告官方PsyDyBench通过分或真人等效分。

## 7. 完整性、测试及复算

本批执行前后校验冻结manifest、Prompt/validator/transport源码及依赖、全部transcript/source_map和A原始数据hash；回执请求逐字等于预先冻结请求，费用逐条重算并与budget一致。原始0929、R02、A图表与量表结果未改写。新报告器在冻结评分包之外，保证推理期间不修改任何评分代码。

前轮新增33项离线/mock测试通过，相关测试56项通过；另两项旧baseline fixture路由hash失败已在 `offline_test_results.txt` 留档，不为本实验修改旧配置或放松校验。新增正式报告测试与本次完整性审计另见 `formal_run/validation.json`。报告器只读取已落盘回执，复算无需新增付费请求：

```bash
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.psychological_dynamics_results
```

本批推理已执行，不重复prepare、不重抽两次耗尽的错误。保留首轮干跑及零API验证作为历史记录，不将它们误当当前费用/标注状态。

## 8. 图表选择与后续需要

保留实验A及阶段覆盖4张图，新增可观察表达/功能轨迹与证据覆盖2张，共6张canonical PNG。轨迹聚焦低落、自我价值与功能干扰，其他稀疏/全NA域在完整coverage图中呈现，不扩张空白分面。不生成by_repeat展开（汇报价值低）、重复箱/柱图和格式副本（信息重复）、人际ICC/AR/临床排名（单病例短面板与baseline n=1不满足）、human-reference/baseline自评曲线（数据缺失）。主收敛无资格时不造相关散点图。

下一步若需要更强结论，应先做独立语义/时间证据校准、统一医生和同构测量，再增加baseline独立重复及多persona、人类纵向锚。新增这些实验需要另行设计与授权，本批不自动启动。
'''
    (docs/REPORT_NAME).write_text(text,encoding='utf-8')
    generated={str(p):sha(p) for p in folder.glob('*') if p.is_file() and p.name not in ('report_manifest.json','validation.json')}
    generated[str(docs/REPORT_NAME)]=sha(docs/REPORT_NAME)
    save(folder/'report_manifest.json',{'reporter_source_sha256':sha(__file__),'immutable_generated':generated,
         'scorer_manifest_sha256':sha(output/'manifest.json'),'raw_receipt_files':len(audit['sources']),
         'status':'complete_with_errors' if audit['session_status'].get('error',0) else 'complete',
         'new_api_calls_by_reporting':0})
    return {'report':str(docs/REPORT_NAME),'sessions':audit['session_status'],'requests':audit['requests'],
            'known_cost_cny':audit['known_cost_cny'],'primary_convergence_eligible_runs':eligible}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=DEFAULT);parser.add_argument('--docs',type=Path,default=DOCS)
    args=parser.parse_args();print(json.dumps(build(args.output,args.docs),ensure_ascii=False,indent=2))
