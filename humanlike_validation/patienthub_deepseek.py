"""Blind, budget-bounded PatientHub full-session scoring; never generates speech."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import random
import shutil
import threading
import time

from humanlike_validation import patienthub_eval as hub
from humanlike_validation.baseline_inputs.study import load_study
from humanlike_validation.baseline_inputs.patienthub import to_patienthub_samples
from humanlike_validation.patienthub_budget import ROOT, OLD, R02
from modules.model.api_cost import calculate_cost

DEFAULT=ROOT/'humanlike_outputs/patienthub/full/patienthub_0929_r02_deepseek_20261016'
PRIVATE=ROOT/'humanlike_outputs/patienthub/private/patienthub_0929_r02_deepseek_20261016'
SETTINGS={'model':'deepseek-flash','temperature':0,'seed':42,'max_tokens':4096}
LOCK=threading.RLock()


def read(path):return json.loads(Path(path).read_text())
def now():return datetime.now(timezone.utc).isoformat()


def request_for(sample,rubric,category,errors=None):
    request=hub.make_request(sample,rubric,category,SETTINGS)
    request.pop('chat_template_kwargs');request.pop('seed')
    request['extra_body']={'thinking':{'type':'disabled'}}
    # Encode an existing validator constraint, without inferring extra states.
    if category=='consistency' and sum(m['role']=='client' for m in sample['messages'])<2:
        data=json.loads(request['messages'][1]['content'])
        leaf=data['output_schema']['properties']['aspects']['properties']['self_consistency']['properties']
        leaf.update(score={'const':None},observability={'const':'not_observable'},evidence_message_ids={'const':[]})
        data['cross_turn_input_eligibility']={'eligible':False,'reason':'本场少于两条患者消息，无法比较轮间连贯性；self_consistency输出not_observable、score=null、空证据。其他项按原rubric判断。'}
        request['messages'][1]['content']=json.dumps(data,ensure_ascii=False)
    if errors:
        request['messages'][0]['content']+='\n上次输出未通过格式/引文校验。按原始 rubric 和原文重新输出本类全部 aspects；不能编造引文，不可观察用 null。需修复的问题：'+json.dumps(errors,ensure_ascii=False)
    return request


def prepare(output=DEFAULT,private=PRIVATE):
    output,private=Path(output),Path(private)
    if output.exists() or private.exists():raise FileExistsError('never overwrite a prepared evaluation')
    archive=read(OLD/'inputs.json')
    for s in archive:
        if hub.file_hash(s['source']['path'])!=s['source']['sha256']:raise ValueError('historical source changed')
    study=load_study(R02,include_real_quality_issues=True)
    original=archive+to_patienthub_samples(study)
    if len(original)!=240 or len({s['outer_run'] for s in original})!=20:raise ValueError('incorrect evaluation cohort')
    if any(s['profile']!=original[0]['profile'] for s in original):raise ValueError('shared profile differs')
    rubric=hub.load_rubric(hub.RUBRIC)
    if rubric!=read(OLD/'rubric.json'):raise ValueError('rubric differs from frozen v1.2.0')
    runs=sorted({s['outer_run'] for s in original});random.Random(20261016).shuffle(runs)
    aliases={run:f'C{i:02d}' for i,run in enumerate(runs,1)}
    identities={aliases[s['outer_run']]:{'group':s['group'],'run':s['outer_run'],'repeat':s['repeat']} for s in original}
    samples=[];source_map={}
    for s in original:
        alias=aliases[s['outer_run']];sid=f'{alias}_S{s["cbt_session"]:02d}'
        clean={k:s[k] for k in ['repeat','cbt_session','cbt_stage','phase','started_at','profile']}
        clean.update(id=sid,group=alias,outer_run=alias,meeting_id=sid,record_id=sid,
            messages=[{k:m[k] for k in ['message_id','role','content']} for m in s['messages']])
        clean['input_sha256']=hub.digest(clean);samples.append(clean)
        source_map[sid]={'original_id':s['id'],'source':s['source'],'original_input_sha256':s['input_sha256']}
    samples.sort(key=lambda s:s['id'])
    output.mkdir(parents=True);private.mkdir(parents=True)
    hub.save(output/'inputs.json',samples);hub.save(output/'rubric.json',rubric)
    hub.save(private/'identity_map.json',identities);hub.save(private/'source_map.json',source_map)
    hub.save(output/'pricing.json',read(ROOT/'data/deepseek_pricing.v1.json'))
    # Preserve all prior results and source files; scoring never writes these.
    sources=[OLD/'inputs.json',OLD/'rubric.json',R02/'experiment_manifest.json']
    sources += [Path(s['source']['path']) for s in original]
    hub.save(private/'source_hashes.json',{str(p):hub.file_hash(p) for p in sources})
    code=output/'code';code.mkdir()
    for name in ['patienthub_eval.py','patienthub_deepseek.py']:
        shutil.copyfile(Path(__file__).with_name(name),code/name)
    plan={'schema_version':1,'prepared_at':now(),'scope':'0929 G1/G4/G7 x5 + five R02 baselines x1',
        'sessions':240,'outer_runs':20,'patient_turns':sum(m['role']=='client' for s in samples for m in s['messages']),
        'aspects':2160,'normal_category_requests':720,'mode':'full; user explicitly skipped smoke',
        'settings':SETTINGS,'no_think':{'type':'disabled'},'max_attempts_per_category':2,'workers':8,'budget_cny':25,
        'adaptation':['Remove source_role provenance from all public messages; keep exact id/role/content and move sources outside Judge inputs.',
            'Map run/session identifiers to neutral aliases; never transmit them as evidence of condition.',
            'Use official thinking.disabled; omit local chat_template_kwargs and unsupported seed from wire.',
            'Encode existing two-patient-message requirement as input eligibility for self_consistency.'],
        'immutable':{str(p.relative_to(output)):hub.file_hash(p) for p in output.rglob('*') if p.is_file()}}
    hub.save(output/'manifest.json',plan)
    hub.save(output/'pipeline_status.json',{'phase':'prepared','at':now(),'generation_started':False,'judge_calls':0})
    return plan


def verify(output):
    plan=read(output/'manifest.json')
    for name,expected in plan['immutable'].items():
        if hub.file_hash(output/name)!=expected:raise ValueError('frozen input/code changed: '+name)
    for name in ['patienthub_eval.py','patienthub_deepseek.py']:
        if hub.file_hash(Path(__file__).with_name(name))!=hub.file_hash(output/'code'/name):raise ValueError('current scorer differs; restore frozen code before resuming')
    return plan


class BudgetExceeded(RuntimeError):pass
class ProtocolViolation(RuntimeError):pass


class Budget:
    def __init__(self,path,cap=25):
        self.path,self.cap=Path(path),cap
        self.data=read(path) if Path(path).exists() else {'settled_cny':0.0,'known_cost_cny':0.0,'unknown_cost_attempts':0,'inflight':{}}
        # Exclusive owner proves any persisted inflight requests are orphaned.
        if self.data['inflight']:
            self.data['settled_cny']+=sum(self.data['inflight'].values())
            self.data['unknown_cost_attempts']+=len(self.data['inflight']);self.data['inflight']={}
            hub.save(self.path,self.data)
    def reserve(self,key,request):
        # Byte-level upper bound on text tokens plus generous chat overhead.
        tokens=len(json.dumps(request['messages'],ensure_ascii=False).encode())+1024
        amount=(tokens*2+request['max_tokens']*8)/1e6
        with LOCK:
            if self.data['settled_cny']+sum(self.data['inflight'].values())+amount>self.cap:raise BudgetExceeded('budget incl. in-flight maximum reservations would exceed cap')
            if key in self.data['inflight']:raise ValueError('duplicate request reservation')
            self.data['inflight'][key]=amount;hub.save(self.path,self.data)
        return amount
    def settle(self,key,cost):
        with LOCK:
            reserved=self.data['inflight'].pop(key)
            if cost is None:
                self.data['unknown_cost_attempts']+=1;cost=reserved
            else:self.data['known_cost_cny']+=cost
            self.data['settled_cny']+=cost;hub.save(self.path,self.data)
            if cost>reserved+1e-9:raise ProtocolViolation('actual charge estimate exceeded byte/token reservation')


def response_identity(raw):
    actual=raw.get('model');choice=(raw.get('choices') or [{}])[0];message=choice.get('message') or {}
    reasoning=((raw.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens')
    if not actual or (message.get('reasoning_content') or '').strip() or '<think>' in (message.get('content') or '').lower() or (reasoning is not None and reasoning!=0):
        raise ProtocolViolation('missing actual model or unexpected thinking output')
    return {'endpoint':'https://api.deepseek.com','requested_model':SETTINGS['model'],'actual_model':actual,
        'thinking':{'type':'disabled'},'temperature':0,'max_tokens':4096}


def cost_of(raw,started,pricing):
    usage=raw.get('usage') or {}
    if any(usage.get(k) is None for k in ['prompt_cache_hit_tokens','prompt_cache_miss_tokens','completion_tokens']):return None
    cost=calculate_cost(model=raw['model'],request_started_at=started,hit_tokens=usage['prompt_cache_hit_tokens'],
        miss_tokens=usage['prompt_cache_miss_tokens'],completion_tokens=usage['completion_tokens'],pricing=pricing)
    return cost['total_cost_cny'] if cost['known'] else None


def judge_category(output,sample,rubric,category,client,budget,halt):
    ids=[a['id'] for a in rubric['aspects'] if a['category']==category]
    folder=output/'sessions'/sample['id']/category;folder.mkdir(parents=True,exist_ok=True)
    result_path=folder/'result.json'
    final=read(result_path)['aspects'] if result_path.exists() else {}
    # Recover a response saved before a crash, without calling the API again.
    attempts=sorted(folder.glob('attempt_*.json'))
    for p in attempts:
        prior=read(p)
        if prior.get('response') is not None and prior.get('no_think_verified') and not prior.get('protocol_error'):
            identity=response_identity(prior['response'])
            if not (output/'judge_metadata.json').exists() or read(output/'judge_metadata.json')['identity']!=identity or prior['judge_fingerprint']!=hub.digest(identity):
                raise ProtocolViolation('cached response lacks matching actual Judge identity')
            checked=hub.validate_response(prior['response'],sample,ids)
            for aid in ids:
                if final.get(aid,{}).get('status') not in ('ok','na'):
                    final[aid]={**checked[aid],'result_source':str(p.relative_to(output))}
    pending=[a for a in ids if final.get(a,{}).get('status') not in ('ok','na')]
    if not pending:return final
    for number in range(len(attempts)+1,3):
        if halt.is_set():return None
        errors={a:final[a]['error'] for a in pending if a in final and final[a].get('error')}
        request=request_for(sample,rubric,category,errors)
        path=folder/f'attempt_{number:03d}.json';key=str(path.relative_to(output));started=now()
        budget.reserve(key,request)
        event={'category':category,'attempt':number,'request':request,'started_at':started,'status':'requesting',
            'input_sha256':sample['input_sha256'],'response':None,'cost_cny':None,'validated':None}
        hub.save(path,event);raw=None;cost=None;fatal=None
        try:
            response=client.chat.completions.create(**request);raw=response.model_dump(mode='json')
            event['response']=raw;event['usage']=raw.get('usage');cost=cost_of(raw,started,read(output/'pricing.json'))
            identity=response_identity(raw)
            with LOCK:
                meta_path=output/'judge_metadata.json'
                if meta_path.exists() and read(meta_path)['identity']!=identity:raise ProtocolViolation('actual Judge identity changed')
                if not meta_path.exists():hub.save(meta_path,{'identity':identity,'fingerprint':hub.digest(identity)})
            event['judge_fingerprint']=hub.digest(identity);event['no_think_verified']=True
            checked=hub.validate_response(raw,sample,ids)
        except ProtocolViolation as exc:
            event['protocol_error']=str(exc);halt.set();fatal=exc
            checked={a:hub.failed('protocol_error',str(exc)) for a in ids}
        except Exception as exc:
            event['transport_error']=type(exc).__name__
            checked={a:hub.failed('call_error',type(exc).__name__+': request failed') for a in ids}
        finally:
            event.update(response=raw,validated=checked,cost_cny=cost,finished_at=now(),status='finished')
            hub.save(path,event);budget.settle(key,cost)
        if fatal:raise fatal
        for aid in pending:final[aid]={**checked[aid],'result_source':key}
        hub.save(result_path,{'input_sha256':sample['input_sha256'],'aspects':final})
        pending=[a for a in pending if final[a]['status']=='error']
        if not pending:break
    # An interrupted request counts as an attempt and can never silently be NA.
    for aid in pending:
        if aid not in final:final[aid]=hub.failed('interrupted_request','No completed response after the globally bounded attempts')
    hub.save(result_path,{'input_sha256':sample['input_sha256'],'aspects':final})
    return final


def run(output=DEFAULT,execute=False):
    output=Path(output);plan=verify(output)
    if not execute:return {'mode':'preview','scope':plan['scope'],'sessions':plan['sessions'],'api_calls':0}
    import openai
    key=os.environ.get('DEEPSEEK_API_KEY')
    if not key:raise ValueError('DEEPSEEK_API_KEY missing')
    handle=(output/'.owner.lock').open('a');fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    try:
        if (output/'PROTOCOL_FAILED.json').exists():raise ProtocolViolation('prior protocol violation requires explicit audit; cannot auto resume')
        samples=read(output/'inputs.json');rubric=read(output/'rubric.json')
        budget=Budget(output/'budget_state.json',plan['budget_cny']);halt=threading.Event()
        client=openai.OpenAI(api_key=key,base_url='https://api.deepseek.com',timeout=180,max_retries=0)
        jobs=[(s,c) for s in samples for c in hub.CATEGORIES];random.Random(42).shuffle(jobs)
        completed=0;stopped=[]
        def work(job):
            try:return judge_category(output,job[0],rubric,job[1],client,budget,halt)
            except (BudgetExceeded,ProtocolViolation):halt.set();raise
        with ThreadPoolExecutor(max_workers=plan['workers']) as pool:
            futures=[pool.submit(work,j) for j in jobs]
            for future in as_completed(futures):
                try:
                    if future.result() is not None:completed+=1
                except (BudgetExceeded,ProtocolViolation) as exc:stopped.append(type(exc).__name__+': '+str(exc))
                hub.save(output/'pipeline_status.json',{'phase':'judging_full','at':now(),'completed_category_jobs':completed,
                    'total_category_jobs':len(jobs),'budget':budget.data,'generation_started':False,'stop_reasons':stopped})
        if stopped:
            if any(s.startswith('ProtocolViolation') for s in stopped):hub.save(output/'PROTOCOL_FAILED.json',{'at':now(),'errors':stopped})
            hub.save(output/'STOPPED.json',{'at':now(),'errors':stopped,'completed_category_jobs':completed})
            raise RuntimeError('evaluation stopped safely; see STOPPED.json')
        results={}
        for s in samples:
            result={}
            for c in hub.CATEGORIES:result.update(read(output/'sessions'/s['id']/c/'result.json')['aspects'])
            if set(result)!=set(hub.ASPECT_IDS):raise ValueError('missing aspects')
            results[s['id']]=result
            hub.save(output/'sessions'/s['id']/'result.json',{'input_sha256':s['input_sha256'],'aspects':result})
        hub.save(output/'results.json',results)
        counts={k:sum(a['status']==k for r in results.values() for a in r.values()) for k in ['ok','na','error']}
        status={'phase':'judging_complete','at':now(),'status':'complete_with_errors' if counts['error'] else 'complete',
            'sessions':len(results),'aspect_status_counts':counts,'budget':budget.data,'generation_started':False}
        hub.save(output/'JUDGING_COMPLETE.json',status);hub.save(output/'pipeline_status.json',status)
        return status
    finally:handle.close()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('mode',choices=['prepare','run']);p.add_argument('--output',type=Path,default=DEFAULT);p.add_argument('--execute',action='store_true');a=p.parse_args()
    if a.mode=='prepare':result=prepare(a.output)
    else:
        if a.execute:
            from dotenv import load_dotenv
            load_dotenv(ROOT/'.env',override=False)
        result=run(a.output,a.execute)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
