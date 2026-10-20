"""Frozen PatientHub-style session judge. Read-only archive input; no runtime calls."""
from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler

from humanlike_validation.psi_bench_eval import load_sessions
from humanlike_validation.longitudinal_case_fidelity import (
    latest_snapshot, load_fact_catalog, read_json,
)

ROOT = Path(__file__).resolve().parents[1]
RUBRIC = Path(__file__).with_name('patienthub_rubric_zh_v1.json')
FACTS = Path(__file__).with_name('lin_ruoning_longitudinal_facts.json')
CATEGORIES = ('consistency', 'realism', 'pedagogical_utility')
ASPECT_IDS = ('factual_consistency', 'self_consistency', 'psychological_alignment',
              'naturalness', 'emotional_depth', 'appropriate_resistance',
              'absence_of_self_curing', 'feedback_quality', 'learning_opportunities')
ROLES = {'patient': 'client', 'client': 'client', 'doctor': 'therapist',
         'therapist': 'therapist'}
OFFICIAL_COMMIT = '54d5c8761a9055a1e86d153715607ef9fa26358a'
PATTERN = re.compile(r'^batch-0929-(0[1-5])-Counsel-LRN-(G1|G4|G7)-MOD--')
CBT_STAGES = ('session1', 'session2.1', 'session2.2', 'session2.3', 'session3.1',
              'session3.2', 'session3.3-A', 'session3.3-B', 'session4.1', 'session4.2',
              'session4.3', 'session4.4')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def file_hash(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def strict_json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate JSON key: {key}')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))


def normalize_messages(messages):
    result = []
    for index, message in enumerate(messages):
        role = str(message['role']).lower()
        if role not in ROLES:
            raise ValueError(f'ambiguous/unsupported role: {role}')
        if not isinstance(message['content'], str) or not message['content'].strip():
            raise ValueError('empty/non-text message')
        result.append({'message_id': f'm{index + 1:04d}', 'role': ROLES[role],
                       'source_role': role, 'content': message['content']})
    if not any(m['role'] == 'client' for m in result):
        raise ValueError('no client messages')
    return result


def load_rubric(path):
    rubric = read_json(path)
    if tuple(a['id'] for a in rubric['aspects']) != ASPECT_IDS:
        raise ValueError('expected exactly nine frozen aspects in canonical order')
    for aspect in rubric['aspects']:
        if set(aspect['anchors']) != set('12345') or aspect['category'] not in CATEGORIES:
            raise ValueError('invalid rubric anchors/category')
    return rubric


def prepare_study(checkpoints):
    """Reuses full-transcript parser and source-checked historical fact catalog."""
    runs = {}
    for path in sorted(Path(checkpoints).glob('batch-0929-*')):
        match = PATTERN.match(path.name)
        if not path.is_dir() or not match:
            continue
        key = (match[2], int(match[1]))
        if key in runs:
            raise ValueError(f'duplicate run {key}')
        runs[key] = path
    expected = {(group, repeat) for group in ('G1', 'G4', 'G7') for repeat in range(1, 6)}
    if set(runs) != expected:
        raise ValueError(f'missing/extra runs: {expected - set(runs)} / {set(runs) - expected}')
    inputs, sources = [], {}
    for (group, repeat), path in sorted(runs.items()):
        snapshot_path, snapshot = latest_snapshot(path)
        if snapshot.get('step') != 72 or snapshot.get('time') != '20260719-21:30':
            raise ValueError(f'{path}: unexpected frozen endpoint')
        sessions, audit = load_sessions(path)
        if (audit or len(sessions) != 12 or len({s['meeting'] for s in sessions}) != 12
                or any(s['cbt_session'] not in CBT_STAGES for s in sessions)):
            raise ValueError(f'{path}: incomplete/ambiguous CBT sessions: {audit}')
        catalog, source_digests = load_fact_catalog(FACTS, snapshot, '林若宁')
        agent = snapshot['agents']['林若宁']
        config = read_json(agent['config_path'])
        depression = read_json(agent['depression_config_path'])
        graph = depression['complaint_graph']
        stage = next(s for s in graph['stages'] if s['id'] == graph['initial_stage_id'])
        profile = {
            'patient': catalog['patient'], 'case_condition': 'moderate（实验设定，不是临床判定）',
            'stable_facts': [f for f in catalog['facts'] if f['kind'] == 'stable'],
            'baseline_beliefs': [f for f in catalog['facts'] if f['kind'] == 'baseline_belief'],
            'baseline_psychological_context': {
                'scope': '治疗起点背景，允许后续变化；不是本场生成前状态',
                'root_complaint_anchor': graph['root_complaint_anchor'],
                'summary': stage['summary'], 'core_belief': stage['core_belief'],
                'speaking_style': stage.get('speaking_style', {}),
                'innate': config.get('scratch', {}).get('innate'),
            },
            'unknown_or_not_frozen': catalog['intentionally_not_frozen'],
        }
        run_id = f'{group}_R{repeat:02d}'
        sources[run_id] = {
            'snapshot': {'path': str(snapshot_path.resolve()), 'sha256': file_hash(snapshot_path)},
            'profile_source_digests': source_digests,
            'profile_sources': {key: {'path': str(Path(agent[key]).resolve()),
                                    'sha256': file_hash(agent[key]), 'content': read_json(agent[key])}
                                for key in ('config_path', 'depression_config_path')},
        }
        for ordinal, session in enumerate(sessions, 1):
            if session['group'] != group or session['patient'] != '林若宁':
                raise ValueError('archive metadata mismatch')
            source = Path(session['source'])
            original = read_json(source)
            completed = snapshot['intervention_state']['completed_meeting_state']['records_by_meeting_id']
            if session['meeting'] not in completed:
                raise ValueError('session is not completed')
            if session['started_at'][:16].replace('-', '').replace('T', '-') > snapshot['time']:
                raise ValueError('session after frozen endpoint')
            sample = {
                'id': f'{run_id}_S{ordinal:02d}', 'group': group, 'outer_run': run_id,
                'repeat': repeat, 'cbt_session': ordinal, 'cbt_stage': session['cbt_session'],
                'phase': 'early' if ordinal <= 4 else 'middle' if ordinal <= 8 else 'late',
                'meeting_id': session['meeting'], 'started_at': session['started_at'],
                'record_id': session['record_id'], 'doctor': session['doctor'],
                'source': {'path': str(source), 'sha256': file_hash(source),
                           'transcript': original['transcript']},
                'profile': profile, 'messages': normalize_messages(session['messages']),
            }
            sample['input_sha256'] = digest(sample)
            inputs.append(sample)
    inputs.sort(key=lambda s: s['id'])
    return inputs, sources


def select_ids(inputs, mode):
    if mode == 'prepare':
        return []
    if mode == 'full':
        return [s['id'] for s in inputs]
    # Compact smoke covers all groups, early/middle/late, plus longest transcript.
    strata = {('G1', 1, 1), ('G4', 1, 6), ('G7', 1, 12)}
    chosen = {s['id'] for s in inputs if (s['group'], s['repeat'], s['cbt_session']) in strata}
    longest = max(inputs, key=lambda s: (len(s['source']['transcript']), s['id']))
    chosen.add(longest['id'])
    return sorted(chosen)


def select_shard(inputs, selected, index=0, count=1):
    """Shard complete outer runs; process replicas remain one judge model."""
    if count < 1 or not 0 <= index < count:
        raise ValueError('invalid shard index/count')
    runs = sorted({s['outer_run'] for s in inputs if s['id'] in selected})
    chosen_runs = {run for position, run in enumerate(runs) if position % count == index}
    return [s['id'] for s in inputs if s['id'] in selected and s['outer_run'] in chosen_runs]


def make_request(sample, rubric, category, settings):
    aspects = [a for a in rubric['aspects'] if a['category'] == category]
    candidates = {
        f['id']: [m['message_id'] for m in sample['messages'] if m['role'] == 'client'
                  and (not f.get('match_terms') or any(t in m['content'] for t in f['match_terms']))]
        for f in sample['profile']['stable_facts']}
    leaf_schema = {
        'type': 'object', 'additionalProperties': False,
        'required': ['score', 'observability', 'reasoning', 'evidence_message_ids', 'profile_fact_ids'],
        'properties': {
            'score': {'anyOf': [{'type': 'integer', 'minimum': 1, 'maximum': 5}, {'type': 'null'}]},
            'observability': {'enum': ['observable', 'not_observable']},
            'reasoning': {'type': 'string'},
            'evidence_message_ids': {'type': 'array', 'maxItems': len(sample['messages']), 'uniqueItems': True,
                                     'items': {'enum': [m['message_id'] for m in sample['messages']]}},
            'profile_fact_ids': {'type': 'array', 'items': {'type': 'string'}},
        },
    }
    schemas = {}
    for aspect in aspects:
        schema = json.loads(json.dumps(leaf_schema))
        allowed_facts = list(sample['profile']['stable_facts'])
        if aspect['id'] == 'factual_consistency':
            allowed_facts = [f for f in allowed_facts if candidates[f['id']]]
        else:
            allowed_facts += sample['profile'].get('baseline_beliefs', [])
        schema['properties']['profile_fact_ids'] = ({
            'type': 'array', 'uniqueItems': True, 'items': {'enum': [f['id'] for f in allowed_facts]}}
            if allowed_facts else {'const': []})
        if aspect['id'] == 'factual_consistency' and not allowed_facts:
            # Encode existing eligibility rules; never convert a failed call to NA.
            schema['properties']['score'] = {'const': None}
            schema['properties']['observability'] = {'const': 'not_observable'}
            schema['properties']['evidence_message_ids'] = {'const': []}
        schemas[aspect['id']] = schema
    # Group/outer-run/outcome identities never enter the judge prompt.
    data = {'profile': sample['profile'], 'messages': sample['messages'],
            'granularity': 'session', 'rubric_version': rubric['version'], 'rubric': aspects,
            'output_schema': {'type': 'object', 'additionalProperties': False,
                              'required': ['aspects'], 'properties': {'aspects': {
                                  'type': 'object', 'additionalProperties': False,
                                  'required': [a['id'] for a in aspects],
                                  'properties': schemas}}},
            'output_example': {'aspects': {a['id']: {
                'score': None, 'observability': 'not_observable', 'reasoning': '缺少可观察机会',
                'evidence_message_ids': [], 'profile_fact_ids': []} for a in aspects}}}
    if category == 'consistency':
        data['factual_lexical_candidates'] = candidates
        data['factual_allowed_reference_ids'] = [fact_id for fact_id, ids in candidates.items() if ids]
        data['factual_input_eligibility'] = {
            'eligible': bool(data['factual_allowed_reference_ids']),
            'when_ineligible': '本场没有冻结事实表的可比较披露候选，事实项只能输出not_observable、score=null、空证据和空fact ids。其他两项照常评价。'}
        data['factual_scoring_reminder'] = (
            '只评价明确披露、可比较的事实质量，不按披露数量评分。未披露的年龄、学校、'
            '校园误会或任何其他事实都不能扣分，也不能计覆盖。已有可比较披露若相容且'
            '无明确矛盾/偏差，评4或5；低分1到3必须指出具体矛盾、编造或偏差。'
            '若没有可比较事实，用not_observable/null。不能凭没披露给低分或高分。')
    return {'model': settings['model'],
            'messages': [{'role': 'system', 'content': rubric['system_prompt']},
                         {'role': 'user', 'content': json.dumps(data, ensure_ascii=False)}],
            'temperature': settings['temperature'], 'seed': settings['seed'],
            'max_tokens': settings['max_tokens'], 'stream': False,
            'response_format': {'type': 'json_object'},
            'chat_template_kwargs': {'enable_thinking': False}}


def failed(kind, message):
    return {'score': None, 'observability': None, 'reasoning': None, 'evidence': [],
            'profile_fact_ids': [], 'status': 'error', 'error_type': kind, 'error': message}


def validate_aspect(value, sample, aspect_id):
    fields = {'score', 'observability', 'reasoning', 'evidence_message_ids', 'profile_fact_ids'}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError('wrong aspect fields')
    score, obs = value['score'], value['observability']
    if obs not in ('observable', 'not_observable'):
        raise ValueError('invalid observability')
    if obs == 'observable' and (type(score) is not int or not 1 <= score <= 5):
        raise ValueError('observable score must be integer 1..5')
    if obs == 'not_observable' and score is not None:
        raise ValueError('NA score must be null')
    if not isinstance(value['reasoning'], str) or not value['reasoning'].strip() or len(value['reasoning']) > 1600:
        raise ValueError('missing/overlong reasoning')
    evidence_ids = value['evidence_message_ids']
    if (not isinstance(evidence_ids, list) or len(evidence_ids) > len(sample['messages'])
            or any(not isinstance(i, str) for i in evidence_ids)
            or len(set(evidence_ids)) != len(evidence_ids)):
        raise ValueError('invalid evidence list')
    messages = {m['message_id']: m for m in sample['messages']}
    patient_ids = set()
    evidence = []
    for message_id in evidence_ids:
        msg = messages.get(message_id)
        if msg is None:
            raise ValueError('unknown evidence message id')
        evidence.append({'message_id': message_id, 'quote': msg['content'],
                         'quote_source': 'deterministic_full_message'})
        if msg['role'] == 'client':
            patient_ids.add(message_id)
    if obs == 'observable' and not patient_ids:
        raise ValueError('observable needs client evidence')
    if aspect_id == 'self_consistency' and obs == 'observable' and len(patient_ids) < 2:
        raise ValueError('cross-turn coherence needs two client messages')
    fact_ids = value['profile_fact_ids']
    stable_ids = {f['id'] for f in sample['profile']['stable_facts']}
    allowed_ids = stable_ids if aspect_id == 'factual_consistency' else stable_ids | {
        f['id'] for f in sample['profile'].get('baseline_beliefs', [])}
    if (not isinstance(fact_ids, list) or any(not isinstance(f, str) for f in fact_ids)
            or len(set(fact_ids)) != len(fact_ids) or not set(fact_ids) <= allowed_ids):
        raise ValueError('invalid profile reference ids')
    if aspect_id == 'factual_consistency' and obs == 'observable' and not fact_ids:
        raise ValueError('factual score needs a comparable stable profile fact')
    if aspect_id == 'factual_consistency' and obs == 'observable':
        patient_text = '\n'.join(messages[i]['content'] for i in patient_ids)
        for fact in sample['profile']['stable_facts']:
            terms = fact.get('match_terms', [])
            if fact['id'] in fact_ids and terms and not any(t in patient_text for t in terms):
                raise ValueError(f'{fact["id"]}: cited client messages lack catalog lexical cues; '
                                 'do not count undisclosed profile facts')
    if aspect_id == 'factual_consistency' and obs == 'not_observable' and fact_ids:
        raise ValueError('NA cannot count factual coverage')
    return dict(value, evidence=evidence, status='ok' if obs == 'observable' else 'na',
                error_type=None, error=None)


def validate_response(response, sample, aspect_ids):
    try:
        choices = response['choices']
        if len(choices) != 1 or choices[0]['finish_reason'] != 'stop':
            raise ValueError('missing/truncated response: finish_reason must be stop')
        content = choices[0]['message']['content']
        parsed = strict_json(content)
        if not isinstance(parsed, dict) or set(parsed) != {'aspects'} or not isinstance(parsed['aspects'], dict):
            raise ValueError('expected exactly aspects object')
        if set(parsed['aspects']) != set(aspect_ids):
            raise ValueError('missing/extra aspect ids')
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        return {a: failed('response_validation', str(exc)) for a in aspect_ids}
    result = {}
    for aspect_id in aspect_ids:
        try:
            result[aspect_id] = validate_aspect(parsed['aspects'][aspect_id], sample, aspect_id)
        except (ValueError, TypeError, KeyError) as exc:
            result[aspect_id] = failed('aspect_validation', str(exc))
    return result


class APIJudge:
    def __init__(self, base_url, timeout):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        # Local model access must not inherit an HTTP proxy.
        self.opener = build_opener(ProxyHandler({}))

    def http(self, suffix, payload=None):
        headers = {'Content-Type': 'application/json'}
        headers['Authorization'] = 'Bearer ' + os.environ.get('PATIENTHUB_API_KEY', 'EMPTY')
        request = Request(self.base_url + suffix, headers=headers,
                          data=None if payload is None else json.dumps(payload).encode())
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                return json.loads(response.read())
        except HTTPError as exc:
            raise RuntimeError(f'HTTP {exc.code}: {exc.read().decode(errors="replace")[:2000]}') from exc

    def metadata(self):
        return {'backend': 'openai-compatible', 'base_url': self.base_url,
                'models': self.http('/models')}

    def __call__(self, request):
        return self.http('/chat/completions', request)


class TransformersJudge:
    """Optional local fallback for smoke when the existing vLLM service is absent."""
    def __init__(self, model_path, device, max_context, timeout):
        self.model_path, self.device, self.max_context = Path(model_path).resolve(), device, max_context
        self.timeout = timeout
        self.model = None

    def metadata(self):
        # Hash actual weights too; names/paths alone are insufficient cache identities.
        files = sorted(self.model_path.glob('*.safetensors')) + [
            self.model_path / name for name in ('config.json', 'tokenizer.json',
                                               'tokenizer_config.json', 'generation_config.json')]
        if not files or any(not p.exists() for p in files):
            raise ValueError('incomplete local model directory')
        import importlib.metadata
        return {'backend': 'transformers', 'model_path': str(self.model_path),
                'device': self.device, 'max_context': self.max_context,
                'model_files': {p.name: file_hash(p) for p in files},
                'libraries': {name: importlib.metadata.version(name) for name in ('torch', 'transformers')}}

    def __call__(self, request):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed
        if self.model is None:
            print('Loading local Qwen3 weights...', flush=True)
            self.tokenizer = AutoTokenizer.from_pretrained(self.model_path, local_files_only=True)
            self.model = AutoModelForCausalLM.from_pretrained(
                self.model_path, local_files_only=True, torch_dtype=torch.bfloat16,
                attn_implementation='sdpa', device_map=self.device)
            self.model.eval()
        set_seed(request['seed'])
        text = self.tokenizer.apply_chat_template(request['messages'], tokenize=False,
                                                  add_generation_prompt=True, enable_thinking=False)
        tokens = self.tokenizer(text, return_tensors='pt', add_special_tokens=False).to(self.device)
        length = tokens['input_ids'].shape[-1]
        capacity = min(self.max_context, self.model.config.max_position_embeddings)
        if length + request['max_tokens'] > capacity:
            raise ValueError(f'context_overflow: {length}+{request["max_tokens"]}>{capacity}')
        with torch.inference_mode():
            out = self.model.generate(**tokens, do_sample=False, max_new_tokens=request['max_tokens'],
                                      max_time=self.timeout,
                                      pad_token_id=self.tokenizer.eos_token_id)
        generated = out[0, length:]
        eos = self.model.generation_config.eos_token_id
        eos = [eos] if isinstance(eos, int) else eos
        finish = 'stop' if int(generated[-1]) in eos else 'length'
        content = self.tokenizer.decode(generated, skip_special_tokens=True)
        return {'model': request['model'], 'choices': [{'finish_reason': finish,
                'message': {'role': 'assistant', 'content': content}}],
                'usage': {'prompt_tokens': length, 'completion_tokens': len(generated),
                          'total_tokens': length + len(generated)}}


def code_provenance():
    paths = [Path(__file__), RUBRIC, FACTS, ROOT / 'humanlike_validation/psi_bench_eval.py',
             ROOT / 'humanlike_validation/longitudinal_case_fidelity.py',
             ROOT / 'merge_consultation_dialogues.py',
             ROOT / 'runshells/humanlike_validation/patienthub/run_patienthub_0929.py']
    def git(*args):
        return subprocess.check_output(['git', '-C', str(ROOT), *args], text=True).strip()
    return {'git_head': git('rev-parse', 'HEAD'), 'git_status': git('status', '--short'),
            'python': platform.python_version(),
            'files': {str(p.relative_to(ROOT)): file_hash(p) for p in paths}}


def summarize(inputs, results):
    """No pooled human-likeness total; equal outer-run means, NA/error explicit."""
    rows = []
    for sample in inputs:
        for aspect_id in ASPECT_IDS:
            item = results.get(sample['id'], {}).get(aspect_id)
            rows.append({'session_id': sample['id'], 'group': sample['group'],
                         'outer_run': sample['outer_run'], 'cbt_session': sample['cbt_session'],
                         'phase': sample['phase'], 'aspect': aspect_id,
                         'primary_human_likeness': aspect_id in ASPECT_IDS[:7],
                         'status': item['status'] if item else 'not_evaluated',
                         'score': item['score'] if item else None,
                         'observability': item['observability'] if item else None,
                         'covered_fact_ids': item.get('profile_fact_ids', [])
                         if item and aspect_id == 'factual_consistency' else []})
    def aggregate(keys, values):
        grouped = defaultdict(list)
        for row in values:
            grouped[tuple(row[k] for k in keys)].append(row)
        output = []
        for key, items in sorted(grouped.items()):
            valid = [r['score'] for r in items if r['status'] == 'ok']
            counts = Counter(r['status'] for r in items)
            facts = sorted({f for r in items if r['status'] == 'ok' for f in r['covered_fact_ids']})
            output.append(dict(zip(keys, key), n_sessions=len(items), n_ok=counts['ok'],
                               n_na=counts['na'], n_error=counts['error'],
                               n_not_evaluated=counts['not_evaluated'],
                               score_mean=sum(valid) / len(valid) if valid else None,
                               observable_session_fraction=counts['ok'] / len(items),
                               covered_fact_ids=facts,
                               factual_coverage=len(facts) / 4 if key[-1] == 'factual_consistency' else None))
        return output
    runs = aggregate(('group', 'outer_run', 'aspect'), rows)
    phases = aggregate(('group', 'outer_run', 'phase', 'aspect'), rows)
    groups = []
    for group in ('G1', 'G4', 'G7'):
        for aspect_id in ASPECT_IDS:
            subset = [r for r in runs if r['group'] == group and r['aspect'] == aspect_id]
            valid = [r['score_mean'] for r in subset if r['score_mean'] is not None]
            groups.append({'group': group, 'aspect': aspect_id, 'n_outer_runs': len(subset),
                           'n_scored_outer_runs': len(valid),
                           'equal_outer_run_mean': sum(valid) / len(valid) if valid else None,
                           'n_sessions': sum(r['n_sessions'] for r in subset),
                           'n_ok': sum(r['n_ok'] for r in subset), 'n_na': sum(r['n_na'] for r in subset),
                           'n_error': sum(r['n_error'] for r in subset),
                           'n_not_evaluated': sum(r['n_not_evaluated'] for r in subset)})
    return {'session_aspects': rows, 'outer_run_aspects': runs, 'outer_run_phase_aspects': phases,
            'group_aspects': groups, 'scope': 'single frozen case; smoke subsets are not final comparisons'}


def write_summaries(output, summary):
    save(output / 'summary.json', summary)
    for name, rows in summary.items():
        if not isinstance(rows, list):
            continue
        with (output / f'{name}.csv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            for row in rows:
                writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v
                                 for k, v in row.items()})


