"""Explicitly gated transport with shared accounting, immutable cache and recovery."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
import fcntl
import math
import os
import threading

from humanlike_validation.deepseek_judge import read, save, digest
from humanlike_validation.patienthub_deepseek import Budget, BudgetExceeded, ProtocolViolation, cost_of, response_identity
from .study import DEFAULT, verify
from . import observer

LOCK = threading.RLock()


def now():return datetime.now(timezone.utc).isoformat()


def pin_identity(output, raw):
    identity=response_identity(raw)
    if not raw['model'].startswith('deepseek-'):
        raise ProtocolViolation('unexpected actual model')
    with LOCK:
        path=output/'judge_metadata.json'
        if path.exists() and read(path)['identity']!=identity:
            raise ProtocolViolation('actual observer identity changed')
        if not path.exists():save(path,{'identity':identity,'fingerprint':digest(identity)})
    return digest(identity)


def checked_cache(output, event, task, request):
    if event['input_sha256'] != task['input_sha256'] or event['request'] != request:
        raise ProtocolViolation('cached request/task mismatch')
    if event.get('protocol_error'):raise ProtocolViolation('previous protocol failure requires audit')
    if event.get('response') is not None:
        fingerprint=pin_identity(output,event['response'])
        if event.get('judge_fingerprint',fingerprint)!=fingerprint:
            raise ProtocolViolation('cache model fingerprint mismatch')
        return observer.validate(event['response'],task)
    return {'status':'error','domains':None,'error':'interrupted_or_transport_error'}


def judge_task(output, task, settings, client, budget, halt):
    request=observer.request_for(task,settings)
    folder=output/'cache'/task['id'];folder.mkdir(parents=True,exist_ok=True)
    result_path=folder/'result.json'
    attempts=sorted(folder.glob('attempt_*.json'))
    checked=None
    # Raw responses are authoritative: recover a completed request after a crash.
    for path in attempts:
        checked=checked_cache(output,read(path),task,request)
        if checked['status']=='ok':
            save(result_path,{'input_sha256':task['input_sha256'],**checked,'source_attempt':path.name})
            return checked
    for index in range(len(attempts)+1,settings['max_attempts']+1):
        if halt.is_set():return None
        path=folder/f'attempt_{index:03d}.json';key=str(path.relative_to(output));started=now()
        event={'input_sha256':task['input_sha256'],'request':request,'started_at':started,'response':None,'cost_cny':None}
        # Shared byte-token upper bound includes max output, unknown charges and inflight calls.
        with LOCK:
            if halt.is_set():return None
            budget.reserve(key,request)
        save(path,event);cost=None
        try:
            raw=client.chat.completions.create(**request).model_dump(mode='json')
            event['response']=raw
            cost=cost_of(raw,started,read(output/'pricing.json'))
            save(path,event)  # Retain raw wire response before any parsing.
            event['judge_fingerprint']=pin_identity(output,raw)
            checked=observer.validate(raw,task)
        except ProtocolViolation as exc:
            event['protocol_error']=str(exc);halt.set();raise
        except Exception as exc:
            event['transport_error']=type(exc).__name__
            checked={'status':'error','domains':None,'error':type(exc).__name__}
        finally:
            event.update(cost_cny=cost,finished_at=now(),validated=checked)
            save(path,event)
            budget.settle(key,cost)
        save(result_path,{'input_sha256':task['input_sha256'],**checked,'source_attempt':path.name})
        if checked['status']=='ok':return checked
    checked=checked or {'status':'error','domains':None,'error':'attempts_exhausted'}
    save(result_path,{'input_sha256':task['input_sha256'],**checked})
    return checked


def run(output=DEFAULT, execute=False, budget_cny=None, workers=None):
    output=Path(output);manifest=verify(output)
    settings=dict(manifest['settings'])
    if not execute:
        # Preview must not even import the API SDK or read credentials.
        return {'mode':'dry-run','api_calls':0,'sessions':manifest['sessions'],
                'budget_estimate':str(output/'budget_estimate.json'),'pending_approval':True}
    cap=settings['budget_cny'] if budget_cny is None else budget_cny
    if not math.isfinite(cap) or not 0<cap<=settings['budget_cny']:
        raise ValueError('execution cap must be positive and cannot exceed frozen cap')
    workers=settings['workers'] if workers is None else workers
    if not 1<=workers<=settings['workers']:raise ValueError('workers exceeds frozen limit')
    owner=(output/'.owner.lock').open('a')
    try:
        fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (output/'PROTOCOL_FAILED.json').exists():raise ProtocolViolation('audit previous protocol failure before resuming')
        from dotenv import load_dotenv
        load_dotenv(override=False)
        import openai
        key=os.environ.get('DEEPSEEK_API_KEY')
        if not key:raise ValueError('DEEPSEEK_API_KEY missing')
        client=openai.OpenAI(api_key=key,base_url='https://api.deepseek.com',timeout=180,max_retries=0)
        budget=Budget(output/'budget_state.json',cap);halt=threading.Event()
        tasks=read(output/'tasks.json');errors=[];done=0
        def work(task):
            try:return judge_task(output,task,settings,client,budget,halt)
            except Exception:
                halt.set();raise
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures=[pool.submit(work,task) for task in tasks]
            for f in as_completed(futures):
                try:
                    if f.result() is not None:done+=1
                except Exception as exc:
                    errors.append(f'{type(exc).__name__}: {exc}')
                    if isinstance(exc,ProtocolViolation):save(output/'PROTOCOL_FAILED.json',{'error':str(exc),'at':now()})
                save(output/'pipeline_status.json',{'completed_tasks':done,'total_tasks':len(tasks),'budget':budget.data,'errors':errors,'at':now()})
        if errors:raise RuntimeError('stopped safely; inspect pipeline_status.json')
        results={t['id']:read(output/'cache'/t['id']/'result.json') for t in tasks}
        save(output/'results.json',results)
        return {'status_counts':{s:sum(r['status']==s for r in results.values()) for s in ('ok','error')},'budget':budget.data}
    finally:
        owner.close()
