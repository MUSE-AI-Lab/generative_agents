"""Full-cohort descriptive statistics and explicit post-hoc sensitivities, zero API."""
from collections import Counter,defaultdict
from copy import deepcopy
import csv
from pathlib import Path
from statistics import mean,stdev
import numpy as np
from humanlike_validation.deepseek_judge import read,save,sha
from humanlike_validation.annomi_kokoro.study import write_csv
from .study import DEFAULT,GROUPS,NAMES
from .protocol import TYPES,EMERGENCE
from .metrics import coverage,segmenter


def descriptive(values):
    values=[float(x) for x in values if x is not None]
    return {'n':len(values),'mean':mean(values) if values else None,'sd':stdev(values) if len(values)>1 else None,
            'min':min(values) if values else None,'max':max(values) if values else None}


def exclude_events(events,policy):
    def drop(e):
        future=e['main_type']=='Action' and e['temporal']=='future'
        enacted=e['main_type']=='Action' and e['temporal']=='in_session'
        return future or (policy=='drop_future_and_in_session_action' and enacted)
    return [e for e in events if not drop(e)]


def add_intervening_doctors(session,events):
    """Sensitivity upper bound, NOT adjudication of relevance or new primary spans."""
    order={m['message_id']:i for i,m in enumerate(session['messages'])};messages=session['messages'];result=deepcopy(events)
    additions=0
    for e in result:
        if not e['formal_eligible']:continue
        segs=e['located_segments'];seen={s['message_id'] for s in segs}
        patients=sorted({order[s['message_id']] for s in segs if s.get('role')=='patient' and s['valid_range']})
        for left,right in zip(patients,patients[1:]):
            if any(messages[i]['role']=='patient' for i in range(left+1,right)):continue
            for i in range(left+1,right):
                m=messages[i]
                if m['role']!='doctor' or m['message_id'] in seen:continue
                segs.append({'message_id':m['message_id'],'quote':m['content'],'valid_range':True,'role':'doctor',
                             'match':{'status':'sensitivity_doctor_fill','start':0,'end':len(m['content'])}})
                seen.add(m['message_id']);additions+=1
        e['located_segments']=sorted(segs,key=lambda s:(order[s['message_id']],s['match']['start'] or 0))
    return result,additions


