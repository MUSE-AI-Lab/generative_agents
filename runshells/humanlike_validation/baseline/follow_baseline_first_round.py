#!/usr/bin/env python3
"""Finish the authorized four evaluations after generation, then release Qwen."""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter.trace import atomic_json
from humanlike_validation.baseline_inputs.report import build_reports


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment',required=True,type=Path)
    parser.add_argument('--reports',required=True,type=Path)
    args=parser.parse_args();root=args.experiment.resolve()
    status='waiting_for_generation';error=None
    try:
        while not (root/'generation_status.json').exists():
            if (root/'cleanup_result.json').exists(): raise RuntimeError('generation services failed before batch completion')
            time.sleep(3)
        outcome=json.loads((root/'generation_status.json').read_text())
        if outcome['returncode']!=0: raise RuntimeError('incomplete first-round generation; no fixture or route substitution permitted')
        inputs=root/'evaluation_inputs/baseline_v1';output=root/'evaluation/judge_v1'
        script=ROOT/'runshells/humanlike_validation/baseline/run_patient_baseline_evaluation.py'
        status='preparing'
        atomic_json(root/'pipeline_status.json',{'status':status})
        subprocess.run([sys.executable,str(script),'prepare','--experiment',str(root),'--include-real-quality-issues'],cwd=ROOT,check=True)
        status='evaluating'
        atomic_json(root/'pipeline_status.json',{'status':status,'workers':4})
        with (root/'evaluation.log').open('w') as handle:
            subprocess.run([sys.executable,str(script),'evaluate','--inputs',str(inputs),'--output',str(output),
                '--base-url','http://127.0.0.1:18000/v1','--model','qwen3-8b-vllm','--workers','4',
                '--evaluators','static','ptc','longitudinal','state',
                '--ptc-reference-rows',str(root/'historical_reference/esc_reference_rows.jsonl')],
                cwd=ROOT,check=True,stdout=handle,stderr=subprocess.STDOUT)
        status='evaluated'
    except BaseException as exc:
        error=f'{type(exc).__name__}: {exc}';status='interrupted'
    finally:
        (root/'release_services').touch()
        atomic_json(root/'pipeline_status.json',{'status':status,'error':error})
        deadline=time.monotonic()+30
        while not (root/'cleanup_result.json').exists() and time.monotonic()<deadline:
            time.sleep(.5)
        import importlib
        from humanlike_validation.baseline_inputs import report
        importlib.reload(report).build_reports(root,args.reports)
        print(json.dumps({'status':status,'error':error,'reports':str(args.reports)},ensure_ascii=False),flush=True)
    return 0 if status=='evaluated' else 1


if __name__=='__main__': raise SystemExit(main())
