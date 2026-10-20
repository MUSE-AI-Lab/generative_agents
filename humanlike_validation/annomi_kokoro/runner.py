"""Resumable, shared ¥15 ceiling. Uses existing PatientHub budget and cost logic."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import fcntl
import json
import os
from pathlib import Path
import threading
import time

from humanlike_validation.patienthub_eval import save, digest
from humanlike_validation.patienthub_deepseek import Budget, BudgetExceeded, ProtocolViolation, cost_of, now
from .study import read, verify, ROOT
from . import protocol

LOCK=threading.RLock()


def identity(raw):
    message=((raw.get('choices') or [{}])[0]).get('message') or {}
    reasoning=((raw.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens')
    if raw.get('model')!='deepseek-flash' or (message.get('reasoning_content') or '').strip() or reasoning not in (None,0) or '<think>' in (message.get('content') or '').lower():
        raise ProtocolViolation('model identity or non-thinking protocol violation')
    return {'base_url':'https://api.deepseek.com','model':raw['model'],'thinking':{'type':'disabled'},'temperature':0,'max_tokens':512}


def decode(raw, task):
    choice=raw['choices'][0]
    if choice.get('finish_reason')!='stop':raise ValueError('abnormal/truncated finish reason')
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result:raise ValueError('duplicate JSON key')
            result[k]=v
        return result
    value=json.loads(choice['message']['content'],object_pairs_hook=unique)
    return protocol.validate(value,task)


def run(output, execute=False):
    output=Path(output);verify(output);tasks=read(output/'tasks.json');config=read(output/'config.json')
    pending=[t for t in tasks if not (output/'answers'/f"{t['id']}.json").exists()]
    if not execute:return {'mode':'preview','pending':len(pending),'api_calls':0}
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    key=os.getenv('DEEPSEEK_API_KEY')
    if not key:raise ValueError('DEEPSEEK_API_KEY missing')
    import openai
    owner=(output/'.owner.lock').open('a');fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if (output/'PROTOCOL_FAILED.json').exists():owner.close();raise ProtocolViolation('previous protocol failure requires audit')
    budget=Budget(output/'budget_state.json',config['budget_cny']);pricing=read(output/'pricing.json')
    client=openai.OpenAI(api_key=key,base_url='https://api.deepseek.com',timeout=90,max_retries=0)
    halt=threading.Event();stops=[];started=time.monotonic();completed=0
    status={'status':'running','at':now(),'answered':len(tasks)-len(pending),'pending':len(pending),
            'budget':budget.data,'budget_cap_cny':config['budget_cny'],'generation_started':False,'stop_reasons':stops}
    def work(task):
        if halt.is_set():return
        result_path=output/'answers'/f"{task['id']}.json"
        if result_path.exists():return
        req=protocol.request(task);task_hash=digest(task);last_error='exhausted/interrupted attempts'
        for number in range(1,config['attempts']+1):
            path=output/'transport'/task['id']/f'attempt_{number:02d}.json'
            slot=str(path.relative_to(output))
            if path.exists():
                event=read(path)
                if event['task_sha256']!=task_hash or event['request']!=req:raise ProtocolViolation('cached request identity mismatch')
                if event.get('protocol_error'):raise ProtocolViolation(event['protocol_error'])
                if event.get('response'):
                    try:
                        ident=identity(event['response']);labels=decode(event['response'],task)
                        with LOCK:
                            mp=output/'judge_metadata.json'
                            if mp.exists() and ident!=read(mp)['identity']:raise ProtocolViolation('cached model drift')
                            if not mp.exists():save(mp,{'identity':ident,'fingerprint':digest(ident)})
                        event.update(validated=labels,parse_status='ok',no_think_verified=True,judge_fingerprint=digest(ident))
                        save(path,event)
                        save(result_path,{'task_sha256':task_hash,'parse_status':'ok','labels':labels,'attempt_source':slot})
                        return
                    except (ValueError,KeyError) as exc:last_error=str(exc)
                continue
            if halt.is_set():return
            # All attempts use the exact same Prompt and payload. No adaptive repair prompts.
            budget.reserve(slot,req)
            event={'task_sha256':task_hash,'request':req,'started_at':now(),'response':None,
                   'usage':None,'cost_cny':None,'parse_status':'requesting','attempt':number}
            save(path,event);fatal=None;labels=None
            try:
                raw=client.chat.completions.create(**req).model_dump(mode='json')
                event.update(response=raw,usage=raw.get('usage'),cost_cny=cost_of(raw,event['started_at'],pricing))
                save(path,event)
                ident=identity(raw)
                with LOCK:
                    metadata=output/'judge_metadata.json'
                    if metadata.exists() and read(metadata)['identity']!=ident:raise ProtocolViolation('actual model drift')
                    if not metadata.exists():save(metadata,{'identity':ident,'fingerprint':digest(ident)})
                event['no_think_verified']=True;event['judge_fingerprint']=digest(ident)
                labels=decode(raw,task);event['validated']=labels;event['parse_status']='ok'
            except ProtocolViolation as exc:
                event['protocol_error']=str(exc);halt.set();fatal=exc
            except Exception as exc:
                last_error=str(exc) if isinstance(exc,(ValueError,KeyError)) else type(exc).__name__
                event['error']=last_error;event['parse_status']='parsing_error' if event['response'] else 'transport_error'
            finally:
                event['finished_at']=now();save(path,event)
                budget.settle(slot,event['cost_cny'])
            if fatal:raise fatal
            if labels is not None:
                save(result_path,{'task_sha256':task_hash,'parse_status':'ok','labels':labels,'attempt_source':slot})
                return
        save(result_path,{'task_sha256':task_hash,'parse_status':'error','labels':None,'error':last_error})
    try:
        # Submit in bounded batches so a ceiling stop preserves untouched pending work.
        for offset in range(0,len(pending),config['workers']):
            batch=pending[offset:offset+config['workers']]
            with ThreadPoolExecutor(max_workers=config['workers']) as pool:
                futures=[pool.submit(work,t) for t in batch]
                for future in as_completed(futures):
                    try:future.result()
                    except (BudgetExceeded,ProtocolViolation) as exc:
                        halt.set();stops.append(type(exc).__name__+': '+str(exc))
                        if isinstance(exc,ProtocolViolation):save(output/'PROTOCOL_FAILED.json',{'at':now(),'error':str(exc)})
                    completed+=1
            answered=len(list((output/'answers').glob('*.json')))
            status={'status':'stopped' if halt.is_set() else 'running','at':now(),'answered':answered,
                    'pending':len(tasks)-answered,'budget':budget.data,'budget_cap_cny':config['budget_cny'],
                    'elapsed_seconds':round(time.monotonic()-started,1),'stop_reasons':stops,'generation_started':False}
            save(output/'pipeline_status.json',status)
            print(json.dumps({k:status[k] for k in ('status','answered','pending','elapsed_seconds')},ensure_ascii=False),flush=True)
            if halt.is_set():break
        answer_files=list((output/'answers').glob('*.json'))
        n_error=sum(read(p)['parse_status']!='ok' for p in answer_files)
        status.update(status='stopped' if halt.is_set() else 'complete_with_errors' if n_error else 'complete',
                      answered=len(answer_files),pending=len(tasks)-len(answer_files),parsing_errors=n_error)
        save(output/'pipeline_status.json',status)
        if not status['pending']:save(output/'JUDGING_COMPLETE.json',status)
        return status
    finally:client.close();owner.close()
