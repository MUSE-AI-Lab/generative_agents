#!/usr/bin/env python3
"""Formal 5x5 PatientHub/PTC/direct-Valence preparation, scoring and reports."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from humanlike_validation.formal_baseline.run import main
if __name__=='__main__':main()
