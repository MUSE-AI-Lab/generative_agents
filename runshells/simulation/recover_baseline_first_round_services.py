#!/usr/bin/env python3
"""Own identical model services for the authorized interrupted R01 and evaluation."""
import argparse
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter.trace import atomic_json
CLIENT='/data/zyli/conda/envs/llm-depression/bin/python'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--experiment',required=True,type=Path)
    args=parser.parse_args();root=args.experiment.resolve()
    conditions=json.loads((root/'frozen/conditions.json').read_text())
    environment=json.loads((root/'frozen/environment_manifest.json').read_text())
    for p,h in {**conditions['hashes'],**environment['model_config_hashes']}.items():
        source=Path(p) if Path(p).is_absolute() else ROOT/p
        if hashlib.sha256(source.read_bytes()).hexdigest()!=h: raise ValueError(f'frozen source changed: {p}')
    manifest=json.loads((root/'experiment_manifest.json').read_text())
    pending=[e['baseline_id'] for e in manifest['runs'].values() if e['status']!='completed']
    if set(pending)!={'patientact','roleplaydoh'}: raise ValueError('only the two original interrupted R01 may resume')
    if (root/'generation_status.json').exists() or (root/'release_services').exists(): raise ValueError('unexpected stage/release marker')
    for port in (18000,18001):
        with socket.socket() as connection:
            connection.settimeout(.5)
            if connection.connect_ex(('127.0.0.1',port))==0: raise ValueError(f'port occupied: {port}')
    gpu=subprocess.check_output(['nvidia-smi','--query-gpu=index,memory.free,utilization.gpu','--format=csv,noheader,nounits'],text=True)
    free={int(row.split(',')[0]):int(row.split(',')[1]) for row in gpu.splitlines()}
    if min(free[1],free[2])<11565 or free[4]<4200: raise ValueError('insufficient GPU headroom for Qwen 1/2, BGE 4')
    logs=root/'service_logs/recovery';logs.mkdir(parents=True,exist_ok=True)
    client_env={**os.environ,'PYTHONPATH':'/tmp/patient_adapter_deps_20261013:/tmp/baseline_client_recovery_extra_20261014','PYTHONDONTWRITEBYTECODE':'1',
        'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','RAYON_NUM_THREADS':'2','TOKIO_WORKER_THREADS':'2'}
    server_env={**os.environ,'PYTHONPATH':'/tmp/baseline_vllm_overlay_20261014','HF_HUB_OFFLINE':'1',
        'TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1','TOKENIZERS_PARALLELISM':'false',
        'OMP_NUM_THREADS':'2','VLLM_USE_V1':'0','VLLM_CACHE_ROOT':str(root/'vllm_cache')}
    processes=[];handles=[];owned=set();status='failed';error=None;clock=time.monotonic()
    follower=monitor=None
    def groups(excluded=None):
        group_ids={p.pid for p in processes if p.pid not in (excluded or set())}
        output=subprocess.check_output(['ps','-eo','pid=,pgid='],text=True)
        return {int(row.split()[0]) for row in output.splitlines() if int(row.split()[1]) in group_ids}
    def launch(command,log,env):
        handle=(logs/log).open('w');handles.append(handle)
        p=subprocess.Popen(command,cwd=ROOT,env=env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True)
        processes.append(p);owned.add(p.pid);return p
    def stop(p):
        try: os.killpg(p.pid,signal.SIGTERM)
        except ProcessLookupError: pass
    def ready(p,port):
        deadline=time.monotonic()+360
        while time.monotonic()<deadline:
            owned.update(groups())
            if p.poll() is not None: raise RuntimeError(f'service {port} exited {p.returncode}')
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/v1/models',timeout=2) as response:
                    if response.status==200:return
            except Exception:pass
            time.sleep(2)
        raise TimeoutError(f'service {port} not ready')
    def interrupted(signum,frame):raise KeyboardInterrupt(f'signal {signum}')
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    try:
        atomic_json(root/'recovery_conditions.json',{'at':datetime.now(timezone.utc).isoformat(),
            'reason':'user-confirmed host reboot','remaining_original_r01':pending,
            'gpu_before':gpu.splitlines(),'gpu_ids':{'qwen':[1,2],'bge':[4]},
            'original_gpu_ids':conditions['gpu_ids'],'hardware_change':'GPU 3 lacks original Qwen headroom after reboot',
            'model_commands_unchanged':True,'generation_source_hashes_unchanged':True,
            'new_repeats':0,'resume':'exact accepted doctor checkpoint plus native response state; no discarded accepted prefix'})
        chat=launch(conditions['chat_command'],'qwen.log',{**server_env,'CUDA_VISIBLE_DEVICES':'1,2'})
        embed=launch(conditions['embedding_command'],'bge.log',{**server_env,'CUDA_VISIBLE_DEVICES':'4'})
        atomic_json(root/'owned_services_recovery.json',{'chat_pid':chat.pid,'embed_pid':embed.pid,'ports':[18000,18001]})
        ready(chat,18000);ready(embed,18001)
        atomic_json(root/'service_recovery_status.json',{'status':'ready','startup_seconds':time.monotonic()-clock})
        print('Identical Qwen TP2 on GPU 1/2, BGE on GPU 4 ready; continuing two original R01.',flush=True)
        monitor=launch([CLIENT,str(ROOT/'runshells/simulation/monitor_baseline_first_round.py'),str(root)],'monitor.log',client_env)
        follower=launch([CLIENT,str(ROOT/'runshells/humanlike_validation/baseline/follow_baseline_first_round.py'),
            '--experiment',str(root),'--reports',str(ROOT/'docs/02_实验分析与评估/类人验证/baseline_first_round_20261014')],'evaluation_pipeline.log',client_env)
        generation=launch([CLIENT,str(ROOT/'runshells/simulation/resume_baseline_first_round.py'),'--experiment',str(root)],'generation.log',client_env)
        while generation.poll() is None:
            owned.update(groups())
            if chat.poll() is not None or embed.poll() is not None: raise RuntimeError('owned model service exited during recovery')
            time.sleep(3)
        atomic_json(root/'generation_status.json',{'returncode':generation.returncode,
            'status':'completed_after_host_reboot' if not generation.returncode else 'recovery_failed',
            'recovery_elapsed_seconds':time.monotonic()-clock,'initial_five_way_phase_interrupted':True})
        stop(embed);print('Generation ended; separate BGE released; four evaluations proceeding.',flush=True)
        if generation.returncode:raise RuntimeError(f'recovery exited {generation.returncode}; inspect per-method recovery logs')
        while not (root/'release_services').exists():
            if chat.poll() is not None:raise RuntimeError('Qwen exited during evaluation')
            owned.update(groups());time.sleep(3)
        # Let the follower observe cleanup before rendering its final reports.
        status='completed'
    except BaseException as exc:
        error=f'{type(exc).__name__}: {exc}';print(error,flush=True)
    finally:
        owned.update(groups())
        # Preserve follower/CPU monitor briefly so they can read cleanup_result.
        keep={p.pid for p in processes if p in (follower,monitor)}
        for p in reversed(processes):
            if p.pid not in keep:stop(p)
        deadline=time.monotonic()+10
        def remaining_gpu_groups():
            return groups(excluded=keep)
        while remaining_gpu_groups() and time.monotonic()<deadline:time.sleep(.5)
        for p in processes:
            if p.pid in keep:continue
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            p.wait(timeout=10)
        active=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader,nounits'],text=True)
        gpu_pids={int(s) for s in active.splitlines() if s.strip().isdigit()}
        atomic_json(root/'cleanup_result.json',{'status':status,'error':error,'owned_pids':sorted(owned),
            'remaining_owned_gpu_pids':sorted(owned&gpu_pids),'remaining_owned_group_pids':sorted(remaining_gpu_groups()),
            'cpu_finalizers_temporarily_retained':sorted(keep),'elapsed_seconds':time.monotonic()-clock,
            'only_owned_groups_terminated':True,'original_services_ended_by_host_reboot':True})
        for p in processes:
            if p.pid not in keep:continue
            try:p.wait(timeout=45)
            except subprocess.TimeoutExpired:stop(p);p.wait(timeout=10)
        result=json.loads((root/'cleanup_result.json').read_text());result['remaining_owned_group_pids']=sorted(groups())
        result['cpu_finalizers_temporarily_retained']=[];atomic_json(root/'cleanup_result.json',result)
        for handle in handles:handle.close()
        print(json.dumps(result),flush=True)
    return int(status!='completed')


if __name__=='__main__':raise SystemExit(main())
