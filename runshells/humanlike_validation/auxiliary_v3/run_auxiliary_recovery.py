#!/usr/bin/env python3
"""Run only the user-authorized recovery queue; base batch is never rewritten."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import threading

ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from humanlike_validation.auxiliary_v3.study import read,save,sha,verify
from humanlike_validation.auxiliary_v3.runner import run
from humanlike_validation.auxiliary_v3_recovery import RECOVERY,DEFAULT


def now():return datetime.now(timezone.utc).isoformat()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,default=RECOVERY)
    p.add_argument('--execute',action='store_true');p.add_argument('--workers',type=int,default=8)
    args=p.parse_args();out=args.output;manifest=verify(out);plan=read(out/'RECOVERY_PLAN.json')
    if not args.execute:print(run(out,execute=False,kinds=['common_case']));return
    if sha(DEFAULT/'manifest.json')!=plan['base_manifest_sha256']:raise ValueError('base frozen manifest changed')
    for tid,expected in read(out/'original_answer_hashes.json').items():
        if sha(DEFAULT/'answers'/f'{tid}.json')!=expected:raise ValueError('original answer changed')
    base_cost=read(DEFAULT/'spending.json')
    if base_cost['unknown_cost_attempts'] or abs(base_cost['used_or_reserved_cny']-plan['base_cost_cny'])>1e-8:
        raise ValueError('base costs changed; refresh shared-budget audit without more API calls')
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    save(out/'RECOVERY_EXECUTION_AUTHORIZATION.json',{'authorized_at':now(),
        'user_request':'排查原因然后续跑','manifest_sha256':sha(out/'manifest.json'),
        'base_cost_cny':plan['base_cost_cny'],'local_cap_cny':plan['repair_local_ceiling_cny'],
        'shared_total_cap_cny':40,'additional_attempts_per_remaining_task_max':2,
        'scope':'only original failed Common-Case tasks not recoverable by deterministic format canonicalization'})
    stop=threading.Event();started=now()
    def status(phase='running',error=None):
        counts=Counter(read(p)['status'] for p in (out/'answers').glob('*.json'))
        spend=read(out/'spending.json') if (out/'spending.json').exists() else None
        s={'phase':phase,'started_at':started,'updated_at':now(),
            'expected_tasks':manifest['requests'],'finished_tasks':sum(counts.values()),
            'pending_tasks':manifest['requests']-sum(counts.values()),'answer_status':dict(counts),
            'offline_format_recovered':plan['offline_format_recovered'],'base_cost_cny':plan['base_cost_cny'],
            'repair_spending':spend,'combined_used_or_reserved_cny':plan['base_cost_cny']+(spend['used_or_reserved_cny'] if spend else 0),
            'shared_total_cap_cny':40}
        if error:s['error']=error
        save(out/'pipeline_status.json',s);print(json.dumps(s,ensure_ascii=False),flush=True)
    def monitor():
        while not stop.wait(30):status()
    t=threading.Thread(target=monitor,daemon=True);status();t.start()
    try:
        result=run(out,kinds=['common_case'],execute=True,budget_cny=plan['repair_local_ceiling_cny'],workers=args.workers)
        counts=Counter(read(p)['status'] for p in (out/'answers').glob('*.json'))
        if sum(counts.values())!=manifest['requests']:raise RuntimeError('recovery runner returned with pending tasks')
        save(out/'JUDGING_COMPLETE.json',{'finished_at':now(),'transport':result,'answer_counts':dict(counts),
            'manifest_sha256':sha(out/'manifest.json'),'offline_format_recovered':plan['offline_format_recovered']})
        stop.set();t.join();status('completed_with_errors' if counts['error'] else 'completed')
    except BaseException as exc:
        stop.set();t.join();status('stopped',type(exc).__name__+': '+str(exc));raise


if __name__=='__main__':main()
