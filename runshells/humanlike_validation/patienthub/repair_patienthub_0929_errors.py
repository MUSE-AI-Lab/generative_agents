#!/usr/bin/env python3
"""Same-judge format repair with concrete source-ID hints; no target scores."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import humanlike_validation.patienthub_eval as evaluation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--device', default='cuda:0')
    args = parser.parse_args()
    output = args.output.resolve()
    original_factory = evaluation.make_request
    def concrete_feedback(sample, rubric, category, settings):
        request = original_factory(sample, rubric, category, settings)
        data = json.loads(request['messages'][1]['content'])
        hints = {
            'evidence_message_ids': '必须是已有message_id的字符串数组，互不重复；不要给对象或quote，不要重复同一个id，不能超过本场消息总数。',
            'allowed_client_ids': [m['message_id'] for m in sample['messages'] if m['role'] == 'client'],
            'max_evidence_ids': len(sample['messages']),
        }
        if category == 'consistency':
            hints['factual_evidence_required_for_each_reference'] = data['factual_lexical_candidates']
            hints['factual_only_allowed_profile_fact_ids'] = data['factual_allowed_reference_ids']
            hints['factual_constraint'] = ('若profile_fact_ids包含某id，evidence_message_ids必须至少包含'
                                          '该id候选列表中的一条患者消息，否则校验失败。候选为空的id不能引用。'
                                          '是否可观察和得分仍按原rubric，不因上次失败给低分；无法比较则NA。')
        request['messages'][0]['content'] += (
            '\n这是对格式/证据id校验失败的修复，请遵守以下原有约束的具体提示；'
            '不指定目标分数，也不修改原始病例或rubric：' + json.dumps(hints, ensure_ascii=False))
        return request
    evaluation.make_request = concrete_feedback
    call, verified_metadata = None, None
    repaired = []
    for folder in sorted((output / 'workers').glob('shard*')):
        manifest = evaluation.read_json(folder / 'manifest.json')
        if manifest['status'] not in ('complete', 'completed_with_errors'):
            raise ValueError('wait for ordinary workers and recovery rounds to finish')
        inputs, rubric = evaluation.read_json(folder / 'inputs.json'), evaluation.read_json(folder / 'rubric.json')
        selected = set(manifest['selected_ids'])
        all_results = {sid: evaluation.read_json(folder / 'sessions' / sid / 'result.json')['aspects'] for sid in selected}
        pending = {sid for sid, row in all_results.items() if any(v['status'] == 'error' for v in row.values())}
        if not pending:
            continue
        settings = manifest['identity']['settings']
        if settings['backend'] != 'transformers':
            raise ValueError('this repair adapter is for the frozen local backend only')
        for name, sha in manifest['code_provenance']['files'].items():
            if evaluation.file_hash(ROOT / name) != sha:
                raise ValueError('frozen scoring code changed')
        if call is None:
            call = evaluation.TransformersJudge(settings['model_path'], args.device,
                                                settings['max_context'], settings['timeout'])
            verified_metadata = call.metadata()
        if (verified_metadata['model_files'] != manifest['model_metadata']['model_files']
                or verified_metadata['libraries'] != manifest['model_metadata']['libraries']):
            raise ValueError('repair model identity changed')
        target = folder / 'code' / 'runshells/humanlike_validation/patienthub/repair_patienthub_0929_errors.py'
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(__file__, target)
        adapter = {'version': 'concrete-source-id-format-repair-v1', 'code_sha256': evaluation.file_hash(__file__),
                   'code': str(target.relative_to(folder)), 'pending_sessions': sorted(pending),
                   'started_at': datetime.now(timezone.utc).isoformat(),
                   'policy': 'same frozen rubric/model/full-session grouping; concrete constraint feedback only; no target scores'}
        evaluation.save(folder / 'format_repair_adapter.json', adapter)
        updated = evaluation.evaluate(folder, inputs, rubric, settings, pending, call, retries=2, resume=True)
        all_results.update(updated)
        counts = Counter(v['status'] for row in all_results.values() for v in row.values())
        manifest.update(status='complete' if not counts['error'] else 'completed_with_errors',
                        aspect_status_counts=dict(counts), finished_at=datetime.now(timezone.utc).isoformat())
        adapter['finished_at'] = manifest['finished_at']
        adapter['errors_after'] = counts['error']
        manifest.setdefault('format_repair_adapters', []).append(adapter)
        evaluation.save(folder / 'format_repair_adapter.json', adapter)
        evaluation.save(folder / 'manifest.json', manifest)
        evaluation.write_summaries(folder, evaluation.summarize(inputs, all_results))
        repaired.append({'shard': folder.name, 'status_counts': dict(counts)})
    print(json.dumps(repaired, ensure_ascii=False), flush=True)
    return 0 if all(row['status_counts'].get('error', 0) == 0 for row in repaired) else 1


if __name__ == '__main__':
    raise SystemExit(main())