def build(output=DEFAULT,*,dest=None,groups=GROUPS,names=NAMES,legacy_alias_sensitivity=True):
    GROUPS,NAMES=tuple(groups),names
    output=Path(output);root=Path(dest) if dest is not None else output/'full_report/analysis';records=read(root/'session_metrics.json')
    runs=read(root/'run_metrics.json');events=read(root/'events.json')
    sessions={s['session_id']:s for s in read(output/'sessions.json')};by_session=defaultdict(list)
    for e in events:by_session[e['session_id']].append(e)
    tok=segmenter();risk=[];sensitivity_rows=[];added=0
    for r in records:
        sid=r['id'];es=by_session[sid];original=r['primary']
        if original is None:
            sensitivity_rows.append({'id':sid,'group':r['group'],'run_alias':r['run_alias'],'phase':r['phase'],
                **{key:None for key in ('primary','characters','exact_ranges','patient_processed','patient_denominator',
                    'drop_future_action','drop_future_and_in_session_action','intervening_doctor_upper_bound')}})
            continue
        variants={'primary':original['salience']['overall'],
                  'characters':original['character_salience']['overall'],
                  'exact_ranges':r['exact_ranges']['salience']['overall'],
                  'patient_processed':r['patient_processed']['salience']['overall'],
                  'patient_denominator':100*original['patient_word_counts']['overall']/original['patient_words'] if original['patient_words'] else None}
        for policy in ('drop_future_action','drop_future_and_in_session_action'):
            subset=exclude_events(es,policy)
            variants[policy]=coverage(sessions[sid],{'events':subset},tok)['salience']['overall'] if len(subset)!=len(es) else variants['primary']
        filled,n=add_intervening_doctors(sessions[sid],es);added+=n
        variants['intervening_doctor_upper_bound']=coverage(sessions[sid],{'events':filled},tok)['salience']['overall'] if n else variants['primary']
        sensitivity_rows.append({'id':sid,'group':r['group'],'run_alias':r['run_alias'],'phase':r['phase'],**variants})
        for e in es:
            flags=[]
            if e['formal_eligible'] and e['main_type']=='Action' and e['temporal']=='future':flags.append('future_labelled_action')
            if e['formal_eligible'] and e['main_type']=='Action' and e['temporal']=='in_session':flags.append('in_session_action_requires_enactment_review')
            if e['formal_eligible'] and e['main_type']=='Reflection' and e['subtype']=='II' and e['temporal']=='future':flags.append('reflection_II_future_requires_change_basis_review')
            if e['main_type'] in ('Reconceptualization','Performing Change'):flags.append('all_high_order_review')
            segs=e['located_segments'];inds=sorted({next(i for i,m in enumerate(sessions[sid]['messages']) if m['message_id']==s['message_id']) for s in segs if s['valid_range']})
            if len(inds)>1 and any(sessions[sid]['messages'][i]['role']=='doctor' and not any(s['message_id']==sessions[sid]['messages'][i]['message_id'] for s in segs) for i in range(inds[0]+1,inds[-1])):
                flags.append('intervening_doctor_not_coded')
            if flags:risk.append({'event_id':e['event_id'],'group':e['group'],'flags':flags,'technical_eligible':e['formal_eligible']})
    save(root/'sensitivity_sessions.json',sensitivity_rows);write_csv(root/'sensitivity_sessions.csv',sensitivity_rows)
    save(root/'semantic_risk_flags.json',risk)
    variants=[k for k in sensitivity_rows[0] if k not in ('id','group','run_alias','phase')]
    extended_runs=[];phase_runs=[]
    for run in runs:
        seq=[r for r in records if r['run_alias']==run['run_alias']];sr=[r for r in sensitivity_rows if r['run_alias']==run['run_alias']]
        complete=bool(seq) and all(r['primary'] is not None for r in seq)
        rr={**run,'any_IM_session_fraction':mean(r['primary']['formal_events']>0 for r in seq) if complete else None,
            **{key:mean(r[key] for r in sr) if sr and all(r[key] is not None for r in sr) else None for key in variants}}
        for phase in ('early','middle','late'):
            ps=[r for r in seq if r['phase']==phase]
            phase_complete=bool(ps) and all(r['primary'] is not None for r in ps)
            item={'group':run['group'],'run_alias':run['run_alias'],'repeat':run['repeat'],'phase':phase,
                  **{k:mean(r['primary']['salience'].get(k,0) for r in ps) if phase_complete else None for k in ('overall',*TYPES,'high_order')},
                  'any_IM_fraction':mean(r['primary']['formal_events']>0 for r in ps) if phase_complete else None}
            phase_runs.append(item)
            rr['phase_'+phase]=item['overall'];rr['phase_'+phase+'_high']=item['high_order']
        rr['late_minus_early']=rr['phase_late']-rr['phase_early'] if rr['phase_late'] is not None and rr['phase_early'] is not None else None
        extended_runs.append(rr)
    save(root/'extended_runs.json',extended_runs);write_csv(root/'extended_runs.csv',extended_runs)
    write_csv(root/'phase_runs.csv',phase_runs)
    method_summary=[]
    for group in GROUPS:
        rr=[r for r in extended_runs if r['group']==group];ee=[e for e in events if e['group']==group];ss=[s for s in records if s['group']==group]
        effective_ids={ident for s in ss if s['primary'] is not None for ident in s['primary']['effective_event_ids']};effective=[e for e in ee if e['event_id'] in effective_ids]
        item={'group':group,'n_runs':len(rr),'n_sessions':len(ss),'events':len(ee),'eligible_events':sum(e['formal_eligible'] for e in ee),
              'effective_events':len(effective),'event_types':dict(Counter(e['main_type']+(' '+e['subtype'] if e['subtype'] else '') for e in effective)),
              'future_action_events':sum(e['main_type']=='Action' and e['temporal']=='future' for e in effective),
              'in_session_action_events':sum(e['main_type']=='Action' and e['temporal']=='in_session' for e in effective),
              'emergence_events':dict(Counter(e['emergence'] for e in effective)),
              'zero_IM_sessions':sum(s['primary'] is not None and s['primary']['formal_events']==0 for s in ss),
              'not_observable_or_error_sessions':sum(s['primary'] is None for s in ss),
              'overall':descriptive([r['complete__overall'] for r in rr]),
              'any_IM_session_fraction':descriptive([r['any_IM_session_fraction'] for r in rr]),
              'late_minus_early':descriptive([r['late_minus_early'] for r in rr]),
              'common_stage':descriptive([r['common_stage__overall'] for r in rr]),
              'length_weighted':descriptive([r['length_weighted_overall'] for r in rr]),
              'ordinal_slope':descriptive([r['ordinal_slope__overall'] for r in rr]),
              'dose_adjusted_slope':descriptive([r['dose_adjusted_slope__overall'] for r in rr]),
              'sensitivities':{key:descriptive([r[key] for r in rr]) for key in variants},
              'types':{key:descriptive([r['complete__'+key] for r in rr]) for key in ('overall',*TYPES,'Reflection I','Reflection II','Protest I','Protest II','high_order')},
              'type_share':{key:descriptive([r['complete_type_share__'+key] for r in rr]) for key in (*TYPES,'Reflection I','Reflection II','Protest I','Protest II')},
              'phases':{phase:{key:descriptive([r[key] for r in phase_runs if r['group']==group and r['phase']==phase]) for key in ('overall',*TYPES,'high_order','any_IM_fraction')} for phase in ('early','middle','late')}}
        if legacy_alias_sensitivity and group=='mindvoyager':item['excluding_R016']=descriptive([r['complete__overall'] for r in rr if r['run_alias']!='R016'])
        for origin in EMERGENCE:
            item['emergence_run_fraction__'+origin]=descriptive([r['emergence_share__'+origin] for r in rr])
        method_summary.append(item)
    save(root/'full_method_summary.json',method_summary)
    high=[e for e in events if e['main_type'] in ('Reconceptualization','Performing Change')]
    save(root/'all_high_order_events.json',high)
    diagnostics={'post_hoc':True,'primary_labels_modified':False,'intervening_doctor_additions_upper_bound':added,
                 'risk_flag_counts':dict(Counter(flag for r in risk for flag in r['flags'])),
                 'all_high_order_events':len(high),'high_order_eligible':sum(e['formal_eligible'] for e in high),
                 'no_gold_error_rate':True,'statistics_unit':'outer run, five per method; no cross-method pairing or clinical efficacy test',
                 'sensitivity_definitions':{'drop_future_action':'remove only Action with temporal=future; keep future Reflection/Performing Change; no relabeling',
                 'drop_future_and_in_session_action':'also remove in-session Action as a conservative therapist-guidance sensitivity, not assertion all are invalid',
                 'patient_denominator':'patient coded words / all patient words; adapted denominator, not classic salience',
                 'intervening_doctor_upper_bound':'include all omitted doctor messages between consecutive covered patient messages without skipped patient messages; relevance unadjudicated, upper-bound diagnostic'}}
    save(root/'full_diagnostics.json',diagnostics)
    plot(root,method_summary,extended_runs,groups=GROUPS,names=NAMES)
    return diagnostics


