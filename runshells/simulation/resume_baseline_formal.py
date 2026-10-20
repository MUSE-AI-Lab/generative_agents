#!/usr/bin/env python3
"""Resume an identified formal run using exact receipts, including first meeting.

Offline replay verifies native state/RNG and original accepted text; it never
requests a model or an embedding. New generation starts only after that prefix.
"""
from __future__ import annotations
import argparse
import copy
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter.context import digest, load_config, provenance
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.case_mapping import load_case
from modules.patient_adapter.contracts import SpokenMessage
from modules.patient_adapter.driver import BaselineExperimentDriver, code_identity, patient_assets_identity
from modules.patient_adapter.registry import create_patient, load_patient_config
from runshells.simulation.resume_baseline_r02 import ReceiptReplay, finish_active
from runshells.simulation.run_patient_baseline_study import patient_runtime_for, update_registration


def read(path):return json.loads(Path(path).read_text())
def rows(path):return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()] if Path(path).exists() else []


class ExactReplay(ReceiptReplay):
    kind = 'live'
    def __init__(self,records,config):
        super().__init__(records,config)
        self.meeting_id='';self.input_context={}
    def route_for(self,purpose):return self.config['purpose_routes'][purpose]
    def model_for(self,purpose):return self.config['routes'][self.route_for(purpose)]['model']


class RecordedMemory:
    """Return actual old retrieval receipts, never synthesize search results."""
    def __init__(self,records):self.records=copy.deepcopy(records);self.index=0
    def index_case(self,**kwargs):return 0  # already persisted by original run
    def search(self,text,*,seeker_id,top_k):
        from modules.patient_adapter.compat.anna_dynamic.memory.models import MemoryHit
        if self.index>=len(self.records):raise ValueError('missing original Anna retrieval receipt')
        record=self.records[self.index];self.index+=1
        if record['query']!=text or any(h['seeker_id']!=seeker_id for h in record['hits']):
            raise ValueError('Anna query/owner differs from original receipt')
        if len(record['hits'])>top_k:raise ValueError('original retrieval exceeds native top_k')
        return [MemoryHit(**h) for h in record['hits']]
    @staticmethod
    def format_hits(hits):
        from modules.patient_adapter.compat.anna_dynamic.memory.store import LanceMemoryStore
        return LanceMemoryStore.format_hits(None,hits)


def checked_inputs(root,run_id):
    manifest=read(root/'experiment_manifest.json');entry=manifest['runs'][run_id]
    if entry['mode']!='live':raise ValueError('only real live runs can be resumed')
    folder=root/entry['run_dir'];meta=read(folder/'baseline_run_manifest.json');identity=meta['identity']
    cfg=load_config(root/'frozen/doctor_config.json');case,intake,_,_=load_case(root/'frozen/common_case.json')
    pcfg=load_patient_config(entry['baseline_id'],root/'frozen'/f"{entry['baseline_id']}.json")
    conditions=read(root/'frozen/conditions.json');pcfg['seed']=conditions['base_seed']+entry['repeat_id']-1
    if (code_identity()!=identity['patient_code_sha256'] or patient_assets_identity()!=identity['patient_assets_sha256']
        or provenance(cfg)!=identity['doctor_identity'] or digest(pcfg)!=identity['patient_config_sha256']
        or read(folder/'resolved_patient_config.json')!=pcfg or case.sha256!=identity['case_sha256']):
        raise ValueError('run implementation/config/case/assets changed; cannot silently resume')
    boundary=read(folder/'baseline_checkpoint.json') if (folder/'baseline_checkpoint.json').exists() else None
    snapshot=read(folder/'checkpoints/latest.json')
    if snapshot['identity']!=identity['doctor_identity'] or (boundary and boundary['identity']!=identity):
        raise ValueError('checkpoint identities disagree')
    committed=boundary['committed_meetings'] if boundary else []
    if boundary is None and (snapshot['results'] or snapshot['session']['meeting_ordinal']!=1):
        raise ValueError('only the first uncommitted meeting can lack a closed boundary')
    return entry,folder,identity,cfg,case,intake,pcfg,boundary,snapshot,committed


