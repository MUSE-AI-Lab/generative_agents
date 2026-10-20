"""Bounded paid calls, crash-safe receipts, per-run narrative freeze and pilot barrier."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
import fcntl
import math
import os
from pathlib import Path
import threading

from humanlike_validation.deepseek_judge import read,save,digest,sha
from humanlike_validation.patienthub_deepseek import Budget,ProtocolViolation,BudgetExceeded,cost_of,response_identity
from . import protocol
from .study import DEFAULT,ROOT,verify,coding_task,GROUPS

LOCK=threading.RLock()


def now():return datetime.now(timezone.utc).isoformat()


def judge(output,t,client,budget,halt):
    folder=output/'cache'/t['id'];folder.mkdir(parents=True,exist_ok=True)
    attempts=sorted(folder.glob('attempt_*.json'));checked=None
    for path in attempts:
        a=read(path)
        if a['input_sha256']!=t['input_sha256']:raise ProtocolViolation('cached task changed')
        if a.get('protocol_error'):raise ProtocolViolation('previous protocol error requires review')
        if a.get('response'):
            identity=response_identity(a['response'])
            if identity!=read(output/'judge_identity.json'):raise ProtocolViolation('cached model mismatch')
            checked=protocol.validate_raw(a['response'],t)
            if checked['status']=='ok':
                save(folder/'result.json',{'input_sha256':t['input_sha256'],**checked});return checked
    for index in range(len(attempts)+1,protocol.SETTINGS['max_attempts']+1):
        if halt.is_set():return None
        req=protocol.request_for(t,checked.get('error') if checked else None)
        path=folder/f'attempt_{index:03d}.json';key=str(path.relative_to(output))
        budget.reserve(key,req)
        a={'input_sha256':t['input_sha256'],'request':req,'started_at':now(),'response':None,'cost_cny':None}
        cost=None;fatal=None
        try:
            save(path,a)
            raw=client.chat.completions.create(**req).model_dump(mode='json')
            a['response']=raw;save(path,a)
            cost=cost_of(raw,a['started_at'],read(output/'pricing.json'))
            identity=response_identity(raw)
            if raw['model']!='deepseek-flash':raise ProtocolViolation('unexpected actual model')
            with LOCK:
                pin=output/'judge_identity.json'
                if pin.exists() and read(pin)!=identity:raise ProtocolViolation('actual model identity changed')
                if not pin.exists():save(pin,identity)
            a['no_think_verified']=True;checked=protocol.validate_raw(raw,t)
        except ProtocolViolation as exc:
            halt.set();a['protocol_error']=str(exc);fatal=exc
            checked={'status':'error','error_kind':'protocol','error':str(exc),'events':[]}
        except Exception as exc:
            # Transport absence is not zero cost, and never becomes a valid no-IM session.
            checked={'status':'error','error_kind':'transport','error':type(exc).__name__,'events':[]}
            a['transport_error']=type(exc).__name__
            # Halt the cohort on connectivity failure instead of consuming every task's attempts.
            halt.set()
        finally:
            a.update(cost_cny=cost,finished_at=now(),validated=checked);save(path,a);budget.settle(key,cost)
        save(folder/'result.json',{'input_sha256':t['input_sha256'],**checked})
        if fatal:raise fatal
        if checked['status']=='ok' or halt.is_set():return checked
    checked=checked or {'status':'error','error_kind':'interrupted','error':'attempts exhausted','events':[]}
    save(folder/'result.json',{'input_sha256':t['input_sha256'],**checked});return checked


def pilot_selection(output):
    mapping=read(output/'private/source_map.json');runs=read(output/'private/runs.json')
    selected=[sorted(k for k,v in runs.items() if v['group']==g)[0] for g in GROUPS]
    # Two predetermined sessions per method; broad stage/length mix, no label selection.
    pairs=[(1,9),(2,10),(3,11),(4,12),(1,8),(5,12)]
    ids=[f'{r}_S{o:02d}' for r,pair in zip(selected,pairs) for o in pair]
    return {'runs':selected,'session_ids':ids,'selection':'first blind alias per method; fixed ordinal pairs, before calls'}


def freeze_narrative(output,t,result):
    if result['status']!='ok' or result['annotation']['status']!='ok':raise RuntimeError('problematic narrative unavailable: '+t['id'])
    p=output/'narratives'/t['id'].replace('_N','.json')
    content={'task_sha256':t['input_sha256'],'result_sha256':digest(result),'annotation':result['annotation']}
    if p.exists() and read(p)!=content:raise ProtocolViolation('frozen narrative changed')
    if not p.exists():save(p,content)
    return content


def materialize(output,session_ids=None):
    sessions=read(output/'sessions.json');previous={};tasks=[]
    for s in sessions:
        alias=s['session_id'].split('_')[0];p=output/'narratives'/f'{alias}.json'
        if p.exists() and (session_ids is None or s['session_id'] in session_ids):
            t=coding_task(s,previous.get(alias),read(p)['annotation']);path=output/'coding_tasks'/f'{t["id"]}.json'
            if path.exists() and read(path)!=t:raise ProtocolViolation('materialized task changed')
            if not path.exists():save(path,t)
            tasks.append(t)
        previous[alias]=s
    return tasks


def exact_budget(output,tasks):
    """Called after actual narrative freeze, before any dependent full-session calls."""
    from humanlike_validation.psychological_dynamics.study import token_counts,TOKENIZER,TOKENIZER_PYTHON
    requests=[protocol.request_for(t) for t in tasks]
    counts,backend=token_counts([m['content'] for req in requests for m in req['messages']],TOKENIZER,TOKENIZER_PYTHON)
    ratios=[];outs=[]
    for p in (output/'cache').glob('*/attempt_*.json'):
        a=read(p);u=(a.get('response') or {}).get('usage',{})
        if not u.get('prompt_tokens'):continue
        proxy=4+sum(4+counts.get(m['content'],0) for m in a['request']['messages'])
        # Calibrate only messages present in this exact set (coding pilot).
        if all(m['content'] in counts for m in a['request']['messages']):ratios.append(u['prompt_tokens']/proxy)
        if '_N' not in p.parent.name:outs.append(u.get('completion_tokens',0))
    ratio=max([1.1]+ratios);expected_output=max(3000,sum(outs)/len(outs) if outs else 0)
    inp=math.ceil(sum(4+sum(4+counts[m['content']] for m in r['messages']) for r in requests)*ratio)
    spent=read(output/'spending.json')['settled_cny'] if (output/'spending.json').exists() else 0
    result={'exact_tasks':len(tasks),'tasks_sha256':digest(tasks),'input_tokens':inp,'output_tokens':math.ceil(expected_output*len(tasks)),
            'output_tokens_per_task':expected_output,'calibration_n':len(ratios),'proxy_ratio_upper':ratio,
            'expected_peak_all_miss_cny':(inp*2+expected_output*len(tasks)*8)/1e6,
            'retry_25pct_peak_all_miss_cny':1.25*(inp*2+expected_output*len(tasks)*8)/1e6,
            'spent_before_coding_cny':spent,'hard_cap_cny':50,'tokenizer_backend':backend}
    save(output/f'exact_budget_{len(tasks)}.json',result);return result


def run(output=DEFAULT,execute=False,phase='pilot',budget_cny=50,workers=4):
    output=Path(output);m=verify(output)
    if not execute:return {'mode':'dry-run','api_calls':0,'narratives':30,'coding_sessions':360,'phase':phase,'budget_cny':budget_cny}
    if not math.isfinite(budget_cny) or not 0<budget_cny<=m['settings']['budget_cny']:raise ValueError('budget outside authorized cap')
    if not 1<=workers<=m['settings']['workers']:raise ValueError('invalid workers')
    if not (output/'offline_tests.json').exists() or not read(output/'offline_tests.json')['passed']:raise RuntimeError('offline tests required')
    estimate=read(output/'budget_estimate.json')
    if next(s for s in estimate['scenarios'] if s['scenario']=='retry_25pct')['peak_all_miss_cny']>budget_cny:raise BudgetExceeded('planned 25% reserve exceeds cap')
    pilot=pilot_selection(output)
    if phase=='full':
        gate=read(output/'pilot_review.json')
        if gate.get('decision')!='go':raise RuntimeError('pilot semantic review must pass')
        for p,h in gate['reviewed_hashes'].items():
            if sha(output/p)!=h:raise RuntimeError('reviewed pilot artifact changed')
    with (output/'.owner.lock').open('a') as owner:
        fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        from dotenv import load_dotenv
        load_dotenv(ROOT/'.env',override=False)
        import openai
        key=os.environ.get('DEEPSEEK_API_KEY')
        if not key:raise ValueError('DEEPSEEK_API_KEY missing')
        client=openai.OpenAI(api_key=key,base_url='https://api.deepseek.com',max_retries=0,timeout=300)
        budget=Budget(output/'spending.json',budget_cny);halt=threading.Event()
        save(output/'pilot_selection.json',pilot)
        def batch(tasks):
            results={}
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures={pool.submit(judge,output,t,client,budget,halt):t for t in tasks}
                for f in as_completed(futures):
                    t=futures[f]
                    try:r=f.result()
                    except BudgetExceeded:halt.set();raise
                    results[t['id']]=r
                    save(output/'pipeline_status.json',{'phase':phase,'batch_phase':t['phase'],'finished':len(results),'batch_total':len(tasks),
                        'latest':t['id'],'latest_status':r.get('status') if r else 'pending','at':now(),'halted':halt.is_set(),
                        'known_cost_cny':budget.data['known_cost_cny'],'settled_cny':budget.data['settled_cny']})
            return results
        nt=[t for t in read(output/'tasks_narrative.json') if phase=='full' or t['id'].split('_')[0] in pilot['runs']]
        results=batch(nt)
        if halt.is_set():return {'halted':True,'phase':'narrative','spending':budget.data}
        for t in nt:freeze_narrative(output,t,results[t['id']])
        tasks=materialize(output,pilot['session_ids'] if phase=='pilot' else None)
        exact=exact_budget(output,tasks)
        if exact['spent_before_coding_cny']+exact['retry_25pct_peak_all_miss_cny']>budget_cny:raise BudgetExceeded('actual prompt estimate exceeds remaining budget')
        # Each run is coded chronologically; runs can run in parallel.
        def code_run(alias):
            rr={}
            for t in tasks:
                if t['id'].split('_')[0]!=alias:continue
                if halt.is_set():break
                r=judge(output,t,client,budget,halt);rr[t['id']]=r
                save(output/'progress'/f'{alias}.json',{'finished':len(rr),'latest':t['id'],'at':now()})
                if r and r.get('error_kind')=='truncation':halt.set()  # no blind continuation after truncation
            return rr
        coding={}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for f in as_completed([pool.submit(code_run,r) for r in sorted({t['id'].split('_')[0] for t in tasks})]):coding.update(f.result())
        status={'phase':phase+'_complete' if not halt.is_set() else 'halted','narratives':len(results),'coding':len(coding),
                'coding_ok':sum(r is not None and r['status']=='ok' for r in coding.values()),'spending':budget.data,'at':now()}
        save(output/'pipeline_status.json',status)
        if phase=='full' and len(coding)==360 and not halt.is_set():save(output/'EVALUATION_TASKS_COMPLETE.json',status)
        return status
