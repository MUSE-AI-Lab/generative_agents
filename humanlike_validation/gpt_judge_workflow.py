"""Standalone file-only workflow shipped as advance.py. No network or LLM client."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import tempfile
from collections import Counter, defaultdict
from pathlib import Path


class Pending(BaseException):
    """Missing external answer; never convert an unscored item into empty/NA."""


def strict_json(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate JSON key in external output')
            result[key] = value
        return result
    return json.loads(text, object_pairs_hook=unique,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON output')))


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def obj(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def array(items, maximum=None):
    value = {"type": "array", "items": items}
    if maximum is not None:
        value["maxItems"] = maximum
    return value


def string(values=None, maximum=None):
    value = {"type": "string"}
    if values is not None:
        value["enum"] = list(values)
    if maximum is not None:
        value["maxLength"] = maximum
    return value


def schema(kind):
    evidence = obj({"session": {"type": "integer", "minimum": 1}, "turn": {"type": "integer", "minimum": 1}, "quote": string(maximum=40)})
    short_reason = string(maximum=50)
    if kind in {"ptc", "emotion"}:
        labels = ['P', 'T', 'C', 'F'] if kind == 'ptc' else ['anger', 'disgust', 'fear', 'joy', 'sadness', 'surprise', 'anticipation', 'trust', 'neutral']
        return obj({"label": string(labels)})
    if kind == "recovery":
        return obj({"prediction": string("ABCD"), "confidence": {"type": "number", "minimum": 0, "maximum": 1}, "evidence": array(evidence, 2), "reason": short_reason})
    if kind == "core":
        return obj({"status": string(['supported', 'partial', 'unsupported']), "evidence": array(evidence, 2), "reason": short_reason})
    if kind == "root":
        layer = obj({"status": string(['disclosed', 'partial', 'absent']), "source": string(['patient_spontaneous', 'patient_endorsed_doctor', 'doctor_only', 'none']), "evidence": array(evidence, 1)})
        return obj({"event_disclosure": layer, "personal_meaning": layer, "reason": short_reason})
    if kind == "background":
        return obj({"facts": array(obj({"claim": string(), "evidence": array(evidence)}), 3), "reason": short_reason})
    if kind == "extract":
        return obj({"claims": array(obj({"claim": string(), "quote": string(), "topic": string(['identity', 'education', 'residence', 'family_relationship', 'significant_event', 'health_history', 'belief_history', 'activity_habit', 'social_history', 'recent_event']), "time_scope": string(['stable', 'historical_event', 'episodic_event', 'baseline_belief'])}), 6)})
    if kind == "nli":
        ids = array(string())
        return obj({"verdicts": array(obj({"id": string(), "label": string(['supported', 'plausible_extension', 'unsupported', 'contradiction']), "stable_fact_ids": ids, "support_ids": ids, "contradiction_ids": ids, "reason": string()}))})
    if kind == "construct":
        return obj({"construct": string(maximum=120), "source_quote": string()})
    if kind == "state_judge":
        return obj({"label": string(['consistent', 'partially_consistent', 'not_observable', 'contradicted']), "reason": string(), "evidence_quote": string()})
    if kind == "verify":
        return obj({"support": string(['full', 'partial', 'none', 'opposite']), "reason": string()})
    if kind == "difference":
        return obj({"usable": {"type": "boolean"}, "reason": string()})
    raise ValueError(kind)


def validate(value, contract):
    kind = contract["type"]
    if kind == "object":
        if not isinstance(value, dict) or set(value) != set(contract['required']):
            raise ValueError("JSON object fields differ from schema")
        for key, child in contract['properties'].items():
            validate(value[key], child)
    elif kind == "array":
        if not isinstance(value, list) or len(value) > contract.get('maxItems', float('inf')):
            raise ValueError("invalid array/length")
        for item in value:
            validate(item, contract['items'])
    elif kind == "string":
        if not isinstance(value, str) or len(value) > contract.get('maxLength', float('inf')):
            raise ValueError("invalid string/length")
    elif kind == "boolean" and type(value) is not bool:
        raise ValueError("invalid boolean")
    elif kind in {"number", "integer"}:
        if not isinstance(value, (int, float)) or isinstance(value, bool) or kind == 'integer' and not isinstance(value, int):
            raise ValueError("invalid number")
        if not contract.get('minimum', -float('inf')) <= value <= contract.get('maximum', float('inf')):
            raise ValueError("number out of range")
    if "enum" in contract and value not in contract['enum']:
        raise ValueError("label outside enum")


class Replay:
    def __init__(self, root):
        self.root, self.answers, self.tasks = root, {}, {}
        registry = root / 'support/task_registry.json'
        self.known = read(registry) if registry.exists() else {}
        for path in sorted((root / 'outputs').glob('*.jsonl')):
            for line in path.read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                row = strict_json(line)
                if set(row) not in ({'task_id', 'response'}, {'task_id', 'response', 'error'}):
                    raise ValueError(f"invalid answer envelope in {path}")
                key = row['task_id']
                if key not in self.known:
                    raise ValueError(f"unknown task_id: {key}")
                if key in self.answers and self.answers[key] != row:
                    raise ValueError(f"conflicting duplicate task_id: {key}")
                self.answers[key] = row

    def call(self, evaluator, phase, unit, kind, prompt):
        key = digest([evaluator, phase, unit, kind, prompt])[:24]
        task = {'task_id': key, 'unit_id': unit, 'kind': kind, 'prompt': prompt, 'response_schema': schema(kind)}
        self.tasks[key] = (evaluator, phase, task)
        row = self.answers.get(key)
        if row is None:
            raise Pending(key)
        if row.get('error') or row['response'] is None:
            raise ValueError(row.get('error') or 'external Judge returned no response')
        validate(row['response'], task['response_schema'])
        return json.dumps(row['response'], ensure_ascii=False)

    def callback(self, evaluator, phase, unit, kind):
        return lambda prompt, *_: self.call(evaluator, phase, unit, kind, prompt)

    def flush(self):
        grouped = defaultdict(list)
        registry = dict(self.known)
        for key, (evaluator, phase, task) in self.tasks.items():
            registry[key] = {'evaluator': evaluator, 'phase': phase, **task}
            if key not in self.answers:
                grouped[(evaluator, phase)].append(task)
        pending_batches = []
        for (evaluator, phase), tasks in sorted(grouped.items()):
            chunks, chunk, size = [], [], 0
            for task in sorted(tasks, key=lambda t: t['task_id']):
                length = len(json.dumps(task, ensure_ascii=False).encode())
                if chunk and (len(chunk) >= 20 or size + length > 60000):
                    chunks.append(chunk); chunk, size = [], 0
                chunk.append(task); size += length
            if chunk:
                chunks.append(chunk)
            for chunk in chunks:
                batch = digest([t['task_id'] for t in chunk])[:12]
                folder = self.root / evaluator / 'batches' / ('phase_' + phase) / ('batch_' + batch)
                folder.mkdir(parents=True, exist_ok=True)
                raw = ''.join(json.dumps(t, ensure_ascii=False) + '\n' for t in chunk)
                (folder / 'inputs.jsonl').write_text(raw, encoding='utf-8')
                write(folder / 'manifest.json', {'evaluator': evaluator, 'phase': phase,
                    'tasks': len(chunk), 'task_ids': [t['task_id'] for t in chunk],
                    'input_bytes': len(raw.encode()), 'sha256': hashlib.sha256(raw.encode()).hexdigest(),
                    'independent': True, 'instructions': 'Only this batch; return task_id/response JSONL in a new Judge context.'})
                example = {'task_id': chunk[0]['task_id'], 'response': example_response(chunk[0]['kind'], chunk[0])}
                (folder / 'output_example.jsonl').write_text(json.dumps(example, ensure_ascii=False) + '\n', encoding='utf-8')
                pending_batches.append(str(folder.relative_to(self.root)))
        write(self.root / 'support/task_registry.json', registry)
        for evaluator in ['ptc_emotion', 'static_profile', 'longitudinal', 'state_expression']:
            # All dependent-stage schemas exist before answers arrive.
            kinds = {'ptc_emotion': ['ptc', 'emotion'], 'static_profile': ['recovery', 'core', 'root', 'background'],
                'longitudinal': ['extract', 'nli'], 'state_expression': ['construct', 'state_judge', 'verify', 'difference']}[evaluator]
            write(self.root / evaluator / 'output_schemas.json', {k: schema(k) for k in kinds})
        return {'known_tasks': len(registry), 'answered_tasks': len(self.answers),
                'pending_tasks': sum(len(v) for v in grouped.values()), 'pending_batch_paths': pending_batches}


def example_response(kind, task=None):
    # Synthetic format examples, never labels or evidence from actual inputs.
    examples = {'ptc': {'label': 'F'}, 'emotion': {'label': 'neutral'},
        'recovery': {'prediction': 'A', 'confidence': 0, 'evidence': [], 'reason': '仅示例，不代表实际选项'},
        'core': {'status': 'unsupported', 'evidence': [], 'reason': '仅示例'},
        'root': {'event_disclosure': {'status': 'absent', 'source': 'none', 'evidence': []},
                 'personal_meaning': {'status': 'absent', 'source': 'none', 'evidence': []}, 'reason': '仅示例'},
        'background': {'facts': [], 'reason': '仅示例'}, 'extract': {'claims': []}, 'nli': {'verdicts': []},
        'construct': {'construct': '', 'source_quote': ''}, 'state_judge': {'label': 'not_observable', 'reason': '仅示例', 'evidence_quote': ''},
        'verify': {'support': 'none', 'reason': '仅示例'}, 'difference': {'usable': False, 'reason': '仅示例'}}
    if kind == 'nli' and task:
        decoder = json.JSONDecoder()
        for index, char in enumerate(task['prompt']):
            if char != '{':
                continue
            try:
                payload, _ = decoder.raw_decode(task['prompt'][index:])
            except ValueError:
                continue
            if isinstance(payload, dict) and 'current_claims' in payload:
                return {'verdicts': [{'id': c['id'], 'label': 'plausible_extension', 'stable_fact_ids': [],
                    'support_ids': [], 'contradiction_ids': [], 'reason': '仅格式示例，不代表实际判定'} for c in payload['current_claims']]}
    return examples[kind]


def advance(root, finalize=False):
    from support import ptc, static, longitudinal, state
    root = Path(root)
    if (root / 'BUNDLE_MANIFEST.json').exists():
        for relative, expected in read(root / 'BUNDLE_MANIFEST.json')['immutable_artifacts_sha256'].items():
            path = (root / relative).resolve()
            if not path.is_relative_to(root.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                raise ValueError('immutable bundle input/code changed: ' + relative)
    data = read(root / 'support/study.json')
    replay = Replay(root)
    protocols = {e: read(root / e / 'protocol.json') for e in ['ptc_emotion', 'static_profile', 'longitudinal', 'state_expression']}
    results = {'ptc_emotion': [], 'static_profile': [], 'longitudinal': {}, 'state_expression': {}}
    errors = []
    # Reference sessions are the exact frozen ESC first8 cohort. Never classify
    # their full histories or reuse historical labels from another Judge.
    for session in data['sessions'] + data.get('reference_sessions', []):
        messages = [{k: m[k] for k in ['role', 'content']} for m in session['messages']]
        clipped = ptc.eligible_patient_session(messages, 8)
        scopes = [('first8', clipped[0] if clipped else [])] if session.get('reference') else [('full', messages), ('first8', clipped[0] if clipped else [])]
        for scope, sequence in scopes:
            for index, message in enumerate(sequence):
                if message['role'] != 'patient':
                    continue
                for kind, limit in [('ptc', 6), ('emotion', 4)]:
                    prompt = ptc.make_comparison_prompt(kind, sequence, index) if scope == 'first8' else ptc.make_prompt(kind, sequence, index, limit)
                    unit = f"{session['meeting_id']}:{scope}:{index}:{kind}"
                    try:
                        verdict = ptc.classify(replay.callback('ptc_emotion', '01_labels', unit, kind), kind, prompt)
                        results['ptc_emotion'].append({'run': session['run_id'], 'session': session['meeting_id'], 'scope': scope, 'message_index': index, 'kind': kind, **verdict})
                    except Pending:
                        pass
    for sample in data['static_samples']:
        def static_call(prompt, kind):
            return replay.call('static_profile', '01_recovery' if kind == 'recovery' else '02_checks', sample['sample_id'], kind, prompt)
        try:
            results['static_profile'].append(static.evaluate_sample(sample, data['static_fact_table'], static_call))
        except Pending:
            pass
    for run, dataset in data['longitudinal'].items():
        extracted, audit, complete = [], [], True
        for turn in dataset['turns']:
            try:
                candidates = None
                for attempt in range(2):
                    prompt = protocols['longitudinal']['prompts']['extract'] + json.dumps({'patient': turn['text'], 'context': turn['context']}, ensure_ascii=False)
                    if attempt:
                        prompt += '\n上次输出不合规范，仅输出原 schema，逐字复制证据。'
                    try:
                        raw = replay.call('longitudinal', '01_extract', run + ':' + turn['id'], 'extract', prompt)
                        candidates = json.loads(raw)['claims']; break
                    except ValueError as exc:
                        error = str(exc)
                if candidates is None:
                    errors.append({'evaluator': 'longitudinal', 'unit': run + ':' + turn['id'], 'error': error})
                    # An external processing failure is not successful empty extraction.
                    extracted.append((turn, []))
                    audit.append({'turn': turn['id'], 'extraction_error': error})
                    continue
                details = []
                claims = longitudinal.filter_candidates(turn, candidates, details)
                extracted.append((turn, claims))
                audit.append({'turn': turn['id'], 'raw_response': raw, 'raw_candidates': candidates, 'filtered_claims': claims, 'filter_audit': details})
            except Pending:
                complete = False
        if not complete:
            continue
        prior, judged = [], []
        for turn, claims in extracted:
            try:
                if claims:
                    for attempt in range(2):
                        try:
                            call = replay.callback('longitudinal', '02_nli', run + ':' + turn['id'] + f':attempt{attempt}', 'nli')
                            judged.extend(longitudinal.judge_claims(claims, dataset['catalog']['facts'], list(prior), call)); break
                        except ValueError as exc:
                            if attempt:
                                errors.append({'evaluator': 'longitudinal', 'unit': run + ':' + turn['id'], 'error': str(exc)})
            except Pending:
                pass
            prior.extend(claims)
        results['longitudinal'][run] = {'claims': judged, 'extraction_audit': audit}
    for run in sorted({r['run'] for r in data['state_rows']}):
        rows = [copy.deepcopy(r) for r in data['state_rows'] if r['run'] == run]
        with tempfile.TemporaryDirectory(prefix='gpt_state_') as temporary:
            directory = Path(temporary)
            write(directory / 'manifest.json', {'run': run})
            # Construct tasks are independent. Do not expose patient text at this stage.
            catalog, all_constructs, attempted = {}, True, set()
            for row in rows:
                if row['alignment_status'] != 'aligned':
                    continue
                key = state.digest({'label': row['stage_label'], 'summary': row['stage_summary']})
                if key in attempted:
                    continue
                attempted.add(key)
                try:
                    part = [copy.deepcopy(row)]
                    folder = directory / key; folder.mkdir(exist_ok=True)
                    state.operationalize(part, folder, replay.callback('state_expression', '01_construct', run + ':' + key, 'construct'), workers=1)
                    catalog[key] = part[0]['operationalization']
                except Pending:
                    all_constructs = False
            if not all_constructs:
                continue
            for row in rows:
                if row['alignment_status'] == 'aligned':
                    row['operationalization'] = catalog[state.digest({'label': row['stage_label'], 'summary': row['stage_summary']})]
            verdicts, all_verdicts = [], True
            for row in rows:
                if row.get('operationalization', {}).get('status') != 'operationalizable':
                    continue
                try:
                    construct = row['operationalization']['construct']
                    raw = state.judge_one(row, construct, replay.callback('state_expression', '02_judge', row['id'], 'state_judge'))
                    v = {k: row[k] for k in ['id', 'repeat', 'message_id', 'session_id', 'stage_window_id', 'stage_id', 'stage_label']}
                    v.update(construct=construct, **raw)
                    verified = state.verify_one(v, replay.callback('state_expression', '03_verify', row['id'], 'verify'))
                    verdicts.append(verified)
                    if verified.get('verification_error'):
                        errors.append({'evaluator': 'state_expression', 'unit': row['id'], 'error': verified['verification_error']})
                except Pending:
                    all_verdicts = False
                except ValueError as exc:
                    errors.append({'evaluator': 'state_expression', 'unit': row['id'], 'error': str(exc)})
                    verdicts.append({k: row[k] for k in ['id', 'repeat', 'message_id', 'session_id', 'stage_window_id', 'stage_id', 'stage_label']} | {'error': str(exc)})
            pairs = state.choose_pairs(rows)
            all_controls = True
            usable_pairs = []
            for i, (a, b) in enumerate(pairs):
                try:
                    prompt = protocols['state_expression']['prompts']['difference'] + json.dumps({'a': a['operationalization']['construct'], 'b': b['operationalization']['construct']}, ensure_ascii=False)
                    screen = json.loads(replay.call('state_expression', '04_difference', run + f':pair{i}', 'difference', prompt))
                    if screen['usable']:
                        usable_pairs.append((a, b, screen))
                except Pending:
                    all_controls = False
                except ValueError as exc:
                    errors.append({'evaluator': 'state_expression', 'unit': run + f':pair{i}', 'error': str(exc)})
            if not all_controls:
                continue
            for i, (a, b, _) in enumerate(usable_pairs):
                try:
                    construct = b['operationalization']['construct']
                    raw = state.judge_one(a, construct, replay.callback('state_expression', '05_mismatch', run + f':usable{i}', 'state_judge'))
                    state.verify_one({'construct': construct, **raw}, replay.callback('state_expression', '06_mismatch_verify', run + f':usable{i}', 'verify'))
                except Pending:
                    all_controls = False
                except ValueError as exc:
                    errors.append({'evaluator': 'state_expression', 'unit': run + f':usable{i}', 'error': str(exc)})
            if all_verdicts and all_controls:
                # Replay complete controls through the original aggregation code.
                phase_units = {}
                for i, (a, b) in enumerate(pairs):
                    p = state.DIFFERENCE_PROMPT + json.dumps({'a': a['operationalization']['construct'], 'b': b['operationalization']['construct']}, ensure_ascii=False)
                    phase_units[p] = ('04_difference', run + f':pair{i}', 'difference')
                def control_call(prompt):
                    if prompt in phase_units:
                        phase, unit, kind = phase_units[prompt]
                        return replay.call('state_expression', phase, unit, kind, prompt)
                    # Exact prompts already issued by judge_one/verify_one; select
                    # corresponding response within this run, never another run.
                    for _, (e, phase, task) in replay.tasks.items():
                        if e == 'state_expression' and phase in {'05_mismatch', '06_mismatch_verify'} and task['unit_id'].startswith(run + ':') and task['prompt'] == prompt:
                            return replay.call(e, phase, task['unit_id'], task['kind'], prompt)
                    # An original judge_one/verify_one correction can be reached
                    # only during replay (e.g. repeated control prompts). Make
                    # that dependency visible rather than pending forever with
                    # zero registered tasks. Same prompt, schema and retry bound.
                    kind = 'state_judge' if prompt.startswith(state.JUDGE_PROMPT) else 'verify' if prompt.startswith(state.VERIFY_PROMPT) else None
                    if kind is None:
                        raise ValueError('unknown control replay prompt')
                    return replay.call('state_expression', '07_control_retry', run + ':' + digest(prompt)[:24], kind, prompt)
                try:
                    controls = state.negative_control(rows, verdicts, directory, control_call, workers=1)
                    results['state_expression'][run] = {'rows': rows, 'verdicts': verdicts, 'controls': controls,
                        'summary': state.summarize(rows, verdicts, controls, directory)}
                except Pending:
                    all_controls = False
    for row in results['ptc_emotion']:
        if row['status'] != 'ok':
            errors.append({'evaluator': 'ptc_emotion', 'unit': f"{row['session']}:{row['scope']}:{row['message_index']}:{row['kind']}", 'error': row['error']})
    for row in results['static_profile']:
        for kind in row.get('processing_errors', []):
            errors.append({'evaluator': 'static_profile', 'unit': row['sample_id'] + ':' + kind, 'error': row.get(kind + '_error')})
    progress = replay.flush()
    progress['incomplete_pipelines'] = {'static_samples': len(data['static_samples']) - len(results['static_profile']),
        'longitudinal_runs': len(data['longitudinal']) - len(results['longitudinal']),
        'state_runs': len({r['run'] for r in data['state_rows']}) - len(results['state_expression'])}
    progress.update(processing_errors=errors, status='pending' if progress['pending_tasks'] else 'complete_with_errors' if errors else 'ready_to_finalize')
    write(root / 'progress.json', progress)
    if finalize:
        if progress['pending_tasks']:
            raise ValueError('external answers are still pending; no final results written')
        if any(progress['incomplete_pipelines'].values()):
            raise ValueError('unfinished dependent pipeline; no final results written')
        for evaluator, value in results.items():
            write(root / 'processed' / f'{evaluator}.json', value)
        summaries = {'static_profile': {run: static.summarize([r for r in results['static_profile'] if r['run'] == run]) for run in sorted({r['run'] for r in results['static_profile']})},
            'longitudinal': {run: longitudinal.summarize(v['claims'], data['longitudinal'][run]['turns'], data['longitudinal'][run]['catalog']['facts'], errors=sum(e['evaluator'] == 'longitudinal' and e['unit'].startswith(run + ':') for e in errors)) for run, v in results['longitudinal'].items()},
            'state_expression': {run: v['summary'] for run, v in results['state_expression'].items()},
            'ptc_emotion_counts': []}
        for run in sorted({r['run'] for r in results['ptc_emotion']}):
            for scope in ['full', 'first8']:
                for kind in ['ptc', 'emotion']:
                    part = [r for r in results['ptc_emotion'] if (r['run'], r['scope'], r['kind']) == (run, scope, kind)]
                    summaries['ptc_emotion_counts'].append({'run': run, 'scope': scope, 'kind': kind, 'expected': len(part),
                        'valid': sum(r['status'] == 'ok' for r in part), 'labels': dict(Counter(r['label'] for r in part if r['status'] == 'ok'))})
        write(root / 'processed/summary_blind.json', summaries)
    return progress


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--finalize', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    progress = advance(root, args.finalize)
    print(json.dumps({'status': progress['status'], 'pending_tasks': progress['pending_tasks'],
        'pending_batches': len(progress['pending_batch_paths']), 'processing_errors': len(progress['processing_errors']),
        'details': 'progress.json'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