def restore_active(patient, live_runtime, folder, boundary, snapshot, events):
    """Replay original native code and validate each recorded response/state."""
    mid=snapshot['session']['meeting_id'];header={k:snapshot['session'][k] for k in ('meeting_id','meeting_ordinal','start_at')}
    start=read(folder/'sessions'/f"meeting_{header['meeting_ordinal']:03d}"/'patient_state_start.json')
    records=[c for c in live_runtime.calls if c['meeting_id']==mid]
    replay=ExactReplay(records,live_runtime.config);patient.runtime=replay
    memory=None;recorded=None
    if patient.baseline_id=='anna_base':
        # initialize() is lazy: no DB connect or embedding request occurs.
        patient.context.runtime=replay;patient.store.runtime=replay
        if boundary:patient.load_state(boundary['patient_state'])
        memory=patient.store.store
        prior=start['native_state']['retrievals']
        final=next((e['state_after']['retrievals'] for e in reversed(events) if e['event']=='response' and e['in_reply_to'].startswith(mid+'_')),prior)
        if final[:len(prior)]!=prior:raise ValueError('Anna retrieval prefix differs from start snapshot')
        recorded=RecordedMemory(final[len(prior):]);patient.store.store=recorded
        patient.store.retrievals=copy.deepcopy(prior)
    elif boundary:patient.load_state(boundary['patient_state'])
    patient.begin_session(header)
    if patient.export_state()!=start:raise ValueError('native begin/RNG differs from original start snapshot')
    transcript=snapshot['transcript'];prefix=transcript[:-1] if transcript[-1]['role']=='doctor' else transcript
    if len(prefix)%2 or any(m['role']!=('doctor' if i%2==0 else 'patient') for i,m in enumerate(prefix)):
        raise ValueError('accepted prefix is not alternating paired speech')
    existing={e['in_reply_to']:e for e in events if e['event']=='response' and e['in_reply_to'].startswith(mid+'_')}
    regenerated=[];deferred=[]
    for d,p in zip(prefix[::2],prefix[1::2]):
        turn=patient.respond(SpokenMessage(d['message_id'],mid,'doctor',d['text']))
        if turn.content!=p['text'] or p['message_id']!=f"{mid}_p{d['loop_no']}":
            raise ValueError('receipt replay changed accepted patient speech')
        event=patient.events[-1]
        if d['message_id'] in existing:
            deferred.append((event,existing.pop(d['message_id'])))
            # Patient-Ψ returns its live message-list object in native_state.
            # The original serialized earlier events therefore contain the
            # entire last-flushed history. Compare at that same boundary;
            # each individual request is still checked against its old prompt.
            if not existing:
                if any(a!=b for a,b in deferred):raise ValueError('replayed native pre/post-state differs from original event')
                deferred=[]
        else:
            if p is not prefix[-1] or snapshot['pending_patient_id']!=p['message_id']:
                raise ValueError('only final pending patient may lack a flushed native event')
            recovered=copy.deepcopy(event);recovered['recovery']='exact_offline_replay_of_original_receipts';regenerated.append(recovered)
    if existing:raise ValueError('unpaired original response events')
    if recorded and recorded.index!=len(recorded.records):raise ValueError('unconsumed Anna memory receipts')
    patient.events=copy.deepcopy(events)+regenerated
    patient.runtime=live_runtime;live_runtime.meeting_id=mid
    if hasattr(patient,'native') and hasattr(patient.native,'chat_model'):patient.native.chat_model.runtime=live_runtime
    if patient.baseline_id=='anna_base':
        patient.store.store=memory;patient.store.runtime=live_runtime;patient.context.runtime=live_runtime
    return {'accepted_patient_turns_restored':len(prefix)//2,'native_state_exact':True,
        'offline_model_receipts_consumed':replay.index,'new_model_calls_for_accepted_prefix':0,
        'recovered_unflushed_events':len(regenerated)}


