"""DeepSeek no-think transport for immutable blind batches; no implicit execution.

Preparation/token estimation are offline. Only `run --execute` can import an API
client. This module is also shipped as run_judge.py in self-contained bundles.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

_WRITE_LOCK = threading.RLock()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def save(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def workflow(root):
    spec = importlib.util.spec_from_file_location('blind_advance', Path(root) / 'advance.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def freeze_reference(source, output):
    """Reconstruct exactly frozen row IDs/history; old labels stay outside inputs."""
    from humanlike_validation.psi_bench_eval import eligible_patient_session
    import pyarrow.parquet as pq
    source, output = Path(source), Path(output)
    if output.exists():
        raise ValueError('reference freeze exists; never overwrite it')
    rows = [json.loads(x) for x in source.read_text().splitlines() if x.strip()]
    grouped = {}
    for row in rows:
        grouped.setdefault(int(row['esc_row_index']), []).append(row)
    origins = {r['origin'] for r in rows}
    if len(origins) != 1:
        raise ValueError('ambiguous frozen ESC source')
    origin = Path(next(iter(origins)))
    sessions, identities, found = [], {}, set()
    offset = 0
    for batch in pq.ParquetFile(origin).iter_batches(columns=['messages', 'source', 'id_source'], batch_size=1024):
        for record in batch.to_pylist():
            index = offset; offset += 1
            if index not in grouped:
                continue
            old = sorted(grouped[index], key=lambda r: r['turn_index'])
            admitted = eligible_patient_session([{'role': 'patient' if m['role'] == 'assistant' else 'doctor', 'content': m['content']} for m in record['messages']], 8)
            if record['source'] != 'ESC' or not admitted or len(old) != 8:
                raise ValueError('frozen ESC identity/admission changed')
            messages, full = admitted
            current = [(i, m['content']) for i, m in enumerate(messages) if m['role'] == 'patient']
            if [(r['message_index'], r['text']) for r in old] != current or any(str(r['id_source']) != str(record['id_source']) or r['full_patient_turns'] != full for r in old):
                raise ValueError('frozen ESC text/history identity mismatch')
            alias = f'REF{len(sessions)+1:03d}'
            sessions.append({'run_id': 'REF', 'meeting_id': alias, 'reference': True, 'messages': messages})
            identities[alias] = {'esc_row_index': index, 'id_source': record['id_source']}
            found.add(index)
    if found != set(grouped):
        raise ValueError('missing frozen ESC rows')
    save(output / 'sessions.json', sessions)
    save(output / 'manifest.json', {'sessions': len(sessions), 'patient_turns': len(rows), 'history_messages': {'ptc': 6, 'emotion': 4},
         'first8': 8, 'sessions_sha256': sha(output / 'sessions.json'), 'frozen_rows_sha256': sha(source), 'source_parquet_sha256': sha(origin),
         'source_parquet': str(origin), 'identity_map': identities, 'old_labels_included': False})
    return {'sessions': len(sessions), 'patient_turns': len(rows), 'judge_calls': 0}


def check_config(config):
    if config['base_url'] != 'https://api.deepseek.com' or config['model'] != 'deepseek-flash' or config['thinking'] != {'type': 'disabled'}:
        raise ValueError('this protocol requires official DeepSeek Flash with thinking disabled')
    if not 1 <= config['transport_attempts'] <= 3:
        raise ValueError('bounded transport_attempts required')


def prepare(experiment, output, private, config_path, reference):
    from humanlike_validation.gpt_judge_bundle import build_bundle
    experiment, output, private = map(Path, (experiment, output, private))
    config = read(config_path); check_config(config)
    if experiment.name in config['blocked_experiments']:
        raise ValueError('R01 is archived for budget/audit only; no new R01 Judge bundle')
    audit_path = experiment / 'r02_review_approval.json'
    audit = read(audit_path)
    if audit.get('experiment_manifest_sha256') != sha(experiment / 'experiment_manifest.json') or any(audit.get(k) != 'pass' for k in ('doctor', 'baseline_fidelity', 'memory')):
        raise ValueError('complete the Doctor/fidelity/memory review for this exact experiment before preparing Judge tasks')
    ref_manifest = read(Path(reference) / 'manifest.json')
    if sha(Path(reference) / 'sessions.json') != ref_manifest['sessions_sha256'] or any(ref_manifest.get(k) != v for k, v in config['esc_reference'].items()):
        raise ValueError('ESC freeze/cohort hash mismatch: do not substitute the frozen reference')
    counts = build_bundle(experiment, output, private)
    data_path = output / 'support/study.json'; data = read(data_path)
    data['reference_sessions'] = read(Path(reference) / 'sessions.json'); save(data_path, data)
    save(private / 'esc_reference_manifest.json', ref_manifest)
    save(private / 'r02_review_approval.json', audit)
    # Keep reference identities/old labels outside the public Judge package.
    save(output / 'reference_manifest.json', {k: ref_manifest[k] for k in ('sessions', 'patient_turns', 'history_messages', 'first8', 'sessions_sha256', 'frozen_rows_sha256')})
    save(output / 'judge_config.json', config)
    project = Path(__file__).resolve().parents[1]
    shutil.copyfile(project / config['pricing_file'], output / 'pricing.json')
    shutil.copyfile(Path(__file__), output / 'run_judge.py')
    save(output / 'execution_scope.json', {'source_experiment': experiment.name, 'manifest_sha256': sha(experiment / 'experiment_manifest.json'),
        'review': {k: audit[k] for k in ('doctor', 'baseline_fidelity', 'memory')}, 'review_sha256': sha(audit_path)})
    (output / 'README.md').write_text('''# DeepSeek no-think 四套类人验证

仅对通过 Doctor / fidelity / memory 审查的新实验评分；R01 保留为档案。患者/Doctor 路由不受影响。
原评分 prompt、schema、label、阈值和后处理沿用文件式 GPT 包。API 每个 task 独立上下文，仅发送该项 prompt；不会发送 support、GT、排名或方法名。

1. `python run_judge.py run --bundle .`：只离线校验并打印待处理任务，不访问网络。
2. 获得用户执行授权后，设置 DEEPSEEK_API_KEY，再运行 `python run_judge.py run --bundle . --execute --workers 8`。同一协调器最多8条独立请求并发，串行写outputs；metadata及transport账本加锁，然后advance.py生成后继任务。默认workers=1；不要并发运行两个runner。并发不改变prompt、重试或评分。
3. 全部任务完成后 `python advance.py --finalize`；再运行 `python run_judge.py compare --bundle .`，只计算同一实际模型/配置的 first8 JS distance。

`thinking.type=disabled` 在每个 API 请求中显式设置。响应 reasoning_content 非空、reasoning_tokens>0、实际模型缺失/发生变化均立即停止；不能把思考输出当 no-think。未返回 reasoning token 计数记为 unavailable，不伪造零。
传输重试最多2次；输出不合 schema 留错误，由原 advance 有界纠正，最终失败保留 NA。实际 request/response model、usage/cache、finish_reason、响应原文和 schema 错误写 transport；API key 不落盘。

ESC 仅使用冻结52场×8条原样本及完整原 recent history，不发送旧标签。旧 ESC 标签留原档案；新标签只写本包 outputs/processed。first8 比较只能使用本包 DeepSeek baseline 与本包 DeepSeek ESC；同一 actual model 与 no-think provenance 不完整时拒绝 JS。每次新实验保守地独立重标 ESC，避免别名版本变化混用。
Static recovery 不看 GT；Longitudinal extraction 不看病例；State 缺原生动态前态继续 NA。其余 rubric 和 original prompts 见各 evaluator/protocol.json。
''', encoding='utf-8')
    # The transport sends each original prompt verbatim; this old human-interface
    # instruction is retained only as a rubric, never added to API messages.
    prompt = output / 'JUDGE_PROMPT.md'
    prompt.write_text(prompt.read_text().replace('外部 GPT Judge', 'DeepSeek no-think Judge'), encoding='utf-8')
    manifest = read(output / 'BUNDLE_MANIFEST.json')
    manifest['immutable_artifacts_sha256'] = {str(p.relative_to(output)): sha(p) for p in output.rglob('*') if p.is_file() and 'outputs' not in p.relative_to(output).parts}
    manifest['immutable_artifacts_sha256'].pop('BUNDLE_MANIFEST.json', None)
    manifest['judge_backend'] = 'deepseek_no_think_v1'; save(output / 'BUNDLE_MANIFEST.json', manifest)
    subprocess.run([sys.executable, '-B', str(output / 'advance.py')], check=True)
    return counts


def verify_bundle(root):
    manifest = read(root / 'BUNDLE_MANIFEST.json')
    if manifest.get('judge_backend') != 'deepseek_no_think_v1':
        raise ValueError('not a prepared DeepSeek bundle; never execute the archived GPT/R01 package')
    for relative, expected in manifest['immutable_artifacts_sha256'].items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()) or sha(path) != expected:
            raise ValueError('immutable input/code changed: ' + relative)
    config = read(root / 'judge_config.json'); check_config(config)
    scope = read(root / 'execution_scope.json')
    if scope.get('scope_type') == 'historical_archive_reevaluation':
        # Archive integrity is distinct from a newly generated baseline's
        # Doctor/fidelity/memory approval. Do not invent those approvals.
        audit = read(root / 'archive_input_audit.json')
        if scope.get('audit_sha256') != sha(root / 'archive_input_audit.json') or any(
                audit.get(k) != 'pass' for k in ('completion', 'transcripts', 'case_facts', 'pre_state_alignment')):
            raise ValueError('historical archive input audit failed')
    elif any(scope['review'].get(k) != 'pass' for k in ('doctor', 'baseline_fidelity', 'memory')):
        raise ValueError('source experiment not approved for evaluation')
    if scope['source_experiment'] in config['blocked_experiments']:
        raise ValueError('source experiment blocked for evaluation')
    return config


def request_options(task, config):
    return {'model': config['model'], 'messages': [{'role': 'user', 'content': task['prompt']}],
        'temperature': config['temperature'], 'max_tokens': config['max_tokens'],
        'response_format': {'type': 'json_object'}, 'extra_body': {'thinking': {'type': 'disabled'}}}


class ProtocolViolation(RuntimeError):
    pass


def answer_task(root, task, config, client, module):
    metadata_path = root / 'outputs/JUDGE_METADATA.json'
    for attempt in range(config['transport_attempts']):
        options = request_options(task, config)
        event = {'task_id': task['task_id'], 'kind': task['kind'], 'attempt': attempt + 1,
            'started_at': datetime.now(timezone.utc).isoformat(), 'request_model': config['model'],
            'request_parameters': {k: v for k, v in options.items() if k != 'messages'},
            'prompt_sha256': hashlib.sha256(task['prompt'].encode()).hexdigest(), 'usage': None}
        try:
            response = client.chat.completions.create(**options)
            raw = response.model_dump(mode='json'); event['response'] = raw
            actual = raw.get('model'); event['response_model'] = actual; event['usage'] = raw.get('usage') or {}
            choice = (raw.get('choices') or [{}])[0]; message = choice.get('message') or {}
            reasoning = (event['usage'].get('completion_tokens_details') or {}).get('reasoning_tokens')
            event['reasoning_tokens_observed'] = reasoning
            if not actual or (message.get('reasoning_content') or '').strip() or '<think>' in (message.get('content') or '').lower() or (reasoning is not None and reasoning != 0):
                raise ProtocolViolation('response does not establish no-think: missing model or unexpected reasoning')
            identity = {'backend': config['backend'], 'endpoint': config['base_url'], 'request_model': config['model'], 'response_model': actual,
                'thinking': config['thinking'], 'temperature': config['temperature'], 'max_tokens': config['max_tokens']}
            fingerprint = digest(identity)
            with _WRITE_LOCK:
                metadata = read(metadata_path) if metadata_path.exists() else None
                if metadata and metadata['fingerprint'] != fingerprint:
                    raise ProtocolViolation('actual model/config changed; stop instead of mixing Judge versions')
                if not metadata:
                    metadata = {'identity': identity, 'fingerprint': fingerprint}; save(metadata_path, metadata)
            event.update(fingerprint=fingerprint, no_think_verified=True)
            try:
                if choice.get('finish_reason') != 'stop':
                    raise ValueError('missing, truncated or abnormal finish_reason')
                value = module.strict_json(message.get('content') or '')
                module.validate(value, task['response_schema'])
                answer = {'task_id': task['task_id'], 'response': value}
            except (ValueError, TypeError) as exc:
                answer = {'task_id': task['task_id'], 'response': None, 'error': str(exc)}
            event['answer'] = answer; event['answer_sha256'] = digest(answer)
            return answer
        except ProtocolViolation as exc:
            event['protocol_error'] = str(exc); raise
        except Exception as exc:
            # SDK retries are disabled. Only transport errors reach this retry.
            event['transport_error'] = type(exc).__name__
            if attempt + 1 == config['transport_attempts']:
                answer = {'task_id': task['task_id'], 'response': None, 'error': 'transport failed after bounded retries'}
                event['answer'] = answer; event['answer_sha256'] = digest(answer)
                return answer
            time.sleep(min(2 ** attempt, 4))
        finally:
            ledger = root / 'transport/calls.jsonl'; ledger.parent.mkdir(exist_ok=True)
            with _WRITE_LOCK:
                with ledger.open('a', encoding='utf-8') as f:
                    f.write(json.dumps(event, ensure_ascii=False) + '\n')


def run(root, execute=False, workers=1):
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError('workers must be between1 and8; one coordinator owns all files')
    root = Path(root).resolve(); config = verify_bundle(root)
    # Use the original standalone advance dependency logic, including bounded
    # correction tasks and final NA. No scores/thresholds are defined here.
    def advance():
        subprocess.run([sys.executable, '-B', str(root / 'advance.py')], check=True, stdout=subprocess.DEVNULL)
    advance(); progress = read(root / 'progress.json')
    if not execute:
        return {'mode': 'offline', 'pending_tasks': progress['pending_tasks'], 'pending_batches': len(progress['pending_batch_paths']), 'api_calls': 0}
    key = os.environ.get(config['api_key_env'])
    if not key:
        raise ValueError('missing API key environment variable: ' + config['api_key_env'])
    import openai
    client = openai.OpenAI(api_key=key, base_url=config['base_url'], timeout=config['timeout_seconds'], max_retries=0)
    module = workflow(root)
    # A single writer prevents conflicting replies; no hidden parallel context.
    lock = root / '.judge.lock'
    with lock.open('a') as handle:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while progress['pending_tasks']:
            pending = {}
            for relative in progress['pending_batch_paths']:
                folder = root / relative; manifest = read(folder / 'manifest.json')
                if sha(folder / 'inputs.jsonl') != manifest['sha256']:
                    raise ValueError('batch hash mismatch')
                for line in (folder / 'inputs.jsonl').read_text().splitlines():
                    task = module.strict_json(line); path = root / 'outputs' / (task['task_id'] + '.jsonl')
                    if path.exists():
                        continue
                    pending[task['task_id']] = task
            halted = threading.Event()
            def work(task):
                if halted.is_set():
                    return None
                try:
                    return answer_task(root, task, config, client, module)
                except ProtocolViolation:
                    halted.set()
                    raise
            done = 0
            started = datetime.now(timezone.utc).isoformat()
            def status():
                save(root / 'transport/run_status.json', {'phase': 'judge_running', 'at': datetime.now(timezone.utc).isoformat(),
                    'wave_started_at': started, 'workers': workers, 'wave_tasks': len(pending), 'wave_completed': done,
                    'remaining_in_wave': len(pending)-done, 'completed_output_files': len(list((root/'outputs').glob('*.jsonl')))})
            status()
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(work, task) for task in pending.values()]
                for future in as_completed(futures):
                    answer = future.result()
                    if answer is None:
                        continue
                    path = root / 'outputs' / (answer['task_id'] + '.jsonl')
                    temporary = path.with_suffix('.tmp')
                    temporary.write_text(json.dumps(answer, ensure_ascii=False) + '\n', encoding='utf-8'); temporary.replace(path)
                    done += 1
                    status()
            advance(); progress = read(root / 'progress.json')
    if any(progress['incomplete_pipelines'].values()):
        raise ValueError('pipeline incomplete with no pending tasks; inspect progress.json, do not treat this as NA/completed')
    save(root / 'transport/run_status.json', {'phase': 'judge_completed', 'at': datetime.now(timezone.utc).isoformat(),
        'status': progress['status'], 'processing_errors': len(progress['processing_errors']), 'workers': workers})
    return {'status': progress['status'], 'processing_errors': len(progress['processing_errors'])}


def complete_js_distance(a_rows, b_rows, labels):
    """Preserve original first8 NA semantics; never renormalize failed labels."""
    if not a_rows:
        return None, 'NA_no_eligible_session'
    if not b_rows or any(r['status'] != 'ok' for r in a_rows + b_rows):
        return None, 'NA_incomplete_classification'
    a, b = Counter(r['label'] for r in a_rows), Counter(r['label'] for r in b_rows)
    p = [a[x]/len(a_rows) for x in labels]
    q = [b[x]/len(b_rows) for x in labels]
    midpoint = [(x+y)/2 for x,y in zip(p,q)]
    distance = math.sqrt(max(0, sum(x*math.log(x/m) for x,m in zip(p,midpoint) if x)/2 + sum(x*math.log(x/m) for x,m in zip(q,midpoint) if x)/2))
    return distance, 'ok'


def compare(root):
    """JS distance base e; only this exact no-think Judge's reference is legal."""
    root = Path(root).resolve(); verify_bundle(root)
    if read(root / 'progress.json')['pending_tasks']:
        raise ValueError('finish all evaluation tasks first')
    metadata = read(root / 'outputs/JUDGE_METADATA.json')
    receipts = {}
    for line in (root / 'transport/calls.jsonl').read_text().splitlines():
        event = json.loads(line)
        if event.get('answer_sha256'):
            receipts.setdefault(event['task_id'], []).append(event)
    # Require genuine transport receipts for every answer, including correction
    # tasks. An imported old ESC label cannot pass this provenance check.
    for path in (root / 'outputs').glob('*.jsonl'):
        for line in path.read_text().splitlines():
            row = json.loads(line)
            matches = [e for e in receipts.get(row['task_id'], []) if e['answer_sha256'] == digest(row)]
            if not matches or any(e.get('fingerprint') != metadata['fingerprint'] for e in matches if e.get('no_think_verified')):
                raise ValueError('unverified/mixed Judge answer')
            if row.get('response') is not None and not any(e.get('no_think_verified') and e.get('fingerprint') == metadata['fingerprint'] for e in matches):
                raise ValueError('valid label lacks no-think response provenance')
    # Rebuild from the verified answers; never trust an imported processed file.
    subprocess.run([sys.executable, '-B', str(root / 'advance.py'), '--finalize'], check=True, stdout=subprocess.DEVNULL)
    rows = read(root / 'processed/ptc_emotion.json')
    from_labels = read(root / 'ptc_emotion/protocol.json')['labels']
    result = []
    for run_id in sorted({r['run'] for r in rows} - {'REF'}):
        for kind, labels in from_labels.items():
            def counts(run):
                part = [r for r in rows if r['run'] == run and r['kind'] == kind and r['scope'] == 'first8']
                return part, Counter(r['label'] for r in part if r['status'] == 'ok')
            a_rows, a = counts(run_id); b_rows, b = counts('REF')
            if len(b_rows) != read(root / 'reference_manifest.json')['patient_turns']:
                raise ValueError('ESC cohort size mismatch')
            value, status = complete_js_distance(a_rows, b_rows, labels)
            result.append({'run': run_id, 'kind': kind, 'js_distance': value, 'status': status, 'baseline_valid': sum(a.values()), 'baseline_expected': len(a_rows),
                'reference_valid': sum(b.values()), 'reference_expected': len(b_rows), 'judge_fingerprint': metadata['fingerprint']})
    save(root / 'processed/ptc_emotion_same_judge_js.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('freeze-reference'); p.add_argument('--source', type=Path, required=True); p.add_argument('--output', type=Path, required=True)
    p = sub.add_parser('prepare'); p.add_argument('--experiment', type=Path, required=True); p.add_argument('--output', type=Path, required=True); p.add_argument('--private', type=Path, required=True)
    p.add_argument('--config', type=Path, default=Path('experiments/config/humanlike_validation/deepseek_no_think_v1.json')); p.add_argument('--reference', type=Path, required=True)
    p = sub.add_parser('run'); p.add_argument('--bundle', type=Path, required=True); p.add_argument('--execute', action='store_true'); p.add_argument('--workers', type=int, default=1)
    p = sub.add_parser('compare'); p.add_argument('--bundle', type=Path, required=True)
    args = vars(parser.parse_args()); command = args.pop('command')
    if command == 'freeze-reference': value = freeze_reference(**args)
    elif command == 'prepare': value = prepare(args['experiment'], args['output'], args['private'], args['config'], args['reference'])
    elif command == 'run': value = run(args['bundle'], args['execute'], args['workers'])
    else: value = compare(args['bundle'])
    print(json.dumps(value, ensure_ascii=False))


if __name__ == '__main__':
    main()
