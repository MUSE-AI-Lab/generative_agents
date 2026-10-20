"""Opt-in, resumable no-think transport with two attempts total per turn/task."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import threading

from . import protocol
from .study import ROOT, read, save, digest, sha, verify, iter_tasks
from modules.model.api_cost import calculate_cost

LOCK = threading.RLock()


class ProtocolViolation(RuntimeError): pass


def now(): return datetime.now(timezone.utc).isoformat()


def request(task, config):
    return {'model':config['model'],'messages':[{'role':'user','content':task['prompt']}],
        'temperature':0,'max_tokens':config['max_tokens'][task['kind']],
        'response_format':{'type':'json_object'},'extra_body':{'thinking':{'type':'disabled'}}}


def cost(raw, started, pricing):
    u = raw.get('usage') or {}
    keys = ['prompt_cache_hit_tokens','prompt_cache_miss_tokens','completion_tokens']
    if any(u.get(k) is None for k in keys): return None
    result = calculate_cost(model=raw['model'],request_started_at=started,
        hit_tokens=u[keys[0]],miss_tokens=u[keys[1]],completion_tokens=u[keys[2]],pricing=pricing)
    return result['total_cost_cny'] if result['known'] else None


def identity(raw, config):
    msg=((raw.get('choices') or [{}])[0]).get('message') or {}
    reasoning=((raw.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens')
    if raw.get('model') != config['model'] or (msg.get('reasoning_content') or '').strip() or '<think>' in (msg.get('content') or '').lower() or reasoning not in (None,0):
        raise ProtocolViolation('unexpected model or reasoning; stop without mixing judges')
    return {'endpoint':config['base_url'],'model':raw['model'],'thinking':{'type':'disabled'},'temperature':0}


def run(output, kinds=None, execute=False, budget_cny=None, workers=8):
    output=Path(output);manifest=verify(output);config=read(output/'config.json')
    kinds=set(kinds or ['ptc','valence','common_case'])
    if not kinds or not kinds <= {'ptc','valence','common_case'}: raise ValueError('unknown tasks')
    if not 1<=workers<=8: raise ValueError('workers must be 1..8')
    budget_path=output/'budget.json'
    if not budget_path.exists(): raise ValueError('prepare offline budget first')
    budget=read(budget_path)
    if budget['manifest_sha256']!=sha(output/'manifest.json'): raise ValueError('budget belongs to different inputs')
    if not execute:
        counts={k:0 for k in kinds}
        for t in iter_tasks(output):
            if t['kind'] in kinds and not (output/'answers'/f"{t['id']}.json").exists(): counts[t['kind']]+=1
        return {'mode':'offline_preview','pending':counts,'api_calls':0}
    if budget_cny is None or budget_cny<=0: raise ValueError('--budget-cny required for execute')
    route=read(ROOT/'data/config.json')['intervention']['forced_llm']
    if not route.get('enabled') or any(route[k].rstrip('/')!=config[k] for k in ['model','base_url','api_key_env']):
        raise ValueError('current DeepSeek route differs; review before executing')
    key=os.environ.get(config['api_key_env'])
    if not key: raise ValueError('missing '+config['api_key_env'])
    # API client exists only beyond the explicit execution boundary.
    import openai
    facts=read(output/'facts.json')['facts'];pricing=read(output/'pricing.json')
    client=openai.OpenAI(api_key=key,base_url=config['base_url'],timeout=config['timeout_seconds'],max_retries=0)
    halt=threading.Event()
    owner=(output/'.owner.lock').open('a');fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
    state_path=output/'spending.json';ledger_path=output/'spending.jsonl'
    spending={'attempts':{}}
    if ledger_path.exists():
        with ledger_path.open() as ledger:
            for line in ledger:
                event=protocol.strict_json(line)
                if event['action']=='reserve':
                    spending['attempts'][event['slot']]={'reserved_cny':event['reserved_cny'],'cost_cny':None}
                else:
                    spending['attempts'][event['slot']]['cost_cny']=event['cost_cny']
    used_cny=sum(v['reserved_cny'] if v.get('cost_cny') is None else v['cost_cny'] for v in spending['attempts'].values())
    unknown=sum(v['cost_cny'] is None for v in spending['attempts'].values())
    def account(event):
        with ledger_path.open('a',encoding='utf-8') as f:
            f.write(__import__('json').dumps(event,ensure_ascii=False)+'\n')
            f.flush();os.fsync(f.fileno())
        save(state_path,{'used_or_reserved_cny':used_cny,'attempts':len(spending['attempts']),
            'unknown_cost_attempts':unknown,'budget_cny':budget_cny,'ledger':'spending.jsonl'})
    def reserve(slot, cap):
        nonlocal used_cny,unknown
        with LOCK:
            # Unknown/interrupted responses retain reservation; never assume free.
            if used_cny+cap>budget_cny:
                halt.set();raise RuntimeError('budget ceiling reached; pending tasks preserved')
            spending['attempts'][slot]={'reserved_cny':cap,'cost_cny':None}
            used_cny+=cap;unknown+=1
            account({'action':'reserve','slot':slot,'reserved_cny':cap,'at':now()})
    def work(task):
        nonlocal used_cny,unknown
        if halt.is_set(): return
        answer_path=output/'answers'/f"{task['id']}.json"
        if answer_path.exists(): return  # includes terminal errors; never rescore bad results
        result=None
        for number in range(1,config['attempts']+1):
            if halt.is_set(): return
            path=output/'transport'/task['id']/f'attempt_{number}.json'
            if not path.exists() and f"{task['id']}:{number}" in spending['attempts']:
                continue  # reservation persisted before a crash; consume unknown attempt
            if path.exists():
                event=read(path)
                if event.get('protocol_error'): raise ProtocolViolation(event['protocol_error'])
                if event.get('validated') is not None:
                    if not event.get('no_think_verified'): raise ProtocolViolation('cached response lacks provenance')
                    protocol.validate(event['validated'],task['kind'],task['current'],facts)
                    result={'status':'ok','response':event['validated'],'attempt':number}; break
                continue  # crash/failed attempt counts toward global two-attempt cap
            req=request(task,config);started=now();slot=f"{task['id']}:{number}"
            # UTF-8 byte allowance is deliberately more conservative than proxy tokens.
            cap=(budget['runtime_input_byte_allowance']+len(task['prompt'].encode('utf-8')))*pricing['models'][config['model']]['peak']['prompt_cache_miss']/1e6
            cap+=config['max_tokens'][task['kind']]*pricing['models'][config['model']]['peak']['completion']/1e6
            reserve(slot,cap)
            event={'task_id':task['id'],'kind':task['kind'],'attempt':number,'started_at':started,
                'request':req,'response':None,'usage':None,'cost_cny':None,'validated':None,
                'reasoning_tokens_observed':None}
            save(path,event)  # record request before calling API
            fatal=None
            try:
                raw=client.chat.completions.create(**req).model_dump(mode='json')
                event['response']=raw;event['usage']=raw.get('usage');event['cost_cny']=cost(raw,started,pricing)
                save(path,event)  # raw response survives validator/process failure
                ident=identity(raw,config)
                with LOCK:
                    mp=output/'judge_metadata.json'
                    if mp.exists() and read(mp)['identity']!=ident: raise ProtocolViolation('Judge identity drift')
                    if not mp.exists(): save(mp,{'identity':ident,'fingerprint':digest(ident)})
                event['no_think_verified']=True;event['judge_fingerprint']=digest(ident)
                event['reasoning_tokens_observed']=((raw.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens')
                choice=raw['choices'][0]
                if choice.get('finish_reason')!='stop': raise ValueError('truncated/abnormal finish reason')
                value=protocol.strict_json(choice['message']['content'])
                protocol.validate(value,task['kind'],task['current'],facts)
                event['validated']=value
                if task['kind']=='common_case': event['evidence_alignment']=protocol.align_evidence(value,task['current'])
                result={'status':'ok','response':value,'attempt':number}
            except ProtocolViolation as exc:
                event['protocol_error']=str(exc);halt.set();fatal=exc
            except Exception as exc:
                # Exception text can contain headers; retain class only for transport errors.
                event['error']=str(exc) if isinstance(exc,ValueError) else type(exc).__name__
            finally:
                event['finished_at']=now();save(path,event)
                with LOCK:
                    spending['attempts'][slot]['cost_cny']=event['cost_cny']
                    if event['cost_cny'] is not None:
                        used_cny+=event['cost_cny']-spending['attempts'][slot]['reserved_cny'];unknown-=1
                    account({'action':'settle','slot':slot,'cost_cny':event['cost_cny'],'at':now()})
            if fatal: raise fatal
            if result: break
        save(answer_path,{'task_id':task['id'],**(result or {'status':'error','response':None,'error':'two-attempt budget exhausted; see transport'})})
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            batch=[]
            for task in iter_tasks(output):
                if task['kind'] not in kinds or (output/'answers'/f"{task['id']}.json").exists(): continue
                batch.append(task)
                if len(batch)==workers:
                    list(pool.map(work,batch));batch=[]
                    if halt.is_set(): break
            if batch and not halt.is_set(): list(pool.map(work,batch))
    finally:
        client.close();owner.close()
    return {'mode':'executed','answers':len(list((output/'answers').glob('*.json'))), 'halted':halt.is_set()}
