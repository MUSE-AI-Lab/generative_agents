"""Reuse frozen accepted speech; never read historical judge results or private graphs."""
from collections import Counter
from datetime import datetime
from pathlib import Path
import re

from humanlike_validation.deepseek_judge import read, sha, digest
from .protocol import ASSETS, task

ROOT = Path(__file__).resolve().parents[3]
ARCHIVE = ROOT / 'humanlike_outputs/psychological_dynamics/0929_r02_20261018'
CASE = ROOT / 'experiments/config/patient_adapter/common_case_lrn_0929_v1.json'
DEFAULT = ROOT / 'humanlike_outputs/therapy_process/tapct_v1_0929_r02_20261019_r1'


def load_sources(archive=ARCHIVE):
    archive = Path(archive)
    manifest = read(archive/'manifest.json')
    for name in ('tasks.json', 'private/source_map.json', 'coverage.json'):
        if sha(archive/name) != manifest['immutable'][name]:
            raise ValueError('archive hash mismatch: '+name)
    old = read(archive/'tasks.json'); mapping = read(archive/'private/source_map.json')
    coverage = read(archive/'coverage.json'); cov = {r['task_id']: r for r in coverage}
    tasks = []; hashes = {str(archive/n): sha(archive/n) for n in ('manifest.json', 'tasks.json', 'private/source_map.json', 'coverage.json')}
    hashes[str(CASE)] = sha(CASE)
    frozen = read(ASSETS/'themes.v1.json')
    # Export only common patient fields, never source pointers/graphs/profiles/scales.
    patient = read(CASE)['patient']
    shared = {k: patient[k] for k in ('core_belief', 'intermediate_beliefs', 'relevant_history', 'coping_strategies')}
    shared['situation'] = patient['experiences'][0]['situation']
    for run in sorted({v['run_alias'] for v in mapping.values()}):
        sequence = sorted((t for t in old if mapping[t['id']]['run_alias'] == run), key=lambda t: mapping[t['id']]['ordinal'])
        if [mapping[t['id']]['ordinal'] for t in sequence] != list(range(1,13)):
            raise ValueError('expected 12 ordered sessions per run')
        previous = None; previous_time = None
        for t in sequence:
            ident = t['id']; meta = mapping[ident]; messages = t['current_session']['messages']
            path = Path(meta['source']['path'])
            if not path.is_file():
                # Historical absolute root mapping only; never search/choose alternative experiments.
                value = str(path); prefix = '/data/zyli/CODE/generative_agents-2/'
                if value.startswith(prefix): path = ROOT/value[len(prefix):]
            if sha(path) != meta['source']['sha256']:
                raise ValueError('raw source hash mismatch: '+str(path))
            raw = read(path); hashes[str(path)] = sha(path)
            if meta['group'] == 'G1':
                parsed = []
                for part in re.split(r'(?m)^(林若宁|蜻蜓队长):\s*', raw['transcript'])[1:]:
                    if part in ('林若宁', '蜻蜓队长'):
                        parsed.append({'role': 'patient' if part == '林若宁' else 'doctor', 'content': ''})
                    else: parsed[-1]['content'] = part.strip()
                expected = [(m['role'], m['content'].strip()) for m in messages]
                if [(m['role'], m['content'].strip()) for m in parsed] != expected:
                    raise ValueError('raw G1 speech differs')
            else:
                if not all(m['accepted'] for m in raw['messages']):
                    raise ValueError('unaccepted baseline speech')
                if [(m['role'],m['content']) for m in raw['messages']] != [(m['role'],m['content']) for m in messages]:
                    raise ValueError('raw baseline speech differs')
            if not messages or len({m['message_id'] for m in messages}) != len(messages) or any(
                    m['role'] not in ('patient','doctor') or not m['content'].strip() for m in messages):
                raise ValueError('invalid message sequence')
            stamp = datetime.fromisoformat(meta['started_at'])
            if previous_time is not None and stamp <= previous_time:
                raise ValueError('nonincreasing actual session time')
            current = {'session_id': ident, 'messages': messages}
            tasks.append(task('A', ident, {'themes': frozen['themes'], 'common_start': shared,
                                        'previous_session': previous, 'current_session': current}))
            meta['resolved_source_path'] = str(path)
            cov[ident].update(patient_chars=sum(len(m['content']) for m in messages if m['role']=='patient'),
                              doctor_chars=sum(len(m['content']) for m in messages if m['role']=='doctor'))
            previous, previous_time = current, stamp
    counts = Counter(m['group'] for m in mapping.values())
    if len(tasks) != 120 or sorted(counts.values()) != [12,12,12,12,12,60] or counts['G1'] != 60:
        raise ValueError('wrong frozen cohort')
    if sum(r['patient_turns'] for r in coverage) != 1389:
        raise ValueError('patient-turn inventory changed')
    return sorted(tasks, key=lambda t:t['id']), mapping, coverage, hashes


def linking_task(run, tasks, mapping, results):
    sequence = sorted((t for t in tasks if mapping[t['id']]['run_alias'] == run), key=lambda t:mapping[t['id']]['ordinal'])
    sessions = []
    for t in sequence:
        result = results.get(t['id'], {'status':'pending','events':[]})
        sessions.append({'session_id':t['id'], 'date':mapping[t['id']]['started_at'],
                         'messages':t['payload']['current_session']['messages'],
                         'extraction':{k:v for k,v in result.items() if k in ('status','events','observations','error_kind','error')}})
    return task('B', run+'_LINK', {'themes':sequence[0]['payload']['themes'], 'sessions':sessions})


def shared_stages(mapping):
    runs = {m['run_alias'] for m in mapping.values()}
    return sorted(set.intersection(*({m['stage'] for m in mapping.values() if m['run_alias']==run} for run in runs)))
