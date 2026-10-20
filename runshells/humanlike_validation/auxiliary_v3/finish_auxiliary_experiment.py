#!/usr/bin/env python3
"""Wait for the authorized Judge completion marker, then publish without API calls."""
import argparse
from pathlib import Path
import sys
import time
import importlib

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from humanlike_validation.auxiliary_v3.study import DEFAULT,read
from humanlike_validation.auxiliary_experiment_report import publish,REPORT_ROOT

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--bundle',type=Path,default=DEFAULT);p.add_argument('--output',type=Path,default=REPORT_ROOT)
args=p.parse_args()
while not (args.bundle/'JUDGING_COMPLETE.json').exists():
    status=args.bundle/'pipeline_status.json'
    if status.exists() and read(status).get('phase')=='stopped':
        raise RuntimeError('Judge stopped; do not publish partial results as final')
    time.sleep(15)
module=importlib.import_module('humanlike_validation.auxiliary_experiment_report')
module=importlib.reload(module)
print(module.publish(args.bundle,args.output),flush=True)
