#!/usr/bin/env python3
"""Own up to three Qwen replicas and one BGE for baseline generation only.

Snapshot deployment-specific configs, run isolated baseline/repeat workers, and
release only the processes started here on success/failure/SIGTERM. No evaluator
or Judge command is present. A success marker is written only after GPU cleanup.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter.trace import atomic_json
from modules.doctor_adapter.context import load_config
from modules.patient_adapter.case_mapping import load_case
from modules.patient_adapter.registry import BASELINES, load_patient_config, verify_source_ports

CLIENT = '/data/zyli/conda/envs/llm-depression/bin/python'
SERVER = '/data/zyli/conda/envs/easysteer/bin/python'
CLIENT_OVERLAY = '/tmp/baseline_r02_client_extra_20261015:/tmp/patient_adapter_deps_20261013:/tmp/baseline_client_recovery_extra_20261014'
SERVER_OVERLAY = '/tmp/baseline_vllm_overlay_20261014'


def now(): return datetime.now(timezone.utc).isoformat()
def read(path): return json.loads(Path(path).read_text())
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def generation_jobs(cfg):
    for key in ('repeat', 'repeats', 'max_meetings', 'parallel', 'seed'):
        if type(cfg.get(key)) is not int:
            raise ValueError(f'{key} must be an integer')
    if cfg['repeat'] < 1 or cfg['repeats'] < 1 or not 1 <= cfg['parallel'] <= 15 or cfg['max_meetings'] != 12:
        raise ValueError('positive repeat range, at most15 workers and max_meetings12 required')
    if type(cfg.get('qwen_replicas',2)) is not int or not 1 <= cfg.get('qwen_replicas',2) <= 3:
        raise ValueError('qwen_replicas must be between1 and3')
    if cfg['experiment_id'] == 'baseline_r02_20261015' and (cfg['repeat'], cfg['repeats']) != (2, 1):
        raise ValueError('the archived R02 pilot cannot become a formal repeat batch')
    # One of each method in the first wave; each worker still executes its own
    # native chain serially. No shared patient state or global RNG is introduced.
    return [{'baseline_id': baseline, 'repeat_id': repeat, 'patient_seed': cfg['seed']+repeat-1}
        for repeat in range(cfg['repeat'], cfg['repeat']+cfg['repeats']) for baseline in BASELINES]


def generation_command(cfg, frozen, job):
    return [CLIENT, str(ROOT/'runshells/simulation/run_patient_baseline_study.py'),
        '--baseline', job['baseline_id'], '--mode', 'live', '--experiment-id', cfg['experiment_id'],
        '--repeat', str(job['repeat_id']), '--repeats', '1', '--seed', str(cfg['seed']), '--max-meetings', '12',
        '--case', str(frozen/'common_case.json'), '--doctor-config', str(frozen/'doctor_config.json'),
        '--patient-config', str(frozen/(job['baseline_id']+'.json'))]


def check_completed_jobs(manifest, jobs):
    expected = {(j['baseline_id'],j['repeat_id']) for j in jobs}
    entries = list(manifest['runs'].values())
    actual = {(e['baseline_id'],e['repeat_id']) for e in entries}
    if len(entries) != len(expected) or actual != expected or any(e['status'] != 'completed' for e in entries):
        raise RuntimeError('generation manifest does not contain exactly the expected completed baseline/repeat jobs')


def gpu_inventory():
    raw = subprocess.check_output(['nvidia-smi','--query-gpu=index,name,memory.total,memory.free,utilization.gpu','--format=csv,noheader,nounits'],text=True)
    return [{'index':int(p[0]),'name':p[1], 'total_mb':int(p[2]),'free_mb':int(p[3]),'utilization':int(p[4])}
            for p in ([v.strip() for v in line.split(',')] for line in raw.splitlines())]


def select_gpus(inventory,max_qwen=2):
    available = sorted([g for g in inventory if g['free_mb']>=22500 and g['utilization']<=10],key=lambda g:(-g['free_mb'],g['index']))
    for count in range(min(max_qwen,len(available)),0,-1):
        qwen = available[:count]; ids={g['index'] for g in qwen}
        embed = sorted([g for g in inventory if g['index'] not in ids and g['free_mb']>=6000],key=lambda g:(g['utilization'],-g['free_mb'],g['index']))
        if embed: return [g['index'] for g in qwen],embed[0]['index']
    raise RuntimeError('no safe headroom for at least one Qwen (22500MiB) and a separate BGE (6000MiB); other jobs will not be stopped')


def port_open(port):
    with socket.socket() as conn:
        conn.settimeout(.5)
        return conn.connect_ex(('127.0.0.1',port))==0


def process_table():
    return [tuple(map(int,parts[:3])) for parts in (line.split() for line in subprocess.check_output(['ps','-eo','pid=,ppid=,pgid=,stat='],text=True).splitlines()) if not parts[3].startswith('Z')]


class OwnedProcesses:
    def __init__(self,root):
        self.root=root; self.processes=[]; self.handles=[]; self.owned=set()
    def collect(self):
        table=process_table(); roots={p.pid for p in self.processes}
        changed=True
        while changed:
            previous=len(self.owned)
            self.owned.update(pid for pid,ppid,pgid in table if pid in roots or ppid in self.owned or pgid in roots)
            changed=len(self.owned)!=previous
        return {pid for pid,_,pgid in table if pgid in roots}
    def launch(self,command,log,env,**info):
        path=self.root/log;path.parent.mkdir(parents=True,exist_ok=True)
        handle=path.open('w');self.handles.append(handle)
        p=subprocess.Popen(command,cwd=ROOT,env=env,stdout=handle,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True)
        p.deployment_info=info; self.processes.append(p);self.owned.add(p.pid)
        atomic_json(self.root/'owned_processes.json',{'updated_at':now(),'processes':[{'pid':x.pid,**x.deployment_info} for x in self.processes]})
        return p
    def release(self):
        self.collect()
        for p in reversed(self.processes):
            try:os.killpg(p.pid,signal.SIGTERM)
            except ProcessLookupError:pass
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            for p in self.processes:p.poll()
            if not self.collect():break
            time.sleep(.5)
        for p in reversed(self.processes):
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            try:p.wait(timeout=10)
            except subprocess.TimeoutExpired:pass
        # Workers which create their own session remain attributable by the
        # collected parent tree. Never select victims by GPU ID or model name.
        live={pid for pid,_,_ in process_table()} & self.owned
        for pid in live:
            try:os.kill(pid,signal.SIGKILL)
            except ProcessLookupError:pass
        time.sleep(1)
        for handle in self.handles:handle.close()
        raw=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader,nounits'],text=True)
        gpu_pids={int(line) for line in raw.splitlines() if line.strip().isdigit()}
        groups=self.collect()
        return {'remaining_owned_group_pids':sorted(groups),'remaining_owned_gpu_pids':sorted(self.owned & gpu_pids),
                'owned_pids':sorted(self.owned),'only_owned_processes_terminated':True}


def freeze_configs(root,config,qwen_ports,embed_port):
    frozen=root/'frozen';frozen.mkdir(exist_ok=True)
    doctor=load_config(ROOT/config['doctor_config'])
    doctor['llm']['think']['base_url']=f'http://127.0.0.1:{qwen_ports[0]}/v1'
    doctor['llm']['think']['load_balancing']={'enabled':True,'ports':qwen_ports}
    doctor['llm']['think']['request_timeout_seconds']=600
    doctor['llm']['embedding']['base_url']=f'http://127.0.0.1:{embed_port}/v1'
    doctor['llm']['embedding']['load_balancing']={'enabled':False,'ports':[embed_port]}
    load_config(doctor);atomic_json(frozen/'doctor_config.json',doctor)
    for baseline in BASELINES:
        patient=load_patient_config(baseline)
        local=patient['llm']['routes']['local']
        local['base_url']=doctor['llm']['think']['base_url']
        local['load_balancing']={'enabled':True,'ports':qwen_ports}
        local['timeout_seconds']=600
        if patient.get('embedding'):
            patient['embedding']['base_url']=f'http://127.0.0.1:{embed_port}/v1'
        load_patient_config(baseline,patient);atomic_json(frozen/f'{baseline}.json',patient)
    source=ROOT/config['case'];load_case(source)
    (frozen/'common_case.json').write_bytes(source.read_bytes())
    (frozen/'deepseek_pricing.v1.json').write_bytes((ROOT/'data/deepseek_pricing.v1.json').read_bytes())
    return frozen


def client_env():
    env={**os.environ,'PYTHONPATH':CLIENT_OVERLAY,'PYTHONDONTWRITEBYTECODE':'1','PYTHONUNBUFFERED':'1',
         'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','RAYON_NUM_THREADS':'2','TOKIO_WORKER_THREADS':'2'}
    # Tracking is installed by each isolated worker, never inherited from another
    # town/baseline scope into this independent experiment.
    for key in list(env):
        if key.startswith('GA_API_COST_'):env.pop(key)
    return env


def service_commands(qwen_ports,embed_port):
    common=[SERVER,'-m','vllm.entrypoints.openai.api_server','--host','127.0.0.1']
    qwen=[common+['--model','/data/zyli/MODEL/Qwen3-8B','--served-model-name','qwen3-8b-vllm',
        '--port',str(port),'--tensor-parallel-size','1','--dtype','bfloat16','--gpu-memory-utilization','0.94',
        '--max-model-len','40960','--max-num-seqs','8','--max-num-batched-tokens','1024','--enable-chunked-prefill',
        '--guided-decoding-disable-any-whitespace','--enforce-eager'] for port in qwen_ports]
    embed=common+['--model','/data/zyli/MODEL/bge-m3','--served-model-name','bge-m3-vllm','--port',str(embed_port),
        '--task','embed','--dtype','float32','--gpu-memory-utilization','0.15','--max-model-len','8192','--enforce-eager']
    return qwen,embed


def ready(process,port,timeout=600):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if process.poll() is not None:raise RuntimeError(f'service {port} exited: {process.returncode}; inspect service_logs')
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/v1/models',timeout=2) as response:
                if response.status==200:return
        except Exception:pass
        time.sleep(2)
    raise TimeoutError(f'service {port} did not become ready in {timeout}s')


def function_preflight(root):
    from modules.doctor_adapter.llm_runtime import LLMRuntime
    from modules.patient_adapter.llm_runtime import PatientLLMRuntime
    doctor=LLMRuntime(load_config(root/'frozen/doctor_config.json'))
    doctor.bind_accounting_scope('function_rotation',root/'preflight/rotation')
    patient=PatientLLMRuntime(read(root/'frozen/patientact.json')['llm'],run_id='function_rotation_patient',
        ledger_path=root/'preflight/rotation/patient_calls.jsonl')
    urls=[]
    for _ in range(2):
        doctor.text('这是本地服务预检，只回复ok。',caller='preflight_function_rotation',route='think',retry=1)
        urls.append(doctor.last_call['base_url'])
        patient.text([{'role':'user','content':'这是本地服务预检，只回复ok。'}],purpose='patientact.TopicExtraction')
        urls.append(patient.calls[-1]['base_url'])
    ports=read(root/'frozen/doctor_config.json')['llm']['think']['load_balancing']['ports']
    expected=[f'http://127.0.0.1:{ports[i%len(ports)]}/v1' for i in range(4)]
    if urls!=expected:raise RuntimeError(f'actual function rotation mismatch: {urls}')
    embed=read(root/'frozen/doctor_config.json')['llm']['embedding']
    request=urllib.request.Request(embed['base_url']+'/embeddings',data=json.dumps({'model':embed['model'],'input':['本地服务预检']}).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=90) as response:vector=json.load(response)['data'][0]['embedding']
    if not vector:raise RuntimeError('empty BGE preflight vector')
    atomic_json(root/'preflight/function_rotation.json',{'status':'passed','actual_sequence':urls,'expected':expected,
        'rotation':'per-function-request; Doctor and patient share process-local counter','bge_dimensions':len(vector),'deepseek_calls':0,'at':now()})


def generation_api_probe():
    """Benign fixed text only, never replay a patient trace or evaluate labels."""
    from dotenv import load_dotenv
    import httpx
    load_dotenv(ROOT/'.env',override=False)
    payload={'model':'deepseek-flash','messages':[{'role':'user','content':'服务接入检查：请只输出一个 json 对象，内容为 {"ok":true}。'}],
             'temperature':.5,'thinking':{'type':'enabled'},'reasoning_effort':'high','response_format':{'type':'json_object'},'max_tokens':2048}
    try:
        response=httpx.post('https://api.deepseek.com/chat/completions',headers={'Authorization':'Bearer '+os.environ['DEEPSEEK_API_KEY']},json=payload,timeout=60)
        body=response.json()
        valid=response.status_code==200 and bool(body.get('choices')) and body['choices'][0].get('finish_reason')=='stop'
        result={'status':'ready' if valid else 'unavailable','http_status':response.status_code,'error':body.get('error'),
                'request_model':'deepseek-flash','response_model':body.get('model'),'thinking':{'type':'enabled'},'usage':body.get('usage'),'sensitive_data_sent':False}
    except Exception as exc:result={'status':'unavailable','error_type':type(exc).__name__,'sensitive_data_sent':False}
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return int(result['status']!='ready')


def wait_generation_api(root,seconds):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        started=now()
        try:
            response=subprocess.run([CLIENT,str(Path(__file__).resolve()),'--api-probe'],cwd=ROOT,env=client_env(),capture_output=True,text=True,timeout=min(180,max(1,deadline-time.monotonic())))
            try:result=json.loads(response.stdout.strip().splitlines()[-1])
            except (ValueError,IndexError):result={'status':'unavailable','error_type':'invalid_probe_response'}
        except subprocess.TimeoutExpired:result={'status':'unavailable','error_type':'hard_wall_timeout','usage':None}
        result.update(started_at=started,finished_at=now(),purpose='generation_api_readiness_not_judge',fixed_non_sensitive_prompt=True)
        path=root/'preflight/generation_api_checks.jsonl';path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('a') as handle:handle.write(json.dumps(result,ensure_ascii=False)+'\n')
        atomic_json(root/'api_readiness.json',result)
        if result['status']=='ready':return
        time.sleep(min(30,max(0,deadline-time.monotonic())))
    raise TimeoutError('DeepSeek generation API did not recover before readiness deadline; no model services started')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=ROOT/'experiments/config/humanlike_validation/deepseek_no_think_v1.json')
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--api-probe',action='store_true')
    parser.add_argument('--api-wait-seconds',type=int,default=3600)
    parser.add_argument('--max-runtime-hours',type=float,default=72)
    args=parser.parse_args()
    if args.api_probe:return generation_api_probe()
    settings=read(args.config)
    cfg=settings['generation'] if 'generation' in settings else settings['r02']
    jobs=generation_jobs(cfg)
    if not args.execute:
        print(json.dumps({'mode':'preview','experiment':cfg['experiment_id'],'max_qwen_replicas':cfg.get('qwen_replicas',2),'bge_replicas':1,
            'parallel':cfg['parallel'],'jobs':jobs,'job_count':len(jobs),
            'roleplay_check_backend_policy':load_patient_config('roleplaydoh').get('check_backend_policy'),
            'judge':'wait for user after generation','api_calls':0},ensure_ascii=False));return 0
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    if not os.getenv('DEEPSEEK_API_KEY'):raise ValueError('missing DEEPSEEK_API_KEY environment credential')
    load_case(ROOT/cfg['case']);verify_source_ports()
    inventory=gpu_inventory();qwen_gpus,embed_gpu=select_gpus(inventory,cfg.get('qwen_replicas',2))
    ports=[18000,18002,18004][:len(qwen_gpus)];embed_port=18001
    for port in [*ports,embed_port]:
        if port_open(port):raise RuntimeError(f'port already occupied: {port}; no existing service will be stopped')
    root=ROOT/'humanlike_outputs/doctor_adapter'/cfg['experiment_id']
    root.mkdir(parents=True,exist_ok=True)
    if (root/'owned_processes.json').exists() or (root/'experiment_manifest.json').exists():
        raise ValueError('existing owned batch; do not append/restart completed or interrupted runs implicitly')
    import fcntl
    lock=(root/'.owner.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    owner=OwnedProcesses(root);started=time.monotonic();status='failed';error=None;generation_started=False;outcomes=[];last_sample=0
    def state(phase,**extra):
        atomic_json(root/'pipeline_status.json',{'phase':phase,'at':now(),'supervisor_pid':os.getpid(),'judge_started':False,'esc_relabel_started':False,**extra})
    def interrupted(signum,frame):raise KeyboardInterrupt(f'signal {signum}')
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    try:
        state('waiting_for_generation_api',gpu_resources_allocated=False,readiness_deadline_seconds=args.api_wait_seconds)
        wait_generation_api(root,args.api_wait_seconds)
        inventory=gpu_inventory();qwen_gpus,embed_gpu=select_gpus(inventory,cfg.get('qwen_replicas',2))
        ports=[18000,18002,18004][:len(qwen_gpus)]
        for port in [*ports,embed_port]:
            if port_open(port):raise RuntimeError(f'port became occupied while waiting: {port}')
        frozen=freeze_configs(root,cfg,ports,embed_port)
        qwen_commands,embed_command=service_commands(ports,embed_port)
        sources={str(p.relative_to(ROOT)):sha(p) for folder in ['modules/doctor_adapter','modules/patient_adapter'] for p in (ROOT/folder).rglob('*.py')}
        sources['modules/model/endpoint_pool.py']=sha(ROOT/'modules/model/endpoint_pool.py')
        sources['runshells/simulation/run_baseline_r02_services.py']=sha(Path(__file__))
        model_meta={str(p):sha(p) for model in ['Qwen3-8B','bge-m3'] for p in (Path('/data/zyli/MODEL')/model).glob('*config.json')}
        atomic_json(frozen/'conditions.json',{'at':now(),'baselines':list(BASELINES),'repeat_id':cfg['repeat'],'repeats':cfg['repeats'],
            'base_seed':cfg['seed'],'effective_patient_seed':cfg['seed']+cfg['repeat']-1 if cfg['repeats']==1 else None,'jobs':jobs,
            'max_meetings':12,'parallel_processes':cfg['parallel'],'gpu_before':inventory,'gpu_ids':{'qwen':qwen_gpus,'bge':[embed_gpu]},
            'qwen_ports':ports,'embedding_port':embed_port,'chat_commands':qwen_commands,'embedding_command':embed_command,
            'source_sha256':sources,'config_sha256':{p.name:sha(p) for p in frozen.glob('*.json')},
            'changes':['freeze pool to owned endpoints only','Qwen TP1 replicas instead of R01 TP2; same weights/bfloat16 and generation parameters',
                'local timeout 120s to600s for full RoleplayDoh and five-way queuing; original retry/token limits preserved'],
            'evaluation_policy':'generation only; automatic GPU release, then wait for user before audits/Judge/ESC',
            'server_python':SERVER,'client_python':CLIENT,'client_overlay':CLIENT_OVERLAY,'server_overlay':SERVER_OVERLAY,'model_metadata_sha256':model_meta,
            'dependency_additions':{'overrides':'7.7.0','deprecation':'2.1.0','lance-namespace':'0.0.16','lance-namespace-urllib3-client':'0.0.16'}})
        state('deploying',gpu_ids={'qwen':qwen_gpus,'bge':[embed_gpu]},qwen_ports=ports)
        env={**os.environ,'PYTHONPATH':SERVER_OVERLAY,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1',
             'TOKENIZERS_PARALLELISM':'false','OMP_NUM_THREADS':'2','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'2','RAYON_NUM_THREADS':'2','TOKIO_WORKER_THREADS':'2','VLLM_NO_USAGE_STATS':'1','VLLM_USE_V1':'0','VLLM_CACHE_ROOT':str(root/'vllm_cache')}
        services=[]
        for gpu,port,command in zip(qwen_gpus,ports,qwen_commands):
            services.append((owner.launch(command,f'service_logs/qwen_{port}.log',{**env,'CUDA_VISIBLE_DEVICES':str(gpu)},role='qwen',port=port,gpu=gpu),port))
        services.append((owner.launch(embed_command,'service_logs/bge_18001.log',{**env,'CUDA_VISIBLE_DEVICES':str(embed_gpu)},role='bge',port=embed_port,gpu=embed_gpu),embed_port))
        for process,port in services:ready(process,port);owner.collect()
        state('local_function_preflight')
        function_preflight(root)
        state('generation_running',started_at=now(),qwen_ports=ports,gpu_ids={'qwen':qwen_gpus,'bge':[embed_gpu]})
        generation_started=True
        active={};pending=list(jobs)
        while pending or active:
            if time.monotonic()-started>args.max_runtime_hours*3600:raise TimeoutError('generation owner runtime bound reached')
            for process,port in services:
                if process.poll() is not None:raise RuntimeError(f'owned service {port} exited during generation')
            while pending and len(active)<cfg['parallel']:
                job=pending.pop(0);baseline=job['baseline_id'];repeat=job['repeat_id']
                key=f'{baseline}_r{repeat:02d}'
                command=generation_command(cfg,frozen,job)
                active[key]=(owner.launch(command,f'logs/{key}.log',client_env(),role='generation',baseline=baseline,repeat_id=repeat),time.monotonic(),command,job)
            for key,(process,clock,command,job) in list(active.items()):
                if process.poll() is None:continue
                outcome={**job,'returncode':process.returncode,'elapsed_seconds':time.monotonic()-clock,'finished_at':now(),'command':command}
                outcomes.append(outcome);atomic_json(root/'process_outcomes'/f'{key}.json',outcome);del active[key]
                # Keep the failed run's outcome; unrelated running/pending jobs
                # must continue instead of cancelling the entire repeat batch.
            owner.collect()
            if time.monotonic()-last_sample>=30:
                sample={'at':now(),'phase':'generation','gpus':gpu_inventory(),'qwen_metrics':{}}
                for _,port in services[:-1]:
                    try:
                        with urllib.request.urlopen(f'http://127.0.0.1:{port}/metrics',timeout=2) as response: lines=response.read().decode().splitlines()
                        sample['qwen_metrics'][str(port)]=[line for line in lines if not line.startswith('#') and any(key in line for key in ['num_requests_running','num_requests_waiting','gpu_cache_usage_perc'])]
                    except Exception as exc:sample['qwen_metrics'][str(port)]={'error':type(exc).__name__}
                with (root/'resource_samples.jsonl').open('a') as handle:handle.write(json.dumps(sample)+'\n')
                last_sample=time.monotonic()
            atomic_json(root/'generation_progress.json',{'at':now(),
                'active_baselines':sorted({item[3]['baseline_id'] for item in active.values()}),
                'active_runs':list(active),'completed':outcomes,'pending':pending,'expected_jobs':len(jobs),'judge_started':False})
            time.sleep(5)
        manifest=read(root/'experiment_manifest.json')
        check_completed_jobs(manifest,jobs)
        atomic_json(root/'batch_result.json',{'runs':outcomes})
        status='completed'
    except BaseException as exc:
        error=f'{type(exc).__name__}: {exc}';print(error,flush=True)
    finally:
        if generation_started:
            completed=[x for x in outcomes if x['returncode']==0]
            atomic_json(root/'generation_status.json',{'status':status,'error':error,'at':now(),
                'completed_baselines':len({x['baseline_id'] for x in completed}),'completed_runs':len(completed),
                'expected_runs':len(jobs),'elapsed_seconds':time.monotonic()-started})
        state('releasing_gpu',generation_status=status,error=error)
        try:
            cleanup=owner.release()
            owned_ports=[p.deployment_info['port'] for p in owner.processes if 'port' in p.deployment_info]
            cleanup.update(ports_closed={str(p):not port_open(p) for p in owned_ports})
            verified=not cleanup['remaining_owned_group_pids'] and not cleanup['remaining_owned_gpu_pids'] and all(cleanup['ports_closed'].values())
            cleanup.update(status=status,error=error,cleanup_verified=verified,at=now(),elapsed_seconds=time.monotonic()-started)
        except BaseException as exc:
            cleanup={'status':status,'error':error,'cleanup_verified':False,'cleanup_error':f'{type(exc).__name__}: {exc}','at':now()};verified=False
        atomic_json(root/'cleanup_result.json',cleanup)
        marker='GENERATION_COMPLETE_AND_RELEASED.json' if status=='completed' and verified else 'GENERATION_FAILED_AND_RELEASED.json' if verified else 'RESOURCE_RELEASE_FAILED.json'
        atomic_json(root/marker,{'status':status,'cleanup_verified':verified,'generation_started':generation_started,'error':error,'at':now(),'next':'wait for user; Doctor/fidelity/memory audits, then DeepSeek four evaluators and frozen ESC relabel'})
        state('generation_completed_waiting_user' if status=='completed' and verified else 'failed',marker=marker,error=error)
        print(json.dumps({'marker':marker,'cleanup':cleanup},ensure_ascii=False),flush=True)
    return int(status!='completed' or not verified)


if __name__=='__main__':raise SystemExit(main())
