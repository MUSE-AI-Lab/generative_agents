#!/usr/bin/env python3
"""Bounded diagnostic of actual failed PatientAct inputs; never accepted speech."""
from __future__ import annotations
import argparse
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.compat.patientact_native import Response
from runshells.simulation.baseline_recovery_transport import (
    RecoveryPatientRuntime,PATIENTACT_RESPONSE_JSON_POLICY,patientact_prefix_endpoint)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--execute',action='store_true')
    a=p.parse_args();root=a.experiment.resolve();out=a.output.resolve()
    manifest=json.loads((root/'experiment_manifest.json').read_text());selected=[]
    for rid,e in manifest['runs'].items():
        if e['baseline_id']!='patientact' or e['status']=='completed':continue
        records=[json.loads(l) for l in (root/'api_cost'/rid/'patient_calls.jsonl').read_text().splitlines() if l.strip()]
        call=next(c for c in reversed(records) if c['purpose']=='patientact.Response')
        if call['schema']!=Response.model_json_schema():raise ValueError('source schema differs from native Response')
        selected.append(call)
    if not 1<=len(selected)<=5:raise ValueError('diagnostic expects one to five interrupted PatientAct repeats')
    if not a.execute:
        print(json.dumps({'source_calls':[c['call_id'] for c in selected],'logical_requests':2*len(selected),
                          'hard_api_request_limit':15,'api_calls':0}));return
    out.mkdir(parents=True,exist_ok=False)
    from dotenv import load_dotenv
    import os
    from openai import OpenAI
    load_dotenv(ROOT/'.env',override=False)
    cfg=json.loads((root/'frozen/patientact.json').read_text())['llm']
    api=cfg['routes']['api'];client=OpenAI(api_key=os.environ[api['api_key_env']],
        base_url=patientact_prefix_endpoint(api['base_url']),timeout=api['timeout_seconds'],max_retries=0)
    count=0
    def guarded(**kwargs):
        nonlocal count
        if count>=15:raise RuntimeError('diagnostic hard API request limit reached')
        count+=1;atomic_json(out/'request_count.json',{'started':count,'limit':15})
        return client.chat.completions.create(**kwargs)
    runtime=RecoveryPatientRuntime(cfg,run_id=out.name,ledger_path=out/'patient_calls.jsonl',wire_path=out/'wire_calls.jsonl',
        clients={'api':SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=guarded)))})
    runtime.bind_accounting_scope(out/'accounting',diagnostic_only=True)
    report={'started_at':datetime.now(timezone.utc).isoformat(),'policy_id':PATIENTACT_RESPONSE_JSON_POLICY,
            'include_in_evaluation':False,'accepted_patient_speech':False,'judge_started':False,
            'hard_api_request_limit':15,'unchanged_native_api_config':api,'results':[],'passed':False}
    atomic_json(out/'manifest.json',report)
    try:
        for cycle in range(2):
            for index,c in enumerate(selected):
                runtime.meeting_id=f'probe_{cycle+1}_{index+1}'
                atomic_json(out/f'input_{index+1}.json',{'source_call_id':c['call_id'],'messages':c['messages'],'schema':c['schema']})
                before=len(runtime.calls)
                value=runtime.json(copy.deepcopy(c['messages'][:-1]),purpose='patientact.Response',
                    schema=c['schema'],validator=Response.model_validate)
                if not value.content.strip():raise ValueError('empty native content after valid JSON')
                if runtime.calls[-1]['messages']!=c['messages']:raise ValueError('logical input changed')
                report['results'].append({'source_call_id':c['call_id'],'cycle':cycle+1,
                    'attempts':len(runtime.calls)-before,'response_model':runtime.calls[-1]['response_model'],
                    'content_characters':len(value.content),'usage':runtime.calls[-1]['usage']})
                atomic_json(out/'manifest.json',report)
        report['passed']=True
    finally:
        report.update(finished_at=datetime.now(timezone.utc).isoformat(),api_requests_started=count)
        atomic_json(out/'manifest.json',report)
    print(json.dumps({'passed':report['passed'],'valid_outputs':len(report['results']),'api_requests_started':count}))


if __name__=='__main__':main()
