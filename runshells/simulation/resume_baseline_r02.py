#!/usr/bin/env python3
"""Resume existing R02 identities; restore accepted speech, never rerun meetings.

Check-only performs local evidence checks without constructing a live Doctor or
opening Anna's database. MindVoyager replay consumes archived receipts locally;
it makes no model requests and creates no financial receipts.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from modules.doctor_adapter.context import PatientMessage, digest, load_config, provenance
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.contracts import SpokenMessage
from modules.patient_adapter.driver import BaselineExperimentDriver, code_identity, patient_assets_identity, write_jsonl
from modules.patient_adapter.case_mapping import load_case
from modules.patient_adapter.llm_runtime import PatientLLMRuntime, strict_json, validate_schema
from modules.patient_adapter.registry import create_patient, load_patient_config
from runshells.simulation.resume_baseline_first_round import restore_patient, rows
from runshells.simulation.run_patient_baseline_study import update_registration
from runshells.simulation.baseline_recovery_transport import RecoveryPatientRuntime


def read(path):
    return json.loads(Path(path).read_text())


class ReceiptReplay:
    """Only replay exactly matching, already recorded native calls, in order."""
    def __init__(self, records, config):
        self.records = copy.deepcopy(records)
        self.config = config
        self.calls = []
        self.index = 0

    def _reply(self, messages, purpose, schema=None, validator=None):
        expected = copy.deepcopy(messages)
        if schema is not None:
            route = self.config['purpose_routes'][purpose]
            instruction = '只输出符合以下schema的JSON对象，不附加说明。未知信息不编造。'
            if route == 'local':
                instruction += '根据之前的任务填写字段的实际取值，输出JSON实例，不要复述schema定义。'
            expected.append({'role': 'user', 'content': instruction + '\n' + json.dumps(schema, ensure_ascii=False)})
        while self.index < len(self.records):
            record = self.records[self.index]
            if record['purpose'] != purpose or record['messages'] != expected or record.get('schema') != schema:
                raise ValueError('archived native call does not match replay purpose/messages/schema')
            self.index += 1
            self.calls.append(record)
            if record['status'] != 'success':
                continue
            value = record['raw_response'] if schema is None else strict_json(
                record.get('repaired_response', record['raw_response']))
            if schema is not None:
                validate_schema(value, schema)
            if value != record['parsed_response']:
                raise ValueError('archived raw/parsed native receipt mismatch')
            return validator(value) if validator else value
        raise ValueError('missing recorded native response; replay cannot generate a replacement')

    def text(self, messages, *, purpose):
        return self._reply(messages, purpose)

    def json(self, messages, *, purpose, schema, validator=None, **kwargs):
        return self._reply(messages, purpose, schema, validator)


def restore_mindvoyager(patient, boundary, snapshot, events):
    """Reexecute native transitions using only original receipts, including P17."""
    patient.load_state(boundary['patient_state'])
    header = {k: snapshot['session'][k] for k in ('meeting_id', 'meeting_ordinal', 'start_at')}
    mid = header['meeting_id']
    transcript = snapshot['transcript']
    prefix = transcript if transcript[-1]['role'] == 'patient' else transcript[:-1]
    if len(prefix) % 2 or any(m['role'] != ('doctor' if i % 2 == 0 else 'patient') for i, m in enumerate(prefix)):
        raise ValueError('MindVoyager accepted speech is not paired')
    if transcript[-1]['role'] == 'patient' and snapshot['pending_patient_id'] != transcript[-1]['message_id']:
        raise ValueError('MindVoyager final accepted patient input is not pending')
    original = patient.runtime
    existing = {e['in_reply_to']: e for e in events if e['event'] == 'response' and e['in_reply_to'].startswith(mid + '_')}
    begin = [e for e in events if e['event'] == 'begin' and e['session']['meeting_id'] == mid]
    if len(begin) != 1:
        raise ValueError('missing or duplicate native begin evidence')
    patient.events = []
    patient.begin_session(header)
    if patient.events[0] != begin[0]:
        raise ValueError('native reset/mask state changed')
    recovered = []
    for d, p in zip(prefix[::2], prefix[1::2]):
        records = [c for c in original.calls if c['meeting_id'] == mid
                   and c.get('input_context', {}).get('doctor_message_id') == d['message_id']]
        replay = ReceiptReplay(records, original.config)
        patient.runtime = replay
        patient.native.chat_model.runtime = replay
        try:
            turn = patient.respond(SpokenMessage(d['message_id'], mid, 'doctor', d['text']))
        finally:
            patient.runtime = original
            patient.native.chat_model.runtime = original
        event = patient.events[-1]
        if replay.index != len(records) or turn.content != p['text'] or p['message_id'] != f"{mid}_p{d['loop_no']}":
            raise ValueError('native replay differs from accepted speech or has unconsumed receipts')
        if d['message_id'] in existing:
            if event != existing.pop(d['message_id']):
                raise ValueError('native replay differs from persisted pre/post state')
        else:
            if p is not prefix[-1] or snapshot['pending_patient_id'] != p['message_id']:
                raise ValueError('only the final pending patient may lack a saved response event')
            event['recovery'] = 'exact_offline_replay_of_original_receipts'
            recovered.append(event)
    if existing:
        raise ValueError('patient trace has unpaired accepted responses')
    patient.events = copy.deepcopy(events) + recovered
    original.meeting_id = mid
    return {'native_state_exact': True, 'accepted_prefix_patient_turns': len(prefix) // 2,
            'recovered_pending_response_events': len(recovered), 'offline_replay_only': True, 'meeting_id': mid}


def checked_inputs(root, baseline):
    entries = [(rid, e) for rid, e in read(root / 'experiment_manifest.json')['runs'].items() if e['baseline_id'] == baseline]
    if len(entries) != 1:
        raise ValueError('requires exactly one existing run per baseline')
    rid, entry = entries[0]
    if entry['repeat_id'] != 2 or entry['mode'] != 'live':
        raise ValueError('requires the original live R02')
    folder = root / entry['run_dir']
    boundary = read(folder / 'baseline_checkpoint.json')
    snapshot = read(folder / 'checkpoints/latest.json')
    identity = boundary['identity']
    cfg = load_config(root / 'frozen/doctor_config.json')
    case, intake, _, _ = load_case(root / 'frozen/common_case.json')
    pcfg = load_patient_config(baseline, root / f'frozen/{baseline}.json')
    pcfg['seed'] = read(root / 'frozen/conditions.json')['effective_patient_seed']
    if (code_identity() != identity['patient_code_sha256'] or patient_assets_identity() != identity['patient_assets_sha256']
            or provenance(cfg) != identity['doctor_identity'] or snapshot['identity'] != identity['doctor_identity']
            or digest(pcfg) != identity['patient_config_sha256'] or case.sha256 != identity['case_sha256']):
        raise ValueError('frozen case/config/code/assets identity changed; recovery refused')
    if read(folder / 'resolved_patient_config.json') != pcfg:
        raise ValueError('resolved patient configuration changed')
    return rid, entry, folder, boundary, snapshot, cfg, case, intake, pcfg


def finish_active(driver, intake, checks):
    doctor, patient = driver.doctor, driver.patient
    header = patient.session
    mid = header['meeting_id']
    directory = driver.run_dir / 'sessions' / f"meeting_{header['meeting_ordinal']:03d}"
    doctor.runtime.set_accounting_context(meeting_id=mid, meeting_ordinal=header['meeting_ordinal'],
                                         cbt_session_id=doctor.context.session.cbt_session_id)
    driver._save_trace()
    turn = doctor.last_turn
    if doctor.pending_patient_id:
        pending = doctor.context.transcript[-1]
        turn = doctor.respond(PatientMessage(pending['text'], pending['message_id']))
        driver._save_trace()
    while turn.await_patient_reply:
        spoken = driver._spoken_doctor(turn)
        patient.runtime.input_context = {'public_calendar': header, 'doctor_message_id': spoken.message_id,
            'patient_readable_history_policy': patient.history_policy,
            'earlier_spoken_doctor_ids': [m['message_id'] for m in patient.messages if m['role'] == 'doctor']}
        reply = patient.respond(spoken)
        turn = doctor.respond(PatientMessage(reply.content, f'{mid}_p{turn.doctor_turn_no}'))
        driver._save_trace()
    result = doctor.end_session()
    public = [{'message_id': m['message_id'], 'role': m['role'], 'content': m['text']} for m in result.transcript]
    close = {'meeting_id': mid, 'messages': public, 'reason': result.close_reason}
    p_result = patient.end_session(close)
    generations = {f'{mid}_p{i+1}': v['turn'] for i, v in enumerate(patient.responses.values())}
    standard = {'schema_version': 'baseline-transcript-v1', 'run_id': doctor.run_id, 'case_id': patient.case.case_id,
        'baseline_id': patient.baseline_id, 'variant_id': patient.config['variant_id'], 'repeat_id': driver.repeat_id,
        'meeting_id': mid, 'meeting_ordinal': header['meeting_ordinal'], 'cbt_session_id': result.cbt_session_before,
        'started_at': header['start_at'], 'patient': intake.name, 'doctor': doctor.config['doctor']['name'],
        'runtime_kind': {'doctor': 'live', 'patient': 'live'},
        'messages': [{**m, 'message_ordinal': i, 'loop_no': source['loop_no'], 'accepted': True,
                     'patient_generation': generations.get(m['message_id'])}
                    for i, (m, source) in enumerate(zip(public, result.transcript), 1)],
        'termination': {'reason': result.close_reason, 'status': 'completed', 'transition_action': result.transition_action,
                       'next_cbt_session_id': result.next_cbt_session_id, 'treatment_completed': result.treatment_completed},
        'source': result.artifact_refs['transcript'], 'recovery': checks}
    atomic_json(directory / 'standardized_transcript.json', standard)
    atomic_json(directory / 'patient_state_end.json', patient.export_state())
    atomic_json(directory / 'patient_session_result.json', p_result)
    write_jsonl(directory / 'patient_readable_history.jsonl', [c for c in patient.runtime.calls if c['meeting_id'] == mid]
                + [{'purpose': 'public_session_close', 'messages': public, 'model_call': False}])
    driver.committed.append(mid)
    atomic_json(driver.run_dir / 'baseline_checkpoint.json', {'schema_version': 1, 'identity': driver.identity,
                'committed_meetings': driver.committed, 'patient_state': patient.export_state()})
    driver._save_trace()


def resume_one(root, baseline, *, check_only=False, attempt=None, check_backend_policy_path=None):
    rid, entry, folder, boundary, snapshot, cfg, case, intake, pcfg = checked_inputs(root, baseline)
    if entry['status'] == 'completed':
        return {'baseline': baseline, 'already_completed': True, 'committed': len(boundary['committed_meetings'])}
    committed = boundary['committed_meetings']
    active = snapshot['session']['meeting_id'] not in committed
    checks = {'baseline': baseline, 'committed_before': len(committed), 'active_session': active,
              'identity_verified': True, 'accepted_transcript_sha256': digest(snapshot['transcript'])}
    events = rows(folder / 'traces/patient_trace.jsonl')
    if not check_only:
        from dotenv import load_dotenv
        load_dotenv(ROOT / '.env', override=False)
    # No live Doctor or LanceDB connection is constructed in check-only mode.
    if check_only and not active:
        return checks
    policy_path = ROOT / 'experiments/config/patient_adapter/roleplaydoh_recovery_budget_v1.json'
    generation_policy = read(policy_path) if baseline == 'roleplaydoh' else None
    check_policy = pcfg.get('check_backend_policy')
    if check_backend_policy_path is not None:
        if baseline != 'roleplaydoh':
            raise ValueError('check backend override is only allowed for RoleplayDoh')
        from runshells.simulation.roleplay_check_backend import validate_policy
        check_policy = validate_policy(read(check_backend_policy_path))
    runtime = RecoveryPatientRuntime(pcfg['llm'], run_id=rid, ledger_path=root / 'api_cost' / rid / 'patient_calls.jsonl',
        wire_path=root / 'api_cost' / rid / 'recovery_transport_calls.jsonl', generation_policy=generation_policy,
        check_backend_policy=check_policy)
    if digest(runtime.describe()) != boundary['identity']['patient_effective_runtime_sha256']:
        raise ValueError('effective patient runtime identity changed')
    patient = create_patient(baseline, pcfg, runtime=runtime, run_id=rid, run_dir=folder)
    patient.initialize(case)
    if active:
        if snapshot['session']['meeting_ordinal'] != len(committed) + 1:
            raise ValueError('active session is not the immediate successor of committed history')
        checks.update(restore_mindvoyager(patient, boundary, snapshot, events) if baseline == 'mindvoyager'
                      else restore_patient(patient, boundary, snapshot, events))
    if check_only:
        return checks
    if not attempt or not (root / 'recovery' / attempt / 'attempt.json').exists():
        raise ValueError('must be launched under a recorded recovery supervisor')
    backup = folder / 'recovery' / attempt
    backup.mkdir(parents=True, exist_ok=False)
    for name in ('checkpoints/latest.json', 'baseline_checkpoint.json', 'run_timing.json', 'traces/patient_trace.jsonl',
                 'traces/doctor_trace.jsonl', 'baseline_run_manifest.json', 'run_manifest.json'):
        source = folder / name
        if source.exists():
            target = backup / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    atomic_json(backup / 'recovery_manifest.json', {**checks, 'identity': boundary['identity'],
        'all_accepted_speech_preserved': True, 'uncommitted_auxiliary_calls': 'retained in original ledgers',
        'no_replacement_model_calls_for_accepted_patient_speech': True,
        'transport': {'local_json': 'stream + usage;1200s wall bound; native schema/attempts unchanged',
            'api': 'same thinking/model/JSON mode; format-only correction after empty reply, within native retry bound',
            'effective_wire_log': str(runtime.wire_path.relative_to(root)),
            'logical_native_requests': 'original patient_calls.jsonl; join actual requests by call_id'},
        'generation_policy': generation_policy, 'check_backend_policy': check_policy})
    if check_policy:
        recorded=read(backup/'recovery_manifest.json')
        recorded['transport']['api']='original thinking/high for refine; explicit no-think policy for check only'
        atomic_json(backup/'recovery_manifest.json',recorded)
    if generation_policy:
        policy_record = {'policy': generation_policy, 'policy_sha256': digest(generation_policy),
            'activation_attempt': attempt, 'committed_sessions_preserved': len(committed),
            'active_meeting': snapshot['session']['meeting_id'],
            'accepted_patient_prefix_preserved': checks.get('accepted_prefix_patient_turns', 0),
            'logical_config_retained': True, 'effective_options_source': str(runtime.wire_path.relative_to(root))}
        atomic_json(backup / 'generation_policy_activation.json', policy_record)
        atomic_json(folder / 'effective_generation_policy.json', policy_record)
        entry['effective_generation_policy_file'] = str((folder / 'effective_generation_policy.json').relative_to(root))
    if check_policy:
        check_record = {'policy':check_policy, 'policy_sha256':digest(check_policy), 'activation_attempt':attempt,
            'committed_sessions_preserved':len(committed), 'active_meeting':snapshot['session']['meeting_id'],
            'accepted_patient_prefix_preserved':checks.get('accepted_prefix_patient_turns',0),
            'logical_config_retained':True, 'effective_options_source':str(runtime.wire_path.relative_to(root)),
            'mixed_backend_pilot':True, 'not_uniform_backend_from_run_start':True}
        atomic_json(backup/'check_backend_activation.json',check_record)
        atomic_json(folder/'effective_check_backend_policy.json',check_record)
        entry['effective_check_backend_policy_file']=str((folder/'effective_check_backend_policy.json').relative_to(root))
    from modules.doctor_adapter import DoctorAdapter
    from modules.doctor_adapter.llm_runtime import LLMRuntime
    from modules.model.api_cost import configure_tracking
    druntime = LLMRuntime(cfg)
    druntime.bind_accounting_scope(rid, root)
    configure_tracking(rid, phase='simulation', experiment_data_root=root, rebuild=False)
    doctor = DoctorAdapter(cfg, druntime, run_dir=folder, run_id=rid, resume=True)
    if [r.meeting_id for r in doctor.results] != committed or set(doctor.history.records) != set(committed):
        raise ValueError('doctor results/history disagree with patient committed boundary')
    if active:
        driver = object.__new__(BaselineExperimentDriver)
        driver.doctor, driver.patient, driver.run_dir, driver.repeat_id = doctor, patient, folder, 2
        driver.start_at = datetime.fromisoformat(boundary['identity']['start_at'])
        driver.committed, driver.accounting_root, driver.identity = list(committed), root, boundary['identity']
        context = {'case_id': case.case_id, 'baseline_id': baseline, 'repeat_id': 2}
        runtime.bind_accounting_scope(root, **context)
        druntime.set_accounting_context(**context)
    else:
        driver = BaselineExperimentDriver(doctor, patient, repeat_id=2, start_at=boundary['identity']['start_at'], resume=True)
        patient.events = copy.deepcopy(events)
    timing = read(folder / 'run_timing.json')
    interrupted_at = read(root / 'recovery' / attempt / 'attempt.json')['previous_generation_ended_at']
    for segment in timing['segments']:
        if segment['status'] == 'running':
            segment.update(status='interrupted_by_previous_supervisor', ended_at=interrupted_at,
                elapsed_seconds=(datetime.fromisoformat(interrupted_at)-datetime.fromisoformat(segment['started_at'])).total_seconds())
    # Anna failed before a new Doctor session existed; keep that failed startup
    # attempt separately instead of assigning two timing rows to the same meeting.
    if not active:
        old = [t for t in timing['sessions'] if t['meeting_id'] not in committed]
        timing.setdefault('interrupted_session_attempts', []).extend(old)
        timing['sessions'] = [t for t in timing['sessions'] if t['meeting_id'] in committed]
    atomic_json(folder / 'run_timing.json', timing)
    entry.pop('error', None)
    entry.update(status='running', recovery_attempt=attempt)
    update_registration(root, rid, entry)
    try:
        if active:
            driver._manifest('running', requested_max_meetings=12)
            clock = time.monotonic()
            started = datetime.now(timezone.utc).isoformat()
            segment = {'started_at': started, 'status': 'running', 'recovery': attempt}
            timing['segments'].append(segment)
            atomic_json(folder / 'run_timing.json', timing)
            finish_active(driver, intake, checks)
            ended = datetime.now(timezone.utc).isoformat()
            elapsed = time.monotonic() - clock
            segment.update(status='completed', ended_at=ended, elapsed_seconds=elapsed)
            session = next(t for t in timing['sessions'] if t['meeting_id'] == checks['meeting_id'])
            previous = (datetime.fromisoformat(interrupted_at)-datetime.fromisoformat(session['started_at'])).total_seconds()
            session.update(status='completed', ended_at=ended, elapsed_seconds=previous+elapsed,
                           recovery_seconds=elapsed, excluded_interruption_seconds=(datetime.fromisoformat(started)-datetime.fromisoformat(interrupted_at)).total_seconds())
            atomic_json(folder / 'run_timing.json', timing)
        results = driver.run(intake, 12)
    except Exception as exc:
        driver._save_trace()
        driver._manifest('interrupted', error=f'{type(exc).__name__}: {exc}')
        entry.update(status='interrupted', error=f'{type(exc).__name__}: {exc}')
        update_registration(root, rid, entry)
        raise
    entry.pop('error', None)
    entry.update(status='completed', completed_meetings=len(results))
    update_registration(root, rid, entry)
    return {**checks, 'completed_meetings': len(results), 'status': 'completed'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--baseline', required=True, choices=['patient_psi', 'roleplaydoh', 'patientact', 'anna_base', 'mindvoyager'])
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--attempt')
    parser.add_argument('--check-backend-policy', type=Path)
    args = parser.parse_args()
    print(json.dumps(resume_one(args.experiment.resolve(), args.baseline, check_only=args.check_only, attempt=args.attempt,
        check_backend_policy_path=args.check_backend_policy), ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
