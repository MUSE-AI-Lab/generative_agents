"""Explicit paid-run boundary; persistent raw attempts, budget and exact-payload cache."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
import fcntl
import json
import math
import os
import threading

from humanlike_validation.deepseek_judge import read, save, digest
from humanlike_validation.patienthub_deepseek import Budget, ProtocolViolation, cost_of, response_identity
from .protocol import request_for, validate_raw, SETTINGS
from .sources import DEFAULT, linking_task

LOCK = threading.RLock()


def now():
    return datetime.now(timezone.utc).isoformat()


def pin(output, raw, request):
    identity = response_identity(raw)  # shared no-thinking checks
    if not str(raw['model']).startswith('deepseek-'):
        raise ProtocolViolation('unexpected returned model')
    # Shared helper's legacy max_tokens=4096 is metadata only; pin actual TAPCT parameters.
    identity['max_tokens'] = {'A':SETTINGS['max_tokens_A'], 'B':SETTINGS['max_tokens_B']}
    identity['protocol'] = 'tapct_v1.0.0'
    with LOCK:
        path = output/'judge_identity.json'
        if path.exists() and read(path) != identity:
            raise ProtocolViolation('actual model identity changed')
        if not path.exists(): save(path, identity)
    return digest(identity)


def judge(output, t, client, budget, halt):
    """The ONLY function issuing a request. Client injection is used by offline tests."""
    output = Path(output); req = request_for(t)
    folder = output/'cache'/t['id']; folder.mkdir(parents=True, exist_ok=True)
    paths = sorted(folder.glob('attempt_*.json'))
    checked = None
    for path in paths:
        attempt = read(path)
        if attempt['input_sha256'] != t['input_sha256'] or attempt['request'] != req:
            raise ProtocolViolation('cache identity mismatch')
        if attempt.get('protocol_error'):
            raise ProtocolViolation('previous protocol failure needs audit')
        if attempt.get('response') is not None:
            fingerprint = pin(output, attempt['response'], req)
            if attempt.get('fingerprint',fingerprint) != fingerprint:
                raise ProtocolViolation('cache model mismatch')
            checked = validate_raw(attempt['response'], t)
            if checked['status']=='ok':
                save(folder/'result.json', {'input_sha256':t['input_sha256'], **checked})
                return checked
    for index in range(len(paths)+1, SETTINGS['max_attempts']+1):
        if halt.is_set(): return None
        path = folder/f'attempt_{index:03d}.json'; key = str(path.relative_to(output))
        with LOCK:
            if halt.is_set(): return None
            budget.reserve(key, req)
        event = {'input_sha256':t['input_sha256'], 'request':req, 'started_at':now(),
                 'response':None, 'cost_cny':None}
        cost = None; checked = None
        try:
            save(path,event)  # persisted before network; orphan reservation charged conservatively
            raw = client.chat.completions.create(**req).model_dump(mode='json')
            event['response'] = raw
            save(path,event)  # raw response retained even if parsing or identity checks fail
            cost = cost_of(raw,event['started_at'],read(output/'pricing.json'))
            event['fingerprint'] = pin(output,raw,req)
            checked = validate_raw(raw,t)
        except ProtocolViolation as exc:
            halt.set(); event['protocol_error'] = str(exc)
            raise
        except Exception as exc:
            checked = {'status':'error','error_kind':'transport','error':type(exc).__name__,'events':[]}
        finally:
            event.update(cost_cny=cost, finished_at=now(), validated=checked)
            save(path,event)
            budget.settle(key,cost)
        save(folder/'result.json',{'input_sha256':t['input_sha256'], **checked})
        if checked['status']=='ok': return checked
    checked = checked or {'status':'error','error_kind':'exhausted_or_interrupted','events':[]}
    save(folder/'result.json',{'input_sha256':t['input_sha256'], **checked})
    return checked


def run(output=DEFAULT, execute=False, budget_cny=None, workers=None):
    from .study import verify
    output = Path(output); manifest = verify(output)
    if not execute:
        return {'mode':'dry-run','api_calls':0,'A_requests':120,'B_requests_max':10,'awaiting_user_approval':True}
    cap = SETTINGS['budget_cny'] if budget_cny is None else budget_cny
    workers = SETTINGS['workers'] if workers is None else workers
    if not math.isfinite(cap) or not 0 < cap <= manifest['settings']['budget_cny']:
        raise ValueError('cap must be positive and cannot exceed frozen budget')
    if not isinstance(workers,int) or not 1 <= workers <= SETTINGS['workers']:
        raise ValueError('invalid workers')
    with (output/'.owner.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (output/'PROTOCOL_FAILED.json').exists():
            raise ProtocolViolation('audit previous protocol failure first')
        # Never import SDK or read credentials in prepare/verify/mock/preview/report paths.
        from dotenv import load_dotenv
        load_dotenv(override=False)
        import openai
        key = os.environ.get('DEEPSEEK_API_KEY')
        if not key: raise ValueError('DEEPSEEK_API_KEY missing')
        client = openai.OpenAI(api_key=key,base_url='https://api.deepseek.com',max_retries=0,timeout=300)
        budget = Budget(output/'budget_state.json',cap); halt = threading.Event()
        tasks = read(output/'tasks_A.json'); mapping = read(output/'private/source_map.json')
        def batch(sequence):
            results = {}; failures = []
            def work(t):
                try: return judge(output,t,client,budget,halt)
                except Exception:
                    halt.set(); raise
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures={pool.submit(work,t):t for t in sequence}
                for f in as_completed(futures):
                    t=futures[f]
                    try:
                        result=f.result()
                        if result is not None: results[t['id']]=result
                    except Exception as exc:
                        failures.append(f'{type(exc).__name__}: {exc}')
                        if isinstance(exc,ProtocolViolation):
                            save(output/'PROTOCOL_FAILED.json',{'at':now(),'error':str(exc)})
                    save(output/'progress.json',{'phase':t['phase'],'done':len(results),'total':len(sequence),
                                                 'budget':budget.data,'failures':failures,'at':now()})
            if failures: raise RuntimeError('stopped; inspect progress.json and budget_state.json')
            return results
        a = batch(tasks); save(output/'results_A.json',a)
        b_tasks = [linking_task(r,tasks,mapping,a) for r in sorted({m['run_alias'] for m in mapping.values()})]
        ceilings = read(output/'budget_estimate.json')['B_payload_byte_ceilings']
        for t in b_tasks:
            if len(json.dumps(request_for(t)['messages'],ensure_ascii=False).encode())+1024 > ceilings[t['id']]:
                raise ValueError('actual stage B exceeds frozen envelope; review budget, never truncate')
        actual = {'tasks':b_tasks,'requests':{t['id']:request_for(t) for t in b_tasks},'A_results_sha256':digest(a)}
        dynamic = output/'materialized_B.json'
        if dynamic.exists() and read(dynamic) != actual:
            raise ProtocolViolation('A results changed after B materialization; use a new version')
        save(dynamic,actual)
        skip = {t['id']:{'status':'ok','chains':[],'links':[],'rule_skip':'no_A_events'} for t in b_tasks
                if not any(s['extraction'].get('events') for s in t['payload']['sessions'])}
        b = {**skip, **batch([t for t in b_tasks if t['id'] not in skip])}
        save(output/'results_B.json',b)
        from .metrics import report
        report(output)
        return {'A_ok':sum(r['status']=='ok' for r in a.values()),'B_ok':sum(r['status']=='ok' for r in b.values()),
                'budget':budget.data,'errors_preserved':True}