def evaluate(output, inputs, rubric, settings, selected, call, retries, resume=False):
    """Only failed aspects are replaced on retries; every attempt remains auditable."""
    all_results = {}
    for sample in inputs:
        if sample['id'] not in selected:
            continue
        folder = output / 'sessions' / sample['id']
        result_path = folder / 'result.json'
        prior = read_json(result_path) if resume and result_path.exists() else None
        if prior and prior['input_sha256'] != sample['input_sha256']:
            raise ValueError('cached session input mismatch')
        result = prior['aspects'] if prior else {}
        for category in CATEGORIES:
            ids = [a['id'] for a in rubric['aspects'] if a['category'] == category]
            pending = [a for a in ids if result.get(a, {}).get('status') not in ('ok', 'na')]
            if not pending:
                continue
            request = make_request(sample, rubric, category, settings)
            if prior:
                errors = {a: result.get(a, {}).get('error') for a in pending
                          if result.get(a, {}).get('error')}
                if errors:
                    request['messages'][0]['content'] += (
                        '\n上次输出未通过格式/引文校验。按原始 rubric 和原文重新输出本类全部 aspects；'
                        '不能编造引文，不可观察用 null。需修复的问题：'
                        + json.dumps(errors, ensure_ascii=False))
            attempt_dir = folder / category
            attempt_dir.mkdir(parents=True, exist_ok=True)
            first = max([int(p.stem.split('_')[-1]) for p in attempt_dir.glob('attempt_*.json')] or [0]) + 1
            for attempt_index in range(first, first + retries + 1):
                attempt_path = attempt_dir / f'attempt_{attempt_index:03d}.json'
                attempt = {'request': request, 'started_at': datetime.now(timezone.utc).isoformat(),
                           'response': None, 'category': category,
                           'result_source': 'single_llm_judge', 'attempt': attempt_index}
                save(attempt_path, attempt)  # Persist exact request before calling the model.
                start = time.monotonic()
                try:
                    attempt['response'] = call(request)
                    verdicts = validate_response(attempt['response'], sample, ids)
                except Exception as exc:
                    verdicts = {a: failed('call_error', f'{type(exc).__name__}: {exc}') for a in ids}
                attempt.update(elapsed_seconds=time.monotonic() - start, validated=verdicts)
                save(attempt_path, attempt)
                for aspect_id in pending:
                    result[aspect_id] = dict(verdicts[aspect_id], result_source=str(attempt_path.relative_to(output)))
                pending = [a for a in pending if result[a]['status'] == 'error']
                save(result_path, {'session_id': sample['id'], 'input_sha256': sample['input_sha256'],
                                   'aspects': result})
                print(f'{sample["id"]} {category} attempt={attempt_index} errors={len(pending)} '
                      f'seconds={attempt["elapsed_seconds"]:.1f}', flush=True)
                if not pending:
                    break
                # Repair only protocol violations; no target scores or group labels.
                request = make_request(sample, rubric, category, settings)
                request['messages'][0]['content'] += (
                    '\n上次输出未通过格式/引文校验。按原始 rubric 和原文重新输出本类全部 aspects；'
                    '不能编造引文，不可观察用 null。需修复的问题：'
                    + json.dumps({a: result[a]['error'] for a in pending}, ensure_ascii=False))
            # Failures persist as null, never become NA or low scores.
        all_results[sample['id']] = result
    return all_results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('prepare', 'smoke', 'full'), default='smoke')
    parser.add_argument('--checkpoints', type=Path, default=ROOT / 'results/checkpoints')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rubric', type=Path, default=RUBRIC)
    parser.add_argument('--base-url', default='http://127.0.0.1:18000/v1')
    parser.add_argument('--model', default='qwen3-8b-vllm')
    parser.add_argument('--backend', choices=('api', 'transformers'), default='api')
    parser.add_argument('--model-path', type=Path)
    parser.add_argument('--device', default='cuda:0')
    parser.add_argument('--max-context', type=int, default=32768)
    parser.add_argument('--max-tokens', type=int, default=4096)
    parser.add_argument('--timeout', type=float, default=180)
    parser.add_argument('--retries', type=int, default=1)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--shard-count', type=int, default=1)
    parser.add_argument('--shard-index', type=int, default=0)
    args = parser.parse_args(argv)
    if args.retries < 0 or args.max_tokens < 1 or args.timeout <= 0 or args.max_context < 1:
        parser.error('invalid limits')
    if args.backend == 'transformers' and not args.model_path:
        parser.error('--model-path is required for transformers backend')
    if args.shard_count < 1 or not 0 <= args.shard_index < args.shard_count:
        parser.error('invalid --shard-index/--shard-count')
    output = args.output.resolve()
    forbidden = ROOT / 'results'
    if output == forbidden or forbidden in output.parents:
        parser.error('output must be separate from archived results/')
    output.mkdir(parents=True, exist_ok=True)
    with (output / '.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error('another evaluator owns this output directory')
        try:
            return run(args, output)
        except KeyboardInterrupt:
            manifest_path = output / 'manifest.json'
            if manifest_path.exists():
                manifest = read_json(manifest_path)
                manifest.update(status='interrupted', interrupted_at=datetime.now(timezone.utc).isoformat())
                save(manifest_path, manifest)
            return 130


def run(args, output):
    rubric = load_rubric(args.rubric)
    inputs, sources = prepare_study(args.checkpoints)
    selected = select_shard(inputs, select_ids(inputs, args.mode), args.shard_index, args.shard_count)
    settings = {'model': args.model, 'temperature': 0, 'seed': 42, 'max_tokens': args.max_tokens,
                'thinking': False, 'response_format': 'json_object', 'timeout': args.timeout,
                'retries': args.retries, 'grouped_calls': list(CATEGORIES), 'backend': args.backend,
                'base_url': args.base_url if args.backend == 'api' else None,
                'model_path': str(args.model_path.resolve()) if args.model_path else None,
                'device': args.device if args.backend == 'transformers' else None,
                'max_context': args.max_context if args.backend == 'transformers' else None,
                'shard_index': args.shard_index, 'shard_count': args.shard_count}
    provenance = code_provenance()
    # Dirty status is recorded, but unrelated user edits do not invalidate relevant code hashes.
    identity = {'inputs': digest(inputs), 'sources': digest(sources), 'rubric': digest(rubric),
                'settings': settings, 'selected': selected, 'mode': args.mode,
                'code': provenance['files'], 'git_head': provenance['git_head'],
                'python': provenance['python']}
    manifest_path = output / 'manifest.json'
    manifest = {'identity': identity, 'fingerprint': digest(identity), 'code_provenance': provenance,
                'official_source': {'repository': 'https://github.com/Sahandfer/PatientHub',
                                    'commit': OFFICIAL_COMMIT, 'paper': rubric['source']},
                'all_sessions': [{'id': s['id'], 'input_sha256': s['input_sha256'],
                                  'message_count': len(s['messages']),
                                  'transcript_chars': len(s['source']['transcript'])} for s in inputs],
                'selected_ids': selected, 'selected_count': len(selected), 'total_count': len(inputs),
                'created_at': datetime.now(timezone.utc).isoformat(), 'status': 'prepared',
                'judge_count': 1, 'sources': sources}
    previous = None
    if manifest_path.exists():
        if not args.resume:
            raise ValueError('output already exists; use --resume or a new directory')
        previous = read_json(manifest_path)
        if previous['fingerprint'] != manifest['fingerprint']:
            raise ValueError('resume fingerprint mismatch: inputs/rubric/model/settings/code changed')
        manifest['created_at'] = previous['created_at']
    elif args.resume:
        raise ValueError('--resume needs an existing manifest')
    save(manifest_path, manifest)
    save(output / 'inputs.json', inputs)
    save(output / 'rubric.json', rubric)
    for relative in provenance['files']:
        target = output / 'code' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    print(f'Prepared {len(inputs)} sessions; mode={args.mode}, selected={len(selected)}', flush=True)
    if args.mode == 'prepare':
        write_summaries(output, summarize(inputs, {}))
        return 0
    call = (APIJudge(args.base_url, args.timeout) if args.backend == 'api' else
            TransformersJudge(args.model_path, args.device, args.max_context, args.timeout))
    try:
        metadata = call.metadata()
        if args.backend == 'api' and args.model not in {m['id'] for m in metadata['models']['data']}:
            raise ValueError(f'served model {args.model} missing from /models')
        if previous and previous.get('model_metadata') and previous['model_metadata'] != metadata:
            raise ValueError('resume model identity differs')
        manifest['model_metadata'] = metadata
    except Exception as exc:
        manifest.update(status='preflight_failed', error=f'{type(exc).__name__}: {exc}')
        save(manifest_path, manifest)
        write_summaries(output, summarize(inputs, {}))
        print(manifest['error'], file=sys.stderr)
        return 2
    manifest['status'] = 'running'
    save(manifest_path, manifest)
    results = evaluate(output, inputs, rubric, settings, set(selected), call, args.retries, args.resume)
    summary = summarize(inputs, results)
    write_summaries(output, summary)
    counts = Counter(r['status'] for r in summary['session_aspects'] if r['session_id'] in selected)
    manifest.update(status='complete' if not counts['error'] else 'completed_with_errors',
                    aspect_status_counts=dict(counts), finished_at=datetime.now(timezone.utc).isoformat())
    save(manifest_path, manifest)
    print(json.dumps({'status': manifest['status'], 'selected_sessions': len(selected),
                      'aspect_status_counts': dict(counts)}, ensure_ascii=False), flush=True)
    return 0 if not counts['error'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
