#!/usr/bin/env python3
"""Independent offline PatientHub-style evaluation of frozen 0929 CBT sessions."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from humanlike_validation.patienthub_eval import main

if __name__ == '__main__':
    raise SystemExit(main())
