"""Coverage-aware run-level observer analysis; no session-level patient tests."""
from collections import defaultdict
from pathlib import Path
from statistics import mean
import numpy as np

from humanlike_validation.deepseek_judge import read, save
from humanlike_validation.annomi_kokoro.study import write_csv, GROUPS
from humanlike_validation.patienthub_eval import CBT_STAGES
from .observer import DOMAINS
from .scales import correlation, residuals, time_value

SYMPTOMS=tuple(k for k in DOMAINS if k!='functional_interference')


def extract_rows(tasks, mapping, results):
    rows=[]
    for t in tasks:
        m=mapping[t['id']];result=results.get(t['id'])
        status=result['status'] if result else 'pending'
        for d in DOMAINS:
            item=result['domains'][d] if status=='ok' else None
            rows.append({'task_id':t['id'],'group':m['group'],'run':m['run_alias'],'ordinal':m['ordinal'],
                         'stage':m['stage'],'started_at':m['started_at'],'domain':d,'annotation_status':status,
                         'state':item['state'] if item else None,'intensity':item['intensity'] if item else None,
                         'evidence':item['evidence'] if item else None})
    return rows


def adjacent_summary(points):
    """Never bridge a missing session or change the symptom denominator silently."""
    points=sorted(points,key=lambda p:p['ordinal'])
    pairs=[(a,b) for a,b in zip(points,points[1:]) if b['ordinal']==a['ordinal']+1 and a['intensity'] is not None and b['intensity'] is not None]
    steps=[b['intensity']-a['intensity'] for a,b in pairs]
    reversals=sum(steps[i]*steps[i-1]<0 for i in range(1,len(steps)) if pairs[i-1][1]['ordinal']==pairs[i][0]['ordinal'])
    streak,longest=0,0
    for i,step in enumerate(steps):
        continuous=i>0 and pairs[i-1][1]['ordinal']==pairs[i][0]['ordinal']
        streak=(streak+1 if continuous and step==steps[i-1] else 1) if step<0 else 0
        longest=max(longest,streak)
    rebound,nadir,previous=0,None,None
    for point in points:
        value=point['intensity']
        if value is None:
            nadir,previous=None,None
            continue
        if previous is None or point['ordinal']!=previous+1:nadir=value
        nadir=min(nadir,value);rebound=max(rebound,value-nadir);previous=point['ordinal']
    return {'eligible_adjacent_pairs':len(pairs),'mean_absolute_adjacent_change':mean(abs(v) for v in steps) if steps else None,
            'mean_adjacent_change':mean(steps) if steps else None,'fraction_flat':mean(v==0 for v in steps) if steps else None,
            'fraction_improving':mean(v<0 for v in steps) if steps else None,
            'max_adjacent_rebound':max([0]+steps) if steps else None,'direction_reversals':reversals,
            'max_contiguous_rebound':rebound if pairs else None,
            'longest_equal_negative_step_streak':longest,
            'possible_mechanical_constant_decrement':longest>=3,
            'note':'flat/monotone flags are diagnostics, not evidence of human-like or non-human dynamics'}


