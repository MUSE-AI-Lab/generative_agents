import argparse
import json
from pathlib import Path
from .study import DEFAULT,prepare,verify,estimate


def main():
    p=argparse.ArgumentParser(description='Classic IMCS exploratory evaluator; existing transcripts only')
    p.add_argument('mode',choices=['prepare','verify','budget','mock','run','report'])
    p.add_argument('--output',type=Path,default=DEFAULT);p.add_argument('--execute',action='store_true')
    p.add_argument('--phase',choices=['pilot','full'],default='pilot');p.add_argument('--budget-cny',type=float,default=50)
    p.add_argument('--workers',type=int,default=4);a=p.parse_args()
    if a.mode=='prepare':result=prepare(a.output)
    elif a.mode=='verify':result=verify(a.output)['summary']
    elif a.mode=='budget':result=estimate(a.output)
    elif a.mode=='mock':
        from .offline import mock
        result=mock(a.output)
    elif a.mode=='report':
        from .report import build
        from humanlike_validation.deepseek_judge import read
        recovery=a.output/'recovery01/recovery_manifest.json'
        result=build(a.output,a.output/'full_report/analysis',read(recovery)['overrides']) if recovery.exists() else build(a.output)
    else:
        from .runner import run
        result=run(a.output,a.execute,a.phase,a.budget_cny,a.workers)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
