#!/usr/bin/env python3
"""Own services while continuing unfinished R02 only; never run evaluation."""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from modules.doctor_adapter.trace import atomic_json
from runshells.simulation import run_baseline_r02_services as service
from runshells.simulation.resume_baseline_r02 import checked_inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, default=ROOT / 'humanlike_outputs/doctor_adapter/baseline_r02_20261015')
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--api-wait-seconds', type=int, default=3600)
    parser.add_argument('--max-runtime-hours', type=float, default=72)
    parser.add_argument('--check-backend-policy', type=Path)
    args = parser.parse_args()
    root = args.experiment.resolve()
    check_policy = None
    if args.check_backend_policy:
        from runshells.simulation.roleplay_check_backend import validate_policy
        args.check_backend_policy = args.check_backend_policy.resolve()
        check_policy = validate_policy(service.read(args.check_backend_policy))
    manifest = service.read(root / 'experiment_manifest.json')
    if len(manifest['runs']) != 5 or {e['baseline_id'] for e in manifest['runs'].values()} != set(service.BASELINES):
        raise ValueError('requires exactly the original five R02 runs')
    pending = []
    checks = []
    for baseline in service.BASELINES:
        rid, entry, folder, boundary, snapshot, *_ = checked_inputs(root, baseline)
        complete = entry['status'] == 'completed'
        checks.append({'baseline': baseline, 'run_id': rid, 'committed': len(boundary['committed_meetings']), 'preserve_completed': complete})
        if not complete:
            pending.append(baseline)
    if not args.execute:
        print(json.dumps({'mode': 'preview', 'resume_only': pending, 'runs': checks, 'judge_started': False}, ensure_ascii=False))
        return 0
    lock = (root / '.owner.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    previous_cleanup = service.read(root / 'cleanup_result.json')
    if not previous_cleanup.get('cleanup_verified'):
        raise ValueError('previous owner resources have not been verified released')
    if not pending:
        raise ValueError('all runs already completed; do not relaunch')
    ports = service.read(root / 'frozen/doctor_config.json')['llm']['think']['load_balancing']['ports']
    embed_port = 18001
    if ports != [18000, 18002]:
        raise ValueError('this continuation requires the original two frozen endpoints')
    for port in ports + [embed_port]:
        if service.port_open(port):
            raise ValueError(f'port {port} is occupied; existing services will not be stopped')
    attempt = 'context_recovery_' + service.now().replace(':', '').replace('-', '').split('.')[0]
    archive = root / 'recovery' / attempt
    archive.mkdir(parents=True, exist_ok=False)
    previous_status = service.read(root / 'generation_status.json')
    previous_ended = previous_status['at']
    previous_owner = service.read(root / 'owned_processes.json')
    if previous_status.get('recovery_attempt') and not any(
            p.get('role') == 'generation_recovery' for p in previous_owner['processes']):
        # A deployment-only failed recovery did not restart any session clock.
        previous_ended = service.read(root / 'recovery' / previous_status['recovery_attempt'] / 'attempt.json')['previous_generation_ended_at']
    for name in ('pipeline_status.json', 'generation_status.json', 'generation_progress.json', 'cleanup_result.json',
                 'owned_processes.json', 'GENERATION_FAILED_AND_RELEASED.json', 'RESOURCE_RELEASE_FAILED.json',
                 'experiment_manifest.json', 'batch_result.json'):
        source = root / name
        if source.exists():
            shutil.copy2(source, archive / name)
    # Immutable content hashes make preservation of all prior accepted sessions
    # and the already completed method independently checkable after continuation.
    preserved = {str(p.relative_to(root)): service.sha(p) for p in root.glob('runs/**/standardized_transcript.json')}
    atomic_json(archive / 'attempt.json', {'attempt': attempt, 'started_at': service.now(), 'runs': checks,
        'previous_generation_ended_at': previous_ended, 'resume_only': pending, 'preserved_session_sha256': preserved,
        'reason': 'continue original incomplete R02 after recorded native transport failure',
        'previous_errors': {e['baseline_id']: e.get('error') for e in manifest['runs'].values() if e['status'] != 'completed'},
        'deployment_change': 'Qwen native context40960/memory0.94; disable free JSON whitespace; local JSON streaming and empty API JSON format correction; explicit RoleplayDoh local8192 output budget; same weights/BF16/native prompts/routes/seed/schema/attempts',
        'judge_started': False, 'esc_relabel_started': False})
    if check_policy:
        atomic_json(archive/'check_backend_policy.json',check_policy)
        data=service.read(archive/'attempt.json')
        data.update(check_backend_policy=check_policy, check_backend_changed=True,
            mixed_backend_pilot=True, reason='bounded probe passed; explicitly replace RoleplayDoh check backend only, preserving accepted speech')
        data['deployment_change'] += '; EXCEPTION: RoleplayDoh check now uses recorded DeepSeek no-think API policy'
        atomic_json(archive/'attempt.json',data)
    for name in ('GENERATION_FAILED_AND_RELEASED.json', 'RESOURCE_RELEASE_FAILED.json'):
        (root / name).unlink(missing_ok=True)
    owner = service.OwnedProcesses(root)
    started = time.monotonic()
    status, error, verified = 'failed', None, False
    outcomes = []
    services = []

    def state(phase, **extra):
        atomic_json(root / 'pipeline_status.json', {'phase': phase, 'at': service.now(), 'supervisor_pid': os.getpid(),
            'recovery_attempt': attempt, 'judge_started': False, 'esc_relabel_started': False, **extra})
        if phase == 'generation_running':
            atomic_json(root / 'generation_status.json', {'status': 'running', 'error': None, 'at': service.now(),
                'recovery_attempt': attempt, 'judge_started': False, 'esc_relabel_started': False})
        elif phase in {'recovery_evidence_preflight','waiting_for_generation_api','deploying','local_function_preflight'}:
            atomic_json(root/'generation_status.json',{'status':'preparing','phase':phase,'error':None,
                'at':service.now(),'recovery_attempt':attempt,'judge_started':False,'esc_relabel_started':False})
        print(json.dumps({'phase': phase, 'at': service.now(), 'recovery_attempt': attempt, **extra}), flush=True)

    def interrupted(signum, frame):
        raise KeyboardInterrupt(f'signal {signum}')

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        state('recovery_evidence_preflight', resume_only=pending)
        for baseline in pending:
            result = subprocess.run([service.CLIENT, str(ROOT / 'runshells/simulation/resume_baseline_r02.py'),
                '--experiment', str(root), '--baseline', baseline, '--check-only'], cwd=ROOT, env=service.client_env(),
                capture_output=True, text=True, timeout=180)
            (archive / f'{baseline}_check.log').write_text(result.stdout + result.stderr)
            if result.returncode:
                raise RuntimeError(f'{baseline} offline recovery evidence check failed; inspect {archive}')
        state('waiting_for_generation_api', gpu_resources_allocated=False)
        service.wait_generation_api(root, args.api_wait_seconds)
        inventory = service.gpu_inventory()
        qwen_gpus, embed_gpu = service.select_gpus(inventory)
        if len(qwen_gpus) != len(ports):
            raise RuntimeError('not enough idle GPUs for both original frozen endpoints; no config mutation')
        for port in ports + [embed_port]:
            if service.port_open(port):
                raise RuntimeError(f'port {port} became occupied')
        qwen_commands, embed_command = service.service_commands(ports, embed_port)
        scripts = [Path(__file__), ROOT / 'runshells/simulation/resume_baseline_r02.py',
                   ROOT / 'runshells/simulation/roleplay_check_backend.py',
                   ROOT / 'runshells/simulation/run_baseline_r02_services.py', ROOT / 'runshells/simulation/baseline_recovery_transport.py']
        executed_sources = archive / 'executed_sources'
        executed_sources.mkdir()
        for source in scripts:
            shutil.copy2(source, executed_sources / source.name)
        generation_policy_path = ROOT / 'experiments/config/patient_adapter/roleplaydoh_recovery_budget_v1.json'
        shutil.copy2(generation_policy_path, archive / 'roleplaydoh_recovery_budget_v1.json')
        atomic_json(archive / 'deployment.json', {'at': service.now(), 'gpu_before': inventory,
            'qwen_gpus': qwen_gpus, 'bge_gpu': embed_gpu, 'qwen_commands': qwen_commands, 'embedding_command': embed_command,
            'qwen_native_config': '/data/zyli/MODEL/Qwen3-8B/config.json',
            'original_frozen_conditions_preserved': True, 'original_frozen_config_sha256':
                {p.name: service.sha(p) for p in (root / 'frozen').glob('*.json')},
            'recovery_scripts_sha256': {p.name: service.sha(p) for p in scripts},
            'generation_policy': service.read(generation_policy_path),
            'generation_policy_sha256': service.sha(generation_policy_path)})
        state('deploying', gpu_ids={'qwen': qwen_gpus, 'bge': [embed_gpu]}, qwen_ports=ports)
        env = {**os.environ, 'PYTHONPATH': service.SERVER_OVERLAY, 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
            'PYTHONDONTWRITEBYTECODE': '1', 'TOKENIZERS_PARALLELISM': 'false', 'OMP_NUM_THREADS': '2', 'OPENBLAS_NUM_THREADS': '1',
            'MKL_NUM_THREADS': '2', 'RAYON_NUM_THREADS': '2', 'TOKIO_WORKER_THREADS': '2', 'VLLM_NO_USAGE_STATS': '1',
            'VLLM_USE_V1': '0', 'VLLM_CACHE_ROOT': str(root / 'vllm_cache')}
        for gpu, port, command in zip(qwen_gpus, ports, qwen_commands):
            process = owner.launch(command, f'recovery/{attempt}/service_logs/qwen_{port}.log', {**env, 'CUDA_VISIBLE_DEVICES': str(gpu)},
                                   role='qwen', port=port, gpu=gpu)
            services.append((process, port))
        services.append((owner.launch(embed_command, f'recovery/{attempt}/service_logs/bge_18001.log',
            {**env, 'CUDA_VISIBLE_DEVICES': str(embed_gpu)}, role='bge', port=embed_port, gpu=embed_gpu), embed_port))
        for process, port in services:
            service.ready(process, port)
            owner.collect()
        state('local_function_preflight')
        shutil.copy2(root / 'preflight/function_rotation.json', archive / 'original_function_rotation.json')
        service.function_preflight(root)
        state('generation_running', resume_only=pending, qwen_ports=ports, gpu_ids={'qwen': qwen_gpus, 'bge': [embed_gpu]})
        active = {}
        for baseline in pending:
            command = [service.CLIENT, str(ROOT / 'runshells/simulation/resume_baseline_r02.py'), '--experiment', str(root),
                       '--baseline', baseline, '--attempt', attempt]
            if check_policy and baseline == 'roleplaydoh':
                command += ['--check-backend-policy',str(archive/'check_backend_policy.json')]
            active[baseline] = (owner.launch(command, f'recovery/{attempt}/logs/{baseline}.log', service.client_env(),
                                            role='generation_recovery', baseline=baseline), time.monotonic())
        while active:
            if time.monotonic() - started > args.max_runtime_hours * 3600:
                raise TimeoutError('recovery owner runtime bound reached')
            for process, port in services:
                if process.poll() is not None:
                    raise RuntimeError(f'owned service {port} exited during recovery')
            for baseline, (process, clock) in list(active.items()):
                if process.poll() is None:
                    continue
                outcome = {'baseline_id': baseline, 'repeat_id': 2, 'returncode': process.returncode,
                    'elapsed_seconds': time.monotonic() - clock, 'finished_at': service.now(), 'recovery_attempt': attempt}
                outcomes.append(outcome)
                atomic_json(root / 'process_outcomes' / f'{baseline}_r02.json', outcome)
                del active[baseline]
                # A baseline error is recorded, but other healthy runs finish.
            owner.collect()
            atomic_json(root / 'generation_progress.json', {'at': service.now(), 'active_baselines': list(active),
                'recovery_outcomes': outcomes, 'preserved_completed': [c['baseline'] for c in checks if c['preserve_completed']],
                'pending': [], 'judge_started': False, 'recovery_attempt': attempt})
            progress={}
            current=service.read(root/'experiment_manifest.json')
            for rid,entry in current['runs'].items():
                folder=root/entry['run_dir']
                checkpoint=service.read(folder/'baseline_checkpoint.json')
                snapshot=service.read(folder/'checkpoints/latest.json')
                progress[entry['baseline_id']]={'status':entry['status'],
                    'completed_meetings':len(checkpoint['committed_meetings']),
                    'max_meetings':12,'latest_meeting':snapshot['session']['meeting_ordinal']}
            atomic_json(root/'generation_status.json',{'status':'running','error':None,'at':service.now(),
                'completed_baselines':sum(e['status']=='completed' for e in current['runs'].values()),
                'per_baseline':progress,'recovery_attempt':attempt,'judge_started':False,'esc_relabel_started':False,
                'check_backend_policy_id':check_policy['policy_id'] if check_policy else None})
            time.sleep(5)
        final = service.read(root / 'experiment_manifest.json')
        if any(e['status'] != 'completed' for e in final['runs'].values()) or any(o['returncode'] for o in outcomes):
            raise RuntimeError('some R02 runs remain incomplete; inspect recovery outcomes/logs')
        if any(service.sha(root / name) != value for name, value in preserved.items()):
            raise RuntimeError('a previously completed accepted transcript changed')
        batch = [service.read(root / 'process_outcomes' / f'{b}_r02.json') for b in service.BASELINES]
        atomic_json(root / 'batch_result.json', {'runs': batch, 'recovery_attempt': attempt})
        status = 'completed'
    except BaseException as exc:
        error = f'{type(exc).__name__}: {exc}'
        print(error, flush=True)
    finally:
        final = service.read(root / 'experiment_manifest.json')
        atomic_json(root / 'generation_status.json', {'status': status, 'error': error, 'at': service.now(),
            'completed_baselines': sum(e['status'] == 'completed' for e in final['runs'].values()),
            'recovery_attempt': attempt, 'recovery_elapsed_seconds': time.monotonic() - started})
        state('releasing_gpu', generation_status=status, error=error)
        try:
            cleanup = owner.release()
            cleanup['ports_closed'] = {str(p.deployment_info['port']): not service.port_open(p.deployment_info['port'])
                                      for p in owner.processes if 'port' in p.deployment_info}
            verified = not cleanup['remaining_owned_group_pids'] and not cleanup['remaining_owned_gpu_pids'] and all(cleanup['ports_closed'].values())
            cleanup.update(status=status, error=error, cleanup_verified=verified, at=service.now(), recovery_attempt=attempt)
        except BaseException as exc:
            cleanup = {'status': status, 'error': error, 'cleanup_verified': False,
                       'cleanup_error': f'{type(exc).__name__}: {exc}', 'at': service.now()}
        atomic_json(root / 'cleanup_result.json', cleanup)
        marker = ('GENERATION_COMPLETE_AND_RELEASED.json' if status == 'completed' and verified else
                  'GENERATION_FAILED_AND_RELEASED.json' if verified else 'RESOURCE_RELEASE_FAILED.json')
        atomic_json(root / marker, {'status': status, 'cleanup_verified': verified, 'error': error,
            'recovery_attempt': attempt, 'at': service.now(), 'next': 'wait for user; no Judge or ESC started'})
        state('generation_completed_waiting_user' if status == 'completed' and verified else 'failed', marker=marker, error=error)
        print(json.dumps({'marker': marker, 'cleanup': cleanup}, ensure_ascii=False), flush=True)
    return int(status != 'completed' or not verified)


if __name__ == '__main__':
    raise SystemExit(main())
