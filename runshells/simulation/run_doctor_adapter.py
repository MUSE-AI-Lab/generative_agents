#!/usr/bin/env python3
"""Thin standalone entry; leaves existing simulation entrypoints unchanged."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from modules.doctor_adapter.driver import main

if __name__ == "__main__":
    raise SystemExit(main())