def plot(root,methods,runs,*,groups=GROUPS,names=NAMES):
    GROUPS,NAMES=tuple(groups),names
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    figures=root/'figures';figures.mkdir(exist_ok=True)
    names=[NAMES[m['group']] for m in methods];colors=plt.get_cmap('tab10').colors
    fig,axes=plt.subplots(2,3,figsize=(14,7))
    for ax,key in zip(axes.flat,('overall',*TYPES)):
        vals=[[r['complete__'+key] for r in runs if r['group']==g and r['complete__'+key] is not None] for g in GROUPS]
        ax.boxplot(vals,showfliers=False,widths=.5)
        for i,v in enumerate(vals):ax.scatter(np.full(len(v),i+1)+np.linspace(-.12,.12,len(v)),v,s=20,color=colors[i],zorder=3)
        ax.set_xticks(range(1,7),names,rotation=25,ha='right',fontsize=7);ax.set_title(key+' (5 outer runs/method)');ax.set_ylabel('Word salience (%)')
        ax.set_ylim(bottom=0)
    fig.suptitle('Raw IMCS-based LLM labels; semantic validity not established',fontsize=11)
    fig.tight_layout();fig.savefig(figures/'repeat_distributions.png',dpi=180);plt.close(fig)
    fig,axes=plt.subplots(1,2,figsize=(12,4.5))
    for i,m in enumerate(methods):
        for ax,key in zip(axes,('overall','high_order')):
            vals=[m['phases'][p][key]['mean'] for p in ('early','middle','late')]
            ax.plot([1,2,3],vals,'o-',label=names[i],color=colors[i])
            for r in runs:
                if r['group']==m['group']:ax.plot([1,2,3],[r['phase_'+p+('_high' if key=='high_order' else '')] for p in ('early','middle','late')],color=colors[i],alpha=.13,lw=.8)
            ax.set_xticks([1,2,3],['Early S1-4','Middle S5-8','Late S9-12']);ax.set_ylabel('Word salience (%)');ax.set_title(key+' / run-equal, n=5')
    axes[0].legend(fontsize=7);fig.suptitle('Physical-session phases: not equal CBT-stage exposure',fontsize=11)
    fig.tight_layout();fig.savefig(figures/'phase_and_high_order.png',dpi=180);plt.close(fig)
    fig,axes=plt.subplots(1,2,figsize=(13,4.5))
    policies=['primary','characters','drop_future_action','drop_future_and_in_session_action','intervening_doctor_upper_bound']
    a=np.array([[m['sensitivities'][p]['mean'] for p in policies] for m in methods],dtype=float);im=axes[0].imshow(a,aspect='auto',cmap='Blues')
    axes[0].set_yticks(range(6),names);axes[0].set_xticks(range(len(policies)),['Raw words','Characters','No future\nAction','No future /\nin-session Action','Doctor fill\nupper bound'],rotation=20,ha='right',fontsize=7)
    for i in range(6):
        for j in range(len(policies)):axes[0].text(j,i,f'{a[i,j]:.2f}' if np.isfinite(a[i,j]) else 'NA',ha='center',va='center',fontsize=8)
    axes[0].set_title('Run-equal overall salience sensitivity (%)');fig.colorbar(im,ax=axes[0],shrink=.7)
    left=np.zeros(6)
    for j,origin in enumerate(EMERGENCE):
        values=[100*(m['emergence_run_fraction__'+origin]['mean'] or 0) for m in methods]
        axes[1].barh(np.arange(6),values,left=left,label=origin.replace('therapist_','T_').replace('patient_','P_'),color=colors[j]);left+=values
    axes[1].set_yticks(range(6),names);axes[1].invert_yaxis();axes[1].set(xlabel='Run-equal event share (%)',title='Emergence among nonzero-event runs; NA runs omitted')
    axes[1].legend(fontsize=6,loc='lower right');fig.tight_layout();fig.savefig(figures/'robustness_and_emergence.png',dpi=180);plt.close(fig)
    save(root/'figure_manifest.json',{'generated':[p.name for p in sorted(figures.glob('*.png'))],
         'omitted':{'low_value':'per-repeat galleries and per-session chart expansion','redundant':'radar/total-score ranking and duplicate bars',
                    'design':'clinical efficacy, causal superiority, paired cross-method tests; one common case with different generation protocols',
                    'missing':'temporal salience/audio, expert reliability/gold accuracy'},
         'unit':'outer run; n=5 per method','semantic_warning':'raw scoring bias remains; sensitivity is post-hoc and does not change primary labels'})


if __name__=='__main__':print(build())
