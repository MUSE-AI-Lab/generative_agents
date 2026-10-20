"""Project actual pre-response conditioning into the existing conformity audit.

Native controls are not labelled V3 stages. Fixed T0 profiles and masked views
are not current psychological states; preserve their source provenance as NA.
No doctor tracker, evaluator truth or post-response mediator state is used.
"""
import json
import re
from collections import Counter
from pathlib import Path

from modules.doctor_adapter.context import digest
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.driver import write_jsonl
from humanlike_validation import psyche_state_expression as existing

PURPOSE = {'patient_psi':'patientpsi.response', 'roleplaydoh':'roleplaydoh.refine',
           'anna_base':'anna.response', 'patientact':'patientact.Response', 'mindvoyager':'mindvoyager.response'}
CURRENT_STATE_KINDS = {'native_dynamic_reminder', 'native_current_reaction'}


def response_focus(baseline, messages, case):
    """Select recorded psychological text, never a score or inferred post-state."""
    if baseline == 'anna_base':
        reminder = next((m['content'] for m in reversed(messages)
                         if m['content'].startswith('当前的情绪状态是：')), '')
        return reminder.split('，涉及到之前疗程的信息是：',1)[0], 'native_dynamic_reminder'
    if baseline == 'patientact':
        guidance = next((m['content'] for m in messages if 'reaction=' in m['content']), '')
        # Behaviour/trust/disclosure instructions are not psychological truth.
        match = re.search(r'reaction=[^\n]+（([^）]+)）', guidance)
        return (match.group(1) if match else ''), 'native_current_reaction'
    if baseline == 'mindvoyager':
        system = next((m['content'] for m in messages if m['role']=='system'), '')
        match = re.search(r'^反应：([^\n]+)', system, re.M)
        return (match.group(1).split('；')[0] if match and match.group(1)!='unknown' else ''), 'native_masked_case_view'
    text = '\n'.join(m['content'] for m in messages)
    thought = case['patient']['experiences'][0]['thought']
    return (thought if thought in text else ''), 'native_fixed_profile'


def to_state_expression_rows(study):
    rows, calls_by_run = [], {}
    for run_id, meta in study.runs.items():
        ledger = Path(meta['api_cost_directory'])/'patient_calls.jsonl'
        calls_by_run[run_id] = {c['call_id']:c for c in
            (json.loads(line) for line in ledger.read_text().splitlines())}
    for session in study.sessions:
        previous_patient, previous_doctor, last_key, window = '', '', None, 0
        for message in session['messages']:
            if message['role']=='doctor':
                previous_doctor = message['content']; continue
            generation = message.get('patient_generation') or {}
            calls = [calls_by_run[session['run_id']].get(cid) for cid in generation.get('call_ids', [])]
            selected = [c for c in calls if c and c['purpose']==PURPOSE[session['baseline_id']] and c['status']=='success']
            focus, kind, ref, alignment = '', '', None, 'pre_state_unproven'
            if selected:
                call = selected[-1]
                if call['meeting_id']!=session['meeting_id'] or call['input_context']['doctor_message_id']!=generation['in_reply_to']:
                    raise ValueError('generation/state source belongs to another turn')
                focus, kind = response_focus(session['baseline_id'], call['messages'], study.case)
                ref = {'call_id':call['call_id'], 'input_sha256':call['input_sha256'],
                       'purpose':call['purpose'], 'started_at':call['started_at'], 'state_kind':kind}
                alignment = ('no_native_current_psychological_state' if kind not in CURRENT_STATE_KINDS else
                             'aligned' if focus else 'no_recorded_psychological_focus')
            key = (kind, focus)
            if key != last_key: window += 1
            last_key = key
            rows.append({'id':f"{session['run_id']}:{message['message_id']}",
                'repeat':session['repeat_id'], 'run':session['run_id'], 'baseline_id':session['baseline_id'],
                'message_id':message['message_id'], 'session_id':session['meeting_id'],
                'session_order':session['meeting_ordinal'], 'ordinal':message['message_ordinal'],
                'stage_id':digest(key), 'stage_label':'native_response_condition', 'stage_summary':focus,
                'psychological_focus':focus,
                'stage_window_id':f"{session['meeting_id']}:window:{window:04d}",
                'patient_text':message['content'], 'doctor_before':previous_doctor,
                'patient_before':previous_patient, 'alignment_status':alignment,
                'state_source':ref, 'source_path':session['source_path'],
                'scope':'pre-response conditioning; native source types differ from historical V3 stages'})
            previous_patient = message['content']
    return rows


def evaluate_state_rows(rows, output, call, workers=4):
    """Keep old extraction, labels, evidence verifier, scores and denominators."""
    output = Path(output)
    results = {}
    for run_id in sorted({r['run'] for r in rows}):
        part = [dict(r) for r in rows if r['run']==run_id]
        folder = output/run_id; folder.mkdir(parents=True, exist_ok=True)
        atomic_json(folder/'manifest.json', {'status':'running', 'run':run_id,
            'adapter':'standardized_pre_response_v1', 'patient_utterances':len(part),
            'state_kinds':dict(Counter((r.get('state_source') or {}).get('state_kind','unavailable') for r in part))})
        existing.operationalize(part, folder, call, workers=workers)
        first = existing.judge_all(part, folder, call, workers=workers)
        final = existing.verify_all(first, folder, call, workers=workers)
        controls = existing.negative_control(part, final, folder, call, workers=min(workers,4), limit=30)
        summary = existing.summarize(part, final, controls, folder)
        summary['scoring_errors'] = sum(bool(v.get('error') or v.get('verification_error')) for v in final)
        summary['baseline_id'] = part[0]['baseline_id']
        summary['accepted_sessions'] = len({r['session_id'] for r in part})
        summary['state_source_unavailable'] = sum(r['alignment_status']!='aligned' for r in part)
        summary['state_source_unavailable_reasons'] = dict(Counter(r['alignment_status'] for r in part if r['alignment_status']!='aligned'))
        summary['state_kind_coverage'] = dict(Counter((r.get('state_source') or {}).get('state_kind','unavailable') for r in part))
        atomic_json(folder/'summary.json', summary)
        results[run_id] = summary
    return results
