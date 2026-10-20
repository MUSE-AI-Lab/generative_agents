#!/usr/bin/env python3
"""Resume a host-reboot interrupted turn from recorded native state, without reruns.

Only PatientAct/RoleplayDoh are supported: their complete mutable native state
is recorded on every accepted response, and neither native chain uses RNG.
Generation source, case, prompts, models and budgets remain unchanged.
"""
import argparse
import copy
import hashlib
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter import DoctorAdapter
from modules.doctor_adapter.context import PatientMessage, digest, load_config, provenance
from modules.doctor_adapter.llm_runtime import LLMRuntime
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.contracts import PatientTurn
from modules.patient_adapter.driver import BaselineExperimentDriver, code_identity, patient_assets_identity, write_jsonl
from modules.patient_adapter.case_mapping import load_case
from modules.patient_adapter.llm_runtime import PatientLLMRuntime
from modules.patient_adapter.registry import create_patient, load_patient_config


def rows(path):
    return [json.loads(s) for s in Path(path).read_text().splitlines() if s.strip()]


def restore_patient(patient,boundary,snapshot,events):
    """Restore only a fully evidenced accepted-response boundary."""
    patient.load_state(boundary['patient_state'])
    mid=snapshot['session']['meeting_id']; transcript=snapshot['transcript']
    if snapshot['pending_patient_id'] or not snapshot['last_turn']['await_patient_reply']:
        raise ValueError('recovery requires an accepted doctor reply awaiting its next patient')
    if transcript[-1]['role']!='doctor' or transcript[-1]['text']!=snapshot['last_turn']['message']:
        raise ValueError('doctor checkpoint/accepted speech mismatch')
    prefix=transcript[:-1]
    if len(prefix)%2 or any(m['role']!=('doctor' if i%2==0 else 'patient') for i,m in enumerate(prefix)):
        raise ValueError('accepted prefix is not alternating paired speech')
    active_events=[e for e in events if e['event']=='response' and e['in_reply_to'].startswith(mid+'_')]
    by_reply={e['in_reply_to']:e for e in active_events}
    if len(by_reply)!=len(active_events) or len(by_reply)!=len(prefix)//2 or not by_reply:
        raise ValueError('patient trace must cover exactly the accepted patient prefix')
    patient.session={k:snapshot['session'][k] for k in ('meeting_id','meeting_ordinal','start_at')}
    patient.runtime.meeting_id=mid;patient.closed=False;patient.failed=False
    patient._begin_native()
    patient.events=copy.deepcopy(events);patient.messages=[];patient.responses={}
    for i in range(0,len(prefix),2):
        d,p=prefix[i:i+2];event=by_reply[d['message_id']]
        if event['accepted_content']!=p['text'] or p['message_id']!=f"{mid}_p{d['loop_no']}":
            raise ValueError('patient/doctor accepted source alignment mismatch')
        turn=PatientTurn(p['text'],d['message_id'],f'{mid}_generation_{i//2+1}',event['status'],tuple(event['call_ids']))
        patient.responses[d['message_id']]={'doctor_text':d['text'],'turn':asdict(turn)}
        patient.messages.extend([{'role':'doctor','content':d['text'],'message_id':d['message_id']},
                                 {'role':'patient','content':p['text'],'in_reply_to':d['message_id']}])
    native=by_reply[prefix[-2]['message_id']]['state_after']
    if patient.baseline_id=='patientact':
        if any(native[k]!=patient.data[k] for k in ('profile','memory','seed')):
            raise ValueError('native case projection changed')
        for key in ('messages','trust_level','reaction','reaction_intensity','behavior','recent_behaviors','resistance_pattern'):
            setattr(patient.native,key,copy.deepcopy(native[key]))
    elif patient.baseline_id=='roleplaydoh':
        if native['profile']!=patient.profile or native['principles']!=patient.principles:
            raise ValueError('profile/principles changed')
        patient.native_messages=copy.deepcopy(native['messages']);patient.last_pipeline=copy.deepcopy(native['last_pipeline'])
    else: raise ValueError('native turn recovery unsupported for this method')
    if patient.native_state()!=native: raise ValueError('native restoration is not exact')
    return {'native_state_exact':True,'accepted_prefix_patient_turns':len(by_reply),
            'next_doctor_turn':snapshot['last_turn']['doctor_turn_no'],'meeting_id':mid}


