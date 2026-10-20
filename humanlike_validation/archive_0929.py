"""Re-evaluate G1/G4/G7 archives using the exact frozen R02 scoring code.

Preparation is read-only with respect to archives/R02 and never calls an API.
Only archive IO/identity adaptation is new; prompts, schema and scoring are copied.
"""
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys

from humanlike_validation.deepseek_judge import read, save, sha, verify_bundle
from humanlike_validation import static_profile_v6 as static
from humanlike_validation import longitudinal_case_fidelity as long
from humanlike_validation import psyche_state_expression as state
from humanlike_validation.static_profile_recovery import build_pool

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT/'humanlike_outputs/deepseek_judge/r02_20261015/bundle'
DEST = ROOT/'humanlike_outputs/deepseek_judge/0929_g1_g4_g7_20261016'
PRIVATE = ROOT/'humanlike_outputs/deepseek_judge_private/0929_g1_g4_g7_20261016'


def align_cbt_rows(sessions, rows):
    """Match accepted generation-bound rows by exact time AND speech, once only."""
    index = defaultdict(list)
    for row in rows:
        stamp = datetime.fromisoformat(row['accepted_at']).replace(tzinfo=None).isoformat()
        index[(stamp, row['patient_text'])].append(row)
    result, used = [], set()
    for ordinal, session in enumerate(sessions, 1):
        stamp = datetime.fromisoformat(session['started_at']).replace(tzinfo=None).isoformat()
        for number, msg in enumerate(session['messages'], 1):
            if msg['role'] != 'patient':
                continue
            matches = index[(stamp, msg['content'])]
            if len(matches) != 1 or matches[0]['message_id'] in used:
                raise ValueError('missing/ambiguous accepted pre-state binding')
            row = dict(matches[0]); used.add(row['message_id'])
            row.update(session_id=session['meeting'], session_order=ordinal)
            result.append(row)
    return result


