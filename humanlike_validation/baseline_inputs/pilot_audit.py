"""Read-only accepted-speech/protocol/native-chain audit before offline judging."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import re

from modules.doctor_adapter.structured import validate
from modules.doctor_adapter.termination import stop_signal
from .study import load_study
from .memory_audit import audit_memory, lines, read


def audit_pilot(root, *, by_run=False):
    root = Path(root)
    study = load_study(root, include_real_quality_issues=True)
    result = {'sessions': len(study.sessions), 'patient_turns': 0, 'baselines': {}, 'violations': [],
              'scope': ('completed baseline repeats; per-run protocol/native/memory evidence retained' if by_run else
                        'completed R02 pilot; explicit within-run RoleplayDoh budget/backend revisions')}
    for rid, entry in study.manifest['runs'].items():
        folder = root / entry['run_dir']
        trace = lines(folder / 'traces/doctor_trace.jsonl')
        calls = {c['call_id']: c for c in lines(root / 'api_cost' / rid / 'patient_calls.jsonl')}
        sessions = [s for s in study.sessions if s['run_id'] == rid]
        doctors = {e['output']['message_id']: e for e in trace if e['role'] == 'doctor'}
        counts = Counter()
        evidence = []
        for event in trace:
            if event['role'] == 'structured_output_attempt':
                if event['meta']['validation_error']:
                    counts['rejected_structured_attempts'] += 1
                else:
                    try:
                        schema = json.loads(event['prompt_text'].rsplit('\n', 1)[-1])
                        validate(event['output'], schema)
                        counts['legal_structured_outputs'] += 1
                    except Exception as exc:
                        result['violations'].append({'run': rid, 'seq': event['seq'], 'error': str(exc)})
            if event['role'] == 'response_strategy_selector_llm':
                output = event['output']
                norm, route = output['normalized_output'], output['router']
                if norm['primary_strategy'] not in route['allowed_primary_strategies'] or norm['micro_skill'] not in route['allowed_micro_skills']:
                    result['violations'].append({'run': rid, 'seq': event['seq'], 'error': 'selector outside legal strategy/micro-skill enum'})
            if event['role'] == 'judge_llm':
                raw, norm = event['output']['raw_output'], event['output']['normalized_output']
                policy = event['meta'].get('termination_policy', {})
                counts['raw_true_suppressed'] += raw.get('terminate') is True and not norm['terminate']
                if not norm['turn_goal'].strip() or (raw.get('terminate') is True and not norm['terminate'] and policy.get('suppressed_count', 0) > 5):
                    result['violations'].append({'run': rid, 'seq': event['seq'], 'error': 'empty turn_goal or termination gate exceeded'})
                if policy.get('reason'):
                    counts['termination_override_' + policy['reason']] += 1
        required = {
            'patient_psi': {'patientpsi.response'},
            'roleplaydoh': {'roleplaydoh.draft', 'roleplaydoh.check', 'roleplaydoh.refine'},
            'patientact': {'patientact.Response', 'patientact.TrustUpdate', 'patientact.Reaction', 'patientact.Behavior'},
            'anna_base': {'anna.response', 'anna.emotion_inference'},
            'mindvoyager': {'mindvoyager.response'},
        }[entry['baseline_id']]
        for session in sessions:
            messages = session['messages']
            for index, message in enumerate(messages):
                if message['role'] == 'doctor':
                    event = doctors[message['message_id']]
                    decision = event['meta']['judge']
                    counts['accepted_doctor_turns'] += 1
                    if decision['terminate']:
                        counts['closing_doctor_turns'] += 1
                        if index != len(messages)-1 or '?' in message['content'] or '？' in message['content']:
                            result['violations'].append({'run': rid, 'message': message['message_id'], 'error': 'closing asks a question or continues patient dialogue'})
                    continue
                counts['accepted_patient_turns'] += 1
                generation = message['patient_generation']
                native = [calls[c] for c in generation['call_ids']]
                successful = {c['purpose'] for c in native if c['status'] == 'success'}
                if not required <= successful:
                    result['violations'].append({'run': rid, 'message': message['message_id'], 'error': 'missing native mechanism', 'missing': sorted(required-successful)})
                signal = stop_signal(SimpleNamespace(latest_patient_reply=message['content']))
                if signal == 'explicit':
                    counts['explicit_stop_requests'] += 1
                    following = messages[index+1:]
                    honored = len(following) == 1 and following[0]['role'] == 'doctor' and doctors[following[0]['message_id']]['meta']['judge']['terminate']
                    evidence.append({'message_id': message['message_id'], 'explicit_stop_honored': bool(honored)})
                    if not honored:
                        result['violations'].append({'run': rid, 'message': message['message_id'], 'error': 'explicit stop not honored'})
            counts['close_' + session['termination']['reason']] += 1
        starts = [read(p)['native_state'] for p in sorted(folder.glob('sessions/*/patient_state_start.json'))]
        if entry['baseline_id'] == 'roleplaydoh':
            if any(len(s['principles']) != 25 or sum(len(v) for v in s['principles'].values()) != 112 for s in starts):
                result['violations'].append({'run': rid, 'error': 'RoleplayDoh full principles missing'})
        if entry['baseline_id'] == 'mindvoyager' and any(s['turn_count'] != 0 or s['visible_internal_keys'] for s in starts):
            result['violations'].append({'run': rid, 'error': 'MindVoyager reset/mask lifecycle changed'})
        policies = {p.name: read(p) for p in folder.glob('effective*policy.json')}
        result['baselines'][rid if by_run else entry['baseline_id']] = {'run_id': rid, 'baseline_id': entry['baseline_id'], 'sessions': len(sessions), 'counts': dict(counts),
            'native_successful_purposes': dict(Counter(c['purpose'] for c in calls.values() if c['status'] == 'success')),
            'stop_evidence': evidence, 'policies': policies,
            'history_policy': study.runs[rid]['history_policy'], 'reset_policy': study.runs[rid]['reset_policy']}
        result['patient_turns'] += counts['accepted_patient_turns']
    result['memory'] = audit_memory(root, by_run=by_run)
    result['violations'].extend(result['memory']['violations'])
    result['manifest_sha256'] = hashlib.sha256((root / 'experiment_manifest.json').read_bytes()).hexdigest()
    return result
