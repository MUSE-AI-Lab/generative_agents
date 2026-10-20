#!/usr/bin/env python3
"""Audit completed PatientHub shards and generate six report figures + report."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from humanlike_validation.patienthub_analysis import main
if __name__ == '__main__':
    raise SystemExit(main())
