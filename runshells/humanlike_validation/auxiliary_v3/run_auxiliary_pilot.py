#!/usr/bin/env python3
"""Independent auxiliary experiments. Prepare/budget/report never call an API."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from humanlike_validation.auxiliary_v3.study import DEFAULT, PARQUET, prepare


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['prepare','budget','run','report'])
    p.add_argument('--output',type=Path,default=DEFAULT)
    p.add_argument('--parquet',type=Path,default=PARQUET)
    p.add_argument('--reference-fraction',type=float,default=.2)
    p.add_argument('--reference-seed',type=int,default=20261017)
    p.add_argument('--kinds',nargs='+',choices=['ptc','valence','common_case'])
    p.add_argument('--execute',action='store_true')
    p.add_argument('--budget-cny',type=float)
    p.add_argument('--workers',type=int,default=8)
    args=p.parse_args()
    if args.action=='prepare': result=prepare(args.output,args.parquet,args.reference_fraction,args.reference_seed)
    elif args.action=='budget':
        from humanlike_validation.auxiliary_v3.budget import estimate
        result=estimate(args.output)
    elif args.action=='run':
        from humanlike_validation.auxiliary_v3.runner import run
        result=run(args.output,args.kinds,args.execute,args.budget_cny,args.workers)
    else:
        from humanlike_validation.auxiliary_v3.analysis import summarize
        result=summarize(args.output)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__': main()
