#!/usr/bin/env python3
"""Coordinate the user-authorized frozen pilot; never changes scoring inputs."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from humanlike_validation.auxiliary_v3.study import DEFAULT,read,save,sha,verify
from humanlike_validation.auxiliary_v3.runner import run
from humanlike_validation.auxiliary_v3.analysis import summarize


def now():return datetime.now(timezone.utc).isoformat()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=DEFAULT)
    p.add_argument('--execute',action='store_true')
    p.add_argument('--budget-cny',type=float,default=40)
    p.add_argument('--workers',type=int,default=8)
    args=p.parse_args();out=args.output;manifest=verify(out)
    if not args.execute:
        print(json.dumps(run(out,execute=False),ensure_ascii=False));return
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    authorization=out/'EXECUTION_AUTHORIZATION.json'
    if not authorization.exists():
        save(authorization,{'authorized_at':now(),'scope':'user approved running frozen 1/5-reference PTC/Valence and Common-Case; create a new results directory and analysis report',
            'manifest_sha256':sha(out/'manifest.json'),'expected_requests':manifest['requests'],
            'recommended_budget_cny':read(out/'budget.json')['scenarios']['recommended']['total']['cost_cny'],
            'rounded_total_ceiling_cny':args.budget_cny,'workers':args.workers,
            'old_labels_reused':False,'full_reference_expansion_authorized':False})
    elif read(authorization)['manifest_sha256']!=sha(out/'manifest.json'):
        raise ValueError('authorization is bound to another frozen input package')
    stop=threading.Event();started=now()
    def status(phase='running',error=None):
        counts=Counter();kinds=Counter()
        for path in (out/'answers').glob('*.json'):
            a=read(path);counts[a['status']]+=1
        s={'phase':phase,'started_at':started,'updated_at':now(),'expected_tasks':manifest['requests'],
            'finished_tasks':sum(counts.values()),'answer_status':dict(counts),
            'pending_tasks':manifest['requests']-sum(counts.values()),
            'spending':read(out/'spending.json') if (out/'spending.json').exists() else None}
        if error:s['error']=error
        save(out/'pipeline_status.json',s)
        print(json.dumps(s,ensure_ascii=False),flush=True)
    def monitor():
        while not stop.wait(30):status()
    monitor_thread=threading.Thread(target=monitor,daemon=True)
    status();monitor_thread.start()
    try:
        result=run(out,execute=True,budget_cny=args.budget_cny,workers=args.workers)
        aggregated=summarize(out)
        if aggregated['pending']:raise RuntimeError('runner returned with pending tasks')
        save(out/'JUDGING_COMPLETE.json',{'finished_at':now(),'transport':result,'aggregation':aggregated,
            'manifest_sha256':sha(out/'manifest.json')})
        stop.set();monitor_thread.join();status('completed_with_errors' if aggregated['failed'] else 'completed')
    except BaseException as exc:
        stop.set();monitor_thread.join();status('stopped',type(exc).__name__+': '+str(exc));raise


if __name__=='__main__':main()
