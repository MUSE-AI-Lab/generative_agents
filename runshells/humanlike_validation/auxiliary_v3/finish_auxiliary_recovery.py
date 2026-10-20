#!/usr/bin/env python3
"""Publish the recovery overlay after judging; this process never calls an API."""
import argparse
import importlib
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[3];sys.path.insert(0,str(ROOT))
from humanlike_validation.auxiliary_v3.study import read,save
from humanlike_validation.auxiliary_v3_recovery import RECOVERY,RESULTS


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recovery',type=Path,default=RECOVERY);p.add_argument('--output',type=Path,default=RESULTS)
    args=p.parse_args();save(args.output/'EXPERIMENT_STATUS.json',{'phase':'waiting_for_recovery',
        'pipeline_status':str(args.recovery/'pipeline_status.json'),'original_results_retained':True})
    while not (args.recovery/'JUDGING_COMPLETE.json').exists():
        path=args.recovery/'pipeline_status.json'
        if path.exists() and read(path).get('phase')=='stopped':
            save(args.output/'EXPERIMENT_STATUS.json',{'phase':'recovery_stopped','reason':read(path).get('error')})
            raise RuntimeError('Recovery stopped; final report not published')
        time.sleep(15)
    try:
        save(args.output/'EXPERIMENT_STATUS.json',{'phase':'building_recovery_report'})
        module=importlib.import_module('humanlike_validation.auxiliary_recovery_report')
        print(module.publish_recovery(args.recovery,args.output),flush=True)
    except BaseException as exc:
        save(args.output/'EXPERIMENT_STATUS.json',{'phase':'report_failed','error':type(exc).__name__+': '+str(exc),
            'rebuild':'python -m humanlike_validation.auxiliary_recovery_report'})
        raise


if __name__=='__main__':main()
