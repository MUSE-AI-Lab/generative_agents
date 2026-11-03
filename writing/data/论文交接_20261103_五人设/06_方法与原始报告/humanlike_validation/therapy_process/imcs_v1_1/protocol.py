"""Versioned classic-IMCS requests, permissive evidence location and strict structure."""
import json
from pathlib import Path
from humanlike_validation.deepseek_judge import read, digest
from humanlike_validation.therapy_process.theme_tracking.protocol import check_schema, locate

ASSETS = Path(__file__).with_name('protocols')
VERSION = 'imcs_classic_2011_v1.1.0'
TYPES = ('Action', 'Reflection', 'Protest', 'Reconceptualization', 'Performing Change')
EMERGENCE = ('therapist_proposed_accepted', 'therapist_facilitated', 'patient_spontaneous')
SETTINGS = {'model':'deepseek-flash','temperature':0,'max_tokens_narrative':4096,
            'max_tokens_coding':16384,'max_attempts':2,'workers':4,'budget_cny':50.0}


def task(phase, ident, payload):
    t = {'phase':phase, 'id':ident, 'payload':payload, 'protocol':VERSION}
    t['input_sha256'] = digest(t)
    return t


def request_for(t, errors=None):
    phase=t['phase']
    prompt=(ASSETS/f'{phase}.v1_1.zh.txt').read_text()
    if errors: prompt+='\n上次JSON/结构错误，请修复并完整重输，不改变标准：'+str(errors)[:1000]
    return {'model':SETTINGS['model'],'temperature':0,'max_tokens':SETTINGS['max_tokens_'+phase],
            'extra_body':{'thinking':{'type':'disabled'}},'response_format':{'type':'json_object'},
            'messages':[{'role':'system','content':prompt}, {'role':'user','content':json.dumps(
                {**t['payload'],'output_schema':read(ASSETS/f'{phase}.v1_1.schema.json')},ensure_ascii=False)}]}


def resolve(evidence, messages):
    """Never infer a span from a message ID alone. Retain unmapped candidates."""
    m=messages.get(evidence['message_id'])
    warning=[]
    if m is None:
        return {**evidence,'match':{'status':'invalid_message','start':None,'end':None},'valid_range':False,'warnings':['invalid_message']}
    match=locate(evidence['quote'],m['content']) if evidence['quote'].strip() else {'status':'unlocated','start':None,'end':None}
    # A supplied offset is only valid when its exact slice equals the quote.
    a,b=evidence.get('start'),evidence.get('end')
    if isinstance(a,int) and isinstance(b,int) and 0<=a<b<=len(m['content']) and m['content'][a:b]==evidence['quote']:
        match={**match,'status':'exact_offset','start':a,'end':b,'occurrences':1}
    if (match.get('occurrences') or 0)>1 and match['status']!='exact_offset':
        warning.append('ambiguous_repeated_quote');match={**match,'start':None,'end':None}
    if match['status'] not in ('exact','exact_offset'):warning.append(match['status'])
    return {**evidence,'match':match,'valid_range':match['start'] is not None,'role':m['role'],
            'matched_text':m['content'][match['start']:match['end']] if match['start'] is not None else None,'warnings':warning}


