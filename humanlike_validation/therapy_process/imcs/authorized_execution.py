"""Explicitly authorized continuation; frozen scorer and pilot No-Go remain intact.

Execution only: no report generation or semantic re-scoring. Completion/stop receipts
are independent of the historical pilot's files.
"""
import argparse
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor, as_completed
import fcntl
import json
import math
import os
from pathlib import Path
import threading

from humanlike_validation.deepseek_judge import read, save, sha
from humanlike_validation.patienthub_deepseek import Budget, BudgetExceeded, LOCK as BUDGET_LOCK
from . import runner
from .study import DEFAULT, ROOT, verify


def authorize_check(output, cap):
    manifest=verify(output)
    auth=read(output/'full_execution/authorization.json')
    if auth.get('explicit_user_requested_full_execution') is not True:
        raise RuntimeError('explicit continuation authorization required')
    if not math.isfinite(cap) or not 0 < cap <= min(auth['budget_cny'],manifest['settings']['budget_cny']):
        raise ValueError('budget exceeds authorized ceiling')
    for name,expected in auth['pinned_files'].items():
        if sha(output/name)!=expected:raise ValueError('authorization input changed: '+name)
    if sha(__file__)!=auth['execution_code_sha256']:raise ValueError('execution wrapper changed')
    review=read(output/'pilot_review.json')
    for name,expected in review['reviewed_hashes'].items():
        if sha(output/name)!=expected:raise ValueError('pilot artifact changed: '+name)
    if not read(output/'offline_tests.json')['passed']:raise ValueError('offline tests not passed')
    planned=next(x for x in read(output/'budget_estimate.json')['scenarios'] if x['scenario']=='retry_25pct')
    if planned['peak_all_miss_cny']>cap:raise BudgetExceeded('planned budget exceeds ceiling')
    return manifest


def inventory(output):
    rows={}
    for phase,ids in [('narrative',[t['id'] for t in read(output/'tasks_narrative.json')]),
                      ('coding',[s['session_id'] for s in read(output/'sessions.json')])]:
        counts={'expected':len(ids),'ok':0,'error':0,'pending':0}
        for ident in ids:
            p=output/'cache'/ident/'result.json'
            state=read(p).get('status') if p.exists() else 'pending'
            counts[state if state in ('ok','error') else 'pending']+=1
        rows[phase]=counts
    return rows


def finish(output, state, reason=None):
    """End marker means this process ended; status distinguishes complete from stopped."""
    folder=output/'full_execution';counts=inventory(output)
    finished={'status':state,'at':runner.now(),'reason':reason,'inventory':counts,
              'spending':read(output/'spending.json') if (output/'spending.json').exists() else None,
              'analysis_started':False,'semantic_validation_passed':False,
              'pilot_review_preserved':read(output/'pilot_review.json')['decision']}
    save(folder/'progress.json',finished)
    save(output/'pipeline_status.json',{'phase':'authorized_full_'+state,**finished})
    save(folder/'EXPERIMENT_FINISHED.json',finished)
    return finished


def execute(output=DEFAULT, cap=50, workers=4):
    output=Path(output);folder=output/'full_execution'
    manifest=authorize_check(output,cap)
    if not 1<=workers<=manifest['settings']['workers']:raise ValueError('invalid workers')
    if (folder/'EXPERIMENT_FINISHED.json').exists():raise FileExistsError('execution already ended; inspect receipt before any new continuation')
    with (output/'.owner.lock').open('a') as owner:
        fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        save(folder/'started.json',{'pid':os.getpid(),'at':runner.now(),'cap_cny':cap,'workers':workers,
             'policy':'explicit user continuation despite historical semantic No-Go; frozen scorer unchanged',
             'manifest_sha256':sha(output/'manifest.json'),'analysis_started':False})
        halt=threading.Event();progress_lock=threading.Lock()
        budget=None
        try:
            from dotenv import load_dotenv
            load_dotenv(ROOT/'.env',override=False)
            import openai
            key=os.environ.get('DEEPSEEK_API_KEY')
            if not key:raise ValueError('DEEPSEEK_API_KEY missing')
            client=openai.OpenAI(api_key=key,base_url='https://api.deepseek.com',max_retries=0,timeout=300)
            budget=Budget(output/'spending.json',cap)

            def progress(phase,ident):
                with progress_lock:
                    with BUDGET_LOCK:snapshot=deepcopy(budget.data)
                    record={'status':'running','phase':phase,'latest':ident,'at':runner.now(),
                            'inventory':inventory(output),'spending':snapshot,'analysis_started':False}
                    save(folder/'progress.json',record)
                    save(output/'pipeline_status.json',{'execution':'authorized_full',**record})

            def one(t):
                if halt.is_set():return None
                try:
                    result=runner.judge(output,t,client,budget,halt)
                    if result and result.get('error_kind')=='truncation':halt.set()
                    progress(t['phase'],t['id'])
                    return result
                except BaseException:
                    halt.set()
                    raise

            nt=read(output/'tasks_narrative.json');narratives={}
            with ThreadPoolExecutor(max_workers=workers) as pool:
                pending={pool.submit(one,t):t for t in nt}
                for future in as_completed(pending):narratives[pending[future]['id']]=future.result()
            if halt.is_set():return finish(output,'stopped','narrative transport/protocol/truncation failure; inspect raw attempts')
            for t in nt:runner.freeze_narrative(output,t,narratives[t['id']])
            tasks=runner.materialize(output)
            if len(tasks)!=360:raise ValueError('expected exactly 360 coding tasks')
            save(folder/'narrative_freeze.json',{'files':{str(p.relative_to(output)):sha(p) for p in (output/'narratives').glob('*.json')},
                                               'count':30,'at':runner.now()})
            estimate=runner.exact_budget(output,tasks)
            save(folder/'actual_prompt_budget.json',estimate)
            if budget.data['settled_cny']+estimate['retry_25pct_peak_all_miss_cny']>cap:
                raise BudgetExceeded('actual full prompts plus 25% retry reserve exceed remaining budget')

            def code_run(alias):
                for t in tasks:
                    if t['id'].split('_')[0]!=alias:continue
                    if halt.is_set():break
                    one(t)

            with ThreadPoolExecutor(max_workers=workers) as pool:
                for future in as_completed([pool.submit(code_run,r) for r in sorted({t['id'].split('_')[0] for t in tasks})]):
                    future.result()
            if halt.is_set():return finish(output,'stopped','coding transport/protocol/truncation failure; inspect raw attempts')
            authorize_check(output,cap)
            counts=inventory(output)
            if counts['coding']['pending'] or counts['narrative']['ok']!=30:
                return finish(output,'stopped','incomplete tasks retained; not filled with zero')
            state='completed_with_errors' if counts['coding']['error'] else 'completed'
            receipt=finish(output,state)
            save(output/'EVALUATION_TASKS_COMPLETE.json',receipt)
            return receipt
        except BaseException as exc:
            halt.set()
            return finish(output,'stopped',type(exc).__name__+': '+str(exc))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=DEFAULT)
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--budget-cny',type=float,default=50)
    parser.add_argument('--workers',type=int,default=4)
    args=parser.parse_args()
    if args.execute:result=execute(args.output,args.budget_cny,args.workers)
    else:
        authorize_check(args.output,args.budget_cny)
        result={'mode':'dry-run','api_calls':0,'inventory':inventory(args.output),'analysis_started':False}
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':main()
