"""Read-only result replay; missing runs remain NA, including a failed pilot gate."""
from collections import Counter,defaultdict
from pathlib import Path
from statistics import mean,stdev
import json
import math
import numpy as np

from humanlike_validation.deepseek_judge import read,save,sha,digest
from humanlike_validation.annomi_kokoro.study import write_csv
from .study import DEFAULT,DOCS,GROUPS,NAMES,verify
from .protocol import TYPES,EMERGENCE,validate_raw
from .metrics import segmenter,coverage,tokens

SUBTYPES=('Reflection I','Reflection II','Protest I','Protest II')
KEYS=('overall',*TYPES,*SUBTYPES,'high_order')


def average(values):
    good=[v for v in values if v is not None]
    return mean(good) if good else None


def build(output=DEFAULT,dest=None,overrides=None):
    output=Path(output);verify(output);dest=Path(dest) if dest is not None else output/'analysis';dest.mkdir(parents=True,exist_ok=True)
    overrides=overrides or {}
    sessions=read(output/'sessions.json');mapping=read(output/'private/source_map.json');runs=read(output/'private/runs.json')
    tok=segmenter();records=[];events=[];replay=[];source_rows=[]
    sensitivities=('primary','exact_ranges','patient_processed','patient_only')
    for s in sessions:
        ident=s['session_id'];meta=mapping[ident];alias=meta['run_alias'];rp=output/'cache'/ident/'result.json'
        result=read(rp) if rp.exists() else {'status':'pending','events':[]}
        override=overrides.get(ident)
        if override:
            result=read(output/override['result_path'])
            task=read(output/'coding_tasks'/f'{ident}.json')
            recovered=validate_raw(read(output/override['normalized_response_path']),task)
            if recovered!={k:v for k,v in result.items() if k!='input_sha256'}:raise ValueError('recovery replay mismatch')
        if rp.exists():
            task=read(output/'coding_tasks'/f'{ident}.json')
            adopted=None
            for attempt in sorted(rp.parent.glob('attempt_*.json')):
                a=read(attempt)
                if a.get('response'):
                    r=validate_raw(a['response'],task)
                    replay.append({'id':ident,'attempt':attempt.name,'status':r['status'],'equal_adopted':r=={k:v for k,v in result.items() if k!='input_sha256'}})
                    if r['status']=='ok':adopted=r;break
            if adopted is not None and adopted!={k:v for k,v in result.items() if k!='input_sha256'}:raise ValueError('replayed result mismatch')
            if override:replay.append({'id':ident,'attempt':'nullable_offset_recovery','status':'ok','equal_adopted':True})
        source={'id':ident,'group':meta['group'],'run_alias':alias,'repeat':meta['repeat'],'ordinal':meta['ordinal'],
                'stage':meta['stage'],'phase':('early' if meta['ordinal']<=4 else 'middle' if meta['ordinal']<=8 else 'late'),
                'patient_turns':sum(m['role']=='patient' for m in s['messages']),
                'patient_chars':sum(len(m['content']) for m in s['messages'] if m['role']=='patient'),
                'doctor_chars':sum(len(m['content']) for m in s['messages'] if m['role']=='doctor'),
                'words':sum(len(tokens(m['content'],tok)) for m in s['messages'])}
        source_rows.append(source)
        observed=result['status']=='ok' and result.get('observability')=='codable'
        row={**source,'status':result['status'],'observability':result.get('observability'),
             'coded':result['status']=='ok','observable':observed,'error_kind':result.get('error_kind')}
        for sensitivity in sensitivities:
            metric=coverage(s,result,tok,sensitivity) if observed else None
            row[sensitivity]=metric
        records.append(row)
        for e in result.get('events',[]):
            events.append({'session_id':ident,'group':meta['group'],'run_alias':alias,'repeat':meta['repeat'],
                           'ordinal':meta['ordinal'],'stage':meta['stage'],**e})
    save(dest/'session_metrics.json',records);save(dest/'events.json',events);save(dest/'replay_audit.json',replay)
    flat=[]
    for r in records:
        item={k:r[k] for k in source_rows[0] if k in r};item.update(status=r['status'],observability=r['observability'])
        for sensitivity in sensitivities:
            met=r[sensitivity]
            for key in KEYS:item[sensitivity+'__'+key]=met['salience'].get(key,0) if met else None
        met=r['primary']
        for key in KEYS:item['character__'+key]=met['character_salience'].get(key,0) if met else None
        item['formal_events']=met['formal_events'] if met else None;item['candidate_events']=met['candidates_or_unranged'] if met else None
        flat.append(item)
    write_csv(dest/'session_metrics.csv',flat);write_csv(dest/'source_sessions.csv',source_rows)
    run_rows=[];phase_rows=[];stage_rows=[]
    common_stages=sorted(set.intersection(*({r['stage'] for r in records if r['run_alias']==alias} for alias in runs)))
    for alias,identity in sorted(runs.items()):
        seq=[r for r in records if r['run_alias']==alias];valid=[r for r in seq if r['observable']]
        row={'run_alias':alias,'group':identity['group'],'repeat':identity['repeat'],'source_sessions':len(seq),
             'coded_sessions':sum(r['coded'] for r in seq),'codable_sessions':len(valid),
             'complete_run':len(valid)==len(seq),'coding_observability':len(valid)/len(seq),
             'source_patient_chars':sum(r['patient_chars'] for r in seq),'mean_words':mean(r['words'] for r in seq),
             'formal_events':sum(r['primary']['formal_events'] for r in valid),
             'candidate_events':sum(r['primary']['candidates_or_unranged'] for r in valid)}
        # Available subset is diagnostic; complete-run values remain NA until all sessions coded.
        for key in KEYS:
            value=average([r['primary']['salience'].get(key,0) for r in valid])
            row['diagnostic__'+key]=value;row['complete__'+key]=value if row['complete_run'] else None
            row['character__'+key]=average([r['primary']['character_salience'].get(key,0) for r in valid])
            for sensitivity in sensitivities[1:]:row[sensitivity+'__'+key]=average([r[sensitivity]['salience'].get(key,0) for r in valid])
        for key in TYPES+SUBTYPES:
            row['diagnostic_occurrence_sessions__'+key]=sum(r['primary']['event_counts'].get(key,0)>0 for r in valid)
            row['diagnostic_events__'+key]=sum(r['primary']['event_counts'].get(key,0) for r in valid)
            total=row['diagnostic__overall']
            row['diagnostic_type_share__'+key]=row['diagnostic__'+key]/total if total else None
            row['complete_type_share__'+key]=row['diagnostic_type_share__'+key] if row['complete_run'] else None
        row['length_weighted_overall']=100*sum(r['primary']['word_counts']['overall'] for r in valid)/sum(r['primary']['total_words'] for r in valid) if valid else None
        for origin in EMERGENCE:
            total=sum(r['primary']['emergence_counts'].get(origin,0) for r in valid)
            row['emergence__'+origin]=total;row['emergence_share__'+origin]=total/row['formal_events'] if row['formal_events'] else None
        for key in KEYS:
            if len(valid)>=6:
                x=np.array([r['ordinal'] for r in valid],float);y=np.array([r['primary']['salience'].get(key,0) for r in valid],float)
                row['ordinal_slope__'+key]=float(np.polyfit(x,y,1)[0])
                design=np.column_stack([np.ones(len(valid)),x,np.log([r['words'] for r in valid]),
                                        [r['patient_chars']/(r['patient_chars']+r['doctor_chars']) for r in valid]])
                row['dose_adjusted_slope__'+key]=float(np.linalg.lstsq(design,y,rcond=None)[0][1]) if np.linalg.matrix_rank(design)==4 else None
            else:row['ordinal_slope__'+key]=None;row['dose_adjusted_slope__'+key]=None
        for stage in sorted({r['stage'] for r in seq}):
            subset=[r for r in valid if r['stage']==stage]
            stage_rows.append({'group':row['group'],'run_alias':alias,'stage':stage,'n_codable':len(subset),
                               **{k:average([r['primary']['salience'].get(k,0) for r in subset]) for k in KEYS}})
        for key in KEYS:
            sr=[r for r in stage_rows if r['run_alias']==alias and r['stage'] in common_stages]
            row['common_stage__'+key]=average([r[key] for r in sr]) if len(sr)==len(common_stages) and all(r[key] is not None for r in sr) else None
        for phase in ('early','middle','late'):
            subset=[r for r in valid if r['phase']==phase];expected=sum(r['phase']==phase for r in seq)
            phase_rows.append({'group':row['group'],'run_alias':alias,'phase':phase,'n_codable':len(subset),'n_expected':expected,
                               **{k:average([r['primary']['salience'].get(k,0) for r in subset]) if len(subset)==expected else None for k in KEYS}})
        run_rows.append(row)
    write_csv(dest/'run_metrics.csv',run_rows);write_csv(dest/'phase_metrics.csv',phase_rows);write_csv(dest/'stage_metrics.csv',stage_rows)
    save(dest/'run_metrics.json',run_rows)
    methods=[]
    for group in GROUPS:
        rr=[r for r in run_rows if r['group']==group];sr=[r for r in records if r['group']==group];es=[e for e in events if e['group']==group]
        valid=[r for r in sr if r['observable']];total_formal=sum(r['primary']['formal_events'] for r in valid)
        counts=Counter(e['main_type']+(' '+e['subtype'] if e['subtype'] else '') for e in es if e['formal_eligible'])
        item={'group':group,'source_runs':len(rr),'source_sessions':len(sr),'coded_sessions':sum(r['coded'] for r in sr),
              'diagnostic_runs':sum(r['coded_sessions']>0 for r in rr),'complete_runs':sum(r['complete_run'] for r in rr),
              'events':len(es),'technically_eligible_events':sum(e['formal_eligible'] for e in es),'exclusive_effective_events':total_formal,
              'raw_types':dict(counts),'doctor_word_share':average([r['primary']['doctor_included_word_share'] for r in valid]),
              'mean_session_words_all_source':mean(r['words'] for r in sr),'patient_turns':sum(r['patient_turns'] for r in sr)}
        for key in KEYS:
            vals=[r['complete__'+key] for r in rr if r['complete__'+key] is not None]
            item[key]={'mean':average(vals),'sd':stdev(vals) if len(vals)>1 else None,'n':len(vals),
                       'range':[min(vals),max(vals)] if vals else None,
                       'pilot_diagnostic':average([r['diagnostic__'+key] for r in rr]),
                       'pilot_char_diagnostic':average([r['character__'+key] for r in rr])}
        methods.append(item)
    save(dest/'methods.json',methods)
    receipt_rows=[]
    for f in sorted((output/'cache').glob('*/attempt_*.json')):
        a=read(f);u=(a.get('response') or {}).get('usage') or {}
        receipt_rows.append({'task':f.parent.name,'phase':'narrative' if f.parent.name.endswith('_N') else 'coding',
            'path':str(f.relative_to(output)),'sha256':sha(f),'status':(a.get('validated') or {}).get('status'),
            'error_kind':(a.get('validated') or {}).get('error_kind'),'cost_cny':a.get('cost_cny'),
            'prompt_tokens':u.get('prompt_tokens',0),'completion_tokens':u.get('completion_tokens',0),
            'hit_tokens':u.get('prompt_cache_hit_tokens',0),'miss_tokens':u.get('prompt_cache_miss_tokens',0),
            'reasoning_tokens':(u.get('completion_tokens_details') or {}).get('reasoning_tokens',0),
            'no_think_verified':a.get('no_think_verified',False)})
    write_csv(dest/'api_receipts.csv',receipt_rows)
    costs={'attempts':len(receipt_rows),'model_responses':sum(r['prompt_tokens']>0 for r in receipt_rows),
           'known_cost_cny':sum(r['cost_cny'] or 0 for r in receipt_rows),'unknown_cost_attempts':sum(r['cost_cny'] is None for r in receipt_rows),
           'input_tokens':sum(r['prompt_tokens'] for r in receipt_rows),'output_tokens':sum(r['completion_tokens'] for r in receipt_rows),
           'reasoning_tokens':sum(r['reasoning_tokens'] for r in receipt_rows),'all_no_think':all(r['no_think_verified'] for r in receipt_rows)}
    if receipt_rows and abs(costs['known_cost_cny']-read(output/'spending.json')['known_cost_cny'])>1e-9:raise ValueError('ledger mismatch')
    # Whole corpus is available for stage/dose audit, never filled with simulated labels.
    coverage_summary=[]
    for group in GROUPS:
        src=[r for r in source_rows if r['group']==group]
        coverage_summary.append({'group':group,'runs':len({r['run_alias'] for r in src}),'sessions':len(src),
            'patient_turns':sum(r['patient_turns'] for r in src),'patient_chars':sum(r['patient_chars'] for r in src),
            'doctor_chars':sum(r['doctor_chars'] for r in src),'mean_words':mean(r['words'] for r in src),
            'stage_counts':dict(Counter(r['stage'] for r in src))})
    save(dest/'source_summary.json',coverage_summary)
    summary={'source_runs':30,'source_sessions':360,'narratives_frozen':len(list((output/'narratives').glob('*.json'))),
             'recovered_sessions':len(overrides),
             'coded_sessions':sum(r['coded'] for r in records),'pending_sessions':sum(r['status']=='pending' for r in records),
             'complete_coded_runs':sum(r['complete_run'] for r in run_rows),'candidate_events':sum(not e['formal_eligible'] for e in events),
             'raw_events':len(events),'technically_eligible_events':sum(e['formal_eligible'] for e in events),
             'source_common_stages':common_stages,'statistics_unit':'outer run; incomplete subsets diagnostic only',
             'semantic_gate':read(output/'pilot_review.json').get('decision') if (output/'pilot_review.json').exists() else 'unreviewed',
             'costs':costs,'evidence_match_statuses':dict(Counter(s['match']['status'] for e in events for s in e['located_segments'])),
             'evidence_warnings':dict(Counter(w for e in events for w in e['warnings'])),
             'formal_type_counts':dict(Counter(e['main_type']+(' '+e['subtype'] if e['subtype'] else '') for e in events if e['formal_eligible']))}
    save(dest/'summary.json',summary)
    plot(dest,records,source_rows,summary)
    return summary


