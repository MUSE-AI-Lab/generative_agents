"""Offline fixtures validate plumbing only; never create production psychological labels."""
from humanlike_validation.deepseek_judge import read,save
from .protocol import task,validate
from .study import verify,coding_task
from .metrics import coverage,segmenter


def narrative_fixture(session):
    m=next(m for m in session['messages'] if m['role']=='patient')
    return {'status':'ok','rationale':'MOCK ONLY; no clinical judgment','patterns':[{
        'pattern_id':'P1','description':'MOCK ONLY','original_position':'MOCK','maintaining_behaviors':'MOCK',
        'impact':'MOCK','exception_criterion':'MOCK','non_exception_caution':'MOCK',
        'evidence':[{'session_id':session['session_id'],'message_id':m['message_id'],'quote':m['content']}]}],
        'outcome_blind_definition_note':'MOCK ONLY'}


def mock(output):
    verify(output);ns=read(output/'tasks_narrative.json');ss=read(output/'sessions.json');tok=segmenter()
    n=0;c=0;word_total=0;previous={}
    for t in ns:
        result=validate(narrative_fixture(t['payload']['sessions'][0]),t)
        assert result['status']=='ok';n+=1
    for s in ss:
        alias=s['session_id'].split('_')[0]
        narrative=narrative_fixture(next(x for x in ss if x['session_id'].startswith(alias+'_')))
        t=coding_task(s,previous.get(alias),narrative)
        r=validate({'status':'codable','rationale':'MOCK empty fixtures, no semantic claim','events':[],'near_misses':[]},t)
        met=coverage(s,r,tok);assert met['salience']['overall']==0
        word_total+=met['total_words'];c+=1;previous[alias]=s
    result={'passed':n==30 and c==360,'narrative_tasks':n,'coding_tasks':c,'words_tokenized':word_total,
            'api_calls':0,'semantic_accuracy':None,'warning':'MOCK ONLY; empty fixture labels are never adopted as real annotations'}
    save(output/'mock/plumbing.json',result)
    return result
