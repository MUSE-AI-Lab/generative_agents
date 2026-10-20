#!/usr/bin/env python3
"""Bounded generation-backend probe; not a Judge or accepted patient speech."""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from modules.doctor_adapter.trace import atomic_json
from modules.doctor_adapter.context import digest
from modules.patient_adapter.llm_runtime import strict_json
from runshells.simulation.baseline_recovery_transport import RecoveryPatientRuntime


class ProbeBudget:
    def __init__(self, output, *, limit=1., max_requests=6):
        self.output, self.limit, self.max_requests = output, limit, max_requests
        self.reserved_or_spent, self.count, self.last_reserve = 0., 0, 0.

    def save(self):
        atomic_json(self.output/'budget.json', {'limit_cny': self.limit, 'request_limit': self.max_requests,
            'requests_started': self.count, 'conservative_spent_or_reserved_cny': self.reserved_or_spent,
            'unknown_usage_keeps_full_reservation': True, 'pricing': 'peak all-cache-miss, CNY2/input-M,CNY8/output-M'})

    def before(self, wire):
        # UTF-8 byte count is a deliberately generous text token proxy, plus
        # 4096 overhead tokens; each output is bounded by max_tokens=8192.
        upper_input = len(json.dumps(wire['messages'], ensure_ascii=False).encode('utf-8')) + 4096
        reserve = (upper_input*2 + wire['max_tokens']*8)/1e6
        if self.count >= self.max_requests or self.reserved_or_spent + reserve > self.limit:
            raise RuntimeError('probe request/cost reservation cap reached; no further API requests')
        self.count += 1
        self.last_reserve = reserve
        self.reserved_or_spent += reserve
        self.save()

    def received(self, usage):
        if type(usage.get('prompt_tokens')) is int and type(usage.get('completion_tokens')) is int:
            actual_upper = (usage['prompt_tokens']*2 + usage['completion_tokens']*8)/1e6
            self.reserved_or_spent += actual_upper-self.last_reserve
        self.save()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, default=ROOT/'humanlike_outputs/doctor_adapter/baseline_r02_20261015')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    root, output = args.experiment.resolve(), args.output.resolve()
    run = next(root.glob('runs/roleplaydoh/*/*/*'))
    calls = [json.loads(s) for s in (root/'api_cost'/run.name/'patient_calls.jsonl').read_text().splitlines() if s.strip()]
    checks = [c for c in calls if c['purpose']=='roleplaydoh.check']
    good = [c for c in checks if c['status']=='success']
    failed = [c for c in checks if c.get('finish_reason')=='length']
    selected = []
    for c in [good[0], max(good, key=lambda c:c['usage']['prompt_tokens']), *reversed(failed), *reversed(good)]:
        if digest(c['messages']) not in {digest(x['messages']) for x in selected}:
            selected.append(c)
        if len(selected) == 3:
            break
    if len({digest(c['messages']) for c in selected}) != 3:
        raise ValueError('probe requires three distinct archived real check inputs')
    if not args.execute:
        print(json.dumps({'mode':'preview','selected_call_ids':[c['call_id'] for c in selected],
            'max_total_requests':6,'max_budget_cny':1,'include_in_evaluation':False}))
        return 0
    output.mkdir(parents=True, exist_ok=False)
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env', override=False)
    cfg = json.loads((root/'frozen/roleplaydoh.json').read_text())['llm']
    policy = json.loads((ROOT/'experiments/config/patient_adapter/roleplaydoh_deepseek_check_v1.json').read_text())
    runtime = RecoveryPatientRuntime(cfg, run_id=output.name, ledger_path=output/'patient_calls.jsonl',
        wire_path=output/'wire_calls.jsonl', check_backend_policy=policy)
    runtime.bind_accounting_scope(output/'accounting', diagnostic_only=True)
    guard = ProbeBudget(output)
    runtime.check_backend.request_guard = guard
    results = []
    report = {'started_at':datetime.now(timezone.utc).isoformat(), 'include_in_evaluation':False,
        'scope':'generation check backend probe only; no accepted patient speech or offline Judge',
        'policy':policy,'selected_source_calls':[c['call_id'] for c in selected], 'passed':False}
    atomic_json(output/'manifest.json', report)
    try:
        for i,c in enumerate(selected):
            runtime.meeting_id = f'probe_{i+1}'
            atomic_json(output/f'input_{i+1}.json', {'source_call_id':c['call_id'],'messages':c['messages'],
                'schema':c['schema'],'source_seconds':c['elapsed_seconds'],'source_status':c['status']})
            before = len(runtime.calls)
            answer = runtime.json(copy.deepcopy(c['messages'][:-1]), purpose='roleplaydoh.check', schema=c['schema'], allow_json_repair=True)
            new = runtime.calls[before:]
            if runtime.calls[-1]['messages'] != c['messages']:
                raise ValueError('probe changed original logical check input')
            # Probe admission checks, not changes to the native method validator.
            strict_json(runtime.calls[-1]['raw_response'])
            questions = answer['result']['questions']
            unique = len(set(q.strip().casefold() for q in questions))
            if not questions or unique != len(questions):
                raise ValueError('probe returned empty or exactly repeated questions')
            results.append({'source_call_id':c['call_id'],'source_status':c['status'],
                'source_elapsed_seconds':c['elapsed_seconds'],'new_attempts':len(new),
                'new_elapsed_seconds':sum(x['elapsed_seconds'] for x in new),
                'questions':len(questions),'exact_duplicates':len(questions)-unique,
                'finish_reason':runtime.calls[-1]['finish_reason'],
                'usage':runtime.calls[-1]['usage'],'response_model':runtime.calls[-1]['response_model'],
                'raw_json_valid':True,'no_think_verified':True})
            atomic_json(output/'results.json', results)
        reference = statistics.median(c['elapsed_seconds'] for c in good)
        median = statistics.median(r['new_elapsed_seconds'] for r in results)
        report.update(passed=median<reference*.5, median_new_seconds=median,
            median_original_success_seconds=reference, speedup_ratio=reference/median)
    except Exception as exc:
        report['error'] = f'{type(exc).__name__}: {exc}'
    finally:
        report.update(finished_at=datetime.now(timezone.utc).isoformat(),results=results,
            requests_started=guard.count, conservative_peak_cost_cny=guard.reserved_or_spent,
            recorded_cost_cny=sum(c.get('cost_cny') or 0 for c in runtime.calls))
        atomic_json(output/'result.json', report)
    print(json.dumps(report, ensure_ascii=False))
    return int(not report['passed'])


if __name__=='__main__':
    raise SystemExit(main())