def summarize(rows, mapping, shared_stages, scale_nodes=()):
    domain_runs=[];adjacent=[];stage_rows=[];convergence=[]
    for run in sorted({r['run'] for r in rows}):
        rr=[r for r in rows if r['run']==run]
        group=rr[0]['group']
        for d in DOMAINS:
            points=sorted([r for r in rr if r['domain']==d],key=lambda p:p['ordinal'])
            valid=[p for p in points if p['intensity'] is not None]
            days=[(time_value(p['started_at'])-time_value(valid[0]['started_at'])).total_seconds()/86400 for p in valid] if valid else []
            domain_runs.append({'group':group,'run':run,'domain':d,'sessions':len(points),
                                'observed_sessions':len(valid),'insufficient_sessions':sum(p['state']=='insufficient' for p in points),
                                'present_sessions':sum(p['state']=='present' for p in points),'denied_sessions':sum(p['state']=='denied' for p in points),
                                'annotation_errors':sum(p['annotation_status']=='error' for p in points),
                                'annotation_pending':sum(p['annotation_status']=='pending' for p in points),
                                'observed_range':max(p['intensity'] for p in valid)-min(p['intensity'] for p in valid) if valid else None,
                                'slope_per_actual_day_observed_only':float(np.polyfit(days,[p['intensity'] for p in valid],1)[0]) if len(valid)>=3 and np.ptp(days)>0 else None,
                                'first_last_change':points[-1]['intensity']-points[0]['intensity'] if points[0]['intensity'] is not None and points[-1]['intensity'] is not None else None,
                                **adjacent_summary(points)})
        ordinals=sorted({r['ordinal'] for r in rr})
        for a,b in zip(ordinals,ordinals[1:]):
            first={r['domain']:r for r in rr if r['ordinal']==a and r['domain'] in SYMPTOMS}
            second={r['domain']:r for r in rr if r['ordinal']==b and r['domain'] in SYMPTOMS}
            common=[d for d in SYMPTOMS if first[d]['intensity'] is not None and second[d]['intensity'] is not None]
            deltas=[second[d]['intensity']-first[d]['intensity'] for d in common]
            adjacent.append({'group':group,'run':run,'before':a,'after':b,'domains':common,'n_common_observed_domains':len(common),
                             'paired_domain_mean_change_exploratory':mean(deltas) if len(common)>=3 else None,
                             'strict_nine_domain_mean_change':mean(deltas) if len(common)==9 else None,
                             'patient_turns_not_weighted':True})
        for stage in shared_stages:
            for d in DOMAINS:
                part=[r for r in rr if r['stage']==stage and r['domain']==d]
                valid=[r['intensity'] for r in part if r['intensity'] is not None]
                stage_rows.append({'group':group,'run':run,'stage':stage,'domain':d,'sessions':len(part),
                                   'observed':len(valid),'mean':mean(valid) if valid else None,
                                   'all_repeated_stage_sessions_observed':bool(part) and len(valid)==len(part)})
        if group=='G1':
            original=next(m['original_run'] for m in mapping.values() if m['run_alias']==run)
            sn=sorted([n for n in scale_nodes if n['run']==original and n['scale']=='总体抑郁水平及干扰程度量表'],key=lambda n:n['session'])
            # Require fixed domains with evidence at all five scale-aligned sessions.
            aligned=[]
            for n in sn:
                pts=[r for r in rr if r['ordinal']==n['session'] and r['domain'] in SYMPTOMS]
                if not pts or time_value(pts[0]['started_at'])!=time_value(n['sim_time']):
                    continue
                aligned.append((n,{r['domain']:r['intensity'] for r in pts}))
            fixed=[d for d in SYMPTOMS if len(aligned)==5 and all(p[d] is not None for _,p in aligned)]
            x=[p['mean'] for p,_ in aligned]
            y=[mean(p[d] for d in fixed) for _,p in aligned] if len(fixed)>=3 else []
            time=[(time_value(n['sim_time'])-time_value(aligned[0][0]['sim_time'])).total_seconds()/86400 for n,_ in aligned]
            convergence.append({'run':run,'aligned_nodes':len(aligned),'fixed_observed_domains':fixed,'eligible':len(y)==5,
                                'pearson_r':correlation(x,y) if y else None,
                                'detrended_r':correlation(residuals(time,x),residuals(time,y)) if y else None,
                                'difference_r':correlation(np.diff(x),np.diff(y)) if y else None,
                                'note':'self-report and dialogue expression are different measures; no PHQ truth'})
    # Common-stage contrasts also retain fixed domain sets between adjacent stages.
    stage_pairs=[]
    stage_order=[s for s in CBT_STAGES if s in shared_stages]
    for run in sorted({r['run'] for r in rows}):
        sr=[r for r in stage_rows if r['run']==run]
        for a,b in zip(stage_order,stage_order[1:]):
            first={r['domain']:r for r in sr if r['stage']==a};second={r['domain']:r for r in sr if r['stage']==b}
            ds=[d for d in SYMPTOMS if first[d]['all_repeated_stage_sessions_observed'] and second[d]['all_repeated_stage_sessions_observed']]
            stage_pairs.append({'run':run,'group':sr[0]['group'],'before':a,'after':b,'domains':ds,
                                'mean_change':mean(second[d]['mean']-first[d]['mean'] for d in ds) if len(ds)>=3 else None})
    groups=[]
    for g in GROUPS:
        runs=sorted({r['run'] for r in rows if r['group']==g})
        for d in DOMAINS:
            rs=[r for r in domain_runs if r['group']==g and r['domain']==d]
            values=[r['mean_absolute_adjacent_change'] for r in rs if r['mean_absolute_adjacent_change'] is not None]
            endpoint=[r['first_last_change'] for r in rs if r['first_last_change'] is not None]
            groups.append({'group':g,'domain':d,'n_outer_runs':len(runs),'n_eligible_runs':len(values),
                           'equal_run_mean_absolute_step':mean(values) if values else None,
                           'equal_run_first_last_change':mean(endpoint) if endpoint else None,'n_endpoint_eligible_runs':len(endpoint),
                           'observed_sessions':sum(r['observed_sessions'] for r in rs),
                           'insufficient_sessions':sum(r['insufficient_sessions'] for r in rs),
                           'annotation_errors':sum(r['annotation_errors'] for r in rs),'annotation_pending':sum(r['annotation_pending'] for r in rs),
                           'inference':'descriptive; baseline n=1, no independent-session significance test'})
    return {'domain_runs':domain_runs,'adjacent_sessions':adjacent,'common_stage_cells':stage_rows,
            'common_stage_adjacent_changes':stage_pairs,'group_domain_summary':groups,'g1_scale_convergence':convergence}


def analyze(output):
    output=Path(output)
    from .study import verify
    manifest=verify(output)
    tasks=read(output/'tasks.json');mapping=read(output/'private/source_map.json')
    # Even analysis revalidates raw cache and actual Judge identity without network.
    from .runner import checked_cache
    from .observer import request_for
    results={}
    for task in tasks:
        for path in sorted((output/'cache'/task['id']).glob('attempt_*.json')):
            checked=checked_cache(output,read(path),task,request_for(task,manifest['settings']))
            results[task['id']]=checked
            if checked['status']=='ok':break
    rows=extract_rows(tasks,mapping,results)
    nodes=read(output/'scale_analysis.json')['nodes'] if (output/'scale_analysis.json').exists() else []
    result={'scope':'dialogue-observed symptom trajectory','annotations':len(results),'sessions':len(tasks),
            **summarize(rows,mapping,manifest['shared_stages'],nodes)}
    save(output/'observer_analysis.json',result);write_csv(output/'observer_domain_rows.csv',rows)
    for name,value in result.items():
        if isinstance(value,list):write_csv(output/f'observer_{name}.csv',value)
    return result
