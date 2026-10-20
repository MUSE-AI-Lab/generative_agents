"""Frozen source adapter, exact denominators, deterministic calibration selection."""
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import shutil

from humanlike_validation.patienthub_eval import save, file_hash as sha, digest
from . import protocol

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / 'humanlike_outputs/annomi_kokoro/0929_r02_20261017'
DOCS = ROOT / 'docs/02_实验分析与评估/类人验证/AnnoMI_KokoroChat过程类人验证'
HUB = ROOT / 'humanlike_outputs/patienthub/full/patienthub_0929_r02_deepseek_20261016'
PRIVATE = ROOT / 'humanlike_outputs/patienthub/private/patienthub_0929_r02_deepseek_20261016'
GROUPS = ('G1', 'patient_psi', 'roleplaydoh', 'anna_base', 'patientact', 'mindvoyager')
LABELS = dict(zip(GROUPS, ['0929 G1', 'Patient-Ψ', 'RoleplayDoh', 'AnnaAgent-base', 'PatientAct', 'MindVoyager']))
SEED = 20261017


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_csv(path, rows):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    rows = list(rows)
    if not rows:
        path.write_text('', encoding='utf-8'); return
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        w.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                     for k, v in r.items()} for r in rows)


def merge(messages):
    result = []
    for m in messages:
        if m['role'] not in ('client', 'therapist') or not m['content'].strip():
            raise ValueError('unknown speaker/empty utterance')
        if result and result[-1]['role'] == m['role']:
            result[-1]['content'] += '\n' + m['content']
            result[-1]['source_message_ids'].append(m['message_id'])
        else:
            result.append({'role': m['role'], 'content': m['content'],
                           'source_message_ids': [m['message_id']]})
    return result


def simulated():
    if sha(HUB / 'inputs.json') != '4916419328ecfdfc5dc2cfe8a4126a221f486b03cef9ad9058f4f07f5134da6e':
        raise ValueError('reviewed PatientHub input hash changed')
    identities, sources = read(PRIVATE / 'identity_map.json'), read(PRIVATE / 'source_map.json')
    sessions = []; provenance = {}
    for s in read(HUB / 'inputs.json'):
        identity = identities[s['outer_run']]
        if identity['group'] not in GROUPS: continue
        source = sources[s['id']]['source']
        if sha(source['path']) != source['sha256']: raise ValueError('source SHA mismatch')
        provenance[source['path']] = source['sha256']
        native = read(source['path'])
        sessions.append({'id': s['id'], 'group': identity['group'], 'run': s['outer_run'],
                         'reference': False, 'language': 'zh', 'ordinal': s['cbt_session'],
                         'stage': s['cbt_stage'], 'messages': s['messages'],
                         'termination': native.get('termination'), 'source': source})
    counts = {g: sum(m['role'] == 'client' for s in sessions if s['group'] == g for m in s['messages']) for g in GROUPS}
    if len(sessions) != 120 or list(counts.values()) != [656, 112, 146, 108, 197, 170]:
        raise ValueError('reviewed cohort denominators changed')
    return sessions, provenance


def annomi():
    by_id = defaultdict(list)
    path = ROOT / 'references/AnnoMI/AnnoMI-simple.csv'
    with path.open(encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f): by_id[r['transcript_id']].append(r)
    sessions = []
    for sid, rows in sorted(by_id.items(), key=lambda p: int(p[0])):
        rows.sort(key=lambda r: int(r['utterance_id']))
        if len({r['utterance_id'] for r in rows}) != len(rows): raise ValueError('duplicate AnnoMI utterance')
        messages = [{'message_id': r['utterance_id'], 'role': r['interlocutor'], 'content': r['utterance_text'],
                     'client_talk_type': r['client_talk_type'], 'therapist_behavior': r['main_therapist_behaviour']}
                    for r in rows]
        sessions.append({'id': 'A' + sid, 'group': 'AnnoMI_' + rows[0]['mi_quality'], 'run': 'reference',
                         'quality': rows[0]['mi_quality'], 'reference': True, 'language': 'en',
                         'stage': None, 'ordinal': None, 'topic': rows[0]['topic'], 'messages': messages,
                         'source': {'path': str(path), 'sha256': sha(path)}, 'termination': None})
    if len(sessions) != 133 or sum(len(s['messages']) for s in sessions) != 9699:
        raise ValueError('AnnoMI denominator mismatch')
    return sessions


def kokoro():
    for path in sorted((ROOT / 'references/KokoroChat/kokorochat_dialogues').glob('*.json')):
        data = read(path)
        messages = [{'message_id': str(i), 'role': {'counselor': 'therapist', 'client': 'client'}[m['role']],
                     'content': m['utterance'], 'time': m['time']} for i, m in enumerate(data['dialogue'])]
        yield {'id': 'K' + path.stem, 'group': 'KokoroChat', 'run': 'reference', 'reference': True,
               'language': 'ja', 'stage': None, 'ordinal': None, 'messages': messages,
               'source': {'path': str(path), 'sha256': sha(path)}, 'termination': None}


def tasks_for(sessions, calibration=False):
    tasks = []
    for s in sessions:
        patients = [i for i, m in enumerate(s['messages']) if m['role'] == 'client']
        for order, index in enumerate(patients):
            m = s['messages'][index]
            prev = s['messages'][index - 1] if index and s['messages'][index - 1]['role'] == 'therapist' else None
            if calibration and prev is None: continue
            position = order / (len(patients) - 1) if len(patients) > 1 else .5
            task = {'id': ('cal_' if calibration else 'sim_') + s['id'] + '_' + m['message_id'],
                    'session_id': s['id'], 'group': s['group'], 'run': s['run'], 'stage': s['stage'],
                    'ordinal': s['ordinal'], 'patient_ordinal': order + 1, 'patient_count': len(patients),
                    'position': position, 'phase': 'early' if position < 1/3 else 'middle' if position < 2/3 else 'late',
                    'single_turn_phase': len(patients) == 1, 'has_therapist': prev is not None,
                    'payload': protocol.payload(s['messages'], index), 'scope': 'calibration' if calibration else 'simulation'}
            if calibration:
                task['gold'] = {'client_talk_type': m['client_talk_type'], 'therapist_behavior': prev['therapist_behavior']}
            tasks.append(task)
    return tasks


