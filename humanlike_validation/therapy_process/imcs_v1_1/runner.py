"""Bounded paid calls, crash-safe receipts, per-run narrative freeze and pilot barrier."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import datetime,timezone
import fcntl
import math
import os
from pathlib import Path
import threading

from humanlike_validation.deepseek_judge import read,save,digest,sha
from humanlike_validation.patienthub_deepseek import Budget,ProtocolViolation,BudgetExceeded,cost_of,response_identity as legacy_response_identity
from . import protocol
from .study import DEFAULT,ROOT,verify,coding_task,estimate

LOCK=threading.RLock()


def response_identity(raw):
    identity=legacy_response_identity(raw)
    identity.pop('max_tokens',None)
    identity['max_tokens_by_phase']={p:protocol.SETTINGS['max_tokens_'+p] for p in ('narrative','coding')}
    return identity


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
        if checked.get('error_kind')=='truncation':halt.set()
        if checked['status']=='ok' or halt.is_set():return checked
    checked=checked or {'status':'error','error_kind':'interrupted','error':'attempts exhausted','events':[]}
    save(folder/'result.json',{'input_sha256':t['input_sha256'],**checked});return checked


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


def run(output=DEFAULT,execute=False,budget_cny=50,workers=4):
    output=Path(output);manifest=verify(output)
    if not execute:return {'mode':'dry-run','api_calls':0,'narratives':30,'coding_sessions':360,'budget_cny':budget_cny}
    if not math.isfinite(budget_cny) or not 0<budget_cny<=manifest['settings']['budget_cny']:raise ValueError('invalid budget')
    if not 1<=workers<=manifest['settings']['workers']:raise ValueError('invalid concurrency')
    if not read(output/'offline_tests.json')['passed']:raise RuntimeError('offline tests required')
    planned=read(output/'budget_estimate.json')
    if next(x for x in planned['scenarios'] if x['scenario']=='retry_25pct')['peak_all_miss_cny']>budget_cny:
        raise BudgetExceeded('25% retry allowance exceeds cap')
    with (output/'.owner.lock').open('a') as owner:
        fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        from dotenv import load_dotenv
        import openai
        load_dotenv(ROOT/'.env',override=False)
        key=os.environ.get('DEEPSEEK_API_KEY')
        if not key:raise ValueError('DEEPSEEK_API_KEY missing')
        client=openai.OpenAI(api_key=key,base_url='https://api.deepseek.com',max_retries=0,timeout=300)
        budget=Budget(output/'spending.json',budget_cny);halt=threading.Event();finished={};terminal=[]
        def record(t,r):
            with LOCK:
                if r is not None:
                    finished[t['id']]=r
                    terminal.append(r['status']=='error' and r.get('error_kind') in ('json','schema'))
                    if (len(terminal)>=3 and all(terminal[-3:])) or (len(terminal)>=10 and sum(terminal)>=3 and sum(terminal)/len(terminal)>=.2):
                        halt.set()
                status={'phase':t['phase'],'finished':len(finished),'coding_ok':sum('_S' in k and v['status']=='ok' for k,v in finished.items()),
                        'narrative_ok':sum(k.endswith('_N') and v['status']=='ok' for k,v in finished.items()),
                        'latest':t['id'],'latest_status':r['status'] if r else 'pending','at':now(),
                        'halted':halt.is_set(),'spending':budget.data}
                save(output/'pipeline_status.json',status)
                print(t['id'],status['latest_status'],'coding_ok='+str(status['coding_ok']),
                      'cost='+str(round(budget.data['settled_cny'],4)),flush=True)
        try:
            nt=read(output/'tasks_narrative.json');results={}
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures={pool.submit(judge,output,t,client,budget,halt):t for t in nt}
                for f in as_completed(futures):
                    t=futures[f]
                    try:r=f.result()
                    except Exception:halt.set();raise
                    record(t,r);results[t['id']]=r
            if halt.is_set() or any(not r or r['status']!='ok' for r in results.values()):
                raise RuntimeError('narrative stage incomplete; coding not started')
            for t in nt:freeze_narrative(output,t,results[t['id']])
            save(output/'NARRATIVES_FROZEN.json',{'count':30,'at':now(),
                'hashes':{p.name:sha(p) for p in sorted((output/'narratives').glob('*.json'))}})
            tasks=materialize(output)
            exact=estimate(output,tasks,'exact_budget_360.json')
            projected=next(x for x in exact['scenarios'] if x['scenario']=='retry_25pct')['peak_all_miss_cny']
            # Conservative on resume: all 360 sessions, even if some already paid/successful.
            if budget.data['settled_cny']+projected>budget_cny:raise BudgetExceeded('actual narratives plus 25% reserve exceed remaining cap')
            def code_run(alias):
                for t in tasks:
                    if t['id'].split('_')[0]!=alias:continue
                    if halt.is_set():break
                    try:r=judge(output,t,client,budget,halt)
                    except Exception:halt.set();raise
                    record(t,r)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for f in as_completed([pool.submit(code_run,r) for r in sorted({t['id'].split('_')[0] for t in tasks})]):f.result()
            ok=sum('_S' in k and v['status']=='ok' for k,v in finished.items())
            status={'status':'completed' if ok==360 and not halt.is_set() else 'incomplete',
                    'coding_ok':ok,'coding_total':360,'narratives_frozen':30,'spending':budget.data,'at':now(),
                    'protocol':protocol.VERSION,'generation_calls':0}
            save(output/'pipeline_status.json',status)
            save(output/'EXPERIMENT_FINISHED.json',status)
            return status
        except Exception as exc:
            halt.set()
            status={'status':'stopped','error_kind':type(exc).__name__,'error':str(exc),'at':now(),
                    'spending':budget.data,'completed_tasks':len(finished)}
            save(output/'EXPERIMENT_FINISHED.json',status)
            raise