def validate(data,t):
    check_schema(data,read(ASSETS/f'{t["phase"]}.v1_1.schema.json'))
    if t['phase']=='narrative':
        messages={(s['session_id'],m['message_id']):m for s in t['payload']['sessions'] for m in s['messages']}
        ids=[p['pattern_id'] for p in data['patterns']]
        if len(set(ids))!=len(ids) or (data['status']=='ok' and not ids):raise ValueError('invalid narrative pattern IDs')
        warnings=[]
        for p in data['patterns']:
            for ev in p['evidence']:
                m=messages.get((ev['session_id'],ev['message_id']))
                if not m or m['role']!='patient' or locate(ev['quote'],m['content'])['start'] is None:
                    warnings.append({'pattern':p['pattern_id'],'evidence':ev,'warning':'narrative_evidence_unlocated'})
        return {'status':'ok','annotation':data,'evidence_warnings':warnings}
    messages={m['message_id']:m for m in t['payload']['current_session']['messages']}
    order={mid:i for i,mid in enumerate(messages)}
    patterns={p['pattern_id'] for p in t['payload']['problematic_narrative']['patterns']}
    ids=set();events=[]
    if data['status']=='not_observable' and data['events']:raise ValueError('not_observable with coded events')
    for raw in data['events']:
        if raw['local_id'] in ids:raise ValueError('duplicate event ID')
        ids.add(raw['local_id'])
        if raw['main_type'] in ('Reflection','Protest') and raw['subtype'] not in ('I','II'):raise ValueError('missing I/II subtype')
        if raw['main_type'] not in ('Reflection','Protest') and raw['subtype'] is not None:raise ValueError('unexpected subtype')
        e={**raw,'event_id':t['id']+':'+raw['local_id'],'warnings':[]}
        segs=[resolve(s,messages) for s in raw['segments']]
        e['located_segments']=segs
        ev=[resolve(s,messages) for s in raw['patient_evidence']]
        e['located_patient_evidence']=ev
        e['warnings'] += [w for s in segs+ev for w in s['warnings']]
        good=all(s['valid_range'] for s in segs) and bool(segs)
        if not set(raw['pattern_ids'])<=patterns or not raw['pattern_ids']:e['warnings'].append('unknown_pattern');good=False
        # Complete, chronological, patient-bounded episode is required for formal salience.
        if good:
            indices=[(order[s['message_id']],s['match']['start']) for s in segs]
            if indices!=sorted(indices) or segs[0]['role']!='patient' or segs[-1]['role']!='patient':
                e['warnings'].append('invalid_episode_order_or_patient_boundary');good=False
        if not any(s['valid_range'] and s.get('role')=='patient' for s in ev):
            e['warnings'].append('missing_located_patient_evidence');good=False
        if raw['emergence']!='patient_spontaneous':
            trigger=messages.get(raw['trigger_message_id'])
            if not trigger or trigger['role']!='doctor':e['warnings'].append('invalid_trigger')
        for key in ('contrast_evidence','process_evidence','change_marker_evidence','action_evidence','change_basis_evidence'):
            e['located_'+key]=[resolve(s,messages) for s in raw[key]]
            e['warnings'] += [w for s in e['located_'+key] for w in s['warnings']]
        # Check only declared evidence consistency; local code never retypes an IM.
        # A future intention can still be Reflection I or a supported Performing Change.
        if raw['main_type']=='Action':
            enacted=raw['behavior_status'] in ('actually_done','actually_enacted_in_session')
            evidence=any(s['valid_range'] and s.get('role')=='patient' for s in e['located_action_evidence'])
            if not enacted or not evidence or raw['temporal']=='future':
                e['warnings'].append('action_without_declared_actual_enactment');good=False
        if raw['main_type']=='Reflection' and raw['subtype']=='II' and not any(s['valid_range'] for s in e['located_change_basis_evidence']):
            e['warnings'].append('reflection_II_without_located_change_basis');good=False
        if raw['main_type']=='Reconceptualization' and (not any(s['valid_range'] for s in e['located_contrast_evidence']) or not any(s['valid_range'] for s in e['located_process_evidence'])):
            e['warnings'].append('missing_contrast_or_process');good=False
        if raw['main_type']=='Performing Change' and (not any(s['valid_range'] for s in e['located_change_marker_evidence']) or not raw['new_project_or_episode']):
            e['warnings'].append('missing_change_marker');good=False
        e['formal_eligible']=good and not raw['is_candidate']
        events.append(e)
    return {'status':'ok','observability':data['status'],'rationale':data['rationale'],
            'near_misses':data['near_misses'],'events':events,
            'evidence_warnings':sum(bool(e['warnings']) for e in events)}


def validate_raw(raw,t):
    choice=(raw.get('choices') or [{}])[0]
    if choice.get('finish_reason')!='stop':return {'status':'error','error_kind':'truncation','error':'incomplete output','events':[]}
    try:data=json.loads(choice['message']['content'])
    except (ValueError,KeyError,TypeError):return {'status':'error','error_kind':'json','error':'invalid JSON','events':[]}
    try:return validate(data,t)
    except (ValueError,KeyError,TypeError) as exc:return {'status':'error','error_kind':'schema','error':str(exc),'events':[]}
