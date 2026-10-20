#!/usr/bin/env python3
"""Run the same four evaluators with explicit NA handling, then release Qwen."""
import argparse
import importlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter.trace import atomic_json


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--experiment',required=True,type=Path)
    parser.add_argument('--state-only',action='store_true',help='Re-evaluate native explicit focus; preserve the other three completed metrics')
    args=parser.parse_args();root=args.experiment.resolve()
    suffix='state_v3' if args.state_only else 'judge_v2'
    if any(e['status']!='completed' for e in json.loads((root/'experiment_manifest.json').read_text())['runs'].values()):
        raise ValueError('all five original R01 must be complete')
    conditions=json.loads((root/'frozen/conditions.json').read_text())
    client='/data/zyli/conda/envs/llm-depression/bin/python'
    client_env={**os.environ,'PYTHONPATH':'/tmp/patient_adapter_deps_20261013:/tmp/baseline_client_recovery_extra_20261014',
                'PYTHONDONTWRITEBYTECODE':'1','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1'}
    server_env={**os.environ,'PYTHONPATH':'/tmp/baseline_vllm_overlay_20261014','CUDA_VISIBLE_DEVICES':'1,2',
                'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','PYTHONDONTWRITEBYTECODE':'1',
                'TOKENIZERS_PARALLELISM':'false','OMP_NUM_THREADS':'2','VLLM_USE_V1':'0',
                'VLLM_CACHE_ROOT':str(root/'vllm_cache')}
    with socket.socket() as c:
        c.settimeout(.5)
        if c.connect_ex(('127.0.0.1',18000))==0:raise ValueError('Qwen port occupied')
    children=[];handles=[];owned=set();status='interrupted';error=None;clock=time.monotonic()
    def launch(command,path,env):
        path.parent.mkdir(parents=True,exist_ok=True);handle=path.open('w');handles.append(handle)
        p=subprocess.Popen(command,cwd=ROOT,env=env,stdout=handle,stderr=subprocess.STDOUT,start_new_session=True)
        children.append(p);owned.add(p.pid);return p
    def groups():
        ids={p.pid for p in children}
        output=subprocess.check_output(['ps','-eo','pid=,pgid='],text=True)
        return {int(row.split()[0]) for row in output.splitlines() if int(row.split()[1]) in ids}
    def stop(p):
        try:os.killpg(p.pid,signal.SIGTERM)
        except ProcessLookupError:pass
    def interrupted(signum,frame):raise KeyboardInterrupt(f'signal {signum}')
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    try:
        chat=launch(conditions['chat_command'],root/f'service_logs/{suffix}/qwen.log',server_env)
        deadline=time.monotonic()+360
        while True:
            owned.update(groups())
            if chat.poll() is not None:raise RuntimeError('Qwen startup failed')
            try:
                with urllib.request.urlopen('http://127.0.0.1:18000/v1/models',timeout=2) as response:
                    if response.status==200:break
            except Exception:pass
            if time.monotonic()>deadline:raise TimeoutError('Qwen readiness timeout')
            time.sleep(2)
        script=ROOT/'runshells/humanlike_validation/baseline/run_patient_baseline_evaluation.py'
        inputs=root/('evaluation_inputs/baseline_state_v3' if args.state_only else 'evaluation_inputs/baseline_v2')
        output=root/f'evaluation/{suffix}'
        subprocess.run([client,str(script),'prepare','--experiment',str(root),'--output',str(inputs),
            '--include-real-quality-issues'],cwd=ROOT,env=client_env,check=True,stdout=subprocess.DEVNULL)
        atomic_json(root/'pipeline_status.json',{'status':'evaluating_state_v3' if args.state_only else 'evaluating','selected_output':str(output.relative_to(root)),
            'data_generation_completed':True,'new_generation_repeats':0})
        evaluation=launch([client,str(script),'evaluate','--inputs',str(inputs),'--output',str(output),
            '--base-url','http://127.0.0.1:18000/v1','--model','qwen3-8b-vllm','--workers','4',
            '--evaluators',*(['state'] if args.state_only else ['static','ptc','longitudinal','state']),
            '--ptc-reference-rows',str(root/'historical_reference/esc_reference_rows.jsonl')],root/f'{suffix}.log',client_env)
        sample_at=0.
        while evaluation.poll() is None:
            owned.update(groups())
            if chat.poll() is not None:raise RuntimeError('Qwen exited during evaluation')
            if time.monotonic()>=sample_at:
                sample={'at':datetime.now(timezone.utc).isoformat(),'phase':suffix+'_4workers'}
                sample['gpu']=subprocess.check_output(['nvidia-smi','--query-gpu=index,memory.used,memory.free,utilization.gpu','--format=csv,noheader,nounits'],text=True).splitlines()
                try:
                    with urllib.request.urlopen('http://127.0.0.1:18000/metrics',timeout=5) as response:
                        metric_lines=response.read().decode().splitlines()
                    sample['qwen_metrics']=[s for s in metric_lines if not s.startswith('#') and any(k in s for k in ('num_requests_running','num_requests_waiting','num_requests_swapped','gpu_cache_usage_perc'))]
                except Exception as exc:sample['metrics_error']=str(exc)
                with (root/'resource_samples.jsonl').open('a') as handle:handle.write(json.dumps(sample)+'\n')
                sample_at=time.monotonic()+30
            time.sleep(3)
        if evaluation.returncode:raise RuntimeError(f'evaluation exited {evaluation.returncode}')
        final=json.loads((output/'evaluation_manifest.json').read_text())
        status='evaluated' if final['status']=='completed' else 'evaluated_with_quality_issues'
        if args.state_only:
            selection=json.loads((root/'evaluation_selection.json').read_text())
            selection.update(state_override_output='evaluation/state_v3',
                state_override_reason='Exact native psychological focus bypasses only legacy V3 first-sentence background trimming; old scoring labels/prompts/quote verification unchanged')
            atomic_json(root/'evaluation_selection.json',selection)
            if json.loads((root/'evaluation/judge_v2/evaluation_manifest.json').read_text())['status']!='completed':
                status='evaluated_with_quality_issues'
    except BaseException as exc:error=f'{type(exc).__name__}: {exc}'
    finally:
        owned.update(groups())
        for p in reversed(children):stop(p)
        deadline=time.monotonic()+10
        while groups() and time.monotonic()<deadline:time.sleep(.5)
        for p in children:
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            p.wait(timeout=10)
        gpu=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader,nounits'],text=True)
        gpu_ids={int(s) for s in gpu.splitlines() if s.strip().isdigit()}
        previous=json.loads((root/'cleanup_result.json').read_text())
        atomic_json(root/('cleanup_before_state_v3.json' if args.state_only else 'cleanup_after_failed_evaluation_v1.json'),previous)
        cleanup={'status':status,'error':error,'owned_pids':sorted(owned),'remaining_owned_gpu_pids':sorted(owned&gpu_ids),
            'remaining_owned_group_pids':sorted(groups()),'elapsed_seconds':time.monotonic()-clock,'only_owned_groups_terminated':True,
            'previous_generation_services_already_released':True}
        atomic_json(root/'cleanup_result.json',cleanup);atomic_json(root/('cleanup_state_v3.json' if args.state_only else 'cleanup_evaluation_v2.json'),cleanup)
        atomic_json(root/'pipeline_status.json',{'status':status,'error':error,'selected_output':'evaluation/judge_v2',
            'state_override_output':'evaluation/state_v3' if args.state_only and not error else None})
        from humanlike_validation.baseline_inputs import report
        importlib.reload(report).build_reports(root,ROOT/'docs/02_实验分析与评估/类人验证/baseline_first_round_20261014')
        for handle in handles:handle.close()
        print(json.dumps({'status':status,'error':error,'cleanup':cleanup}),flush=True)
    return int(status=='interrupted')


if __name__=='__main__':raise SystemExit(main())
