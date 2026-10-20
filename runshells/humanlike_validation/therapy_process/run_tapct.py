#!/usr/bin/env python3
"""TAPCT: prepare/verify/mock/preview are offline; run --execute requires user approval."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))


def main():
    from humanlike_validation.therapy_process.theme_tracking import study, runner, metrics
    from humanlike_validation.therapy_process.theme_tracking.sources import DEFAULT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('prepare','verify','mock','run','report'))
    parser.add_argument('--output',type=Path,default=DEFAULT)
    parser.add_argument('--execute',action='store_true',help='paid API; use only after explicit user approval')
    parser.add_argument('--budget-cny',type=float,default=None)
    parser.add_argument('--workers',type=int,default=None)
    args=parser.parse_args()
    if args.execute and args.command!='run':parser.error('--execute is only valid for run')
    if args.command=='prepare':result=study.prepare(args.output)
    elif args.command=='verify':result={'verified':True,'summary':study.verify(args.output)['summary']}
    elif args.command=='mock':result=study.mock(args.output)
    elif args.command=='report':
        study.verify(args.output);result=metrics.report(args.output)
    else:result=runner.run(args.output,args.execute,args.budget_cny,args.workers)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
