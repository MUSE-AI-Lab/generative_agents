#!/usr/bin/env python3
"""Continue an existing formal batch, then run its not-yet-started jobs."""
from __future__ import annotations
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter.trace import atomic_json
from runshells.simulation import run_baseline_r02_services as service
from runshells.simulation.resume_baseline_formal import resume_one


def plan(root):
    conditions=service.read(root/'frozen/conditions.json');manifest=service.read(root/'experiment_manifest.json')
    cfg={'experiment_id':manifest['experiment_id'],'repeat':conditions['repeat_id'],'repeats':conditions['repeats'],
         'seed':conditions['base_seed'],'max_meetings':12,'parallel':conditions['parallel_processes'],
         'qwen_replicas':len(conditions['qwen_ports'])}
    jobs=service.generation_jobs(cfg);by_pair={}
    for rid,e in manifest['runs'].items():
        pair=(e['baseline_id'],e['repeat_id'])
        if pair in by_pair:raise ValueError('duplicate baseline/repeat identity')
        by_pair[pair]=(rid,e)
    expected={(j['baseline_id'],j['repeat_id']) for j in jobs}
    if not set(by_pair)<=expected:raise ValueError('manifest contains an unexpected run')
    work=[];preserved=[]
    for j in jobs:
        found=by_pair.get((j['baseline_id'],j['repeat_id']))
        if found:
            rid,e=found
            if e['status']=='completed':preserved.append(rid)
            else:work.append({**j,'kind':'resume','run_id':rid})
        else:work.append({**j,'kind':'fresh'})
    work.sort(key=lambda j:j['kind']!='resume')
    return cfg,jobs,work,preserved


def preserved_prefixes(root):
    result={}
    for rid,e in service.read(root/'experiment_manifest.json')['runs'].items():
        p=root/e['run_dir']/'checkpoints/latest.json'
        if p.exists():
            snap=service.read(p)
            result[rid]={'run_dir':e['run_dir'],'meeting_ordinal':snap['session']['meeting_ordinal'],
                'meeting_id':snap['session']['meeting_id'],'transcript':snap['transcript']}
    return result


def verify_prefixes(root,prefixes):
    for item in prefixes.values():
        folder=root/item['run_dir'];standard=folder/'sessions'/f"meeting_{item['meeting_ordinal']:03d}"/'standardized_transcript.json'
        if standard.exists():
            after=[{'message_id':m['message_id'],'role':m['role'],'text':m['content']} for m in service.read(standard)['messages']]
        else:
            snapshot=service.read(folder/'checkpoints/latest.json')
            if snapshot['session']['meeting_id']!=item['meeting_id']:raise ValueError('missing completed prefix session')
            after=snapshot['transcript']
        before=item['transcript']
        if len(after)<len(before) or any(any(a[k]!=b[k] for k in ('message_id','role','text')) for a,b in zip(after,before)):
            raise ValueError('previous accepted transcript changed')


