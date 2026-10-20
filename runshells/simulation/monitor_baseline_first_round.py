#!/usr/bin/env python3
"""Read-only resource sampling, exits when the owned service cleanup is written."""
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

root = Path(sys.argv[1])
while not (root/'cleanup_result.json').exists():
    row = {'at':datetime.now(timezone.utc).isoformat()}
    row['phase']=('evaluation_4workers' if (root/'generation_status.json').exists() else
                  'recovery_generation_2way' if (root/'recovery_conditions.json').exists() else 'initial_generation_5way')
    result = subprocess.run(['nvidia-smi','--query-gpu=index,memory.used,memory.free,utilization.gpu',
        '--format=csv,noheader,nounits'],capture_output=True,text=True)
    row['gpu'] = result.stdout.splitlines()
    try:
        with urllib.request.urlopen('http://127.0.0.1:18000/metrics',timeout=5) as response:
            lines = response.read().decode().splitlines()
        row['qwen_metrics'] = [x for x in lines if not x.startswith('#') and any(
            key in x for key in ('num_requests_running','num_requests_waiting','num_requests_swapped','gpu_cache_usage_perc'))]
    except Exception as exc: row['metrics_error'] = str(exc)
    with (root/'resource_samples.jsonl').open('a') as handle:
        handle.write(json.dumps(row)+'\n')
    time.sleep(30)
