"""One-owner formal post-generation evaluation; no GPU or patient generation."""
import argparse
from concurrent.futures import ThreadPoolExecutor,wait
import fcntl
import json
from pathlib import Path
import time

from .prepare import DEFAULT,ROOT,read,save,sha,prepare,estimate


def verify_sources(output):
    for path,expected in read(output/'private/source_hashes.json').items():
        if sha(Path(path))!=expected:raise ValueError('original source changed: '+path)


def run(output=DEFAULT,execute=False):
    from humanlike_validation import patienthub_deepseek as hub
    from humanlike_validation.auxiliary_v3.runner import run as annotate
    output=Path(output);verify_sources(output)
    if not execute:
        return {'api_calls':0,'patienthub':hub.run(output/'patienthub',False),
                'ptc_valence':annotate(output/'ptc_valence',kinds=['ptc','valence'],execute=False)}
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    handle=(output/'.owner.lock').open('a');fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    started=time.monotonic()
    try:
        save(output/'pipeline_status.json',{'phase':'evaluating','generation_started':False,'at':hub.now(),
            'workers':'PatientHub4 + PTC/Valence4 =8; original per-runner bounds retained','total_budget_cap_cny':50})
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures={pool.submit(hub.run,output/'patienthub',True):'patienthub',
                     pool.submit(annotate,output/'ptc_valence',kinds=['ptc','valence'],execute=True,budget_cny=25,workers=4):'ptc_valence'}
            pending=set(futures);results={}
            while pending:
                done,pending=wait(pending,timeout=5)
                for f in done:results[futures[f]]=f.result()
                ph_status=read(output/'patienthub/pipeline_status.json') if (output/'patienthub/pipeline_status.json').exists() else {}
                spending=read(output/'ptc_valence/spending.json') if (output/'ptc_valence/spending.json').exists() else {}
                save(output/'pipeline_status.json',{'phase':'evaluating','at':hub.now(),'elapsed_seconds':time.monotonic()-started,
                    'generation_started':False,'completed_evaluators':list(results),'patienthub':ph_status,
                    'ptc_valence_answers':len(list((output/'ptc_valence/answers').glob('*.json'))),
                    'ptc_valence_tasks':read(output/'ptc_valence/manifest.json')['requests'],'ptc_valence_budget':spending})
        if results['ptc_valence'].get('halted'):raise RuntimeError('PTC/Valence stopped with pending tasks')
        expected=read(output/'ptc_valence/manifest.json')['requests']
        if len(list((output/'ptc_valence/answers').glob('*.json')))!=expected:raise ValueError('annotation tasks incomplete')
        verify_sources(output)
        save(output/'EVALUATION_TASKS_COMPLETE.json',{'at':hub.now(),'results':results,'generation_started':False})
        save(output/'pipeline_status.json',{'phase':'evaluation_tasks_complete','at':hub.now(),'elapsed_seconds':time.monotonic()-started})
        return results
    except BaseException as exc:
        save(output/'pipeline_status.json',{'phase':'failed','at':hub.now(),'error':str(exc),'generation_started':False})
        raise
    finally:handle.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['prepare','budget','run','audit','report'])
    p.add_argument('--output',type=Path,default=DEFAULT);p.add_argument('--execute',action='store_true')
    a=p.parse_args()
    if a.mode=='prepare':result=prepare(a.output)
    elif a.mode=='budget':result=estimate(a.output)
    elif a.mode=='run':result=run(a.output,a.execute)
    elif a.mode=='audit':
        from humanlike_validation.baseline_inputs.pilot_audit import audit_pilot
        result=audit_pilot(Path(read(a.output/'manifest.json')['experiment']),by_run=True)
        save(a.output/'protocol_and_memory_audit.json',result)
    else:
        from .report import build
        result=build(a.output)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