def resume_one(root,run_id,*,check_only=False,attempt=None):
    entry,folder,identity,cfg,case,intake,pcfg,boundary,snapshot,committed=checked_inputs(root,run_id)
    if entry['status']=='completed':return {'run_id':run_id,'already_completed':True}
    active=snapshot['session']['meeting_id'] not in committed
    runtime=patient_runtime_for(entry['baseline_id'],'live',pcfg,run_id,root)
    if digest(runtime.describe())!=identity['patient_effective_runtime_sha256']:raise ValueError('runtime identity differs')
    patient=create_patient(entry['baseline_id'],pcfg,runtime=runtime,run_id=run_id,run_dir=folder)
    patient.initialize(case);events=rows(folder/'traces/patient_trace.jsonl')
    checks={'run_id':run_id,'baseline_id':entry['baseline_id'],'repeat_id':entry['repeat_id'],
        'committed_before':len(committed),'accepted_transcript_sha256':digest(snapshot['transcript'])}
    if active:checks.update(restore_active(patient,runtime,folder,boundary,snapshot,events))
    if check_only:return checks
    if not attempt or not (root/'recovery'/attempt/'attempt.json').exists():raise ValueError('recorded supervisor attempt required')
    backup=folder/'recovery'/attempt;backup.mkdir(parents=True,exist_ok=False)
    for name in ('checkpoints/latest.json','baseline_checkpoint.json','run_timing.json','traces/patient_trace.jsonl',
                 'traces/doctor_trace.jsonl','baseline_run_manifest.json','run_manifest.json'):
        source=folder/name
        if source.exists():
            target=backup/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
    atomic_json(backup/'recovery_manifest.json',{**checks,'identity':identity,
        'transport_fix':'PatientAct Response uses official DeepSeek beta JSON-prefix transport v4; raw continuation and exact known prefix logged separately; original strict schema/model/thinking/per-call retry bound retained',
        'unaccepted_auxiliary_calls':'retained as receipts; may be recomputed; accepted speech never regenerated'})
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=False)
    from modules.doctor_adapter import DoctorAdapter
    from modules.doctor_adapter.llm_runtime import LLMRuntime
    from modules.model.api_cost import configure_tracking
    druntime=LLMRuntime(cfg);druntime.bind_accounting_scope(run_id,root)
    configure_tracking(run_id,phase='simulation',experiment_data_root=root,rebuild=False)
    doctor=DoctorAdapter(cfg,druntime,run_dir=folder,run_id=run_id,resume=True)
    if [r.meeting_id for r in doctor.results]!=committed or set(doctor.history.records)!=set(committed):
        raise ValueError('Doctor history/committed boundary disagree')
    if active:
        driver=object.__new__(BaselineExperimentDriver)
        driver.doctor,driver.patient,driver.run_dir=doctor,patient,folder
        driver.repeat_id=entry['repeat_id'];driver.start_at=datetime.fromisoformat(identity['start_at'])
        driver.committed=list(committed);driver.accounting_root=root;driver.identity=identity
        context={'case_id':case.case_id,'baseline_id':entry['baseline_id'],'repeat_id':entry['repeat_id']}
        runtime.bind_accounting_scope(root,**context);druntime.set_accounting_context(**context)
    else:
        driver=BaselineExperimentDriver(doctor,patient,repeat_id=entry['repeat_id'],start_at=identity['start_at'],resume=True)
        patient.events=copy.deepcopy(events)
    timing=read(folder/'run_timing.json');stopped=read(root/'recovery'/attempt/'attempt.json')['previous_generation_ended_at']
    for segment in timing['segments']:
        if segment['status']=='running':segment.update(status='interrupted',ended_at=stopped,
            elapsed_seconds=(datetime.fromisoformat(stopped)-datetime.fromisoformat(segment['started_at'])).total_seconds(),elapsed_is_lower_bound=True)
    atomic_json(folder/'run_timing.json',timing)
    entry.pop('error',None);entry.update(status='running',recovery_attempt=attempt);update_registration(root,run_id,entry)
    try:
        if active:
            driver._manifest('running',requested_max_meetings=12)
            clock=time.monotonic();started=datetime.now(timezone.utc).isoformat()
            segment={'started_at':started,'status':'running','recovery':attempt};timing['segments'].append(segment)
            atomic_json(folder/'run_timing.json',timing)
            finish_active(driver,intake,checks)
            elapsed=time.monotonic()-clock;ended=datetime.now(timezone.utc).isoformat()
            segment.update(status='completed',ended_at=ended,elapsed_seconds=elapsed)
            for row in timing['sessions']:
                if row['meeting_id']==snapshot['session']['meeting_id']:
                    old=row.get('elapsed_seconds')
                    if old is None:old=(datetime.fromisoformat(stopped)-datetime.fromisoformat(row['started_at'])).total_seconds()
                    row.update(status='completed',ended_at=ended,elapsed_seconds=old+elapsed,
                        elapsed_is_lower_bound=True,recovery_seconds=elapsed)
            atomic_json(folder/'run_timing.json',timing)
        results=driver.run(intake,12)
    except BaseException as exc:
        driver._save_trace();driver._manifest('interrupted',error=f'{type(exc).__name__}: {exc}')
        entry.update(status='interrupted',error=f'{type(exc).__name__}: {exc}');update_registration(root,run_id,entry);raise
    entry.update(status='completed',completed_meetings=len(results));update_registration(root,run_id,entry)
    return {**checks,'status':'completed','completed_meetings':len(results)}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--experiment',type=Path,required=True)
    p.add_argument('--run-id',required=True);p.add_argument('--check-only',action='store_true');p.add_argument('--attempt')
    a=p.parse_args();print(json.dumps(resume_one(a.experiment.resolve(),a.run_id,check_only=a.check_only,attempt=a.attempt),ensure_ascii=False))


if __name__=='__main__':main()
