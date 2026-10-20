#!/usr/bin/env python3
"""Own the first-round services and five isolated full flows; release on exit.

No repeats are started here. A release marker permits prompt GPU cleanup if
the caller runs evaluation separately after generation.
"""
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

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.case_mapping import load_case

EASY = '/data/zyli/conda/envs/easysteer/bin/python'
CLIENT = '/data/zyli/conda/envs/llm-depression/bin/python'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment-id', default='baseline_first_round_20261014')
    parser.add_argument('--hold-for-evaluation', action='store_true')
    args = parser.parse_args()
    output = ROOT/'humanlike_outputs/doctor_adapter'/args.experiment_id
    frozen = output/'frozen'; frozen.mkdir(parents=True, exist_ok=True)
    logs = output/'service_logs'; logs.mkdir(exist_ok=True)
    children, handles, owned = [], [], set()
    start = time.monotonic()
    status, error = 'failed', None

    def save(name, data): atomic_json(output/name, data)
    def groups():
        ids = {p.pid for p in children}
        lines = subprocess.check_output(['ps','-eo','pid=,pgid='], text=True).splitlines()
        return {int(x.split()[0]) for x in lines if int(x.split()[1]) in ids}
    def launch(command, log, env):
        handle = (logs/log).open('w'); handles.append(handle)
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=handle,
            stderr=subprocess.STDOUT, start_new_session=True)
        children.append(process); owned.add(process.pid)
        return process
    def ready(process, port, seconds=360):
        deadline = time.monotonic()+seconds
        while time.monotonic()<deadline:
            owned.update(groups())
            if process.poll() is not None: raise RuntimeError(f'service {process.pid} exited {process.returncode}')
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/v1/models', timeout=2) as response:
                    if response.status == 200: return
            except Exception: pass
            time.sleep(2)
        raise TimeoutError(f'service {port} readiness timeout')
    def terminate(process):
        try: os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError: pass
    def interrupt(signum, frame): raise KeyboardInterrupt(f'signal {signum}')
    signal.signal(signal.SIGTERM, interrupt); signal.signal(signal.SIGINT, interrupt)
    try:
        load_case()  # Verify each 0929 witness before any model is loaded.
        case_source = ROOT/'experiments/config/patient_adapter/common_case_lrn_0929_v1.json'
        (frozen/'common_case.json').write_bytes(case_source.read_bytes())
        doctor = json.loads((ROOT/'experiments/config/doctor_adapter/progressive_d_0929_observable.json').read_text())
        for kind, port in [('think',18000),('embedding',18001)]:
            doctor['llm'][kind]['base_url'] = f'http://127.0.0.1:{port}/v1'
            doctor['llm'][kind]['load_balancing'] = {'enabled':False, 'ports':[port]}
        atomic_json(frozen/'doctor_config.json', doctor)
        for source in (ROOT/'experiments/config/patient_adapter').glob('*.json'):
            if source.name in {'patient_psi.json','roleplaydoh.json','anna_base.json','patientact.json','mindvoyager.json'}:
                (frozen/source.name).write_bytes(source.read_bytes())
        gpu = subprocess.check_output(['nvidia-smi','--query-gpu=index,memory.free,utilization.gpu',
            '--format=csv,noheader,nounits'], text=True)
        save('preflight/gpu_before.json', {'rows':gpu.splitlines(), 'at':datetime.now(timezone.utc).isoformat()})
        free = {int(row.split(',')[0]):int(row.split(',')[1]) for row in gpu.splitlines()}
        if not all(free[i] > 11565 for i in (2,3)) or free[4] < 4200:
            raise RuntimeError('insufficient headroom for separate Qwen TP2 on 2/3 and BGE on 4')
        for port in (18000,18001):
            with socket.socket() as connection:
                connection.settimeout(.5)
                if connection.connect_ex(('127.0.0.1',port)) == 0:
                    raise RuntimeError(f'owned port {port} is occupied')
        env = {**os.environ, 'PYTHONPATH':'/tmp/baseline_vllm_overlay_20261014',
            'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1',
            'TOKENIZERS_PARALLELISM':'false','OMP_NUM_THREADS':'2', 'VLLM_USE_V1':'0',
            'VLLM_CACHE_ROOT':str(output/'vllm_cache')}
        command = [EASY,'-m','vllm.entrypoints.openai.api_server','--host','127.0.0.1',
            '--model','/data/zyli/MODEL/Qwen3-8B','--served-model-name','qwen3-8b-vllm',
            '--port','18000','--tensor-parallel-size','2','--distributed-executor-backend','mp',
            '--dtype','bfloat16','--gpu-memory-utilization','0.45','--max-model-len','32768',
            '--max-num-seqs','8','--max-num-batched-tokens','1024','--enable-chunked-prefill',
            '--enforce-eager','--disable-custom-all-reduce']
        embed_command = [EASY,'-m','vllm.entrypoints.openai.api_server','--host','127.0.0.1',
            '--model','/data/zyli/MODEL/bge-m3','--served-model-name','bge-m3-vllm',
            '--port','18001','--task','embed','--dtype','float32','--gpu-memory-utilization','0.15',
            '--max-model-len','8192','--enforce-eager']
        fingerprints = {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ('modules/patient_adapter','modules/doctor_adapter') for p in (ROOT/folder).rglob('*.py')}
        fingerprints.update({str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in frozen.glob('*.json')})
        save('frozen/conditions.json', {'created_at':datetime.now(timezone.utc).isoformat(),
            'git_head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'baselines':['patient_psi','roleplaydoh','anna_base','patientact','mindvoyager'],
            'repeats':1,'parallel_processes':5,'seed':42,'max_meetings':12,'max_loops':60,
            'interval_days':3,'doctor_protocol':doctor['adapter_version'],
            'routing':'hybrid_cost_v1','hashes':fingerprints,'chat_command':command,
            'embedding_command':embed_command,'gpu_ids':{'qwen':[2,3],'bge':[4]},
            'configuration_changes':['Doctor endpoint pool restricted to the two owned endpoints; model/prompt/budget unchanged'],
            'historical_reference':'0929 Small Town; not a controlled head-to-head'})
        chat = launch(command,'qwen.log',{**env,'CUDA_VISIBLE_DEVICES':'2,3'})
        embed = launch(embed_command,'bge.log',{**env,'CUDA_VISIBLE_DEVICES':'4'})
        save('owned_services.json',{'chat_pid':chat.pid,'embed_pid':embed.pid,'ports':[18000,18001]})
        ready(chat,18000); ready(embed,18001)
        save('service_status.json',{'status':'ready','startup_seconds':time.monotonic()-start})
        print('Qwen TP2 and separate BGE ready; starting five full baseline flows.',flush=True)
        client_env = {**os.environ,'PYTHONPATH':'/tmp/patient_adapter_deps_20261013',
            'PYTHONDONTWRITEBYTECODE':'1','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1',
            'RAYON_NUM_THREADS':'2','TOKIO_WORKER_THREADS':'2'}
        generation = launch([CLIENT,str(ROOT/'runshells/simulation/run_patient_baseline_study.py'),
            '--baseline','all','--mode','live','--experiment-id',args.experiment_id,
            '--parallel','5','--repeats','1','--max-meetings','12',
            '--case',str(frozen/'common_case.json'),'--doctor-config',str(frozen/'doctor_config.json')],
            'generation.log',client_env)
        while generation.poll() is None:
            owned.update(groups()); time.sleep(3)
        save('generation_status.json',{'returncode':generation.returncode,'elapsed_seconds':time.monotonic()-start})
        # Embeddings are no longer needed after the generation stage.
        owned.update(groups()); terminate(embed)
        if generation.returncode: raise RuntimeError(f'baseline batch exited {generation.returncode}; inspect independent logs')
        if args.hold_for_evaluation:
            print('Generation completed; BGE released; Qwen waiting for evaluation/release marker.',flush=True)
            while not (output/'release_services').exists():
                if chat.poll() is not None: raise RuntimeError('Qwen exited before evaluation release')
                owned.update(groups()); time.sleep(3)
        status = 'completed'
    except BaseException as exc:
        error = f'{type(exc).__name__}: {exc}'; print(error,flush=True)
    finally:
        owned.update(groups())
        for process in reversed(children): terminate(process)
        deadline = time.monotonic()+10
        while groups() and time.monotonic()<deadline: time.sleep(.5)
        for process in reversed(children):
            try: os.killpg(process.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            process.wait(timeout=10)
        for handle in handles: handle.close()
        active = subprocess.check_output(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader,nounits'],text=True)
        gpu_pids = {int(x) for x in active.splitlines() if x.strip().isdigit()}
        cleanup = {'status':status,'error':error,'owned_pids':sorted(owned),
            'remaining_owned_group_pids':sorted(groups()),'remaining_owned_gpu_pids':sorted(owned & gpu_pids),
            'elapsed_seconds':time.monotonic()-start,'only_owned_groups_terminated':True}
        save('cleanup_result.json',cleanup); print(json.dumps(cleanup),flush=True)
    return 0 if status == 'completed' else 1


if __name__ == '__main__': raise SystemExit(main())
