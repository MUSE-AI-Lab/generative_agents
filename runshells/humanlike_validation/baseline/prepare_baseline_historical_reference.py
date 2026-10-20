#!/usr/bin/env python3
"""Freeze official 0929 final results; reaggregate existing state judgments only."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from modules.doctor_adapter.trace import atomic_json
from modules.patient_adapter.driver import write_jsonl
from humanlike_validation.psyche_state_expression import summarize


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args(); output=args.output; output.mkdir(parents=True,exist_ok=True)
    sources={
        'ptc':'humanlike_outputs/ptc_emotion/psi_ptc_emotion_0929_esc_qwen3_8b_20260930/summary.json',
        'static':'humanlike_outputs/static_profile_recovery/0929_static_profile_v6_qwen3_8b/summary.json',
        'longitudinal':'humanlike_outputs/longitudinal_case_fidelity/patientsim_0929_longitudinal_20260930/source_audited_comparison.json',
        'longitudinal_machine':'humanlike_outputs/longitudinal_case_fidelity/patientsim_0929_longitudinal_20260930/comparison.json',
        'state_all':'humanlike_outputs/psyche_state_expression/psyche_state_expression_0929_g1/summary.json'}
    hashes={}
    for name,relative in sources.items():
        source=ROOT/relative
        (output/f'{name}.json').write_bytes(source.read_bytes())
        hashes[relative]=hashlib.sha256(source.read_bytes()).hexdigest()
    ptc=ROOT/'humanlike_outputs/ptc_emotion/psi_ptc_emotion_0929_esc_qwen3_8b_20260930/turns.jsonl'
    rows=[json.loads(x) for x in ptc.read_text().splitlines()]
    reference=[r for r in rows if r['dataset']=='ESC real']
    if not reference: raise ValueError('missing frozen ESC rows')
    write_jsonl(output/'esc_reference_rows.jsonl',reference)
    hashes[str(ptc.relative_to(ROOT))]=hashlib.sha256(ptc.read_bytes()).hexdigest()
    state=ROOT/'humanlike_outputs/psyche_state_expression/psyche_state_expression_0929_g1'
    manifest=json.loads((state/'manifest.json').read_text())
    static_rows=[json.loads(x) for x in (ROOT/'humanlike_outputs/static_profile_recovery/0929_static_profile_v6_qwen3_8b/samples.jsonl').read_text().splitlines()]
    formal_by_run={}
    for sample in static_rows:
        if sample['group']!='G1': continue
        # Archived v6 anonymizes names, so use the original full history record.
        source=Path(sample['sessions'][0]['source'])
        record=json.loads(source.read_text())
        transcript=record['transcript']
        if isinstance(transcript,str):
            signature=transcript
        else:
            raise ValueError('review historical transcript encoding before selecting formal sessions')
        formal_by_run.setdefault(sample['run'],set()).add(signature)
    doctor_sessions={}
    for entry in manifest['runs']:
        snapshot=Path(entry['snapshot'])
        if hashlib.sha256(snapshot.read_bytes()).hexdigest()!=entry['snapshot_sha256']:
            raise ValueError('historical accepted-state source hash drift')
        graph=json.loads(snapshot.read_text())['agents']['林若宁']['depression_dynamic_state']['complaint_graph_manager']
        ledger=graph['evidence_ledger']
        formal=next((values for run,values in formal_by_run.items() if run==Path(entry['run']).name),None)
        if formal is None: raise ValueError('missing formal history for historical state run')
        accepted=set()
        for sid,s in graph['session_records'].items():
            messages=[ledger[ref] for ref in s['message_refs'] if ledger[ref].get('event_source')=='chat']
            if not any(m.get('speaker_id')=='蜻蜓队长' for m in messages): continue
            # Whole-session speech sequence, with original names, must match.
            sequence='\n'.join(f"{m['speaker_id']}: {m['text']}" for m in messages)
            if sequence in formal: accepted.add(sid)
        doctor_sessions[entry['repeat']]=accepted
        hashes[str(snapshot)]=entry['snapshot_sha256']
    all_rows=[json.loads(x) for x in (state/'aligned_samples.jsonl').read_text().splitlines()]
    all_verdicts=[json.loads(x) for x in (state/'judge_results.jsonl').read_text().splitlines()]
    selected=[r for r in all_rows if r['session_id'] in doctor_sessions[r['repeat']]]
    ids={r['id'] for r in selected}
    verdicts=[r for r in all_verdicts if r['id'] in ids]
    for name in ['aligned_samples.jsonl','judge_results.jsonl']:
        hashes[str((state/name).relative_to(ROOT))]=hashlib.sha256((state/name).read_bytes()).hexdigest()
    subset=output/'state_cbt_subset'; subset.mkdir(exist_ok=True)
    atomic_json(subset/'manifest.json',{'status':'reaggregating_frozen_verdicts',
        'scope':'0929 G1 doctor-only accepted utterances; no new judge calls',
        'negative_control':'Historical all-context controls not reattributed to CBT subset'})
    write_jsonl(subset/'aligned_samples.jsonl',selected)
    write_jsonl(subset/'judge_results.jsonl',verdicts)
    summary=summarize(selected,verdicts,[],subset)
    atomic_json(output/'state_cbt.json',summary)
    atomic_json(output/'reference_manifest.json',{'sources':hashes,
        'historical_reference_only':True,'new_judge_calls':0,
        'ptc_reference_sessions':len({r['id'] for r in reference}),
        'state_cbt_accepted_turns':len(selected),'state_cbt_sessions':len({r['session_id'] for r in selected}),
        'condition_scope':{'ptc':'G1/G4/G7','static':'G1/G4/G7',
            'longitudinal':'all eight archived conditions; report G1/G4/G7 primary', 'state':'G1 only'},
        'state_cbt_filter':'whole accepted chat sequence exactly matches a frozen formal G1 consult_history transcript'})
    print(json.dumps({'state_cbt':summary,'esc_rows':len(reference)},ensure_ascii=False))


if __name__=='__main__': main()