def prepare(output=DEST, private=PRIVATE):
    bundle, private = Path(output)/'bundle', Path(private)
    if bundle.exists() or private.exists():
        raise FileExistsError('choose fresh archive output/private paths; never overwrite')
    verify_bundle(TEMPLATE)
    plan, by_run = static.discover_complete_study(ROOT/'results/experiment_data/batch_state', ROOT/'results/checkpoints')
    facts = static.load_fact_table()
    if facts != read(TEMPLATE/'support/study.json')['static_fact_table']:
        raise ValueError('Static fact table differs from R02')
    samples = static.prepare_study(plan, ROOT/'results/checkpoints', build_pool(ROOT/'frontend/static/assets/village/agents'), facts, seed=42)
    names = sorted(by_run); random.Random(20261016).shuffle(names)
    aliases = {name: f'H{i:03d}' for i, name in enumerate(names, 1)}
    mapping = {aliases[p['run']]: p for p in plan}
    sessions, long_runs, state_rows, provenance = [], {}, [], {}
    expected_catalog = next(iter(read(TEMPLATE/'support/study.json')['longitudinal'].values()))['catalog']
    for item in plan:
        name = item['run']; alias = aliases[name]; run = ROOT/'results/checkpoints'/name
        ordered = list(by_run[name].values())
        snapshot_path, snapshot = long.latest_snapshot(run)
        meta = read(ROOT/'results/experiment_data'/name/'trial_meta.json')
        if snapshot['step'] < meta['step'] or snapshot['intervention_state'].get('active_meetings'):
            raise ValueError('incomplete archive checkpoint')
        catalog, source_hashes = long.load_fact_catalog(Path(__file__).with_name('lin_ruoning_longitudinal_facts.json'), snapshot, '林若宁')
        if catalog != expected_catalog:
            raise ValueError('Longitudinal facts differ from R02')
        # A semantic catalog audit is required for EVERY group, not just G1.
        audit_dir = private/'state_audits'/alias
        audit_dir.mkdir(parents=True)
        stability = state.audit_stage_semantics({item['repeat']: run}, audit_dir)
        native, native_audit = state.extract_run(run, item['repeat'])
        selected = align_cbt_rows(ordered, native)
        turns = []
        selected_by_key = {(r['accepted_at'], r['patient_text']): r for r in selected}
        state_for_run = []
        source_sessions = []
        for ordinal, session in enumerate(ordered, 1):
            mid = f'{alias}_meeting_{ordinal:03d}'
            messages = []
            last_key, window = None, 0
            stamp = datetime.fromisoformat(session['started_at']).replace(tzinfo=None).isoformat()
            for number, msg in enumerate(session['messages'], 1):
                msgid = f'{mid}_{number:03d}'
                messages.append({'message_id': msgid, 'message_ordinal': number, **msg})
                if msg['role'] != 'patient':
                    continue
                turns.append({'id': f'T{len(turns)+1:04d}', 'time': datetime.fromisoformat(session['started_at']).strftime('%Y%m%d-%H:%M'),
                    'context': 'cbt', 'session': mid, 'text': msg['content'], 'message_id': msgid,
                    'meeting_ordinal': ordinal, 'source': f'transcripts/{alias}.json#/{mid}/{msgid}'})
                r = dict(selected_by_key[(stamp, msg['content'])])
                key = (r['stage_label'], r['stage_summary'])
                if key != last_key:
                    window += 1
                last_key = key
                clean = {k: r[k] for k in ('stage_id', 'stage_label', 'stage_summary', 'patient_text', 'doctor_before', 'patient_before', 'alignment_status')}
                clean.update(id=f'{alias}:{msgid}', repeat=item['repeat'], run=alias, message_id=msgid,
                    session_id=mid, session_order=ordinal, ordinal=number, stage_window_id=f'{mid}:window:{window:04d}')
                state_for_run.append(clean)
            sessions.append({'run_id': alias, 'meeting_id': mid, 'meeting_ordinal': ordinal, 'started_at': session['started_at'], 'messages': messages})
            source_sessions.append({'meeting': session['meeting'], 'cbt_session': session['cbt_session'], 'source': session['source'], 'sha256': sha(Path(session['source']))})
        state_rows.extend(state_for_run)
        long_runs[alias] = {'turns': turns, 'catalog': catalog}
        save(audit_dir/'accepted_cbt_bindings.json', selected)
        provenance[alias] = {'run': name, 'snapshot': str(snapshot_path), 'snapshot_sha256': sha(snapshot_path),
            'state_file_sha256': sha(Path(item['state_file'])), 'sessions': source_sessions,
            'case_source_hashes': source_hashes, 'native_state_audit': native_audit,
            'stage_semantic_drifts': stability['total_semantic_drifts'], 'cbt_accepted': len(turns),
            'cbt_pre_state_aligned': sum(r['alignment_status']=='aligned' for r in state_for_run)}
        print(json.dumps({'prepared': alias, 'group': item['condition'], 'repeat': item['repeat'], 'cbt_turns': len(turns), 'aligned': provenance[alias]['cbt_pre_state_aligned']}, ensure_ascii=False), flush=True)
    static_samples = []
    for index, s in enumerate(samples, 1):
        clean = {k: s[k] for k in ('field', 'gt', 'gt_label', 'candidates', 'dialogue', 'repeat', 'session_number', 'prompt')}
        clean.update(sample_id=f'SP{index:04d}', run=aliases[s['run']], condition=aliases[s['run']])
        static_samples.append(clean)
    data = {'sessions': sessions, 'static_samples': static_samples, 'static_fact_table': facts, 'longitudinal': long_runs, 'state_rows': state_rows,
        'reference_sessions': read(TEMPLATE/'support/study.json')['reference_sessions']}
    # Copy frozen scorer and protocols; never regenerate them from current code.
    template_manifest = read(TEMPLATE/'BUNDLE_MANIFEST.json')
    for relative in template_manifest['immutable_artifacts_sha256']:
        if relative.startswith(('transcripts/', 'ptc_emotion/batches/', 'static_profile/batches/', 'longitudinal/batches/', 'state_expression/batches/')):
            continue
        if relative in ('support/study.json', 'execution_scope.json', 'README.md', 'run_judge.py') or relative.endswith(('eligibility.json', 'availability.json')):
            continue
        dest = bundle/relative; dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(TEMPLATE/relative, dest)
    shutil.copyfile(Path(__file__).with_name('deepseek_judge.py'), bundle/'run_judge.py')
    save(bundle/'support/study.json', data)
    save(private/'identity_map.json', mapping); save(private/'source_provenance.json', provenance)
    (bundle/'outputs').mkdir(exist_ok=True)
    save(bundle/'ptc_emotion/eligibility.json', [{'run': s['run_id'], 'session_id': s['meeting_id'], 'patient_turns': sum(m['role']=='patient' for m in s['messages']), 'first8_eligible': sum(m['role']=='patient' for m in s['messages'])>=8} for s in sessions])
    save(bundle/'state_expression/availability.json', [{'run': a, 'accepted': len(long_runs[a]['turns']), 'aligned_pre_state': sum(r['run']==a and r['alignment_status']=='aligned' for r in state_rows)} for a in sorted(mapping)])
    for alias in sorted(mapping):
        save(bundle/'transcripts'/f'{alias}.json', [s for s in sessions if s['run_id']==alias])
    audit = {k: 'pass' for k in ('completion', 'transcripts', 'case_facts', 'pre_state_alignment')}
    audit.update(scope='G1/G4/G7 x5; accepted CBT consultations only; no new simulation',
        runs=len(mapping), sessions=len(sessions), patient_turns=len(state_rows), aligned=sum(r['alignment_status']=='aligned' for r in state_rows),
        all_state_rows_have_native_binding=True, frozen_r02_bundle_manifest_sha256=sha(TEMPLATE/'BUNDLE_MANIFEST.json'),
        static_candidates='Original 0929 v6 seed42 schedule, not resampled by results; same four-choice procedure, not paired R02 items',
        source_provenance_sha256=sha(private/'source_provenance.json'))
    save(bundle/'archive_input_audit.json', audit)
    save(bundle/'execution_scope.json', {'scope_type': 'historical_archive_reevaluation', 'source_experiment': '0929_g1_g4_g7', 'audit_sha256': sha(bundle/'archive_input_audit.json')})
    (bundle/'README.md').write_text('# 0929 同 R02 Judge 重评\n\nG1/G4/G7各5个已完成存档，只评180场CBT；不生成新对话。advance.py、support评分函数和四套protocol逐字复制冻结R02。新run_judge仅增加历史档案完整性门禁，不假称历史Doctor已通过新baseline协议审查。真实名称/来源与逐字pre-state绑定在包外private目录。Static保留原0929 v6 seed42候选；不重抽有效输出或修复失败评分。ESC独立重标原52场416条，并核对实际Judge fingerprint与R02。\n\n执行：python run_judge.py run --bundle . --execute --workers 8；完成：python run_judge.py compare --bundle .。\n', encoding='utf-8')
    counts = {'sessions': len(sessions), 'patient_turns': len(state_rows), 'static_samples': len(static_samples), 'state_rows': len(state_rows), 'blind_runs': len(mapping)}
    # Explicit identifiers must never reach the Judge payload.
    public_text = json.dumps(data, ensure_ascii=False)
    if any(n in public_text for n in names) or any(f'G{g}_R' in public_text for g in (1,4,7)):
        raise ValueError('archive identity leaked')
    artifacts = {str(p.relative_to(bundle)): sha(p) for p in bundle.rglob('*') if p.is_file() and 'outputs' not in p.relative_to(bundle).parts}
    save(bundle/'BUNDLE_MANIFEST.json', {'schema_version':1, 'source_scope':'historical accepted CBT dialogues', 'counts': counts, 'immutable_artifacts_sha256': artifacts, 'judge_backend':'deepseek_no_think_v1', 'generation_api_called':False})
    verify_bundle(bundle)
    subprocess.run([sys.executable, '-B', str(bundle/'advance.py')], check=True)
    return counts


if __name__ == '__main__':
    print(json.dumps(prepare(), ensure_ascii=False))
