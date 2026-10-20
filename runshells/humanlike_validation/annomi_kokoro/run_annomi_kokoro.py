#!/usr/bin/env python3
"""Human-reference structure/process validation: prepare, run, analyze, report."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from humanlike_validation.annomi_kokoro.study import DEFAULT


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode',choices=['prepare','run','analyze','report'])
    p.add_argument('--output',type=Path,default=DEFAULT)
    p.add_argument('--execute',action='store_true')
    a=p.parse_args()
    if a.mode=='prepare':
        from humanlike_validation.annomi_kokoro.study import prepare
        result=prepare(a.output)
    elif a.mode=='run':
        from humanlike_validation.annomi_kokoro.runner import run
        result=run(a.output,a.execute)
    elif a.mode=='analyze':
        from humanlike_validation.annomi_kokoro.analysis import analyze
        result=analyze(a.output)
    else:
        from humanlike_validation.annomi_kokoro.report import report
        result=report(a.output)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