def resume_one(root,baseline,check_only=False):
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    manifest=json.loads((root/'experiment_manifest.json').read_text())
    entries=[(rid,e) for rid,e in manifest['runs'].items() if e['baseline_id']==baseline]
    if len(entries)!=1: raise ValueError('one R01 per supported method is required')
    rid,entry=entries[0];folder=root/entry['run_dir']
    if entry['repeat_id']!=1 or entry['mode']!='live': raise ValueError('not the original real R01')
    if entry['status']=='completed': return {'baseline':baseline,'already_completed':True}
    boundary=json.loads((folder/'baseline_checkpoint.json').read_text())
    snapshot=json.loads((folder/'checkpoints/latest.json').read_text())
    if len(boundary['committed_meetings'])!=11 or snapshot['session']['meeting_ordinal']!=12:
        raise ValueError('this recovery is only for the original last meeting after eleven committed sessions')
    identity=boundary['identity'];cfg=load_config(root/'frozen/doctor_config.json')
    case,intake,_,_=load_case(root/'frozen/common_case.json')
    pcfg=load_patient_config(baseline,root/f'frozen/{baseline}.json')
    if code_identity()!=identity['patient_code_sha256'] or patient_assets_identity()!=identity['patient_assets_sha256']:
        raise ValueError('frozen native code/assets changed')
    if provenance(cfg)!=snapshot['identity'] or snapshot['identity']!=identity['doctor_identity']:
        raise ValueError('frozen doctor code/config/assets changed')
    if digest(pcfg)!=identity['patient_config_sha256'] or case.sha256!=identity['case_sha256']:
        raise ValueError('frozen patient config/case changed')
    runtime=PatientLLMRuntime(pcfg['llm'],run_id=rid,ledger_path=root/'api_cost'/rid/'patient_calls.jsonl')
    patient=create_patient(baseline,pcfg,runtime=runtime,run_id=rid,run_dir=folder);patient.initialize(case)
    events=rows(folder/'traces/patient_trace.jsonl')
    checks=restore_patient(patient,boundary,snapshot,events)
    if check_only: return {'baseline':baseline,**checks}
    backup=folder/'recovery/host_reboot_20261014';backup.mkdir(parents=True,exist_ok=False)
    for name in ['checkpoints/latest.json','baseline_checkpoint.json','run_timing.json','traces/patient_trace.jsonl','traces/doctor_trace.jsonl']:
        p=folder/name;target=backup/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(p.read_bytes())
    druntime=LLMRuntime(cfg);druntime.bind_accounting_scope(rid,root)
    from modules.model.api_cost import configure_tracking
    configure_tracking(rid,phase='simulation',experiment_data_root=root,rebuild=False)
    doctor=DoctorAdapter(cfg,druntime,run_dir=folder,run_id=rid,resume=True)
    if [r.meeting_id for r in doctor.results]!=boundary['committed_meetings'] or set(doctor.history.records)!=set(boundary['committed_meetings']):
        raise ValueError('doctor/patient/history boundary mismatch')
    # Compose the unchanged driver's accounting and commit methods. Its normal
    # constructor intentionally accepts only closed boundaries.
    driver=object.__new__(BaselineExperimentDriver)
    driver.doctor=doctor;driver.patient=patient;driver.run_dir=folder;driver.repeat_id=1
    driver.start_at=datetime.fromisoformat(identity['start_at']);driver.committed=list(boundary['committed_meetings'])
    driver.accounting_root=root;driver.identity=identity
    cost_context={'case_id':case.case_id,'baseline_id':baseline,'repeat_id':1}
    runtime.bind_accounting_scope(root,**cost_context);druntime.set_accounting_context(**cost_context)
    mid=checks['meeting_id'];header=patient.session;directory=folder/'sessions'/f"meeting_{header['meeting_ordinal']:03d}"
    druntime.set_accounting_context(meeting_id=mid,meeting_ordinal=header['meeting_ordinal'],
                                   cbt_session_id=snapshot['session']['cbt_session_id'])
    timing=json.loads((folder/'run_timing.json').read_text());calls=rows(root/'api_cost'/rid/'calls.jsonl')
    attempts=rows(root/'api_cost'/rid/'attempts_started.jsonl')
    last_observed=max([c['response_received_at'] for c in calls]+[a['request_started_at'] for a in attempts])
    last_ts=datetime.fromisoformat(last_observed)
    for old in timing['segments']:
        if old['status']=='running': old.update(status='host_reboot_interrupted',ended_at=last_observed,
            elapsed_seconds=(last_ts-datetime.fromisoformat(old['started_at'])).total_seconds(),elapsed_is_lower_bound=True)
    session_timing=next(t for t in timing['sessions'] if t['meeting_id']==mid)
    before_seconds=(last_ts-datetime.fromisoformat(session_timing['started_at'])).total_seconds()
    started=datetime.now(timezone.utc);clock=time.monotonic()
    segment={'started_at':started.isoformat(),'status':'running','recovery':'exact_recorded_native_state'}
    timing['segments'].append(segment)
    atomic_json(folder/'run_timing.json',timing)
    atomic_json(backup/'recovery_manifest.json',{**checks,'last_observed_before_reboot':last_observed,
        'recovery_started_at':started.isoformat(),'preserved_all_accepted_speech':True,'identity':identity,
        'partial_uncommitted_auxiliary_calls':'kept in financial/patient ledgers; not fabricated as accepted speech'})
    driver._manifest('running',requested_max_meetings=12)
    turn=doctor.last_turn
    generations={f"{mid}_p{i+1}":v['turn'] for i,v in enumerate(patient.responses.values())}
    while turn.await_patient_reply:
        spoken=driver._spoken_doctor(turn)
        runtime.input_context={'public_calendar':header,'doctor_message_id':spoken.message_id,
            'patient_readable_history_policy':patient.history_policy,
            'earlier_spoken_doctor_ids':[m['message_id'] for m in patient.messages if m['role']=='doctor']}
        reply=patient.respond(spoken);pid=f'{mid}_p{turn.doctor_turn_no}';generations[pid]=asdict(reply)
        turn=doctor.respond(PatientMessage(reply.content,pid));driver._save_trace()
    result=doctor.end_session()
    public=[{'message_id':m['message_id'],'role':m['role'],'content':m['text']} for m in result.transcript]
    close={'meeting_id':mid,'messages':public,'reason':result.close_reason};p_result=patient.end_session(close)
    standard={'schema_version':'baseline-transcript-v1','run_id':rid,'case_id':case.case_id,'baseline_id':baseline,
        'variant_id':pcfg['variant_id'],'repeat_id':1,'meeting_id':mid,'meeting_ordinal':header['meeting_ordinal'],
        'cbt_session_id':result.cbt_session_before,'started_at':header['start_at'],'patient':intake.name,'doctor':cfg['doctor']['name'],
        'runtime_kind':{'doctor':'live','patient':'live'},
        'messages':[{**m,'message_ordinal':i,'loop_no':source['loop_no'],'accepted':True,
            'patient_generation':generations.get(m['message_id'])} for i,(m,source) in enumerate(zip(public,result.transcript),1)],
        'termination':{'reason':result.close_reason,'status':'completed','transition_action':result.transition_action,
            'next_cbt_session_id':result.next_cbt_session_id,'treatment_completed':result.treatment_completed},
        'source':result.artifact_refs['transcript'],'recovery':checks}
    atomic_json(directory/'standardized_transcript.json',standard);atomic_json(directory/'patient_state_end.json',patient.export_state())
    atomic_json(directory/'patient_session_result.json',p_result)
    write_jsonl(directory/'patient_readable_history.jsonl',[c for c in runtime.calls if c['meeting_id']==mid]+
        [{'purpose':'public_session_close','messages':public,'model_call':False}])
    driver.committed.append(mid)
    atomic_json(folder/'baseline_checkpoint.json',{'schema_version':1,'identity':identity,'committed_meetings':driver.committed,'patient_state':patient.export_state()})
    driver._save_trace()
    elapsed=time.monotonic()-clock;ended=datetime.now(timezone.utc).isoformat()
    session_timing.update(status='completed',ended_at=ended,elapsed_seconds=before_seconds+elapsed,
        elapsed_is_lower_bound=True,recovery_seconds=elapsed,unobserved_gap_seconds=(started-last_ts).total_seconds())
    segment.update(status='completed',ended_at=ended,elapsed_seconds=elapsed);atomic_json(folder/'run_timing.json',timing)
    driver._manifest('completed',requested_max_meetings=12,actual_meetings=len(driver.committed),treatment_completed=result.treatment_completed)
    entry.update(status='completed',completed_meetings=len(driver.committed),recovered_from_host_reboot=True)
    from runshells.simulation.run_patient_baseline_study import update_registration
    update_registration(root,rid,entry)
    first=min(c['request_started_at'] for c in calls)
    active=sum(t['elapsed_seconds'] for t in timing['segments'])
    outcome={'baseline_id':baseline,'repeat_id':1,'returncode':0,'started_at':first,'ended_at':ended,
        'elapsed_seconds':(datetime.fromisoformat(ended)-datetime.fromisoformat(first)).total_seconds(),
        'active_seconds_lower_bound':active,'elapsed_includes_unobserved_host_downtime':True,
        'recovery_seconds':elapsed,'preserved_patient_prefix_turns':checks['accepted_prefix_patient_turns']}
    atomic_json(root/'process_outcomes'/f'{baseline}_r01.json',outcome)
    return outcome


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--experiment',required=True,type=Path)
    parser.add_argument('--baseline',choices=['patientact','roleplaydoh','all'],default='all');parser.add_argument('--check-only',action='store_true')
    args=parser.parse_args();root=args.experiment.resolve()
    if args.baseline!='all' or args.check_only:
        for b in ('patientact','roleplaydoh') if args.baseline=='all' else [args.baseline]:
            print(json.dumps(resume_one(root,b,args.check_only),ensure_ascii=False),flush=True)
        return 0
    def run(b):
        with (root/'logs'/f'{b}_r01_recovery.log').open('w') as log:
            return subprocess.run([sys.executable,str(Path(__file__).resolve()),'--experiment',str(root),'--baseline',b],
                cwd=ROOT,stdout=log,stderr=subprocess.STDOUT).returncode
    with ThreadPoolExecutor(max_workers=2) as pool: outcomes=list(pool.map(run,['patientact','roleplaydoh']))
    return int(any(outcomes))


if __name__=='__main__': raise SystemExit(main())
