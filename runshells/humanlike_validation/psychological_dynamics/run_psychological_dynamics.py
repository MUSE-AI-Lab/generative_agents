#!/usr/bin/env python3
"""Offline A, blind B preparation/dry-run, explicit paid transport, reporting."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from humanlike_validation.psychological_dynamics.study import DEFAULT, DOCS, TOKENIZER, TOKENIZER_PYTHON


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['prepare','scales','dry-run','run','analyze','report','verify'])
    p.add_argument('--output',type=Path,default=DEFAULT)
    p.add_argument('--docs',type=Path,default=DOCS)
    p.add_argument('--tokenizer',type=Path,default=TOKENIZER)
    p.add_argument('--tokenizer-python',type=Path,default=TOKENIZER_PYTHON)
    p.add_argument('--budget-cny',type=float)
    p.add_argument('--workers',type=int)
    p.add_argument('--execute',action='store_true',help='Paid B inference; requires separate user approval. Never needed for dry-run.')
    a=p.parse_args()
    if a.execute and a.mode!='run':p.error('--execute is only valid with run')
    if a.mode=='prepare':
        from humanlike_validation.psychological_dynamics.study import prepare
        result=prepare(a.output,a.budget_cny if a.budget_cny is not None else 15,a.tokenizer,a.tokenizer_python)
    elif a.mode=='scales':
        from humanlike_validation.psychological_dynamics.scales import analyze
        result=analyze(a.output);result={k:result[k] for k in ('scope','api_calls','outer_runs')}
    elif a.mode in ('run','dry-run'):
        from humanlike_validation.psychological_dynamics.runner import run
        result=run(a.output,a.execute,a.budget_cny,a.workers)
    elif a.mode=='analyze':
        from humanlike_validation.psychological_dynamics.comparison import analyze
        result=analyze(a.output);result={k:result[k] for k in ('scope','annotations','sessions')}
    elif a.mode=='verify':
        from humanlike_validation.psychological_dynamics.study import verify
        result=verify(a.output);result={k:result[k] for k in ('scope','sessions','outer_runs')}
    else:
        from humanlike_validation.psychological_dynamics.report import report
        result=report(a.output,a.docs)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
