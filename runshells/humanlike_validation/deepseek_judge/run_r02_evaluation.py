#!/usr/bin/env python3
"""Resume frozen R02 judging and same-Judge ESC comparison; no generation/GPU."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from modules.doctor_adapter.trace import atomic_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, default=ROOT/'humanlike_outputs/deepseek_judge/r02_20261015/bundle')
    parser.add_argument('--workers', type=int, default=8)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    if not args.execute:
        print(json.dumps({'bundle': str(bundle), 'workers': args.workers, 'api_calls': 0, 'mode': 'preview'}))
        return 0
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env', override=False)
    folder = bundle.parent
    lock = (folder/'.evaluation_owner.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    child = None
    def state(phase, **extra):
        atomic_json(folder/'pipeline_status.json', {'phase': phase, 'at': datetime.now(timezone.utc).isoformat(),
            'pid': os.getpid(), 'bundle': str(bundle), 'workers': args.workers, 'baseline_generation_started': False, **extra})
    def interrupted(signum, frame):
        if child is not None and child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
        raise KeyboardInterrupt(f'signal{signum}')
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        for phase, command in [
            ('judging_r02_and_frozen_esc', [sys.executable, '-B', str(bundle/'run_judge.py'), 'run', '--bundle', str(bundle), '--execute', '--workers', str(args.workers)]),
            ('finalizing_and_same_judge_comparison', [sys.executable, '-B', str(bundle/'run_judge.py'), 'compare', '--bundle', str(bundle)]),
        ]:
            state(phase)
            child = subprocess.Popen(command, cwd=ROOT, start_new_session=True)
            code = child.wait()
            if code:
                raise RuntimeError(f'{phase} returned{code}; partial outputs are retained for resume')
        progress = json.loads((bundle/'progress.json').read_text())
        if progress['pending_tasks'] or any(progress['incomplete_pipelines'].values()):
            raise ValueError('dependent pipelines remain incomplete')
        atomic_json(folder/'JUDGING_COMPLETE.json', {'status': 'completed', 'at': datetime.now(timezone.utc).isoformat(),
            'processing_errors': progress['processing_errors'], 'next': 'statistical reports and pilot limitations'})
        state('judging_complete_report_pending')
        return 0
    except BaseException as exc:
        atomic_json(folder/'EVALUATION_FAILED.json', {'error': f'{type(exc).__name__}: {exc}', 'at': datetime.now(timezone.utc).isoformat()})
        state('failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        if child is not None and child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


if __name__ == '__main__':
    raise SystemExit(main())
