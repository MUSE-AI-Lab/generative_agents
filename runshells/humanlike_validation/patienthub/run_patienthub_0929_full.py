#!/usr/bin/env python3
"""Run disjoint outer-run shards of ONE frozen Qwen judge on local GPU replicas."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from humanlike_validation.patienthub_eval import save, file_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--gpus', default='0,2,6')
    parser.add_argument('--python', default='/data/zyli/conda/envs/easysteer/bin/python')
    parser.add_argument('--model-path', default='/data/zyli/MODEL/Qwen3-8B')
    parser.add_argument('--recovery-rounds', type=int, default=2)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    # UUIDs make CUDA device selection independent of driver enumeration order.
    query = subprocess.check_output(['nvidia-smi', '--query-gpu=index,uuid,memory.free',
                                     '--format=csv,noheader,nounits'], text=True)
    available = {int(row.split(',')[0]): (row.split(',')[1].strip(), int(row.split(',')[2]))
                 for row in query.strip().splitlines()}
    devices = [int(i) for i in args.gpus.split(',')]
    if len(set(devices)) != len(devices) or any(i not in available for i in devices):
        raise ValueError('invalid GPU list')
    if any(available[i][1] < 19500 for i in devices):
        raise ValueError(f'insufficient free GPU memory: {[(i, available[i][1]) for i in devices]}')
    runner = ROOT / 'runshells/humanlike_validation/patienthub/run_patienthub_0929.py'
    commands = []
    for index, device in enumerate(devices):
        destination = output / 'workers' / f'shard{index:02d}'
        cmd = [args.python, str(runner), '--mode', 'full', '--backend', 'transformers',
               '--model', 'Qwen3-8B', '--model-path', args.model_path, '--device', 'cuda:0',
               '--shard-count', str(len(devices)), '--shard-index', str(index),
               '--output', str(destination)]
        commands.append({'shard_index': index, 'physical_gpu': device,
                         'gpu_uuid': available[device][0], 'command': cmd,
                         'output': str(destination)})
    launch_path = output / 'launch.json'
    identity = {'judge_count': 1, 'replica_count': len(devices), 'workers': commands,
                'launcher_sha256': file_hash(__file__), 'recovery_rounds': args.recovery_rounds}
    if launch_path.exists():
        old = json.loads(launch_path.read_text())
        if old != identity:
            raise ValueError('launcher identity mismatch; use original GPUs/settings or a new output')
    else:
        save(launch_path, identity)
    running, logs = {}, []
    rounds = {index: 0 for index in range(len(devices))}
    def start(index):
        item = commands[index]
        destination = Path(item['output'])
        cmd = item['command'].copy()
        if (destination / 'manifest.json').exists():
            cmd.append('--resume')
        env = os.environ.copy()
        env['CUDA_VISIBLE_DEVICES'] = item['gpu_uuid']
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        log = (output / f'shard{index:02d}.log').open('a', encoding='utf-8')
        logs.append(log)
        running[index] = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        print(f'start shard={index}, GPU={item["physical_gpu"]}, recovery_round={rounds[index]}', flush=True)
    for index in rounds:
        start(index)
    last = 0
    try:
        while running:
            for index, process in list(running.items()):
                code = process.poll()
                if code is None:
                    continue
                print(f'exit shard={index}, code={code}', flush=True)
                del running[index]
                if code == 1 and rounds[index] < args.recovery_rounds:
                    rounds[index] += 1
                    start(index)
            if time.monotonic() - last >= 30:
                statuses = {}
                for index, item in enumerate(commands):
                    folder = Path(item['output'])
                    files = list(folder.glob('sessions/*/result.json'))
                    n_complete, n_errors = 0, 0
                    for path in files:
                        row = json.loads(path.read_text())['aspects']
                        n_complete += len(row) == 9
                        n_errors += sum(v['status'] == 'error' for v in row.values())
                    statuses[index] = {'sessions_started': len(files),
                                       'sessions_with_nine_aspects': n_complete, 'current_errors': n_errors}
                save(output / 'progress.json', {'shards': statuses, 'recovery_rounds': rounds})
                print(json.dumps(statuses), flush=True)
                last = time.monotonic()
            time.sleep(2)
    except KeyboardInterrupt:
        for process in running.values():
            process.send_signal(2)
        raise
    finally:
        for log in logs:
            log.close()
    incomplete = []
    for item in commands:
        manifest = Path(item['output']) / 'manifest.json'
        if not manifest.exists() or json.loads(manifest.read_text())['status'] != 'complete':
            incomplete.append(item['shard_index'])
    save(output / 'execution.json', {'recovery_rounds': rounds, 'incomplete_shards': incomplete,
                                     'replicas_are_not_independent_judges': True})
    return 1 if incomplete else 0


if __name__ == '__main__':
    raise SystemExit(main())