def plot(dest,records,sources,summary):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':9,'axes.spines.top':False,'axes.spines.right':False})
    figures=dest/'figures';figures.mkdir(exist_ok=True)
    valid=[r for r in records if r['observable']]
    if summary['complete_coded_runs']==30:
        fig,axes=plt.subplots(2,3,figsize=(14,7),sharex=True)
        for ax,kind in zip(axes.flat,TYPES+('overall',)):
            for group in GROUPS:
                x=[];y=[]
                for ordinal in range(1,13):
                    rs=[r for r in valid if r['group']==group and r['ordinal']==ordinal]
                    x.append(ordinal);y.append(average([r['primary']['salience'].get(kind,0) for r in rs]))
                ax.plot(x,y,label=NAMES[group])
            ax.set(title=kind,ylabel='Textual salience (%)',xlabel='Physical session')
            ax.set_ylim(bottom=0)
        axes.flat[-1].legend(fontsize=7)
        fig.suptitle('Raw LLM labels / five outer runs per method; semantic validity not established',fontsize=11)
        fig.tight_layout();fig.savefig(figures/'type_trajectories.png',dpi=180);plt.close(fig)
    else:
        # Diagnostic view only, with individual sessions and no method ranking/trajectory lines.
        fig,axes=plt.subplots(1,2,figsize=(13,5),gridspec_kw={'width_ratios':[2,1]})
        a=np.array([[r['primary']['salience'].get(k,0) for k in TYPES] for r in valid])
        im=axes[0].imshow(a,aspect='auto',cmap='Blues',vmin=0)
        axes[0].set_xticks(range(5),['Action','Reflection','Protest','Reconcept.','Performing\nChange'])
        axes[0].set_yticks(range(len(valid)),[r['id']+' / '+NAMES[r['group']] for r in valid],fontsize=8)
        axes[0].set_title('Raw pilot labels: semantic gate failed')
        fig.colorbar(im,ax=axes[0],label='Word salience (%)')
        y=np.arange(len(valid));axes[1].barh(y-.15,[r['primary']['salience']['overall'] for r in valid],height=.3,label='Words')
        axes[1].barh(y+.15,[r['primary']['character_salience']['overall'] for r in valid],height=.3,label='Characters',alpha=.7)
        axes[1].invert_yaxis();axes[1].set_yticks(y,[r['id'] for r in valid],fontsize=8)
        axes[1].set(xlabel='Overall salience (%)',title='Boundary / denominator sensitivity');axes[1].legend(fontsize=8)
        fig.tight_layout();fig.savefig(figures/'pilot_diagnostic_salience.png',dpi=180);plt.close(fig)
    stages=list(dict.fromkeys(r['stage'] for r in sorted(sources,key=lambda r:(r['group']!='G1',r['ordinal']))))
    a=np.array([[sum(r['group']==g and r['stage']==s for r in sources) for s in stages] for g in GROUPS])
    fig,ax=plt.subplots(figsize=(12,4));im=ax.imshow(a,aspect='auto',cmap='YlGnBu')
    ax.set_xticks(range(len(stages)),stages,rotation=45,ha='right');ax.set_yticks(range(6),[NAMES[g] for g in GROUPS])
    ax.set_title('Frozen source stage coverage: 30 outer runs / 360 sessions (no IM inference)')
    for i in range(6):
        for j in range(len(stages)):ax.text(j,i,str(a[i,j]),ha='center',va='center',fontsize=8)
    fig.colorbar(im,ax=ax,label='Source sessions');fig.tight_layout();fig.savefig(figures/'source_stage_coverage.png',dpi=180);plt.close(fig)
    save(dest/'figure_manifest.json',{'generated':[p.name for p in figures.glob('*.png')],
        'omitted':{'low_reporting_value':'by_repeat and per-event galleries', 'redundant':'ranking/radar/duplicate bar plots',
                   'design':'five-repeat IM distributions and early/middle/late/high-order trajectories unavailable: semantic pilot gate failed' if summary['complete_coded_runs']<30 else 'causal/clinical efficacy tests',
                   'missing_fields':'temporal salience/audio, expert gold, patient clinical outcomes'},
        'pilot_warning':'raw technically valid labels include confirmed semantic errors; no method-performance inference'})
