#!/usr/bin/env python3
"""Print the approved R02 generation configuration; execute only with --execute."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys
ROOT = Path(__file__).resolve().parents[2]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=ROOT/'experiments/config/humanlike_validation/deepseek_no_think_v1.json')
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args(); config = json.loads(args.config.read_text())['r02']
    command = [sys.executable, str(ROOT/'runshells/simulation/run_patient_baseline_study.py'), '--baseline', 'all', '--mode', 'live']
    for key in ('experiment_id', 'repeat', 'repeats', 'max_meetings', 'parallel', 'seed', 'doctor_config', 'case'):
        command.extend(['--'+key.replace('_','-'), str(config[key])])
    print(shlex.join(command), flush=True)
    if args.execute:
        return subprocess.run(command, cwd=ROOT, check=False).returncode
    print('Configuration preview only; no model services or experiments started.')
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