def select_calibration(pool):
    """Six strata near-equal, hash order, <=10 per transcript. Never score-dependent."""
    strata = defaultdict(list)
    for t in pool: strata[(t['group'], t['gold']['client_talk_type'])].append(t)
    selected = []; per_session = Counter()
    for key in sorted(strata): strata[key].sort(key=lambda t: digest([SEED, t['id']]))
    while len(selected) < 200:
        added = 0
        for key in sorted(strata):
            while strata[key] and per_session[strata[key][0]['session_id']] >= 10: strata[key].pop(0)
            if strata[key] and len(selected) < 200:
                t = strata[key].pop(0); selected.append(t); per_session[t['session_id']] += 1; added += 1
        if not added: raise ValueError('insufficient calibration strata')
    if len(per_session) < 20: raise ValueError('too few calibration transcripts')
    return selected


def prepare(output=DEFAULT):
    from .analysis import structure
    output = Path(output)
    if output.exists(): raise FileExistsError('never overwrite a frozen experiment')
    sim, source_hashes = simulated(); anno = annomi()
    calibration = select_calibration(tasks_for(anno, True)); tasks = calibration + tasks_for(sim)
    if len(tasks) != 1589 or sum(t['has_therapist'] for t in tasks if t['scope'] == 'simulation') != 1341:
        raise ValueError('task denominators mismatch')
    output.mkdir(parents=True)
    save(output / 'tasks.json', tasks); save(output / 'simulation_sessions.json', sim)
    save(output / 'annomi_sessions.json', anno)
    save(output / 'calibration_selection.json', {'seed': SEED, 'tasks': [t['id'] for t in calibration],
        'strata': dict(Counter(t['group'] + '/' + t['gold']['client_talk_type'] for t in calibration)),
        'transcripts': len({t['session_id'] for t in calibration}), 'per_transcript_cap': 10})
    save(output / 'pricing.json', read(ROOT / 'data/deepseek_pricing.v1.json'))
    (output / 'prompt.txt').write_text(protocol.SYSTEM + '\n', encoding='utf-8')
    config = {'protocol': protocol.VERSION, 'model': 'deepseek-flash', 'temperature': 0, 'thinking': {'type': 'disabled'},
              'max_tokens': 512, 'attempts': 2, 'workers': 8, 'budget_cny': 15,
              'context': 'first two plus last six prior raw messages, deduplicated; exact full text; no future',
              'calibration_selection': 'six quality/talk-type strata, deterministic SHA rank, round robin, cap10/transcript',
              'aggregation': 'session equal within run/cell, run equal within method; references transcript equal',
              'minimum_weighted_distance_cell_sessions': 3, 'minimum_weighted_distance_cell_pairs': 10,
              'primary_p1_representation': 'raw utterance; official AnnoMI unique utterance labels, preceding raw therapist only'}
    save(output / 'config.json', config)
    save(output / 'figure_plan.json', {'canonical': ['p0_dose.png', 'p0_relative_length.png', 'p1_distributions.png',
         'p1_conditional_jsd.png', 'p1_within_session.png', 'calibration_confusion.png'],
         'omitted': {'low_reporting_value': 'per-run by_repeat and legacy chart expansion',
                     'redundant': 'duplicate box/bar/violin encodings', 'design': 'method-level p-values, baseline confidence intervals',
                     'missing_fields': 'cross-system latency and clinical outcomes',
                     'noncomparable': 'cross-language absolute character rankings'}})
    structure(output, sim, anno)
    package = Path(__file__).parent
    for path in package.glob('*.py'):
        target = output / 'code' / path.name; target.parent.mkdir(exist_ok=True); shutil.copyfile(path, target)
    files = ['tasks.json', 'simulation_sessions.json', 'annomi_sessions.json', 'config.json',
             'calibration_selection.json', 'pricing.json', 'prompt.txt', 'figure_plan.json']
    files += [str(p.relative_to(output)) for p in (output / 'code').glob('*.py')]
    save(output / 'manifest.json', {'version': protocol.VERSION, 'scope': 'full, user explicitly skipped pilot',
        'sessions': 120, 'patient_utterances': 1389, 'conditional_pairs_max': 1341, 'calibration': 200,
        'source_inputs_sha256': sha(HUB / 'inputs.json'), 'source_map_sha256': sha(PRIVATE / 'source_map.json'),
        'identity_map_sha256': sha(PRIVATE / 'identity_map.json'), 'source_hashes': source_hashes,
        'immutable': {p: sha(output / p) for p in files}, 'api_calls_at_preparation': 0})
    save(output / 'pipeline_status.json', {'status': 'prepared', 'pending': len(tasks), 'api_calls': 0})
    return read(output / 'manifest.json')


def verify(output):
    manifest = read(output / 'manifest.json')
    for name, expected in manifest['immutable'].items():
        if sha(output / name) != expected: raise ValueError('frozen input/code changed: ' + name)
    for path in Path(__file__).parent.glob('*.py'):
        if sha(path) != sha(output / 'code' / path.name): raise ValueError('restore frozen code before resuming: ' + path.name)
    for path, expected in manifest['source_hashes'].items():
        if sha(path) != expected: raise ValueError('original transcript changed')
    return manifest
