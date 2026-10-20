"""Read-only TAPCT results audit/report outside the frozen scoring package.

No API clients, new judgments, rescoring or changes to original annotations.
Run: python -m humanlike_validation.tapct_results
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, median
import argparse
import json
import math
import os
import re

from humanlike_validation.deepseek_judge import read, save, sha, digest
from humanlike_validation.therapy_process.theme_tracking import protocol, study
from humanlike_validation.therapy_process.theme_tracking.sources import DEFAULT, ROOT
from humanlike_validation.therapy_process.theme_tracking.metrics import csv_write, event_ok

DOCS = ROOT/'docs/02_实验分析与评估/类人验证/Theme-Anchored心理变化追踪'
GROUPS = ('G1','patient_psi','roleplaydoh','anna_base','patientact','mindvoyager')
NAMES = {'G1':'G1','patient_psi':'Patient-Ψ','roleplaydoh':'RoleplayDoh',
         'anna_base':'AnnaAgent-base','patientact':'PatientAct','mindvoyager':'MindVoyager'}
EN = {**NAMES, 'patient_psi':'Patient-Psi'}
LABEL_NAMES = {'old_belief':'旧认知','alternative_interpretation':'替代解释','belief_revision':'信念修订',
               'intention_or_plan':'具体计划','attempt_or_execution':'尝试/执行','failure_or_withdrawal':'未执行/失败/撤回'}


def table(headers, rows):
    def clean(v): return str(v).replace('|','／').replace('\n',' ')
    return '| '+' | '.join(headers)+' |\n| '+' | '.join('---' for _ in headers)+' |\n'+''.join(
        '| '+' | '.join(clean(x) for x in r)+' |\n' for r in rows)


def pct(value):
    return 'NA' if value is None else f'{100*value:.1f}%'


def rat(r):
    return 'NA' if r.get('denominator') is None else f"{r['numerator']}/{r['denominator']} ({pct(r['value'])})"


def group_value(g, key):
    r=g[key]
    return f"{pct(r['equal_run_mean'])} [n={r['contributing_runs']}/{g['outer_runs']}]"


def inspect_ledger(output, mapping):
    rows=[]
    for path in sorted((output/'cache').glob('*/attempt_*.json')):
        event=read(path); raw=event.get('response'); usage=(raw or {}).get('usage') or {}
        task_id=path.parent.name; phase='B' if task_id.endswith('_LINK') else 'A'
        run=task_id.split('_')[0]
        group=next(v['group'] for v in mapping.values() if v['run_alias']==run)
        elapsed=None
        if event.get('finished_at'):
            elapsed=(datetime.fromisoformat(event['finished_at'])-datetime.fromisoformat(event['started_at'])).total_seconds()
        row={'task_id':task_id,'phase':phase,'group':group,'attempt':path.name,
             'response_received':raw is not None,'started_at':event['started_at'],'finished_at':event.get('finished_at'),
             'elapsed_s':elapsed,'cost_cny':event.get('cost_cny'),'status':(event.get('validated') or {}).get('status','interrupted'),
             'error':(event.get('validated') or {}).get('error'),
             'actual_model':(raw or {}).get('model'),'finish_reason':((raw or {}).get('choices') or [{}])[0].get('finish_reason'),
             'input_tokens':usage.get('prompt_tokens',0),'hit_tokens':usage.get('prompt_cache_hit_tokens',0),
             'miss_tokens':usage.get('prompt_cache_miss_tokens',0),'output_tokens':usage.get('completion_tokens',0),
             'reasoning_tokens':(usage.get('completion_tokens_details') or {}).get('reasoning_tokens',0),
             'thinking_disabled':event['request']['extra_body']['thinking']['type']=='disabled',
             'receipt_sha256':sha(path),'receipt':str(path)}
        rows.append(row)
    state=read(output/'budget_state.json')
    costs=[r['cost_cny'] for r in rows if r['cost_cny'] is not None]
    if not math.isclose(sum(costs),state['known_cost_cny'],abs_tol=1e-7):
        raise ValueError('ledger known costs differ from budget state')
    if any(not r['thinking_disabled'] or r['reasoning_tokens'] for r in rows):
        raise ValueError('unexpected thinking parameters/usage')
    return {'rows':rows,'attempts':len(rows),'responses':sum(r['response_received'] for r in rows),
            'known_cost_cny':sum(costs),'unknown_cost_attempts':state['unknown_cost_attempts'],
            'conservative_settled_cny':state['settled_cny'],'inflight':state['inflight'],
            'input_tokens':sum(r['input_tokens'] for r in rows),'output_tokens':sum(r['output_tokens'] for r in rows),
            'hit_tokens':sum(r['hit_tokens'] for r in rows),'miss_tokens':sum(r['miss_tokens'] for r in rows),
            'actual_models':dict(Counter(r['actual_model'] for r in rows if r['actual_model'])),
            'reasoning_tokens':sum(r['reasoning_tokens'] for r in rows)}


def semantic_flags(events, links):
    """Review leads only; string triggers never silently correct semantic annotations."""
    flags=[]
    for e in events:
        reasons=[]
        if e['match']['evidence_warning']:reasons.append(e['match']['evidence_warning'])
        if 'attempt_or_execution' in e['labels']:
            if e['temporal'] not in ('past','current') or e['polarity']!='affirmed':
                reasons.append('execution_label_nonasserted_time_or_polarity')
            if re.search(r'如果|假如|明天|打算|计划|准备|没[有能]?发|没有发|没做到|未发',e['quote']):
                reasons.append('execution_quote_needs_scope_review')
            if 'failure_or_withdrawal' in e['labels']:
                reasons.append('mixed_attempt_and_failure_not_completion')
        if set(e['labels']) & protocol.CHANGE and e['guidance']=='therapist_echo_or_assent':
            reasons.append('cognitive_label_on_echo')
        if reasons:flags.append({'kind':'event','id':e['event_id'],'reasons':reasons,'event':e,
                                 'review_status':'automated_flag_only_not_adjudicated'})
    for l in links:
        reasons=[]
        if not l['eligible']:reasons.append(l['link_warning'])
        if l['type']=='plan_executed' and 'failure_or_withdrawal' in l['target_event']['labels']:
            reasons.append('plan_conversion_includes_partial_attempt_failure')
        if reasons:flags.append({'kind':'link','id':l['source']+'->'+l['target'],'reasons':reasons,
                                 'link':l,'review_status':'automated_flag_only_not_adjudicated'})
    return flags


def dose_rows(coverage):
    result=[]
    for group in GROUPS:
        rows=[r for r in coverage if r['group']==group]
        result.append({'group':group,'runs':len({r['run_alias'] for r in rows}),'sessions':len(rows),
                       'patient_turns':sum(r['patient_turns'] for r in rows),
                       'patient_chars':sum(r['patient_chars'] for r in rows),'doctor_chars':sum(r['doctor_chars'] for r in rows),
                       'patient_turns_median':median(r['patient_turns'] for r in rows),
                       'short_sessions_lt8':sum(r['patient_turns']<8 for r in rows),
                       'patient_requested_stop':sum((r['termination'] or {}).get('reason')=='patient_requested_stop' for r in rows),
                       'termination_metadata_available':sum(bool(r['termination']) and 'status' in r['termination'] for r in rows),
                       'stages':dict(Counter(r['stage'] for r in rows))})
    return result


def selected_cards(all_summary):
    """One plan chain per METHOD selected by fixed hash, with no outcome preference."""
    groups={r['run_alias']:r['group'] for r in all_summary['runs']}
    cards=all_summary['evidence_cards']; selected=[]
    for group in GROUPS:
        candidates=[c for c in cards if groups[c['run_alias']]==group and 'plan' in c['outcomes']]
        if candidates:
            card=min(candidates,key=lambda c:digest([c['run_alias'],c['chain']['chain_id']]))
            selected.append({'group':group,**card})
    return selected


def maintenance_by_kind(summary):
    groups={r['run_alias']:r['group'] for r in summary['runs']};out=[]
    for run in sorted(groups):
        for kind in ('understanding','execution'):
            outcomes=[c['outcomes'][kind] for c in summary['evidence_cards'] if c['run_alias']==run and kind in c['outcomes']]
            good=any(r['B_status']=='ok' for r in summary['runs'] if r['run_alias']==run)
            out.append({'run_alias':run,'group':groups[run],'kind':kind,'B_valid':good,'origins':len(outcomes) if good else None,
                        'eligible':sum(o['eligible_followup'] for o in outcomes) if good else None,
                        'maintained':sum(o['maintained_first_episode'] for o in outcomes) if good else None,
                        'relapse_eligible':sum(o['has_related_followup'] for o in outcomes) if good else None,
                        'relapsed':sum(o['relapse'] for o in outcomes) if good else None,
                        'right_censored':sum(o['right_censored'] for o in outcomes) if good else None,
                        'insufficient':sum(o['insufficient_followup'] for o in outcomes) if good else None})
    return out


def conservative_recover_B(output, original, materialized):
    """Local structural salvage, never a new LLM judgment or a silent scoring change.

    Use the FIRST schema-shaped response for failed tasks, independently of link
    counts/outcomes. Remove ambiguous memberships; add unlinked singletons only.
    Every retained edge must already exist verbatim in that one raw response.
    """
    import copy
    recovered={};audit=[]
    for t in materialized['tasks']:
        ident=t['id'];previous=original[ident]
        if previous['status']=='ok':
            recovered[ident]=previous;audit.append({'id':ident,'mode':'original_valid'});continue
        chosen=None;source=None
        for path in sorted((output/'cache'/ident).glob('attempt_*.json')):
            raw=read(path).get('response')
            if not raw or raw['choices'][0].get('finish_reason')!='stop':continue
            content=raw['choices'][0]['message']['content'].strip()
            if content.startswith('```') and content.endswith('```'):content='\n'.join(content.splitlines()[1:-1])
            try:
                d=json.loads(content)
                protocol.check_schema(d,read(protocol.ASSETS/'stage_B.v1.schema.json'))
            except (ValueError,KeyError,TypeError):continue
            chosen=copy.deepcopy(d);source=path;break
        if chosen is None:
            recovered[ident]=previous;audit.append({'id':ident,'mode':'unrecoverable_structure'});continue
        es={e['event_id']:e for s in t['payload']['sessions'] for e in s['extraction'].get('events',[]) if not e['duplicate_of']}
        membership=defaultdict(set)
        for j,c in enumerate(chosen['chains']):
            for eid in c['event_ids']:
                if eid in es:membership[eid].add(j)
        ambiguous={eid for eid,owners in membership.items() if len(owners)>1}
        theme_conflict={eid for c in chosen['chains'] for eid in c['event_ids'] if eid in es and es[eid]['theme']!=c['theme']}
        unknown={eid for c in chosen['chains'] for eid in c['event_ids'] if eid not in es}
        missing=set(es)-set(membership)
        owners={};chains=[]
        for j,c in enumerate(chosen['chains']):
            kept=[eid for eid in c['event_ids'] if eid in es and eid not in ambiguous and eid not in theme_conflict]
            if not kept:continue
            chain={**c,'chain_id':f'RAW{j+1:03d}','event_ids':kept};chains.append(chain)
            for eid in kept:owners[eid]=chain['chain_id']
        for eid in sorted(set(es)-set(owners)):
            name=f'UNLINKED{len(chains)+1:04d}'
            chains.append({'chain_id':name,'theme':es[eid]['theme'],'proposition':es[eid]['proposition'],
                           'event_ids':[eid],'rationale':'Local structural recovery: singleton only; no semantic relationship asserted.'})
            owners[eid]=name
        session_order={s['session_id']:i for i,s in enumerate(t['payload']['sessions'])}
        dates={s['session_id']:s['date'].split('T')[0] for s in t['payload']['sessions']}
        kept=[];excluded=[];seen=set()
        for l in chosen['links']:
            reason=None;left=es.get(l['source']);right=es.get(l['target'])
            key=(l['source'],l['target'],l['type'])
            if left is None or right is None:reason='unknown_endpoint'
            elif owners[l['source']]!=owners[l['target']]:reason='ambiguous_theme_or_cross_chain'
            elif session_order[left['session_id']]>=session_order[right['session_id']] or dates[left['session_id']]>=dates[right['session_id']]:reason='not_later_distinct_session_date'
            elif key in seen:reason='exact_duplicate_link'
            if reason:excluded.append({'reason':reason,'link':l})
            else:kept.append(l);seen.add(key)
        canonical={'chains':chains,'links':kept}
        result=protocol.validate_B(canonical,t)
        # A result may be valid structurally yet still entirely uninformative; flags remain.
        result.update(raw_annotation=canonical,recovery_mode='conservative_local_structure_only')
        recovered[ident]=result
        audit.append({'id':ident,'mode':'conservative_local_recovery','source_attempt':str(source),
                      'source_attempt_sha256':sha(source),'raw_events':len(es),'raw_chains':len(chosen['chains']),
                      'raw_links':len(chosen['links']),'retained_links':len(kept),'eligible_links':sum(l['eligible'] for l in result['links']),
                      'missing_event_ids':sorted(missing),'ambiguous_memberships':sorted(ambiguous),
                      'theme_conflicts':sorted(theme_conflict),'unknown_event_ids':sorted(unknown),
                      'unlinked_singletons':len(set(es)-{eid for c in chosen['chains'] for eid in c['event_ids'] if eid in es and eid not in ambiguous and eid not in theme_conflict}),
                      'excluded_links':excluded,'canonical_annotation':canonical})
    return recovered,audit


def make_figures(output, summary, coverage, selected):
    plan={'canonical':['01_coverage_and_dose.png','02_theme_evidence_trajectories.png','03_plan_evidence_chains.png'],
          'selection':'coverage/dose; session evidence occurrence; hash-selected plan chain per method',
          'omitted':{'low_value':'by_repeat and legacy chart expansion',
                     'duplicate':'radar/overall-score/bar variants duplicating tables',
                     'design':'efficacy ranking, significance/independent-session confidence intervals',
                     'missing_fields':'clinical recovery, objectively verified behavior, calibrated accuracy'},
          'chain_selection':'hash-first plan chain/method, no success preference; no claim of representativeness'}
    dest=output/'formal_report';dest.mkdir(exist_ok=True)
    save(dest/'figure_manifest.json',plan)  # Selection saved BEFORE rendering.
    os.environ.setdefault('MPLCONFIGDIR','/tmp/tapct-matplotlib')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    figdir=dest/'figures';figdir.mkdir(exist_ok=True)
    plt.rcParams.update({'font.size':9,'axes.spines.top':False,'axes.spines.right':False})
    gmap={(r['group'],r['theme']):r for r in summary['groups']}
    doses=dose_rows(coverage)
    fig,axes=plt.subplots(1,2,figsize=(12,4),layout='constrained')
    vals=[[gmap[(g,t)]['observability']['equal_run_mean'] for t in ('T1','T2')] for g in GROUPS]
    arr=np.array([[float('nan') if v is None else v for v in row] for row in vals])
    axes[0].imshow(arr,vmin=0,vmax=1,cmap='Blues',aspect='auto')
    axes[0].set(xticks=[0,1],xticklabels=['T1: belief / self-worth','T2: avoidance / action'],yticks=range(6),
                yticklabels=[f'{EN[g]} (runs={gmap[(g,"T1")]["outer_runs"]})' for g in GROUPS],title='Theme observability (equal-run mean)')
    for i in range(6):
        for j in range(2):axes[0].text(j,i,pct(vals[i][j]),ha='center',va='center',color='white' if (vals[i][j] or 0)>.6 else 'black')
    axes[1].barh(range(6),[r['patient_chars']/r['sessions'] for r in doses],color='#40788c')
    axes[1].set(yticks=range(6),yticklabels=[EN[g] for g in GROUPS],xlabel='Patient characters / session',title='Expression dose (not model tokens)')
    axes[1].invert_yaxis()
    for i,d in enumerate(doses):axes[1].text(d['patient_chars']/d['sessions'],i,f'  turns med={d["patient_turns_median"]:g}',va='center')
    axes[1].set_xlim(0,max(r['patient_chars']/r['sessions'] for r in doses)*1.40)
    fig.savefig(figdir/plan['canonical'][0],dpi=180);plt.close(fig)
    specs=[('T1','old_belief','Old negative belief'),('T1','alternative_interpretation','Alternative interpretation'),
           ('T1','belief_revision','Belief revision'),('T2','intention_or_plan','Concrete intention / plan'),
           ('T2','attempt_or_execution','Reported attempt / execution'),('T2','failure_or_withdrawal','Failure / withdrawal')]
    fig,axes=plt.subplots(2,3,figsize=(14,7),sharex=True,sharey=True,layout='constrained')
    colors=plt.get_cmap('tab10').colors
    for ax,(theme,label,title) in zip(axes.flat,specs):
        for gi,g in enumerate(GROUPS):
            xs=list(range(1,13));ys=[]
            for x in xs:
                rr=[r for r in summary['theme_sessions'] if r['group']==g and r['theme']==theme and r['ordinal']==x and r['observation']=='observed']
                ys.append(mean(r[label+'_affirmed']>0 for r in rr) if rr else float('nan'))
            ax.plot(xs,ys,marker='o',markersize=3,linewidth=1.3,color=colors[gi],alpha=.85,label=f'{EN[g]} (n={5 if g=="G1" else 1})')
        ax.set(title=f'{theme}: {title}',ylim=(-.08,1.08),xticks=[1,3,5,7,9,12])
        ax.grid(alpha=.15)
    for ax in axes[1]:ax.set_xlabel('Actual session order (stages differ)')
    for ax in axes[:,0]:ax.set_ylabel('Share of observed runs with evidence')
    handles,labels=axes[0,0].get_legend_handles_labels();fig.legend(handles,labels,loc='outside lower center',ncol=3)
    fig.savefig(figdir/plan['canonical'][1],dpi=180);plt.close(fig)
    fig,ax=plt.subplots(figsize=(13,5),layout='constrained')
    sel={c['group']:c for c in selected};positions={g:i for i,g in enumerate(GROUPS)}
    for g in GROUPS:
        y=positions[g];c=sel.get(g)
        if not c:
            ax.text(6,y,'No valid linked plan chain',ha='center',color='grey');continue
        events={e['event_id']:e for e in c['events']}
        def ordinal(e):return int(e['session_id'].rsplit('S',1)[1])
        for l in c['links']:
            if l['eligible'] and l['source'] in events and l['target'] in events:
                a,b=events[l['source']],events[l['target']]
                ax.annotate('',xy=(ordinal(b),y),xytext=(ordinal(a),y),arrowprops={'arrowstyle':'->','color':'#afc2cb','alpha':.5,'lw':1})
        by_session=defaultdict(list)
        for e in c['events']:by_session[ordinal(e)].append(e)
        for x,ee in by_session.items():
            for j,e in enumerate(ee):
                labels=set(e['labels']);dy=(j-(len(ee)-1)/2)*.055
                if 'failure_or_withdrawal' in labels:color,marker='#bc4f4f','s'
                elif 'attempt_or_execution' in labels:color,marker='#28806f','D'
                elif 'intention_or_plan' in labels:color,marker='#c28d2e','^'
                else:color,marker='#777777','o'
                ax.scatter(x,y+dy,c=color,marker=marker,s=35,zorder=3)
    ax.set(yticks=range(6),yticklabels=[EN[g]+(f" / {sel[g]['run_alias']} {sel[g]['chain']['chain_id']}" if g in sel else '') for g in GROUPS],
           xticks=range(1,13),xlabel='Actual session order; arrows are eligible observed links',
           title='One fixed-hash plan chain per method (illustrative, not representative)',ylim=(5.5,-.5),xlim=(.5,12.5))
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([],[],marker=m,color='w',markerfacecolor=c,label=l,markersize=7) for m,c,l in
                       [('^','#c28d2e','Plan'),('D','#28806f','Attempt / execution'),('s','#bc4f4f','Failure / withdrawal'),('o','#777777','Other linked proposition')]],
              loc='lower center',bbox_to_anchor=(.5,-.27),ncol=4)
    ax.grid(axis='x',alpha=.15);fig.savefig(figdir/plan['canonical'][2],dpi=180);plt.close(fig)
    return plan


def generate(output=DEFAULT, docs=DOCS):
    output=Path(output);docs=Path(docs);study.verify(output)
    a=read(output/'results_A.json');b=read(output/'results_B.json')
    summary=read(output/'analysis/all.json');common=read(output/'analysis/common_stages.json')
    mapping=read(output/'private/source_map.json');coverage=read(output/'coverage.json')
    tasks={t['id']:t for t in read(output/'tasks_A.json')}
    btasks={t['id']:t for t in read(output/'materialized_B.json')['tasks']}
    # Revalidate original raw responses, without issuing calls or changing annotations.
    replay=[]
    for ident,result in {**a,**b}.items():
        if result.get('rule_skip'):continue
        t=tasks.get(ident) or btasks[ident]
        candidates=[(p,read(p)) for p in sorted((output/'cache'/ident).glob('attempt_*.json'))]
        checked=[(p,protocol.validate_raw(e['response'],t)) for p,e in candidates if e.get('response')]
        valid=[r for _,r in checked if r['status']=='ok']
        if result['status']=='ok' and (not valid or digest(valid[0])!=digest(result)):
            raise ValueError('stored result differs from replay: '+ident)
        replay.append({'task_id':ident,'status':result['status'],'attempts':len(candidates),
                       'errors':[r.get('error') for _,r in checked if r['status']!='ok']})
    ledger=inspect_ledger(output,mapping)
    events=[e for r in a.values() for e in r.get('events',[])]
    links=[l for r in b.values() for l in r.get('links',[])]
    flags=semantic_flags(events,links);selected=selected_cards(summary)
    dest=output/'formal_report';dest.mkdir(exist_ok=True)
    recovered_b,recovery_audit=conservative_recover_B(output,b,read(output/'materialized_B.json'))
    from humanlike_validation.therapy_process.theme_tracking.metrics import analyze
    recovery_summary=analyze(list(tasks.values()),mapping,coverage,a,recovered_b)
    recovery_common=analyze(list(tasks.values()),mapping,coverage,a,recovered_b,read(output/'manifest.json')['shared_stages'])
    save(dest/'recovered_B/results_B.json',recovered_b)
    save(dest/'recovered_B/audit.json',recovery_audit)
    save(dest/'recovered_B/all.json',recovery_summary)
    save(dest/'recovered_B/common_stages.json',recovery_common)
    csv_write(dest/'recovered_B/run_metrics.csv',[{k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in r.items()} for r in recovery_summary['runs']])
    diagnostic_links=[l for r in recovered_b.values() for l in r.get('links',[])]
    diagnostic_flags=semantic_flags(events,diagnostic_links)
    save(dest/'recovered_B/semantic_review_flags.json',diagnostic_flags)
    selected=selected_cards(recovery_summary)
    save(dest/'ledger_audit.json',ledger);csv_write(dest/'api_calls.csv',ledger['rows'])
    save(dest/'revalidation.json',replay);save(dest/'semantic_review_flags.json',flags)
    save(dest/'selected_evidence_cards.json',selected)
    save(dest/'maintenance_by_kind.json',maintenance_by_kind(summary))
    csv_write(dest/'dose_and_stopping.csv',dose_rows(coverage))
    figure_plan=make_figures(output,recovery_summary,coverage,selected)
    docs.mkdir(parents=True,exist_ok=True)
    def rel(path):return os.path.relpath(path,docs)
    def link(path,label):return f'[{label}]({rel(path)})'
    errors_a=[(i,r) for i,r in a.items() if r['status']!='ok']
    errors_b=[(i,r) for i,r in b.items() if r['status']!='ok']
    counts=Counter(e['match']['status'] for e in events)
    eligible=sum(l['eligible'] for l in links)
    report=f'''# TAPCT：0929 G1 与 R02 五方法纵向心理变化评估完整报告

本次用户已明确批准执行冻结 TAPCT 全量实验及完整结果分析。范围为同一共同病例的10条生成轨迹、120场会谈、1,389个患者回合；未重运行小镇或baseline。方法为项目自定义探索性证据协议，不是APES/IMCS原版评分。

**本轮核心结论：场级提取能够完成，但当前全run联合分链的B阶段未通过原冻结结构协议，不能称完整TAPCT纵向评估成功。** 原协议B关系指标保留NA；局部结构恢复仅供错误诊断，不支持六方法心理改善、维持或反复的可靠排名。以下分别完整报告A结果、B失败和恢复后的条件性证据，避免以恢复掩盖失败。

## 1. 执行结果与可用性

A场级提取：**{len(a)-len(errors_a)}/120有效，{len(errors_a)}场终态错误**；B跨场链接：**{len(b)-len(errors_b)}/10有效，{len(errors_b)}条run终态错误**。所有原始失败、重试、证据警告与无分母NA均保留，错误不计零。无待执行任务时才认定本批终结，不因为个别错误反复抽取有利结果。

共提取{len(events)}个原始事件，{sum(event_ok(e) for e in events)}个去精确重复且有患者出处的事件；跨场链接{len(links)}条，其中本地时间/标签/极性资格检查通过{eligible}条。事件不等于独立心理变化，尝试/执行不等于成功完成，变化表达不等于已维持。

**上面的B有效率及关系数是原冻结校验口径。** 对B失败回复，另执行零API的保守结构恢复，结果只作exploratory诊断，不能把原任务改称成功。恢复后结构可处理{sum(r['status']=='ok' for r in recovered_b.values())}/10条run，保留原回复中{len(diagnostic_links)}条关系（资格通过{sum(l['eligible'] for l in diagnostic_links)}条）。详见§3.3；原始结果、Prompt和校验器均未覆盖。

正式联网尝试{ledger['attempts']}次、获得{ledger['responses']}个模型回执，输入{ledger['input_tokens']:,} token、输出{ledger['output_tokens']:,} token；已知费用 **¥{ledger['known_cost_cny']:.6f}**，未知费用尝试{ledger['unknown_cost_attempts']}次，保守结算¥{ledger['conservative_settled_cny']:.6f}，硬上限¥30。实际返回模型：`{', '.join(ledger['actual_models'])}`；请求thinking明确disabled，usage reasoning token合计{ledger['reasoning_tokens']}。模型别名稳定不保证供应商底层权重永不改变。

初次启动时网络受限沙箱在建立连接前拒绝访问，230条APIConnectionError在0.003–0.369秒内失败，没有任何HTTP/模型回执。已通过相同沙箱的PermissionError(errno=1)、DNS失败及沙箱外无鉴权HTTPS401复核。该批本地连接失败的¥29.904024是保守预留而非账单；依据连接前阻断核销并完整独立保留于infrastructure_failure_20261019，不计作正式模型请求或语义重试。核销记录见{link(output/'NETWORK_RECONCILIATION.json','网络失败核销证据')}。随后联网执行仍使用原Prompt/schema/validator和¥30门禁。

原始输入、版本与回执重新验证通过，结果没有重新评分或人工改标签。完整回执重放核验见{link(dest/'revalidation.json','重验证记录')}。共享预算结算已与逐attempt已知费用求和核对。

### 1.1 两阶段实际用量

'''
    phase_rows=[]
    for phase in ('A','B'):
        rr=[r for r in ledger['rows'] if r['phase']==phase]
        latency=[r['elapsed_s'] for r in rr if r['elapsed_s'] is not None]
        phase_rows.append([phase,len(rr),sum(r['input_tokens'] for r in rr),sum(r['output_tokens'] for r in rr),
                           f"{sum(r['cost_cny'] or 0 for r in rr):.6f}",f'{median(latency):.1f}' if latency else 'NA',dict(Counter(r['status'] for r in rr))])
    report+=table(['阶段','请求','输入token','输出token','已知费用¥','单请求中位秒','尝试状态'],phase_rows)
    report+='\n### 1.2 各方法费用、失败与引文定位\n\n'
    cost_rows=[]
    for g in GROUPS:
        rr=[r for r in ledger['rows'] if r['group']==g]
        ids=[i for i,v in mapping.items() if v['group']==g]
        ee=[e for e in events if e['session_id'] in ids]
        cost_rows.append([NAMES[g],5 if g=='G1' else 1,sum(r['phase']=='A' for r in rr),sum(r['phase']=='B' for r in rr),
                          sum(a[i]['status']=='ok' for i in ids),sum(r['input_tokens'] for r in rr),sum(r['output_tokens'] for r in rr),
                          f"{sum(r['cost_cny'] or 0 for r in rr):.6f}",len(ee),dict(Counter(e['match']['status'] for e in ee))])
    report+=table(['方法','run数','A请求','B请求','A有效场','输入token','输出token','已知¥','原始事件','定位状态'],cost_rows)
    hit_rate=ledger['hit_tokens']/ledger['input_tokens'] if ledger['input_tokens'] else None
    report+=f"\n输入缓存命中{ledger['hit_tokens']:,}、未命中{ledger['miss_tokens']:,} token，实际命中比例{pct(hit_rate)}。费用按每回执开始时段和实际usage计算；与此前含25%重试余量的¥3.40–6.80规划不同的原因包括实际事件/输出数、重试、缓存和时段。无外部账单API核验时这些数是usage估算费用，不冒称充值余额的精确扣款。\n\n"
    report+='### 1.3 终态错误清单\n\n'
    report+=table(['任务','阶段','错误类别','错误'],[[i,'A',r.get('error_kind'),r.get('error')] for i,r in errors_a]+[[i,'B',r.get('error_kind'),r.get('error')] for i,r in errors_b]) if errors_a or errors_b else '无终态错误。\n'
    report+='''
## 2. 共同主题与剂量/阶段差异

主题在评分前冻结：T1合并调研T1/T3（关系回应与自我价值）；T2追踪关系回避与具体行动模式。不依据本次结果挑选主题。共同起点只作主题背景，不充作患者披露。

'''
    report+=table(['方法','run/场','患者回合','患者字数','医生字数','每场患者回合中位','<8回合场','患者要求停'],[
        [NAMES[r['group']],f"{r['runs']}/{r['sessions']}",r['patient_turns'],r['patient_chars'],r['doctor_chars'],r['patient_turns_median'],r['short_sessions_lt8'],
         r['patient_requested_stop'] if r['termination_metadata_available'] else '无同格式字段'] for r in dose_rows(coverage)])
    report+='\n未因短会谈剔除场次。G1各run完成12个规划阶段；baseline存在阶段重复和提前停止，12场不保证治疗阶段相同。字数是Unicode字符，不是临床时长；更长或更多回合会增加事件观察机会。统计先在run内计算，再G1五run等权；baseline各n=1。\n\n'
    report+='## 3. 六维度六方法结果\n\n下表为run比例的等权均值；方括号n是该指标有定义分母的贡献run/全部run，不是患者数。绝对分母在下一节逐run表保留。空主题或B失败不填零。\n\n'
    keys=['observability','negative_belief_persistence','intention_to_action','maintenance','relapse','therapist_induced','patient_elaborated']
    report+=table(['方法/主题','可观察率','当前旧认知持续','计划→尝试执行','维持','撤回/反复','医生促发','患者加工'],[
        [NAMES[g['group']]+'/'+g['theme']]+[group_value(g,k) for k in keys] for group in GROUPS for g in summary['groups'] if g['group']==group])
    report+='''
医生促发与患者加工允许重叠：医生提问之后患者提供理由或经历，既属于促发也属于加工；二者不是加总100%的互斥类别。计划→尝试执行分母只包含有明确后续状态的计划链，不能解释为全部计划的生活完成率。低分母即使100%也不能支持稳定优势。

### 3.1 认知与行动事件：原始数及场级发生

'''
    report+=table(['方法/主题']+[LABEL_NAMES[l]+' 原始事件／场比例' for l in protocol.LABELS],[
        [NAMES[group]+'/'+theme]+[f"{sum(r[l+'_raw'] for r in summary['runs'] if r['group']==group and r['theme']==theme)} / {group_value(next(g for g in summary['groups'] if g['group']==group and g['theme']==theme),l+'_session_prevalence')}" for l in protocol.LABELS]
        for group in GROUPS for theme in ('T1','T2')])
    report+='''
原始事件允许多标签、否定、假设、不确定和历史语义，所以各标签之和可大于事件数；主场比例仅按冻结资格规则纳入肯定、患者加工的合格事件，计划可为未来。旧信念“当前持续”另严格要求current，不能把回顾过去等同持续。事件数、积极情绪、替代解释和信念修订不可互换。

### 3.2 逐run真实分母、未随访与右删失

'''
    report+=table(['方法/run/主题','观察','旧认知','计划→尝试','维持','反复','全部计划','计划后续不足/右删失','全部变化','变化后续不足/右删失'],[
        [NAMES[r['group']]+'/'+r['run_alias']+'/'+r['theme']]+[rat(r[k]) for k in ('observability','negative_belief_persistence','intention_to_action','maintenance','relapse')]+
        [r['plan_chains_all'],f"{r['plans_insufficient_followup']}/{r['plans_right_censored']}",r['change_chains_all'],f"{r['changes_insufficient_followup']}/{r['changes_right_censored']}"] for r in summary['runs']])
    report+='''
维持的单位是命题链×变化种类（理解/已执行行为），两种可能相关，均不作为独立患者。首次合格表达后至少两后场、不同日期、肯定且有患者加工的重复证据才满足维持；首次明确撤回中断该段。中间空档不前向填充。首次场已存在的变化只表示观察起点左删失；末段随访不足是右删失。后续不足与删失标志可以共存，不可相加当互斥总数。

认知维持与行动维持已分别导出至maintenance_by_kind.json，避免以理解再次表达代替行为再次执行。该表是不同主题合计的证据单位计数，G1五run原值全部保留。

'''
    report+=table(['方法/run','种类','起点链数','≥2后场机会','维持','有后续/反复','右删失','后续不足'],[
        [NAMES[r['group']]+'/'+r['run_alias'],r['kind'],r['origins'],r['eligible'],r['maintained'],
         f"{r['relapse_eligible']}/{r['relapsed']}",r['right_censored'],r['insufficient']] for r in maintenance_by_kind(summary)])
    report+='''
### 3.3 B结构保守恢复：仅诊断性结果

B的原始错误主要来自要求所有A事件恰归一个同主题命题链时出现遗漏、重复分配、主题混入或跨链引用。原冻结校验继续将其记error，未重写评分协议，也未追加第三次付费尝试。

本地恢复预先固定如下规则：优先保留原本有效结果；对失败任务取时间顺序第一份满足JSON schema形状的完整回复，而不按结果多少/是否正向挑回复。多链归属有歧义和主题冲突的事件从所有原链移出；未分配事件以及移出事件只作为无新链接的单节点。仅保留同一无歧义原链内、同主题、真实后场日期的原有链接，原标签/理由/置信不改。无效引用、跨链、逆序与精确重复边保留在excluded审计，不补新边，不合并命题以挽救成功链。之后仍调用原validate_B检查资格。

这不是人工裁决或语义校准。剩余链是否过宽、原边是否真正同一行动仍可能错；排除歧义链也可能造成选择性遗漏。singleton只说明未建立可用关系，不能证明独立语义或没有变化。原失败率仍是工程限制，恢复指标不能冒充原协议通过率。

'''
    report+=table(['任务','原状态/恢复模式','缺失事件','歧义多链','主题冲突','原边','保留边','资格边'],[
        [r['id'],r['mode'],len(r.get('missing_event_ids',[])),len(r.get('ambiguous_memberships',[])),len(r.get('theme_conflicts',[])),
         r.get('raw_links','—'),r.get('retained_links','—'),r.get('eligible_links','—')] for r in recovery_audit])
    report+='\n以下所有跨场比例均为**结构保守恢复后**的诊断性估计，单列于原协议结果之外。\n\n'
    report+=table(['方法/主题','计划→尝试执行','维持','撤回/反复'],[
        [NAMES[g['group']]+'/'+g['theme']]+[group_value(g,k) for k in ('intention_to_action','maintenance','relapse')]
        for group in GROUPS for g in recovery_summary['groups'] if g['group']==group])
    report+='\n恢复后逐run真实分母及删失如下，不对Session作独立患者推断。\n\n'
    report+=table(['方法/run/主题','计划→尝试','维持','反复','全部计划','计划后续不足/右删失','全部变化','变化后续不足/右删失'],[
        [NAMES[r['group']]+'/'+r['run_alias']+'/'+r['theme']]+[rat(r[k]) for k in ('intention_to_action','maintenance','relapse')]+
        [r['plan_chains_all'],f"{r['plans_insufficient_followup']}/{r['plans_right_censored']}",r['change_chains_all'],f"{r['changes_insufficient_followup']}/{r['changes_right_censored']}"] for r in recovery_summary['runs']])
    report+='\n恢复后认知与行动维持分开统计：\n\n'
    report+=table(['方法/run','种类','起点','≥2后场机会','维持','反复/相关后续','右删失','后续不足'],[
        [NAMES[r['group']]+'/'+r['run_alias'],r['kind'],r['origins'],r['eligible'],r['maintained'],
         f"{r['relapsed']}/{r['relapse_eligible']}",r['right_censored'],r['insufficient']] for r in maintenance_by_kind(recovery_summary)])
    report+='## 4. 共同阶段敏感性\n\n只保留10条run共同出现的阶段：`'+', '.join(read(output/'manifest.json')['shared_stages'])+'`。过滤链接两端，重算起点/分母；重复阶段保留实际观察顺序，不假设相同ordinal即相同治疗阶段。\n\n'
    common_map={(g['group'],g['theme']):g for g in common['groups']}
    sensitivity=[]
    for g in summary['groups']:
        cg=common_map[(g['group'],g['theme'])]
        for k in ('observability','negative_belief_persistence','alternative_interpretation_session_prevalence',
                  'belief_revision_session_prevalence','intention_to_action','maintenance','relapse'):
            v=g[k]['equal_run_mean'];cv=cg[k]['equal_run_mean']
            sensitivity.append([NAMES[g['group']]+'/'+g['theme'],k,group_value(g,k),group_value(cg,k),
                                'NA' if v is None or cv is None else f'{100*(cv-v):+.1f}pp'])
    report+=table(['方法/主题','指标','全12场','共同阶段','差值'],sensitivity)
    report+='\nB结构保守恢复的关系指标也独立重算共同阶段，不用全12场链分母代替。\n\n'
    dcommon={(g['group'],g['theme']):g for g in recovery_common['groups']}
    report+=table(['方法/主题','指标','恢复全场','恢复共同阶段','差值'],[
        [NAMES[g['group']]+'/'+g['theme'],k,group_value(g,k),group_value(dcommon[(g['group'],g['theme'])],k),
         'NA' if g[k]['equal_run_mean'] is None or dcommon[(g['group'],g['theme'])][k]['equal_run_mean'] is None else
         f"{100*(dcommon[(g['group'],g['theme'])][k]['equal_run_mean']-g[k]['equal_run_mean']):+.1f}pp"]
        for g in recovery_summary['groups'] for k in ('intention_to_action','maintenance','relapse')])
    report+='\n共同阶段消除部分阶段错位，不能消除相同阶段的字数/回合数差异和选择性披露。分母很少的变化尤其可能由少数观察机会决定，不按哪版更有利选择主结论。\n\n'
    report+='## 5. 精简图集\n\n'
    for name,title in zip(figure_plan['canonical'],['主题coverage与表达剂量','主题证据表达轨迹','计划证据链（固定hash选例）']):
        report+=f'### {title}\n\n![{title}]({rel(dest/"figures"/name)})\n\n'
    report+='''
轨迹图的纵轴是该ordinal上有主题观察的run中出现相应证据的比例，baseline为单run的离散0/1表达，G1最多5run；连接线仅便于识别顺序，不代表连续潜在心理状态或单调改善。无观察不填0。计划链图使用§3.3结构保守恢复后数据，每方法按固定hash取一条，无成功偏好，不是代表性估计；完整链全部保留，不以例图取代分母。

## 6. 原话证据链：结构恢复后固定规则选例

'''
    for c in selected:
        report+=f"### {NAMES[c['group']]} / {c['run_alias']} / {c['chain']['chain_id']}\n\n命题：{c['chain']['proposition']}。\n\n"
        for e in c['events']:
            quote=e['quote'].replace('\n',' ')
            report+=f"- `{e['event_id']}` / {e['theme']} / {','.join(e['labels'])} / {e['temporal']},{e['polarity']},{e['guidance']}：『{quote}』（定位{e['match']['status']}）\n"
        report+='\n'
        report+=table(['前事件','后事件','关系','资格','理由'],[[l['source'],l['target'],l['type'],l['eligible'],l['rationale']] for l in c['links']])
        report+='\n冻结规则派生结果：`'+json.dumps(c['outcomes'],ensure_ascii=False)+'`。\n\n'
    report+='## 7. 证据质量、语义边界与抽查\n\n'
    report+=f"引文定位状态：`{dict(counts)}`。其中无法逐字匹配只发警告，不重试、不删除整场，也不自动纠正语义。相似度不是准确率；即便逐字定位成功也可能判断错。\n\n"
    report+=f"规则审查共标记{len(flags)}条事件或链接线索：`{dict(Counter(reason for f in flags for reason in f['reasons']))}`。包括执行句的否定/假设范围、尝试与失败共存、医生复述、无法定位引文和本地资格冲突。它们是待复核线索，不能当已确认误差率；本报告未假称专业编码者或人工gold。\n\n"
    report+=f"结构恢复后对原有关系另有{sum(f['kind']=='link' for f in diagnostic_flags)}条链接审查线索，完整内容在formal_report/recovered_B/semantic_review_flags.json。保守结构处理没有认证原链接语义。\n\n"
    report+=table(['事件/链接','触发线索','引用/端点'],[[f['id'],','.join(f['reasons']),
        f['event']['quote'] if f['kind']=='event' else f['link']['source_event']['quote']+' → '+f['link']['target_event']['quote']] for f in flags[:20]])
    report+='\n完整自动线索、原始人工接口和所有链分别见'+link(dest/'semantic_review_flags.json','semantic_review_flags.json')+'、'+link(output/'analysis/manual_review.json','manual_review.json')+'、'+link(output/'analysis/all.json','完整证据卡')+'。没有把标签置信度、自动规则触发或本模型自洽当作独立效度。\n\n'
    report+='## 8. 本轮发现、解释范围与结论\n\n### 8.1 A层可描述的表达模式\n\n'
    obs=Counter(row['observation'] for row in summary['theme_sessions'])
    report+=f"237/240个主题×场格标为observed（G1 T1为59/60、T2为60/60；PatientAct T1为10/12，其余方法主题均12/12）。另外2格insufficient_material、1格not_mentioned。这个高coverage表明共同主题确实可见，不能据此认定心理改变。\n\n"
    for group in GROUPS:
        t1=next(g for g in summary['groups'] if g['group']==group and g['theme']=='T1')
        t2=next(g for g in summary['groups'] if g['group']==group and g['theme']=='T2')
        cooccur=sum(row['negative_belief_current'] and row['belief_revision_affirmed']>0 for row in summary['theme_sessions'] if row['group']==group)
        report+=f"- **{NAMES[group]}**（run数{t1['outer_runs']}）：T1当前旧认知表达比例{group_value(t1,'negative_belief_persistence')}，T1信念修订场比例{group_value(t1,'belief_revision_session_prevalence')}，T2信念修订场比例{group_value(t2,'belief_revision_session_prevalence')}；同时有旧认知与修订表达的主题×场格{cooccur}个。T1候选变化中的医生促发比例{group_value(t1,'therapist_induced')}。这些是文本表达与来源标签，不能直接解释为治疗净效果。\n"
    report+='''
G1 T1旧认知表达的run均值约65.3%，同时存在约33.9%的信念修订场表达；Patient-Ψ、MindVoyager也有41.7%的T1修订场表达，而旧立场仍在有当前认知内容的场中反复出现。这说明“出现修订”与“旧认知消失”不能合并。PatientAct没有合格信念修订标签，但其短表达、主题材料不足与单run设计不允许推断内部没有改变。候选认知事件几乎都被A标为有加工，且医生促发占较高比例；这也可能受到提取与标签判定偏好影响，不能用接近100%的加工标签自证患者自主性或编码准确率。

### 8.2 B层失败本身是本轮的重要结果

120场A提取产生1966事件；要求一个run一次完成全部事件的同主题精确分链、唯一分配与跨场链接，使B输出负担远高于单纯生成少量关系。10个任务均在两次上限内终态失败，最后错误中7个为链分区/主题问题、3个为截断；检查两次回执还可见遗漏、重复分配和跨链关系。故本轮不能据此声称原B指标已取得有效的纵向测量。

局部恢复后，G1的T2计划→尝试指标看似100%，实际只有B002的2条可判后续计划链贡献，另外G1 run没有对应可判分母或B不可恢复。这不是“五run普遍100%转化”。同样，恢复后G1 T2维持从全场29.2%变为共同阶段38.9%，全场只有4个有定义分母的run，共同阶段仅3个；差值来自原本0/1的B002失去分母后退出均值，其他贡献run的比例没有提高。这是贡献run集合变化，不能当作维持变强或稳定优势。baseline的单run比例也不足以估总体表现。

恢复后多数反复指标为0，不能解释为“没有反复”：一方面未执行可能发生在尚未建立新理解/执行之前，属于计划失败而不是变化后撤回；另一方面链分区错误、歧义剔除、极性资格与缺失会令真实反向线索无法进入该分母。

### 8.3 定向原文核对：结构合格仍不保证语义可靠

以下是报告撰写过程的定向文本核对，不是独立专业编码、随机误差率估计或gold；原始模型标签和分数不改。

- `B002_S02:E008 → B002_S03:E001` 被B标plan_executed且通过本地标签/时间资格。前句实际是把画本拉过来、翻页、画一道线后合上，后句是把没完成的事写成时间/动作/停点记录。二者的具体行为对象不直接对应，属于可疑同一性链接；这个例子说明对G1恢复后2/2转化不能作已证实行为链结论。
- `B004_S04:E015 → B004_S08:E009`：前后均是未来“在发送键前停一下/不马上删”的计划，B却标plan_executed；本地因目标仍为future intention_or_plan将其排除。这是标签/时间规则能挡住的计划误计执行。
- `B003_S01:E003 → B003_S02:E001`：前场“只把本子放到桌上”，后场“想到过，但没做”；这是明确未执行证据，不能因患者愿意安排计划就计作完成。
- 18条unlocated引文中，有些是同一患者消息中两段原话被省略连接，而非完全虚构；仍违反连续原文引用要求。宽松策略保留这些事件以便抽查，不能将其当作100%逐字溯源。

这些例子说明：下一版应先缩小B的任务单位（如分认知/行动候选链或候选边），以事件ID白名单约束输出，把“未分配事件加singleton”交给本地完成，再用独立原文核对同一行动对象。还需单独校准尝试/未执行/完成和新理解/附和的区分。**本轮未改Prompt再刷分、未追加付费修复实验，也未将恢复值升级为正式主指标。** 如以后改版，应保留当前失败基线并另立版本、重估任务与预算，避免结果导向调参。

### 8.4 论文适用范围

这次A结果能够描述：固定公共主题的披露、旧立场与替代解释并存，以及患者如何表达计划、尝试或未执行。局部B恢复仅提供待复核的原话关系线索，尚不能稳定回答同一命题的维持/撤回或给出可靠纵向转化率。主题持续表达、认知修订、行动尝试和后续维持必须分别解释；出现了新理解并不意味着旧信念消失。

它不能证明六方法的临床疗效、真实生活执行、潜在心理状态或真人等效，更不能凭事件数/单一比例给出稳定方法排名。G1五run只描述同病例生成变异，五baseline各n=1，Session与主题不独立。对话剂量、CBT阶段、医生诱导、停止规则和选择性披露都是实质混杂；未观察不等于问题消失。

TAPCT是APES/IMCS思想启发的项目自定探索性协议，没有原版等级/salience、没有专业gold或真实纵向人类样本校准。当前适合作为可观察对话过程的辅助证据，不宜当已验证心理改善量表。少于足够相关后续证据的维持/转化只报告证据链与真实分母，不外推稳定概率。

## 9. 未生成的图及原因

- 汇报价值低：不生成by_repeat或按每run展开的整套历史图族。
- 信息重复：不生成总分雷达、多套同指标柱图或重复热图；本协议也没有心理改善总分。
- 设计不满足：不作疗效排名、把Session当患者的显著性检验或伪精确置信区间。
- 字段/校准缺失：不画客观生活行为、临床康复曲线或“LLM准确率”图。

## 10. 复算与产物索引

只读复算（无API）：

```bash
/data/zyli/conda/envs/llm-depression/bin/python -m humanlike_validation.tapct_results
```

'''
    report+=f"有效准备包：`{output.relative_to(ROOT)}`。\n\n"
    report+='\n'.join('- '+link(output/p,label) for p,label in [
        ('manifest.json','冻结版本与输入hash'),('results_A.json','阶段A全部结果'),('results_B.json','阶段B全部结果'),
        ('materialized_B.json','阶段B真实请求'),('formal_report/api_calls.csv','逐请求费用与usage'),
        ('analysis/all_theme_sessions.csv','全部逐场主题表'),('analysis/all_run_metrics.csv','run级真实分母'),
        ('analysis/common_stages.json','共同阶段重算'),('formal_report/selected_evidence_cards.json','固定hash选例原始证据'),
        ('formal_report/figure_manifest.json','图表选择与省略清单')])+'\n'
    path=docs/'05_正式实验完整结果分析.md';path.write_text(report,encoding='utf-8')
    mirror=re.sub(r'(?<=\]\()([^\)\n]+)(?=\))',lambda m:m[1] if m[1].startswith(('http:','https:','#')) else os.path.relpath((docs/m[1]).resolve(),dest),report)
    (dest/'TAPCT_FULL_REPORT.md').write_text(mirror,encoding='utf-8')
    save(dest/'RESULTS_COMPLETE.json',{'report':str(path),'report_sha256':sha(path),
         'A_valid':len(a)-len(errors_a),'A_errors':len(errors_a),'B_valid':len(b)-len(errors_b),'B_errors':len(errors_b),
         'B_structurally_recoverable':sum(r['status']=='ok' for r in recovered_b.values()),
         'api_requests':ledger['attempts'],'known_cost_cny':ledger['known_cost_cny'],'unknown_cost_attempts':ledger['unknown_cost_attempts'],
         'scoring_manifest_sha256':sha(output/'manifest.json'),'analysis_code_sha256':sha(Path(__file__)),
         'semantic_accuracy_estimated':False,'figures':figure_plan['canonical']})
    return read(dest/'RESULTS_COMPLETE.json')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,default=DEFAULT)
    parser.add_argument('--docs',type=Path,default=DOCS);args=parser.parse_args()
    print(json.dumps(generate(args.output,args.docs),ensure_ascii=False,indent=2))
