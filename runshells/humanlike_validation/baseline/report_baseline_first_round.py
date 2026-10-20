#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from humanlike_validation.baseline_inputs.report import build_reports

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--experiment',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    build_reports(args.experiment,args.output)
