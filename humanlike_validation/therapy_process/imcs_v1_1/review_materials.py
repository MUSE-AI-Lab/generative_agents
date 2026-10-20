"""Make source-linked post-experiment dossiers; never assign automated gold labels."""
from collections import Counter,defaultdict
from pathlib import Path
import re
from humanlike_validation.deepseek_judge import read,save,sha
from .study import DEFAULT,GROUPS


def build(output=DEFAULT):
    output=Path(output);root=output/'full_report/analysis'
    sessions={s['session_id']:s for s in read(output/'sessions.json')};mapping=read(output/'private/source_map.json')
    events=read(root/'events.json');records=read(root/'session_metrics.json');by_session=defaultdict(list)
    for e in events:by_session[e['session_id']].append(e)
    selected=defaultdict(list)
    for s in read(output/'semantic_review_plan.json')['fixed_source_sessions']:
        selected[s['session_id']].append('fixed_'+s['phase'])
    for g in GROUPS:
        zero=sorted(r['id'] for r in records if r['group']==g and r['primary']['formal_events']==0)
        if zero:selected[zero[0]].append('zero_IM')
        candidates=sorted(e['session_id'] for e in events if e['group']==g and not e['formal_eligible'])
        if candidates:selected[candidates[0]].append('candidate')
        near=[]
        for sid in sorted(sessions):
            if mapping[sid]['group']!=g:continue
            r=read(output/'cache'/sid/'result.json')
            if r.get('near_misses'):near.append(sid)
        if near:selected[near[0]].append('near_miss')
    high=[e for e in events if e['main_type'] in ('Reconceptualization','Performing Change')]
    for e in high[:20]:selected[e['session_id']].append('high_order_'+e['event_id'])
    # Previously observed source failures: development-set checks, NOT held-out accuracy evidence.
    development=['R001_S01','R001_S03','R001_S08','R001_S11','R003_S02','R003_S12','R002_S04',
                 'R005_S02','R019_S01','R019_S03','R020_S04','R004_S12','R025_S10','R026_S10']
    for sid in development:selected[sid].append('v1_0_development_case')
    dossiers=[]
    for sid,strata in sorted(selected.items()):
        dossiers.append({'session_id':sid,'strata':sorted(set(strata)),**mapping[sid],
            'transcript':sessions[sid]['messages'],'events':by_session[sid],
            'near_misses':read(output/'cache'/sid/'result.json').get('near_misses',[]),
            'source_sha256':sha(output/'sessions.json'),'result_sha256':sha(output/'cache'/sid/'result.json')})
    save(root/'semantic_review_dossiers.json',{'selection_plan':read(output/'semantic_review_plan.json'),
        'dossiers':dossiers,'high_order_inventory_count':len(high),'high_order_source_review_limit':20,
        'no_automatic_accuracy_estimate':True})
    risks=[]
    for e in events:
        s=sessions[e['session_id']];order={m['message_id']:i for i,m in enumerate(s['messages'])}
        segs=[x for x in e['located_segments'] if x['valid_range']]
        if not segs:continue
        lo=min(order[x['message_id']] for x in segs);hi=max(order[x['message_id']] for x in segs)
        omitted=[m for m in s['messages'][lo+1:hi] if m['role']=='doctor' and not any(x['message_id']==m['message_id'] for x in segs)]
        mentioned=[m['message_id'] for m in omitted if m['message_id'] in e['boundary_reason']]
        if mentioned:risks.append({'event_id':e['event_id'],'group':e['group'],'eligible':e['formal_eligible'],
            'omitted_doctors_mentioned_in_boundary':mentioned,'boundary_reason':e['boundary_reason'],
            'note':'risk flag, not all omissions are errors; inspect whether reason says include/exclude and relevant original sentences'})
    save(root/'boundary_instruction_risks.json',risks)
    return {'dossiers':len(dossiers),'high_order':len(high),'boundary_mentions_omitted_doctor':len(risks)}


if __name__=='__main__':print(build())
