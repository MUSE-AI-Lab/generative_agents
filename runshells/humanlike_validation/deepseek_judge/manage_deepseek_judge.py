#!/usr/bin/env python3
"""Prepare/run blind DeepSeek batches. Default run is offline, --execute explicit."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from humanlike_validation.deepseek_judge import main
if __name__ == '__main__':
    main()
