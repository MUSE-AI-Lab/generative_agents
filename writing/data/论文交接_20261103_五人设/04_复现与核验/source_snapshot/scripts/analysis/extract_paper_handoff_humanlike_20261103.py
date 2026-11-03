"""Offline, explicit-cohort extraction of compact paper evidence; no API calls."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

CASES = [
    ('0929', '林若宁', 'formal5_20261019', 'docs/02_实验分析与评估/类人验证/baseline_formal_5repeats_20261018/analysis_20261019', 'results/humanlike/therapy_process/imcs_classic_v1_1/full_report/analysis', 'baseline_r02_formal5_20261018', 'imcs_classic_v1_1'),
    ('1024', '周远航', 'zyh_1024_formal5_20261025', 'results/analysis/zyh_1024_formal5_20261025/a20261025_01', 'results/analysis/imcs_zyh_1024_v1_1_20261026/a20261026_01', 'baseline_zyh_1024_formal5_20261025', 'imcs_zyh_1024_v1_1_20261026'),
    ('1025', '许芳华', 'xfh_1025_formal5_20261026', 'results/analysis/xfh_1025_formal5_20261026/a20261026_01', 'results/analysis/imcs_xfh_1025_v1_1_20261026/a20261026_01', 'baseline_xfh_1025_formal5_20261026', 'imcs_xfh_1025_v1_1_20261026'),
    ('1101', '赵明远', 'zmy_1101_formal5_tp2kv3g_20261102', 'results/analysis/zmy_1101_formal5_tp2kv3g_20261102/a20261102_01', 'results/analysis/imcs_zmy_1101_v1_1_tp2kv3g_20261102/a20261102_01', 'baseline_zmy_1101_formal5_tp2kv3g_20261102', 'imcs_zmy_1101_v1_1_tp2kv3g_20261102'),
]


def write_csv(path: Path, rows: list[dict]) -> None:
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in row.items()} for row in rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    tables: dict[str, list] = defaultdict(list)
    sources = {}
    attachments = []

    def source(path: Path, role: str = 'table_source') -> Path:
        full = args.root / path
        b = full.read_bytes()
        sources[str(path)] = {'source': str(path), 'sha256': hashlib.sha256(b).hexdigest(), 'bytes': len(b), 'role': role}
        return full

    def read(path: Path):
        return json.loads(source(path).read_text())

    for batch, persona, study, analysis, imcs_analysis, baseline, imcs_study in CASES:
        base = {'batch': batch, 'persona': persona, 'study_id': study}
        ap, ip = Path(analysis), Path(imcs_analysis)
        ph = read(ap / 'patienthub_group.json')
        ph_runs = read(ap / 'patienthub_run.json')
        for row in ph:
            for status in ['ok', 'na', 'error']:
                if status not in row:
                    row[status] = sum(r['n_' + status] for r in ph_runs if r['group'] == row['group'] and r['aspect'] == row['aspect'])
        for name in ['patienthub_group', 'patienthub_run', 'alignment_run', 'coverage', 'run_dynamics']:
            rows = ph if name == 'patienthub_group' else read(ap / (name + '.json'))
            tables[name].extend({**base, **r} for r in rows)
        for row in read(ap / 'alignment_groups.json'):
            for metric in ['turn1_8_js', 'turn9_16_js_observed', 'full_js']:
                tables['alignment_group'].append({**base, 'group': row['group'], 'reference': row['reference'], 'kind': row['kind'], 'metric': metric, **row[metric]})
        for row in read(ap / 'group_dynamics.json'):
            for metric, value in row.items():
                if isinstance(value, dict) and 'mean' in value:
                    tables['dynamics_group'].append({**base, 'group': row['group'], 'metric': metric, **value, 'eligible_sessions': row.get('eligible_sessions'), 'valid_sessions': row.get('valid_sessions')})
        runtime = read(ap / 'runtime_by_run.json')
        runtime_keys = ['baseline_id', 'name', 'run_id', 'repeat_id', 'status', 'sessions', 'patient_turns', 'doctor_turns', 'treatment_completed', 'process_seconds', 'calls', 'api_calls', 'local_calls', 'transport_failures', 'validation_failures', 'unknown_cost_calls', 'cost_cny', 'doctor_module_error_count', 'error', 'native_history_policy', 'native_reset_policy']
        tables['baseline_runs'].extend({**base, **{k: r.get(k) for k in runtime_keys}} for r in runtime)
        for method in sorted({r['baseline_id'] for r in runtime}):
            rr = [r for r in runtime if r['baseline_id'] == method]
            tables['baseline_methods'].append({**base, 'method': method, 'n_runs': len(rr), 'completed_runs': sum(r['status'] == 'completed' for r in rr), **{k: sum(r.get(k, 0) or 0 for r in rr) for k in ['sessions', 'patient_turns', 'cost_cny', 'unknown_cost_calls', 'doctor_module_error_count']}})
        ims = read(ip / 'summary.json')
        for row in read(ip / 'full_method_summary.json'):
            for metric in ['overall', 'late_minus_early', 'dose_adjusted_slope', 'emergence_run_fraction__patient_spontaneous']:
                tables['imcs_group'].append({**base, 'imcs_study_id': imcs_study, 'group': row['group'], 'metric': metric, **row[metric], 'n_sessions': row['n_sessions'], 'zero_IM_sessions': row['zero_IM_sessions'], 'not_observable_or_error_sessions': row.get('not_observable_or_error_sessions')})
            for typ, values in row['types'].items():
                tables['imcs_types'].append({**base, 'group': row['group'], 'type': typ, **values})
            for phase, values in row['phases'].items():
                tables['imcs_phases'].append({**base, 'group': row['group'], 'phase': phase, **values['overall']})
        im_run_keys = ['run_alias', 'group', 'repeat', 'source_sessions', 'coded_sessions', 'codable_sessions', 'complete_run', 'primary', 'phase_early', 'phase_middle', 'phase_late', 'late_minus_early', 'complete__high_order', 'dose_adjusted_slope', 'patient_denominator', 'drop_future_and_in_session_action', 'intervening_doctor_upper_bound']
        tables['imcs_runs'].extend({**base, **{k: r.get(k) for k in im_run_keys}} for r in read(ip / 'extended_runs.json'))
        tables['quality_summary'].append({**base, 'baseline_runs': len(runtime), 'baseline_sessions': sum(r['sessions'] for r in runtime), 'baseline_completed_runs': sum(r['status'] == 'completed' for r in runtime), 'baseline_doctor_error_runs': sum(r.get('doctor_module_error_count', 0) > 0 for r in runtime), 'baseline_unknown_cost_calls': sum(r.get('unknown_cost_calls', 0) for r in runtime), 'baseline_known_cost_cny': sum(r['cost_cny'] for r in runtime), 'patienthub_items': sum(r['ok'] + r['na'] + r['error'] for r in ph), 'patienthub_ok': sum(r['ok'] for r in ph), 'patienthub_na': sum(r['na'] for r in ph), 'patienthub_errors': sum(r['error'] for r in ph), 'ptc_valence_terminal_errors': len(read(ap / 'label_errors.json')), 'imcs_coded_sessions': ims['coded_sessions'], 'imcs_complete_runs': ims['complete_coded_runs'], 'imcs_known_cost_cny': ims['costs']['known_cost_cny'], 'imcs_unknown_cost_attempts': ims['costs']['unknown_cost_attempts'], 'imcs_semantic_gate': ims['semantic_gate']})
        # Small immutable completion/protocol witnesses: originals stay untouched.
        paths = [ap/'report_manifest.json', ap/'doctor_module_error_sensitivity.json', Path('results/humanlike/formal_baseline')/study/'REPORTS_COMPLETE.json', Path('results/humanlike/formal_baseline')/study/'EVALUATION_TASKS_COMPLETE.json', Path('results/humanlike/doctor_adapter')/baseline/'experiment_manifest.json', Path('results/humanlike/therapy_process')/imcs_study/'manifest.json']
        for path in paths:
            if (args.root/path).is_file():
                source(path, 'completion_or_protocol_witness')
                attachments.append({'persona': persona, 'source': str(path)})
    for name, rows in tables.items():
        write_csv(args.out/(name+'.csv'), rows)
    # Reconcile published means against the independent run rows, not just counts.
    reconciled = 0
    for group in tables['patienthub_group']:
        values = [r['score_mean'] for r in tables['patienthub_run'] if r['persona'] == group['persona'] and r['group'] == group['group'] and r['aspect'] == group['aspect'] and r['score_mean'] is not None]
        assert math.isclose(statistics.mean(values), group['mean'], abs_tol=1e-12)
        assert len(values) == group['n_outer_runs'] == 5
        reconciled += 1
    for group in tables['alignment_group']:
        values = [r[group['metric']] for r in tables['alignment_run'] if r['persona'] == group['persona'] and r['group'] == group['group'] and r['kind'] == group['kind'] and r['reference'] == group['reference'] and r[group['metric']] is not None]
        assert math.isclose(statistics.mean(values), group['mean'], abs_tol=1e-12)
        assert len(values) == group['n_outer_runs'] == 5
        reconciled += 1
    for group in tables['imcs_group']:
        if group['metric'] != 'overall':
            continue
        values = [r['primary'] for r in tables['imcs_runs'] if r['persona'] == group['persona'] and r['group'] == group['group']]
        assert math.isclose(statistics.mean(values), group['mean'], abs_tol=1e-12)
        assert math.isclose(statistics.stdev(values), group['sd'], abs_tol=1e-12)
        assert len(values) == group['n'] == 5
        reconciled += 1
    review_witnesses = [
        ('林若宁', 'docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/v1.1/04_论文可用性与后续建议.md'),
        ('周远航', 'results/reports/zyh_1024_formal5_20261025/a20261025_01/PROTOCOL_AND_SOURCE_REVIEW.md'),
        ('许芳华', 'results/reports/xfh_1025_formal5_20261026/a20261026_01/PROTOCOL_AND_SOURCE_REVIEW.md'),
        ('许芳华', 'results/reports/imcs_xfh_1025_v1_1_20261026/a20261026_01/IMCS_V1_1_FULL_REPORT_REVIEWED.md'),
        ('赵明远', 'results/reports/imcs_zmy_1101_v1_1_tp2kv3g_20261102/a20261102_01/IMCS_V1_1_FULL_REPORT.md'),
        ('赵明远', 'results/analysis/imcs_zmy_1101_v1_1_tp2kv3g_20261102/a20261102_01/generation_environment_audit.json'),
    ]
    for persona, path in review_witnesses:
        source(Path(path), 'protocol_and_interpretation_witness')
        attachments.append({'persona': persona, 'source': path})
    write_csv(args.out/'source_manifest.csv', list(sources.values()))
    (args.out/'recommended_attachments.json').write_text(json.dumps(attachments, ensure_ascii=False, indent=2)+'\n')
    checks = {'personas': len(CASES), 'baseline_runs': len(tables['baseline_runs']), 'baseline_sessions': sum(r['sessions'] for r in tables['baseline_runs']), 'patienthub_group_rows': len(tables['patienthub_group']), 'patienthub_run_rows': len(tables['patienthub_run']), 'imcs_runs': len(tables['imcs_runs']), 'imcs_sessions': sum(r['coded_sessions'] for r in tables['imcs_runs']), 'patienthub_status_conservation': all(r['patienthub_ok']+r['patienthub_na']+r['patienthub_errors']==4320 for r in tables['quality_summary']), 'new_api_calls': 0}
    assert checks['baseline_runs'] == 100 and checks['baseline_sessions'] == 1200
    assert checks['patienthub_run_rows'] == 1440 and checks['patienthub_group_rows'] == 288
    assert checks['imcs_runs'] == 120 and checks['imcs_sessions'] == 1440
    assert checks['patienthub_status_conservation']
    checks['group_means_reconciled_to_runs'] = reconciled
    (args.out/'verification.json').write_text(json.dumps(checks, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(checks, ensure_ascii=False))


if __name__ == '__main__':
    main()