def verify_transport_probe(root,work,path):
    """Require successful diagnostics of the actual still-failed inputs."""
    from runshells.simulation.baseline_recovery_transport import PATIENTACT_RESPONSE_JSON_POLICY
    failed=[j for j in work if j['baseline_id']=='patientact' and j.get('kind','resume')=='resume']
    if not failed:return None
    if path is None:raise ValueError('PatientAct recovery requires --transport-probe with a passed diagnostic manifest')
    path=path.resolve();report=service.read(path)
    api=service.read(root/'frozen/patientact.json')['llm']['routes']['api']
    expected=set()
    for j in failed:
        receipts=[json.loads(l) for l in (root/'api_cost'/j['run_id']/'patient_calls.jsonl').read_text().splitlines() if l.strip()]
        expected.add(next(c['call_id'] for c in reversed(receipts) if c['purpose']=='patientact.Response'))
    results=report.get('results',[])
    if (report.get('passed') is not True or report.get('policy_id')!=PATIENTACT_RESPONSE_JSON_POLICY
        or report.get('include_in_evaluation') is not False or report.get('accepted_patient_speech') is not False
        or report.get('unchanged_native_api_config')!=api or len(results)!=2*len(expected)
        or {x['source_call_id'] for x in results}!=expected
        or any({x['cycle'] for x in results if x['source_call_id']==c}!={1,2} for c in expected)):
        raise ValueError('transport diagnostic does not cover the current failed inputs and policy')
    return {'manifest':str(path),'sha256':service.sha(path),'policy_id':PATIENTACT_RESPONSE_JSON_POLICY,
            'valid_outputs':len(results),'api_requests_started':report['api_requests_started']}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment',type=Path,default=ROOT/'humanlike_outputs/doctor_adapter/baseline_r02_formal5_20261018')
    p.add_argument('--execute',action='store_true');p.add_argument('--api-wait-seconds',type=int,default=3600)
    p.add_argument('--max-runtime-hours',type=float,default=72)
    p.add_argument('--parallel',type=int,help='Explicit worker concurrency revision; preserve original frozen configs')
    p.add_argument('--transport-probe',type=Path,help='Passed bounded PatientAct generation diagnostic manifest')
    args=p.parse_args();root=args.experiment.resolve();cfg,jobs,work,preserved=plan(root)
    if args.parallel is not None:
        if not 1<=args.parallel<=15:raise ValueError('parallel must be between1 and15')
        cfg['parallel']=args.parallel
    checks=[resume_one(root,j['run_id'],check_only=True) for j in work if j['kind']=='resume']
    if not args.execute:
        print(json.dumps({'mode':'preview','offline_checks':checks,'resume_jobs':sum(j['kind']=='resume' for j in work),
            'fresh_jobs':sum(j['kind']=='fresh' for j in work),'parallel':cfg['parallel'],
            'preserved_completed':preserved,'api_calls':0},ensure_ascii=False));return 0
    if not work:raise ValueError('all jobs already completed')
    probe=verify_transport_probe(root,work,args.transport_probe)
    lock=(root/'.owner.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    cleanup=service.read(root/'cleanup_result.json')
    if not cleanup.get('cleanup_verified'):raise ValueError('previous resource release has not been verified')
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    if not os.getenv('DEEPSEEK_API_KEY'):raise ValueError('missing environment credential')
    ports=service.read(root/'frozen/conditions.json')['qwen_ports'];embed_port=18001
    if any(service.port_open(port) for port in ports+[embed_port]):raise ValueError('owned endpoints occupied; no other process will be stopped')
    attempt='formal_recovery_'+service.now().replace(':','').replace('-','').split('.')[0]
    archive=root/'recovery'/attempt;archive.mkdir(parents=True,exist_ok=False)
    old_status=service.read(root/'generation_status.json')
    for name in ('pipeline_status.json','generation_status.json','generation_progress.json','cleanup_result.json','owned_processes.json',
                 'GENERATION_FAILED_AND_RELEASED.json','RESOURCE_RELEASE_FAILED.json','experiment_manifest.json','batch_result.json'):
        if (root/name).exists():shutil.copy2(root/name,archive/name)
    prefixes=preserved_prefixes(root)
    closed={str(f.relative_to(root)):service.sha(f) for f in root.glob('runs/**/standardized_transcript.json')}
    atomic_json(archive/'accepted_prefixes.json',prefixes)
    atomic_json(archive/'attempt.json',{'attempt':attempt,'at':service.now(),'previous_generation_ended_at':old_status['at'],
        'checks':checks,'work':work,'preserved_completed':preserved,'closed_transcript_sha256':closed,
        'reason':'PatientAct Response returned empty content on all5 original attempts',
        'transport_change':'PatientAct Response JSON prefix v4 via official DeepSeek beta endpoint; original model/thinking, strict native schema and per-call5 attempts unchanged; wire logs retain raw continuation and reconstructed native JSON',
        'transport_probe':probe,
        'accepted_prefix_new_model_calls':0,'parallel':cfg['parallel'],'judge_started':False})
    if probe:shutil.copy2(args.transport_probe,archive/'passed_transport_probe.json')
    scripts=['recover_baseline_formal_services.py','resume_baseline_formal.py','run_patient_baseline_study.py','baseline_recovery_transport.py','resume_baseline_r02.py','probe_patientact_json_envelope.py']
    (archive/'executed_sources').mkdir()
    for name in scripts:shutil.copy2(ROOT/'runshells/simulation'/name,archive/'executed_sources'/name)
    for name in ('GENERATION_FAILED_AND_RELEASED.json','RESOURCE_RELEASE_FAILED.json'):(root/name).unlink(missing_ok=True)
    owner=service.OwnedProcesses(root);started=time.monotonic();status='failed';error=None;verified=False;outcomes=[]
    def state(phase,**extra):
        atomic_json(root/'pipeline_status.json',{'phase':phase,'at':service.now(),'supervisor_pid':os.getpid(),
            'recovery_attempt':attempt,'judge_started':False,'esc_relabel_started':False,**extra})
    def interrupted(signum,frame):raise KeyboardInterrupt(f'signal{signum}')
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    try:
        state('waiting_for_generation_api',gpu_resources_allocated=False)
        service.wait_generation_api(root,args.api_wait_seconds)
        inventory=service.gpu_inventory();qwen,embed=service.select_gpus(inventory,len(ports))
        if len(qwen)!=len(ports):raise ValueError('not enough headroom for the unchanged frozen endpoint pool')
        if any(service.port_open(port) for port in ports+[embed_port]):raise ValueError('endpoint became occupied during wait')
        chats,bge=service.service_commands(ports,embed_port)
        atomic_json(archive/'deployment.json',{'at':service.now(),'qwen_gpus':qwen,'bge_gpu':embed,
            'qwen_ports':ports,'commands':chats,'embedding_command':bge,'original_frozen_configs_unchanged':True,
            'frozen_sha256':{f.name:service.sha(f) for f in (root/'frozen').glob('*.json')}})
        state('deploying',gpu_ids={'qwen':qwen,'bge':[embed]},qwen_ports=ports)
        env={**os.environ,'PYTHONPATH':service.SERVER_OVERLAY,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1',
            'PYTHONDONTWRITEBYTECODE':'1','TOKENIZERS_PARALLELISM':'false','OMP_NUM_THREADS':'2','OPENBLAS_NUM_THREADS':'1',
            'MKL_NUM_THREADS':'2','RAYON_NUM_THREADS':'2','TOKIO_WORKER_THREADS':'2','VLLM_NO_USAGE_STATS':'1',
            'VLLM_USE_V1':'0','VLLM_CACHE_ROOT':str(root/'vllm_cache')}
        services=[]
        for gpu,port,command in zip(qwen,ports,chats):
            services.append((owner.launch(command,f'recovery/{attempt}/service_logs/qwen_{port}.log',
                {**env,'CUDA_VISIBLE_DEVICES':str(gpu)},role='qwen',gpu=gpu,port=port),port))
        services.append((owner.launch(bge,f'recovery/{attempt}/service_logs/bge_18001.log',
            {**env,'CUDA_VISIBLE_DEVICES':str(embed)},role='bge',gpu=embed,port=embed_port),embed_port))
        for process,port in services:service.ready(process,port);owner.collect()
        if (root/'preflight/function_rotation.json').exists():shutil.copy2(root/'preflight/function_rotation.json',archive/'original_function_rotation.json')
        service.function_preflight(root)
        state('generation_running',qwen_ports=ports,gpu_ids={'qwen':qwen,'bge':[embed]})
        active={};pending=list(work)
        while pending or active:
            if time.monotonic()-started>args.max_runtime_hours*3600:raise TimeoutError('formal recovery runtime bound reached')
            if any(process.poll() is not None for process,port in services):raise RuntimeError('owned model service exited')
            while pending and len(active)<cfg['parallel']:
                j=pending.pop(0);key=f"{j['baseline_id']}_r{j['repeat_id']:02d}"
                command=([service.CLIENT,str(ROOT/'runshells/simulation/resume_baseline_formal.py'),
                    '--experiment',str(root),'--run-id',j['run_id'],'--attempt',attempt] if j['kind']=='resume'
                    else service.generation_command(cfg,root/'frozen',j))
                active[key]=(owner.launch(command,f'recovery/{attempt}/logs/{key}.log',service.client_env(),
                    role='generation_recovery' if j['kind']=='resume' else 'generation',baseline=j['baseline_id'],repeat_id=j['repeat_id']),time.monotonic(),j)
            for key,(process,clock,j) in list(active.items()):
                if process.poll() is None:continue
                result={**j,'returncode':process.returncode,'elapsed_seconds':time.monotonic()-clock,
                    'finished_at':service.now(),'recovery_attempt':attempt}
                outcomes.append(result);atomic_json(root/'process_outcomes'/f'{key}.json',result);del active[key]
                # A failed worker is recorded; healthy workers are allowed to finish.
            owner.collect();current=service.read(root/'experiment_manifest.json')
            completed=sum(e['status']=='completed' for e in current['runs'].values())
            per_run={}
            for rid,e in current['runs'].items():
                f=root/e['run_dir']/'baseline_checkpoint.json'
                per_run[rid]={'baseline_id':e['baseline_id'],'repeat_id':e['repeat_id'],'status':e['status'],
                    'completed_meetings':len(service.read(f)['committed_meetings']) if f.exists() else 0}
            atomic_json(root/'generation_progress.json',{'at':service.now(),'active_runs':list(active),'completed':outcomes,
                'pending':pending,'expected_jobs':len(jobs),'completed_runs':completed,'recovery_attempt':attempt,'judge_started':False})
            atomic_json(root/'generation_status.json',{'status':'running','at':service.now(),'completed_runs':completed,
                'expected_runs':len(jobs),'per_run':per_run,'recovery_attempt':attempt,'judge_started':False})
            time.sleep(5)
        service.check_completed_jobs(service.read(root/'experiment_manifest.json'),jobs)
        verify_prefixes(root,prefixes)
        if any(service.sha(root/f)!=h for f,h in closed.items()):raise ValueError('previous completed transcript changed')
        atomic_json(root/'batch_result.json',{'runs':[service.read(root/'process_outcomes'/f"{j['baseline_id']}_r{j['repeat_id']:02d}.json") for j in jobs],'recovery_attempt':attempt})
        status='completed'
    except BaseException as exc:error=f'{type(exc).__name__}: {exc}';print(error,flush=True)
    finally:
        current=service.read(root/'experiment_manifest.json')
        atomic_json(root/'generation_status.json',{'status':status,'at':service.now(),'error':error,
            'completed_runs':sum(e['status']=='completed' for e in current['runs'].values()),'expected_runs':len(jobs),'recovery_attempt':attempt})
        state('releasing_gpu',generation_status=status,error=error)
        try:
            cleanup=owner.release();cleanup['ports_closed']={str(port):not service.port_open(port) for port in ports+[embed_port]}
            verified=not cleanup['remaining_owned_group_pids'] and not cleanup['remaining_owned_gpu_pids'] and all(cleanup['ports_closed'].values())
            cleanup.update(cleanup_verified=verified,at=service.now(),status=status,error=error,recovery_attempt=attempt)
        except BaseException as exc:cleanup={'cleanup_verified':False,'cleanup_error':str(exc),'at':service.now()}
        atomic_json(root/'cleanup_result.json',cleanup)
        marker='GENERATION_COMPLETE_AND_RELEASED.json' if status=='completed' and verified else 'GENERATION_FAILED_AND_RELEASED.json' if verified else 'RESOURCE_RELEASE_FAILED.json'
        atomic_json(root/marker,{'status':status,'cleanup_verified':verified,'error':error,'at':service.now(),
            'recovery_attempt':attempt,'next':'wait for user; no Judge started'})
        state('generation_completed_waiting_user' if status=='completed' and verified else 'failed',error=error,marker=marker)
    return int(status!='completed' or not verified)


if __name__=='__main__':raise SystemExit(main())
