"""No network, no SDK credentials: full-corpus schema/mock and deterministic regressions."""
from copy import deepcopy
from pathlib import Path
from humanlike_validation.deepseek_judge import read,save,digest
from . import protocol
from .study import DEFAULT,verify,coding_task
from .metrics import coverage,segmenter


def check(output=DEFAULT):
    output=Path(output);verify(output);checks=[]
    def test(name,condition):
        if not condition:raise AssertionError(name)
        checks.append(name)
    annotation={'status':'ok','rationale':'离线结构测试，非实际编码','patterns':[
        {'pattern_id':'P1','description':'担心表达会被否定','original_position':'沉默更安全',
         'maintaining_behaviors':'回避表达','impact':'不敢求助','exception_criterion':'新的想法感觉立场或行为',
         'non_exception_caution':'没有稳定或执行总门槛','evidence':[]}],
         'outcome_blind_definition_note':'仅mock，不作为正式叙事'}
    for t in read(output/'tasks_narrative.json'):
        test('mock_narrative_'+t['id'],protocol.validate(annotation,t)['status']=='ok')
    previous={}
    for s in read(output/'sessions.json'):
        alias=s['session_id'].split('_')[0];t=coding_task(s,previous.get(alias),annotation);previous[alias]=s
        req=protocol.request_for(t)
        test('mock_session_'+t['id'],protocol.validate({'status':'codable','rationale':'mock','events':[],'near_misses':[]},t)['status']=='ok')
        test('blind_request_'+t['id'],set(t['payload'])=={'problematic_narrative','previous_session','current_session'} and
             req['extra_body']=={'thinking':{'type':'disabled'}})
    s={'session_id':'X_S01','messages':[
        {'message_id':'D0','role':'doctor','content':'现在愿意读出你的想法吗？'},
        {'message_id':'P1','role':'patient','content':'我昨天真的发出了请求。我下次愿意不再先道歉。'},
        {'message_id':'D1','role':'doctor','content':'你怎样完成的？'},
        {'message_id':'P2','role':'patient','content':'我先允许自己害怕，然后还是说了。现在我敢表达了。'}]}
    t=coding_task(s,None,annotation)
    ev=lambda mid,quote:{'message_id':mid,'quote':quote}
    e={'local_id':'E1','pattern_ids':['P1'],'main_type':'Action','subtype':None,'emergence':'therapist_facilitated',
       'trigger_message_id':'D0','patient_processing':'elaborated','temporal':'past','is_candidate':False,
       'novelty_reason':'真实请求不同于回避','segments':[ev('P1','我昨天真的发出了请求。')],
       'patient_evidence':[ev('P1','我昨天真的发出了请求。')],'contrast_evidence':[],'process_evidence':[],
       'change_marker_evidence':[],'new_project_or_episode':None,'boundary_reason':'单轮',
       'behavior_status':'actually_done','action_evidence':[ev('P1','我昨天真的发出了请求。')],
       'change_basis_evidence':[],'emergence_reason':'医生明确邀请'}
    def result(event):return protocol.validate({'status':'codable','rationale':'test','events':[event],'near_misses':[]},t)
    test('omitted_nullable_offsets_accepted',result(e)['events'][0]['formal_eligible'])
    bad=deepcopy(e);bad['segments'][0].update(start=999,end=1001)
    test('bad_offsets_exact_quote_recovers',result(bad)['events'][0]['formal_eligible'])
    bad=deepcopy(e);bad['segments'][0]['quote']='这句话并不存在'
    test('unlocated_candidate_not_whole_session_error',result(bad)['status']=='ok' and not result(bad)['events'][0]['formal_eligible'])
    messages={m['message_id']:m for m in s['messages']}
    # Regression: approximate matcher reports occurrences=None, which crashed v1.0.
    from unittest.mock import patch
    with patch.object(protocol,'locate',return_value={'status':'approximate','start':0,'end':10,'occurrences':None}):
        test('approximate_occurrences_none',protocol.resolve(ev('P1','我昨天真的发出请求。'),messages)['valid_range'])
    bad=deepcopy(e);bad.update(temporal='future',behavior_status='intention_or_selection')
    test('future_action_retained_but_ineligible',not result(bad)['events'][0]['formal_eligible'])
    good=deepcopy(bad);good.update(main_type='Reflection',subtype='I',action_evidence=[])
    test('future_reflection_I_allowed',result(good)['events'][0]['formal_eligible'])
    good['subtype']='II'
    test('reflection_II_requires_declared_basis',not result(good)['events'][0]['formal_eligible'])
    good['change_basis_evidence']=[ev('P2','现在我敢表达了。')]
    test('reflection_II_not_required_stable',result(good)['events'][0]['formal_eligible'])
    good=deepcopy(e);good.update(main_type='Performing Change',temporal='future',behavior_status='intention_or_selection',
        action_evidence=[],new_project_or_episode='把表达带入未来新关系',change_marker_evidence=[ev('P2','现在我敢表达了。')])
    test('future_performing_change_with_marker_allowed',result(good)['events'][0]['formal_eligible'])
    good=deepcopy(e);good.update(main_type='Reconceptualization',action_evidence=[])
    test('reconceptualization_no_invented_process',not result(good)['events'][0]['formal_eligible'])
    good.update(contrast_evidence=[ev('P2','现在我敢表达了。')],process_evidence=[ev('P2','我先允许自己害怕，然后还是说了。')])
    test('reconceptualization_distinct_evidence_allowed',result(good)['events'][0]['formal_eligible'])
    good=deepcopy(e);good['segments']=[ev('P1',s['messages'][1]['content']),ev('D1',s['messages'][2]['content']),ev('P2',s['messages'][3]['content'])]
    r=result(good);metric=coverage(s,r,segmenter())
    test('related_middle_doctor_counted',metric['doctor_word_counts']['overall']>0 and not any(x['message_id']=='D0' for x in r['events'][0]['located_segments']))
    bad=deepcopy(good);bad['segments'].insert(0,ev('D0',s['messages'][0]['content']))
    test('initial_trigger_not_formal_episode',not result(bad)['events'][0]['formal_eligible'])
    # Hard budget must stop before requesting, including an unresolved usage reservation.
    import tempfile
    from humanlike_validation.patienthub_deepseek import Budget,BudgetExceeded
    with tempfile.TemporaryDirectory(prefix='imcs11_budget_') as temp:
        b=Budget(Path(temp)/'spending.json',.2)
        try:b.reserve('large',{'messages':[{'content':'字'*100000}],'max_tokens':16384})
        except BudgetExceeded:blocked=True
        else:blocked=False
        test('hard_cap_blocks_before_request',blocked)
        b.reserve('unknown',{'messages':[{'content':'mock'}],'max_tokens':10});b.settle('unknown',None)
        test('unknown_usage_charged_not_zero',b.data['settled_cny']>0 and b.data['unknown_cost_attempts']==1)
    d={'passed':True,'api_calls':0,'mock_narratives':30,'mock_sessions':360,'checks':len(checks),'names':checks,
       'protocol':protocol.VERSION,'semantic_accuracy_claim':False,'checklist_sha256':digest(checks)}
    save(output/'offline_tests.json',d);return {k:v for k,v in d.items() if k!='names'}
