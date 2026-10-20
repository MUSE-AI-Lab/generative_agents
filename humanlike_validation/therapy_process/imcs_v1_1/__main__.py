import argparse
import json
from .study import DEFAULT,prepare,estimate

p=argparse.ArgumentParser(description='Classic IMCS v1.1; frozen speech only')
p.add_argument('command',choices=['prepare','estimate','run','report','offline'])
p.add_argument('--output',default=str(DEFAULT))
p.add_argument('--execute',action='store_true')
p.add_argument('--budget-cny',type=float,default=50)
p.add_argument('--workers',type=int,default=4)
a=p.parse_args()
if a.command=='prepare':result=prepare(a.output)
elif a.command=='estimate':result=estimate(a.output)
elif a.command=='run':
    from .runner import run
    result=run(a.output,a.execute,a.budget_cny,a.workers)
elif a.command=='offline':
    from .offline import check
    result=check(a.output)
else:
    from pathlib import Path
    from .report import build
    from .full_analysis import build as extended
    result=build(a.output,Path(a.output)/'full_report/analysis')
    result['extended']=extended(a.output)
print(json.dumps(result,ensure_ascii=False,indent=2))
