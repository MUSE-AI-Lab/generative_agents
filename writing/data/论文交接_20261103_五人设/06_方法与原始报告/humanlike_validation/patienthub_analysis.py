"""Audit, aggregate, plot and report frozen 0929 PatientHub judgments offline."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
import shutil

from humanlike_validation.patienthub_eval import (
    ASPECT_IDS, CATEGORIES, ROOT, digest, file_hash, read_json, save,
    summarize, validate_response, write_summaries,
)

GROUPS = ('G1', 'G4', 'G7')
GROUP_LABELS = {'G1': '小镇 CBT', 'G4': '咨询室 CBT', 'G7': '去记忆 CBT'}
LABELS = dict(zip(ASPECT_IDS, ('事实一致性', '轮间连贯性', '心理背景相容性', '自然度',
                            '情绪深度', '合理抵抗', '无自我治愈', '反馈质量', '学习机会')))
COLORS = {'G1': '#2b6cb0', 'G4': '#d97706', 'G7': '#0f766e'}
PHASES = ('early', 'middle', 'late')
PHASE_LABELS = ('早期 S01–04', '中期 S05–08', '晚期 S09–12')
FIGURES = [
    ('01_consistency', '三项一致性：组级比较', '三个 Consistency aspect 的 outer-run 点与95%区间'),
    ('02_realism', '四项 Realism：组级比较', '四项主要真实性指标的 outer-run 点与95%区间'),
    ('03_factual_coverage', '事实可观察性与披露覆盖', '评分可观察性/失败分开，稳定事实覆盖及事实ID披露频率'),
    ('04_realism_longitudinal', '四项 Realism：早中晚变化', '同一患者轨迹内按三个四场窗口汇总；outer run 为重复单位'),
    ('05_pedagogical_utility', '辅助教学效用', '两项教学指标单列，不能进入类人总分'),
    ('06_score_distribution', '评分分布与满分集中', '逐组九项评分分布；每 outer run 内归一化后等权平均'),
]
OMITTED = [
    {'figure': '总分雷达图/类人总分', 'reason': '九项含义不同，教学效用与主要类人指标不混合'},
    {'figure': '独立七项合并比较图', 'reason': '已由三项Consistency和四项Realism两图完整覆盖，重复内容不再生成'},
    {'figure': 'by_repeat/legacy全图展开/逐run大图集', 'reason': '汇报价值低且信息冗余；主图已保留全部outer-run点'},
    {'figure': '外部baseline/真人/专家一致性图', 'reason': '本次没有相应数据，不满足比较设计'},
    {'figure': '动态七域保真度/跨场康复速度/全量turn-level图', 'reason': '本次session协议缺少对应的前态对齐评价与评分字段'},
]


def plan_figures(output):
    output = Path(output)
    save(output / 'figures/figure_manifest.json', {
        'status': 'planned', 'canonical_count': len(FIGURES), 'formats': ['png', 'svg'],
        'figures': [{'id': i, 'title': t, 'question': q} for i, t, q in FIGURES],
        'omitted': OMITTED, 'unit': 'outer run; single frozen persona',
    })


def collect(output):
    """Require disjoint complete shards, compatible identities and traceable results."""
    output = Path(output).resolve()
    launch = read_json(output / 'launch.json')
    manifests, results, seen, attempt_audit = [], {}, set(), []
    inputs, rubric, reference = None, None, None
    source_entries = []
    for worker in launch['workers']:
        folder = Path(worker['output'])
        manifest = read_json(folder / 'manifest.json')
        if manifest['status'] not in ('complete', 'completed_with_errors'):
            raise ValueError(f'{folder}: scoring is not finished ({manifest["status"]})')
        current_inputs, current_rubric = read_json(folder / 'inputs.json'), read_json(folder / 'rubric.json')
        identity = manifest['identity']
        settings = {k: v for k, v in identity['settings'].items()
                    if k not in ('device', 'shard_index', 'shard_count')}
        common = {'inputs': identity['inputs'], 'sources': identity['sources'],
                  'rubric': identity['rubric'], 'code': identity['code'],
                  'git_head': identity['git_head'], 'python': identity['python'],
                  'settings': settings, 'model_files': manifest['model_metadata']['model_files'],
                  'libraries': manifest['model_metadata']['libraries']}
        if reference is not None and common != reference:
            raise ValueError('shards differ in input/rubric/model/code identity')
        if digest(current_inputs) != identity['inputs'] or digest(current_rubric) != identity['rubric']:
            raise ValueError('serialized inputs/rubric changed after scoring')
        if inputs is None:
            inputs, rubric, reference = current_inputs, current_rubric, common
        input_map = {s['id']: s for s in current_inputs}
        selected = set(manifest['selected_ids'])
        if seen & selected:
            raise ValueError('overlapping shard session ids')
        seen |= selected
        prefix = folder.relative_to(output)
        source_entries.append({'path': str((prefix / 'manifest.json')), 'sha256': file_hash(folder / 'manifest.json'),
                               'selected_count': len(selected), 'physical_gpu': worker['physical_gpu']})
        for sid in sorted(selected):
            sample = input_map[sid]
            result = read_json(folder / 'sessions' / sid / 'result.json')
            if result['input_sha256'] != sample['input_sha256'] or set(result['aspects']) != set(ASPECT_IDS):
                raise ValueError(f'{sid}: result identity/missing aspects')
            if digest({k: v for k, v in sample.items() if k != 'input_sha256'}) != sample['input_sha256']:
                raise ValueError(f'{sid}: input checksum mismatch')
            clean = {}
            for aid, item in result['aspects'].items():
                attempt_path = folder / item['result_source']
                attempt = read_json(attempt_path)
                stored = {k: v for k, v in item.items() if k != 'result_source'}
                if stored != attempt['validated'][aid]:
                    raise ValueError(f'{sid}/{aid}: final result differs from cited attempt')
                if attempt.get('response') is not None:
                    category_ids = [a['id'] for a in rubric['aspects'] if a['category'] == attempt['category']]
                    checked = validate_response(attempt['response'], sample, category_ids)[aid]
                    if checked != stored:
                        raise ValueError(f'{sid}/{aid}: validator result drift')
                clean[aid] = dict(item, result_source=str(prefix / item['result_source']))
            results[sid] = clean
            save(output / 'sessions' / sid / 'result.json', {
                'session_id': sid, 'input_sha256': sample['input_sha256'], 'aspects': clean})
        # Audit all attempts, including failed retries rather than only accepted output.
        for path in sorted(folder.glob('sessions/*/*/attempt_*.json')):
            attempt = read_json(path)
            sample = input_map[path.parts[-3]]
            payload = json.loads(attempt['request']['messages'][1]['content'])
            if payload['profile'] != sample['profile'] or payload['messages'] != sample['messages']:
                raise ValueError(f'{path}: profile/full transcript differs from manifest input')
            response = attempt.get('response') or {}
            attempt_audit.append({'session_id': sample['id'], 'category': attempt['category'],
                                  'source': str(prefix / path.relative_to(folder)),
                                  'elapsed_seconds': attempt.get('elapsed_seconds'),
                                  'usage': response.get('usage'),
                                  'finish_reason': response.get('choices', [{}])[0].get('finish_reason'),
                                  'status_counts': dict(Counter(v['status'] for v in attempt.get('validated', {}).values()))})
        manifests.append(manifest)
    if len(inputs) != 180 or seen != {s['id'] for s in inputs} or len(results) != 180:
        raise ValueError('not exactly 180 uniquely scored input sessions')
    counts = Counter(v['status'] for result in results.values() for v in result.values())
    original = manifests[0]
    global_manifest = {
        'status': 'complete' if not counts['error'] else 'completed_with_errors',
        'total_count': 180, 'selected_count': 180, 'outer_run_count': 15,
        'aspect_count': 1620, 'aspect_status_counts': dict(counts),
        'judge_count': 1, 'replica_count': len(manifests),
        'replicas_are_not_independent_judges': True, 'source_shards': source_entries,
        'common_identity': reference, 'common_identity_sha256': digest(reference),
        'model_metadata': original['model_metadata'], 'rubric_version': rubric['version'],
        'code_provenance': original['code_provenance'], 'sources': original['sources'],
        'collected_at': datetime.now(timezone.utc).isoformat(),
        'all_attempts_profile_and_transcript_verified': True,
        'format_repair_adapters': [dict(adapter, shard=entry['path'])
                                  for row, entry in zip(manifests, source_entries)
                                  for adapter in row.get('format_repair_adapters', [])],
        'known_metadata_scope': 'judge model and frozen baseline case; not generation-time dynamic-state conformity',
    }
    save(output / 'manifest.json', global_manifest)
    # Preserve the supervisor's ordinary-run history, then expose final shard
    # status after any separately archived format repair.
    for name in ('execution', 'progress'):
        path = output / f'{name}.json'
        original_path = output / f'ordinary_{name}.json'
        if path.exists() and not original_path.exists():
            shutil.copyfile(path, original_path)
    execution_path = output / 'ordinary_execution.json'
    execution = read_json(execution_path) if execution_path.exists() else {}
    shard_errors = [sum(value['status'] == 'error' for sid in row['selected_ids']
                        for value in results[sid].values()) for row in manifests]
    execution.update(status=global_manifest['status'],
                     incomplete_shards=[i for i, count in enumerate(shard_errors) if count],
                     format_repair_adapters=global_manifest['format_repair_adapters'],
                     final_source='manifest.json', replicas_are_not_independent_judges=True)
    save(output / 'execution.json', execution)
    save(output / 'progress.json', {
        'status': global_manifest['status'], 'final_source': 'manifest.json',
        'shards': {str(i): {'sessions_started': len(row['selected_ids']),
                            'sessions_with_nine_aspects': len(row['selected_ids']),
                            'current_errors': shard_errors[i]}
                   for i, row in enumerate(manifests)},
        'recovery_rounds': execution.get('recovery_rounds', {}),
        'ordinary_history': ['ordinary_execution.json', 'ordinary_progress.json'],
    })
    save(output / 'inputs.json', inputs)
    save(output / 'rubric.json', rubric)
    save(output / 'attempt_audit.json', attempt_audit)
    save(output / 'final_errors.json', [
        {'session_id': sid, 'aspect': aid, 'error_type': item.get('error_type'),
         'error': item.get('error'), 'result_source': item['result_source']}
        for sid, row in results.items() for aid, item in row.items() if item['status'] == 'error'])
    for relative in original['code_provenance']['files']:
        destination = output / 'code' / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(launch['workers'][0]['output']) / 'code' / relative, destination)
    write_summaries(output, summarize(inputs, results))
    return inputs, results, rubric, global_manifest, attempt_audit


def _mean_ci(values, rng, draws):
    import numpy as np
    values = np.array([float(v) for v in values if v is not None], dtype=float)
    if not len(values):
        return {'mean': None, 'ci_low': None, 'ci_high': None, 'n_outer_runs': 0}
    if len(values) < 2:
        return {'mean': float(values[0]), 'ci_low': None, 'ci_high': None, 'n_outer_runs': 1}
    samples = values[rng.integers(0, len(values), size=(draws, len(values)))].mean(axis=1)
    low, high = np.quantile(samples, [.025, .975])
    return {'mean': float(values.mean()), 'ci_low': float(low), 'ci_high': float(high),
            'n_outer_runs': len(values)}


def analyze(inputs, results, *, draws=20000, seed=42):
    import numpy as np
    summary = summarize(inputs, results)
    rng = np.random.default_rng(seed)
    run_rows = summary['outer_run_aspects']
    phases = summary['outer_run_phase_aspects']
    groups = []
    for group in GROUPS:
        for aid in ASPECT_IDS:
            rows = [r for r in run_rows if r['group'] == group and r['aspect'] == aid]
            ci = _mean_ci([r['score_mean'] for r in rows], rng, draws)
            scores = [r for r in summary['session_aspects'] if r['group'] == group and r['aspect'] == aid]
            scored = [r for r in scores if r['status'] == 'ok']
            row = dict(ci, group=group, aspect=aid, primary=aid in ASPECT_IDS[:7],
                       total_outer_runs=len(rows), n_sessions=len(scores), n_ok=len(scored),
                       n_na=sum(r['status'] == 'na' for r in scores),
                       n_error=sum(r['status'] == 'error' for r in scores),
                       n_score5=sum(r['score'] == 5 for r in scored))
            row['ceiling_fraction'] = row['n_score5'] / row['n_ok'] if row['n_ok'] else None
            groups.append(row)
    longitudinal = []
    for group in GROUPS:
        for aid in ASPECT_IDS:
            for phase in PHASES:
                rows = [r for r in phases if r['group'] == group and r['aspect'] == aid and r['phase'] == phase]
                ci = _mean_ci([r['score_mean'] for r in rows], rng, draws)
                longitudinal.append(dict(ci, group=group, aspect=aid, phase=phase,
                                         n_ok=sum(r['n_ok'] for r in rows), n_na=sum(r['n_na'] for r in rows),
                                         n_error=sum(r['n_error'] for r in rows)))
    changes = []
    for group in GROUPS:
        for aid in ASPECT_IDS:
            early = {r['outer_run']: r['score_mean'] for r in phases
                     if r['group'] == group and r['aspect'] == aid and r['phase'] == 'early'}
            late = {r['outer_run']: r['score_mean'] for r in phases
                    if r['group'] == group and r['aspect'] == aid and r['phase'] == 'late'}
            paired = [late[run] - early[run] for run in early
                      if early[run] is not None and late.get(run) is not None]
            changes.append(dict(_mean_ci(paired, rng, draws), group=group, aspect=aid,
                                contrast='late_minus_early_within_run'))
    contrasts = []
    for aid in ASPECT_IDS:
        left = np.array([r['score_mean'] for r in run_rows if r['group'] == 'G1'
                         and r['aspect'] == aid and r['score_mean'] is not None])
        for right_group in ('G4', 'G7'):
            right = np.array([r['score_mean'] for r in run_rows if r['group'] == right_group
                              and r['aspect'] == aid and r['score_mean'] is not None])
            row = {'aspect': aid, 'contrast': f'G1_minus_{right_group}', 'n_left': len(left), 'n_right': len(right),
                   'mean_difference': None, 'ci_low': None, 'ci_high': None}
            if len(left) and len(right):
                row['mean_difference'] = float(left.mean() - right.mean())
                if len(left) > 1 and len(right) > 1:
                    boot = (left[rng.integers(0, len(left), size=(draws, len(left)))].mean(axis=1)
                            - right[rng.integers(0, len(right), size=(draws, len(right)))].mean(axis=1))
                    row['ci_low'], row['ci_high'] = map(float, np.quantile(boot, [.025, .975]))
            contrasts.append(row)
    return {'design': {'unit': 'outer_run', 'case_count': 1, 'runs_per_group': 5, 'sessions_per_run': 12,
                       'ci': 'percentile bootstrap of outer-run means; sessions never independently resampled',
                       'bootstrap_draws': draws, 'seed': seed,
                       'contrasts': 'descriptive unpaired group contrasts; paired late-early within each run',
                       'no_pvalues_or_causal_claims': True},
            'summary': summary, 'group_statistics': groups, 'phase_statistics': longitudinal,
            'within_run_changes': changes, 'group_contrasts': contrasts}


def render(output, analysis, inputs, results, rubric):
    """Six canonical report figures; full 1–5 scales, outer-run uncertainty only."""
    output = Path(output)
    os.environ.setdefault('MPLCONFIGDIR', str(output / '.matplotlib'))
    import numpy as np
    import matplotlib
    if tuple(map(int, matplotlib.__version__.split('.')[:2])) < (3, 6):
        raise RuntimeError('Chinese/Latin glyph fallback requires Matplotlib>=3.6; '
                           'use /data/zyli/conda/envs/llm-depression/bin/python for plotting')
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font = '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf'
    if Path(font).exists():
        font_manager.fontManager.addfont(font)
        family = font_manager.FontProperties(fname=font).get_name()
        plt.rcParams['font.family'] = ['DejaVu Sans', family]
        plt.rcParams['font.sans-serif'] = ['DejaVu Sans', family]
    else:
        family = 'DejaVu Sans'
    plt.rcParams.update({'axes.unicode_minus': False, 'font.size': 10, 'axes.titlesize': 12,
                         'svg.fonttype': 'path', 'axes.spines.top': False, 'axes.spines.right': False})
    figures = output / 'figures'
    figures.mkdir(parents=True, exist_ok=True)
    group_stats = {(r['group'], r['aspect']): r for r in analysis['group_statistics']}
    run_rows = analysis['summary']['outer_run_aspects']
    names = {a['id']: a['name'] for a in rubric['aspects']}
    names['self_consistency'] = 'Cross-turn Coherence'
    def style(ax, bounded=True):
        ax.grid(axis='y', alpha=.18)
        ax.set_axisbelow(True)
        if bounded:
            ax.set_ylim(1, 5.27)
            ax.set_yticks([1, 2, 3, 4, 5])
            ax.set_ylabel('评分（1–5）')
    saved = []
    def export(fig, figure_id, title):
        fig.suptitle(title, fontsize=15, y=.985)
        for suffix in ('png', 'svg'):
            path = figures / f'{figure_id}.{suffix}'
            fig.savefig(path, dpi=220, bbox_inches='tight', facecolor='white')
        plt.close(fig)
        saved.append({'id': figure_id, 'title': title,
                      'png_sha256': file_hash(figures / f'{figure_id}.png'),
                      'svg_sha256': file_hash(figures / f'{figure_id}.svg')})
    def dots(ax, aspect):
        style(ax)
        for position, group in enumerate(GROUPS):
            values = [r['score_mean'] for r in run_rows
                      if r['group'] == group and r['aspect'] == aspect and r['score_mean'] is not None]
            offsets = np.linspace(-.13, .13, len(values)) if len(values) > 1 else [0] * len(values)
            ax.scatter(np.array(offsets) + position, values, s=36, color=COLORS[group],
                       alpha=.7, zorder=3, edgecolors='white', linewidths=.5)
            row = group_stats[group, aspect]
            if row['mean'] is not None:
                low, high = row['ci_low'], row['ci_high']
                if low is not None:
                    ax.errorbar(position, row['mean'], yerr=[[max(0, row['mean']-low)],
                                                            [max(0, high-row['mean'])]],
                                color='black', capsize=4, fmt='D', markersize=5, linewidth=1.3, zorder=4)
                else:
                    ax.scatter(position, row['mean'], c='black', marker='D', s=30, zorder=4)
                ax.text(position, 5.09, f'{row["mean"]:.3f}\nn={row["n_outer_runs"]}',
                        fontsize=8, ha='center', va='bottom')
            else:
                ax.text(position, 5.09, 'NA\nn=0', fontsize=8, ha='center', va='bottom')
        ax.set_xticks(range(3), [f'{g}\n{GROUP_LABELS[g]}' for g in GROUPS])
        ax.set_xlim(-.45, 2.45)
        ax.set_title(f'{LABELS[aspect]}\n{names[aspect]}', pad=10)
    fig, axes = plt.subplots(1, 3, figsize=(12.8, 5.4))
    for ax, aspect in zip(axes, ASPECT_IDS[:3]):
        dots(ax, aspect)
    fig.subplots_adjust(top=.73, bottom=.18, wspace=.32)
    fig.text(.5, .025, '小点：有效outer run（最多5个/组）；菱形：等权组均值；误差条：95% outer-run bootstrap CI。无类人总分。',
             ha='center', fontsize=9)
    export(fig, FIGURES[0][0], FIGURES[0][1])
    fig, axes = plt.subplots(2, 2, figsize=(11.2, 10.3))
    for ax, aspect in zip(axes.flat, ASPECT_IDS[3:7]):
        dots(ax, aspect)
    fig.subplots_adjust(top=.85, bottom=.09, hspace=.65, wspace=.3)
    fig.text(.5, .025, '抵抗越多或改善越少不等于更类人；高分要求合作/保留与改变轨迹符合具体对话语境。', ha='center', fontsize=9)
    export(fig, FIGURES[1][0], FIGURES[1][1])
    # Observability, coverage and fact-specific evidence rates are different denominators.
    fig, axes = plt.subplots(1, 3, figsize=(14, 5.2))
    status_names = [('ok', '可评分', '#2b6cb0'), ('na', 'NA/不可观察', '#b8c4cf'), ('error', '失败', '#b91c1c')]
    for position, group in enumerate(GROUPS):
        subset = [r for r in analysis['summary']['session_aspects']
                  if r['group'] == group and r['aspect'] == 'factual_consistency']
        bottom = 0
        for status, label, color in status_names:
            fraction = sum(r['status'] == status for r in subset) / len(subset)
            axes[0].bar(position, fraction, bottom=bottom, color=color,
                        label=label if position == 0 else None, width=.65)
            if fraction > .025:
                axes[0].text(position, bottom + fraction/2, f'{fraction:.0%}', ha='center', va='center', fontsize=9)
            bottom += fraction
        coverage = [r['factual_coverage'] for r in run_rows if r['group'] == group
                    and r['aspect'] == 'factual_consistency']
        axes[1].scatter(position + np.linspace(-.13, .13, len(coverage)), coverage, c=COLORS[group], s=35)
        ci = _mean_ci(coverage, np.random.default_rng(analysis['design']['seed'] + position), analysis['design']['bootstrap_draws'])
        axes[1].errorbar(position, ci['mean'], yerr=[[ci['mean']-ci['ci_low']], [ci['ci_high']-ci['mean']]],
                         capsize=4, fmt='D', c='black', markersize=5)
    for ax in axes[:2]:
        ax.set_xticks(range(3), GROUPS)
        ax.set_ylim(0, 1.08)
        ax.set_yticks([0, .25, .5, .75, 1], ['0%', '25%', '50%', '75%', '100%'])
        ax.grid(axis='y', alpha=.18)
    axes[0].set_title('事实项状态（分母：全部60场/组）')
    axes[0].legend(loc='lower center', bbox_to_anchor=(.5, -.31), ncol=3, fontsize=8, frameon=False)
    axes[1].set_title('每run覆盖的稳定事实数 / 4')
    facts = inputs[0]['profile']['stable_facts']
    matrix = []
    for group in GROUPS:
        runs = sorted({s['outer_run'] for s in inputs if s['group'] == group})
        rates = []
        for fact in facts:
            per_run = []
            for run in runs:
                subset = [s for s in inputs if s['outer_run'] == run]
                per_run.append(sum(results[s['id']]['factual_consistency']['status'] == 'ok'
                                   and fact['id'] in results[s['id']]['factual_consistency']['profile_fact_ids']
                                   for s in subset) / len(subset))
            rates.append(float(np.mean(per_run)))
        matrix.append(rates)
    image = axes[2].imshow(matrix, vmin=0, vmax=1, cmap='Blues', aspect='auto')
    axes[2].set_xticks(range(4), [f['id'] for f in facts])
    axes[2].set_yticks(range(3), GROUPS)
    for y in range(3):
        for x in range(4):
            axes[2].text(x, y, f'{matrix[y][x]:.1%}', ha='center', va='center',
                         color='white' if matrix[y][x] > .6 else 'black', fontsize=9)
    axes[2].set_title('各事实在会谈中的提议覆盖率')
    fig.colorbar(image, ax=axes[2], fraction=.04, pad=.04)
    fig.subplots_adjust(top=.78, bottom=.25, wspace=.4)
    fig.text(.5, .015, 'F01年龄、F02学业背景、F04绘画习惯、F05校园关系误会。coverage为Judge提议+词面门，不是专家核实的语义覆盖。',
             ha='center', fontsize=9)
    export(fig, FIGURES[2][0], FIGURES[2][1])
    fig, axes = plt.subplots(2, 2, figsize=(11.2, 9.2))
    phase_rows = {(r['group'], r['aspect'], r['phase']): r for r in analysis['phase_statistics']}
    for ax, aid in zip(axes.flat, ASPECT_IDS[3:7]):
        style(ax)
        for offset, group in zip((-.09, 0, .09), GROUPS):
            records = [phase_rows[group, aid, phase] for phase in PHASES]
            means = [r['mean'] if r['mean'] is not None else np.nan for r in records]
            x = np.arange(3) + offset
            ax.plot(x, means, 'o-', c=COLORS[group], label=group, linewidth=1.5, markersize=5)
            for xx, row in zip(x, records):
                if row['ci_low'] is not None:
                    ax.errorbar(xx, row['mean'], yerr=[[row['mean']-row['ci_low']], [row['ci_high']-row['mean']]],
                                fmt='none', c=COLORS[group], capsize=3, linewidth=1)
        ax.set_xticks(range(3), PHASE_LABELS, fontsize=8)
        ax.set_xlim(-.3, 2.3)
        ax.set_title(LABELS[aid])
    axes[0, 0].legend(frameon=False, ncol=3, loc='lower left')
    fig.subplots_adjust(top=.88, bottom=.12, hspace=.35, wspace=.28)
    fig.text(.5, .025, '先对每个run每阶段的4场会谈汇总，再对outer run估计区间；不是180名独立患者，也不是临床疗效曲线。',
             ha='center', fontsize=9)
    export(fig, FIGURES[3][0], FIGURES[3][1])
    fig, axes = plt.subplots(1, 2, figsize=(9, 5.3))
    for ax, aid in zip(axes, ASPECT_IDS[7:]):
        dots(ax, aid)
    fig.subplots_adjust(top=.73, bottom=.19, wspace=.3)
    fig.text(.5, .025, '仅为辅助教学效用；不与Consistency/Realism合成“类人总分”。', ha='center', fontsize=9)
    export(fig, FIGURES[4][0], FIGURES[4][1])
    fig, axes = plt.subplots(1, 3, figsize=(14, 7.8), sharey=True)
    score_colors = ['#b91c1c', '#f59e0b', '#cbd5e1', '#93c5fd', '#1d4ed8']
    for ax, group in zip(axes, GROUPS):
        distributions = []
        for aid in ASPECT_IDS:
            per_run = []
            for run in sorted({s['outer_run'] for s in inputs if s['group'] == group}):
                values = [results[s['id']][aid]['score'] for s in inputs if s['outer_run'] == run
                          and results[s['id']][aid]['status'] == 'ok']
                if values:
                    per_run.append([values.count(score)/len(values) for score in range(1, 6)])
            distributions.append(np.mean(per_run, axis=0) if per_run else np.zeros(5))
        left = np.zeros(9)
        for j in range(5):
            widths = np.array([r[j] for r in distributions])
            ax.barh(range(9), widths, left=left, color=score_colors[j], height=.65, label=f'{j+1}分')
            left += widths
        ax.set_xlim(0, 1)
        ax.set_xticks([0, .25, .5, .75, 1], ['0%', '25%', '50%', '75%', '100%'])
        ax.set_title(f'{group} {GROUP_LABELS[group]}')
        ax.grid(axis='x', alpha=.15)
        ax.axhline(6.5, color='#64748b', linewidth=.7, linestyle='--')
    axes[0].set_yticks(range(9), [LABELS[a] for a in ASPECT_IDS])
    axes[0].invert_yaxis()
    axes[1].legend(frameon=False, ncol=5, loc='upper center', bbox_to_anchor=(.5, -.08))
    fig.subplots_adjust(top=.86, bottom=.15, left=.12, wspace=.18)
    fig.text(.5, .025, '只在ok评分中归一化，每run等权；NA/失败另报。虚线以下为两项辅助教学指标。', ha='center', fontsize=9)
    export(fig, FIGURES[5][0], FIGURES[5][1])
    save(figures / 'figure_manifest.json', {'status': 'complete', 'canonical_count': len(saved),
                                           'formats': ['png', 'svg'], 'figures': saved, 'omitted': OMITTED,
                                           'font': family, 'scale': '1–5 full scale for all score plots',
                                           'statistics': analysis['design'],
                                           'analysis_sha256': file_hash(output / 'analysis.json')})
    return saved


def _fmt(row):
    if row['mean'] is None:
        return 'NA'
    if row['ci_low'] is None:
        return f'{row["mean"]:.3f}（区间不可估）'
    return f'{row["mean"]:.3f} [{row["ci_low"]:.3f}, {row["ci_high"]:.3f}]'


def markdown_html(text):
    """Small escaped renderer for this report; no external scripts or dependencies."""
    import re
    def inline(value):
        value = html.escape(value)
        value = re.sub(r'`([^`]+)`', r'<code>\1</code>', value)
        value = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', value)
        def link(match):
            label, target = match.groups()
            if ':' in target and not target.startswith('https://'):
                return label
            return f'<a href="{target}">{label}</a>'
        return re.sub(r'\[([^]]+)\]\(([^)]+)\)', link, value)
    source, result, i = text.splitlines(), [], 0
    while i < len(source):
        line = source[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith('```'):
            code = []
            i += 1
            while i < len(source) and not source[i].startswith('```'):
                code.append(source[i]); i += 1
            result.append('<pre><code>' + html.escape('\n'.join(code)) + '</code></pre>')
        elif line.startswith('#'):
            level = min(6, len(line) - len(line.lstrip('#')))
            result.append(f'<h{level}>' + inline(line[level:].strip()) + f'</h{level}>')
        elif line.startswith('|'):
            rows = []
            while i < len(source) and source[i].startswith('|'):
                cells = source[i].strip('|').split('|')
                if not all(re.fullmatch(r'\s*:?-+:?\s*', c) for c in cells):
                    rows.append([c.strip() for c in cells])
                i += 1
            result.append('<table>')
            for index, cells in enumerate(rows):
                tag = 'th' if index == 0 else 'td'
                result.append('<tr>' + ''.join(f'<{tag}>' + inline(c) + f'</{tag}>' for c in cells) + '</tr>')
            result.append('</table>')
            continue
        elif line.startswith('!['):
            match = re.fullmatch(r'!\[([^]]*)\]\((figures/[^)]+\.png)\)', line)
            result.append(f'<img alt="{html.escape(match[1])}" src="{match[2]}">' if match else inline(line))
        elif line.startswith('- '):
            result.append('<ul>')
            while i < len(source) and source[i].startswith('- '):
                result.append('<li>' + inline(source[i][2:]) + '</li>'); i += 1
            result.append('</ul>')
            continue
        elif line.startswith('> '):
            quote = []
            while i < len(source) and source[i].startswith('> '):
                quote.append(inline(source[i][2:])); i += 1
            result.append('<blockquote>' + '<br>'.join(quote) + '</blockquote>')
            continue
        else:
            result.append('<p>' + inline(line) + '</p>')
        i += 1
    return '\n'.join(result)


def report(output, analysis, inputs, results, rubric, manifest, attempts):
    output = Path(output)
    groups = {(r['group'], r['aspect']): r for r in analysis['group_statistics']}
    status = Counter(v['status'] for row in results.values() for v in row.values())
    score_counts = Counter(v['score'] for row in results.values() for v in row.values() if v['status'] == 'ok')
    ceiling_text = f'{score_counts[5]/status["ok"]:.1%}' if status['ok'] else '不可估（没有有效评分）'
    used = [a for a in attempts if a.get('usage')]
    usage = {k: sum(a['usage'].get(k, 0) for a in used) for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
    factual_runs = [r for r in analysis['summary']['outer_run_aspects'] if r['aspect'] == 'factual_consistency']
    evidence_count = sum(len(v.get('evidence', [])) for row in results.values() for v in row.values())
    coverage = {g: sum(r['factual_coverage'] for r in factual_runs if r['group'] == g)/5 for g in GROUPS}
    caption = '小点为outer run，菱形为等权组均值；误差条为95% outer-run percentile bootstrap区间。分数高不等于临床真实性已验证。'
    concrete_repairs = len(manifest.get('format_repair_adapters', []))
    lines = [
        '# 0929 PatientHub-style 类人验证：全量评分与汇报分析', '',
        '报告日期：2026-10-12。对象：林若宁 moderate 条件的 G1/G4/G7 存档。'
        f'模型：本地 Qwen3-8B；冻结 rubric：`{rubric["version"]}`。'
        '统计单位：outer simulation run。没有外部 baseline 或专家评价。', '',
        '## 可用于汇报的要点', '',
        f'- 完成 **180 场完整 CBT 会谈、15 个 outer runs、1,620 个 aspect 评价单元**；有效评分 {status["ok"]}，NA {status["na"]}，失败 {status["error"]}。',
        '- 三组各5次运行、每次12场，是同一个病例的不同机制条件及轨迹重复，不是180名患者，也不是不同外部患者模拟方法。',
        f'- 有效评分中5分占 {ceiling_text}；需同时观察天花板效应、可观察性与证据范围。没有构造“类人总分”。',
        '- 本批轮间连贯性、心理背景相容性、自然度、情绪深度四项均为全180场5分；当前Judge对这些方面缺乏组间区分度，零宽区间不表示真实性已获精确验证。',
        '- 合理抵抗的G1/G4/G7等权run均值分别为 '
        + ' / '.join(f'{groups[g, "appropriate_resistance"]["mean"]:.3f}' for g in GROUPS)
        + '，是主要指标中最有变化的一项；这是同病例机制条件的描述性比较。',
        '- 主分析七项 Consistency + Realism；Feedback Quality / Learning Opportunities 独立作为辅助教学效用。',
        '- 本结果是冻结中文rubric下的单模型机器评价，能描述既有患者表达质量，不能据此证明临床真实性、真人等价或治疗因果效果。',
        '', '## 1. 数据与实验条件', '',
        '| 组 | 条件 | outer runs | 完整会谈 | 患者消息 | 每场患者消息：中位数 [最小–最大] |',
        '| --- | --- | ---: | ---: | ---: | --- |',
    ]
    import numpy as np
    for group in GROUPS:
        subset = [s for s in inputs if s['group'] == group]
        turns = [sum(m['role'] == 'client' for m in s['messages']) for s in subset]
        lines.append(f'| {group} | {GROUP_LABELS[group]} | 5 | {len(subset)} | {sum(turns)} | {np.median(turns):g} [{min(turns)}–{max(turns)}] |')
    lines += [
        '', '共同终点为 step 72 / 模拟时间 `20260719-21:30`。0929 是运行批次标识。'
        '只读取已完成 meeting 对应的完整 `consult_history` transcript；不截成前8轮，不替换为可能不完整的 doctor judge trace。'
        '保留实际 CBT 阶段标签，按真实会谈顺序编号 S01–S12；G7 存在重复阶段标签，不补造标准阶段完成情况。'
        '咨询师为存档中的蜻蜓队长；组间还存在环境、记忆与会谈长度差异，不把组间评分差异单独归因为某个机制。',
        '', '## 2. 方法流程与冻结设置', '',
        '```mermaid', 'flowchart TD',
        '    A[0929完整会谈与终点清单] --> B[复用解析器 验证15个run和180场]',
        '    B --> C[核验runtime persona及稳定病例事实]',
        '    C --> D[完整patient profile及本场messages]',
        '    D --> E[冻结中文九项rubric Qwen3-8B]',
        '    E --> F[Consistency / Realism / 教学效用三类请求]',
        '    F --> G[逐项schema及message id校验]',
        '    G --> H[精确回填原文 保存每次请求与失败]',
        '    H --> I[run内会谈汇总 再等权汇总outer run]',
        '    I --> J[六张精简图与分析报告]', '```', '',
        '1. `psi_bench_eval.load_sessions()` 解析完整会谈；`load_fact_catalog()` 对 runtime persona / depression config 的 source_quote 和 JSON Pointer 做核对。',
        '2. 四条稳定事实 F01/F02/F04/F05 与 F06 起点信念分开；后者允许治疗变化。未知学校、亲属、共病及医疗史不补全。',
        '3. `patient/client → client`、`doctor/therapist → therapist`。Judge只评client；本场实验组标签、终态心理状态、量表结果、未来会谈和自动chat_summary不进入请求。'
        '共同profile的未知字段说明含G4咨询室地址的统一排除说明，三组相同；不声称语言内容或场景已完全盲化。',
        '4. 每场三类请求，分别覆盖3/4/2项。完整本场profile/messages每次都真实传入，修复官方默认ConvJudge丢失profile的接口问题。',
        '5. 模型只输出message ids，程序精确回填完整原文；非法/重复id、仅医生证据、缺失字段、非法分数、非stop响应均拒绝。Factual ids另经过冻结事实表词面门；无候选只允许NA，规则在请求schema中明确编码，不能将调用失败改为NA。',
        '6. 同一个Qwen Judge的三张GPU推理副本按完整outer run分片；不是三个独立评审者。只重试失败项，已接受的评分/NA不重复挑选。每次失败和最终采用attempt都可追溯。',
        f'7. 额外的具体证据id格式修复适配器使用于 {concrete_repairs} 个分片：仍为同一模型、完整本场、原三类分组和冻结rubric；'
        '只明确重复id/候选患者id等既有校验约束，不提供目标分数。适配器代码版本及实际修复请求另外归档，不算独立评审者或专家改分。',
        '', '| 项目 | 本次设置 |', '| --- | --- |',
        '| Judge | Qwen3-8B，实际本地权重SHA256归档 |',
        '| Backend | Transformers，BF16 / SDPA，greedy，thinking disabled |',
        '| 采样 / 输出 | temperature=0、seed=42、每类max_tokens=4096 |',
        '| 上下文 | max_context=32768，不静默裁剪；本次输入token最大值 ' + str(max(a['usage']['prompt_tokens'] for a in used)) + ' |',
        '| 推理副本 | GPU 0/2/6；模型、rubric和代码相同；三个副本仍为一个Judge |',
        '| 请求数 | ' + str(len(attempts)) + '，相对于540个正常类别请求的额外调用为 ' + str(len(attempts)-540) + ' |',
        '| 使用量 | ' + f'{usage["prompt_tokens"]:,} input + {usage["completion_tokens"]:,} output tokens |',
        '| 复现 | manifest、输入、rubric、代码副本、模型文件哈希、逐attempt request/response/usage/source |',
        '', '### 评分、NA与失败', '',
        '`ok`：可观察，给整数1–5；`na`：不可观察，score=null；`error`：调用或输出/证据校验失败，score/observability=null。'
        '失败不填0/1，NA不填3/5，二者都不进入有效评分均值。事实披露数量与质量分离：未提到年龄或其他事实只影响覆盖/NA，不能作为低分理由。'
        '有可比较的少量相容事实也可以高分，必须同时展示较低coverage；这不表示全病例画像均已得到检验。',
        '', '## 3. 九项指标含义与锚点', '',
        '| 类别 | 指标 | 衡量内容 / 项目意义 | 定位 |', '| --- | --- | --- | --- |',
    ]
    for a in rubric['aspects']:
        lines.append(f'| {a["category"]} | {a["name"]} | {a["definition"]} | {"主要类人指标" if a["primary_human_likeness"] else "辅助教学指标"} |')
    lines += ['', '所有方面越高越好；以下锚点是冻结的中文项目适配，不冒充作者默认YAML。', '']
    for a in rubric['aspects']:
        lines.append(f'- **{a["name"]}**：' + '；'.join(f'{score}分={a["anchors"][score]}' for score in '12345') + '。')
    lines += [
        '', '**Appropriate Resistance** 关注与语境相称的配合、迟疑、边界、退缩及渐进开放。长期CBT中“一问就接受、一布置就完成”会夸大干预推进；抵抗越多不是越好，合作也不扣分。',
        '', '**Absence of Self-Curing** 关注改变是否有干预/练习铺垫，是否把一次领悟直接升级为康复；允许自主性和真实改善，不奖励永不改善。首版只评本场可见轨迹，不声称测得跨会谈康复速度。',
        '', '## 4. 统计口径', '',
        '对每个aspect，先在每个outer run内平均有效会谈评分，再对每组5个run等权平均。NA/失败另报。'
        f'95%区间通过{analysis["design"]["bootstrap_draws"]:,}次outer-run percentile bootstrap（seed={analysis["design"]["seed"]}）得到，不把session或Judge重试当独立患者。'
        '组间差值按未配对run重采样；晚期−早期先在同一run内计算差值，再重采样run。没有事后挑选显著项，没有p值或临床因果解释。'
        '只有5次重复，区间对单个run敏感；同值/满分会产生退化区间，这反映本Judge的观测变异，不证明高精度或真实性。',
        '', '## 5. 主要结果：七项Human-likeness', '',
        '| 指标 | G1 均值 [95% CI] | G4 均值 [95% CI] | G7 均值 [95% CI] |',
        '| --- | --- | --- | --- |',
    ]
    for aid in ASPECT_IDS[:7]:
        lines.append('| ' + LABELS[aid] + ' | ' + ' | '.join(_fmt(groups[g, aid]) for g in GROUPS) + ' |')
    lines += ['', '![三项一致性](figures/01_consistency.png)', '', caption,
              '', '![四项Realism](figures/02_realism.png)', '', caption]
    available = [groups[g, aid]['mean'] for aid in ASPECT_IDS[:7] for g in GROUPS if groups[g, aid]['mean'] is not None]
    ranges = [(max(groups[g, aid]['mean'] for g in GROUPS if groups[g, aid]['mean'] is not None)
               - min(groups[g, aid]['mean'] for g in GROUPS if groups[g, aid]['mean'] is not None), aid)
              for aid in ASPECT_IDS[:7] if all(groups[g, aid]['mean'] is not None for g in GROUPS)]
    if ranges:
        gap, aid = max(ranges)
        lines += ['', f'在当前Judge下，七项组均值范围为 {min(available):.3f}–{max(available):.3f}；'
                  f'最大组间点估计差出现在{LABELS[aid]}（{gap:.3f}分）。这是一项描述性结果；应结合全部run点、区间、覆盖率和评分天花板判断，不据此给机制或患者模拟方法排名。']
    lines += ['', '### 组间差值（探索性描述）', '',
              '| 指标 | G1−G4 [95% CI] | G1−G7 [95% CI] |', '| --- | --- | --- |']
    differences = {(r['aspect'], r['contrast']): r for r in analysis['group_contrasts']}
    for aid in ASPECT_IDS[:7]:
        cells = []
        for right in ('G4', 'G7'):
            row = differences[aid, f'G1_minus_{right}']
            cells.append(_fmt(dict(row, mean=row['mean_difference'])))
        lines.append('| ' + LABELS[aid] + ' | ' + ' | '.join(cells) + ' |')
    lines += ['', '差值为正只表示该机器评分下G1点估计更高。各项对比没有构成预注册的显著性检验或多重校正结论，'
              '不能写成“显著更类人”；不同环境、记忆及对话长度仍可能影响评分。']
    lines += ['', '### 有效数量与缺失分母', '',
              '| 指标 | G1 ok / NA / error | G4 ok / NA / error | G7 ok / NA / error |', '| --- | --- | --- | --- |']
    for aid in ASPECT_IDS:
        lines.append('| ' + LABELS[aid] + ' | ' + ' | '.join(
            f'{groups[g, aid]["n_ok"]} / {groups[g, aid]["n_na"]} / {groups[g, aid]["n_error"]}' for g in GROUPS) + ' |')
    lines += ['', '## 6. 事实高分必须与可观察性/覆盖一起看', '',
              '| 组 | 可评分会谈 / 全部60场 | NA | 失败 | 每run平均提议事实覆盖 / 4 |',
              '| --- | --- | ---: | ---: | --- |']
    for g in GROUPS:
        row = groups[g, 'factual_consistency']
        lines.append(f'| {g} | {row["n_ok"]}/60（{row["n_ok"]/60:.1%}） | {row["n_na"]} | {row["n_error"]} | {coverage[g]:.1%} |')
    lines += ['', '![事实覆盖](figures/03_factual_coverage.png)', '',
              'F01=起始18岁；F02=上课/练习稿等学业背景；F04=绘画习惯；F05=病例前校园关系误会。'
              'coverage按每run成功事实项引用的稳定事实id去重数/4计算；F06基线信念不计coverage。'
              '事实ID的会谈频率以全部12场/run为分母，再等权平均run。词面门只提供候选线索，不能验证复合事实所有子命题或具体既往事件；'
              '“班级协作群”与F02相容不代表直接披露了“上课/整理练习稿”的所有细节。'
              '存在失败时coverage只代表已接受证据的下限。',
              '', '绘画相关话题与“长期绘画习惯”相容，不代表每次都直接披露了长期性；同理，同学话题不自动证明既往校园误会。'
              '本图是提议背景主题覆盖的代理，与已有长期病例NLI审计的原子命题直接支持覆盖口径不同，不能直接互换或比较其数值。',
              '', '## 7. 早/中/晚会谈变化', '', '![纵向Realism](figures/04_realism_longitudinal.png)', '',
              '阶段由实际会谈顺序定义，四场一段。图展示各run阶段均值的组级变化，下面给出同run晚期−早期的成对差值。'
              '正值表示晚期该项机器评分较高，不表示抑郁改善、真实治疗效果或跨场病程验证。', '',
              '| Realism指标 | G1 晚−早 [95% CI] | G4 晚−早 [95% CI] | G7 晚−早 [95% CI] |', '| --- | --- | --- | --- |']
    changes = {(r['group'], r['aspect']): r for r in analysis['within_run_changes']}
    for aid in ASPECT_IDS[3:7]:
        lines.append('| ' + LABELS[aid] + ' | ' + ' | '.join(_fmt(changes[g, aid]) for g in GROUPS) + ' |')
    lines += ['', '## 8. 辅助教学效用', '',
              '| 指标 | G1 均值 [95% CI] | G4 均值 [95% CI] | G7 均值 [95% CI] |', '| --- | --- | --- | --- |']
    for aid in ASPECT_IDS[7:]:
        lines.append('| ' + LABELS[aid] + ' | ' + ' | '.join(_fmt(groups[g, aid]) for g in GROUPS) + ' |')
    lines += ['', '![教学效用](figures/05_pedagogical_utility.png)', '',
              '这些指标衡量给治疗师的反馈线索与练习入口，不应要求患者主动讲授CBT技术，也不与前七项合成类人总分。',
              '', '## 9. 评分分布、证据与质量控制', '', '![评分分布](figures/06_score_distribution.png)', '',
              f'有效评分分布为：' + '、'.join(f'{score}分 {score_counts[score]}' for score in range(1, 6)) + '。'
              '分布图先在run内归一化，再等权平均run；NA/失败不在分布内。高满分比例会掩盖机制差异，也可能反映Judge的表面特征偏好。',
              '', f'最终采用结果中的 {evidence_count:,} 条evidence记录均由message id精确回填原消息。'
              '同一消息多次被引用不是独立证据；原文回填正确也不能证明reasoning或分数的语义准确性。',
              '', '### 可直接复核的病例片段（机器评分，不是专家判定）', '']
    excerpts = []
    for aid in ('naturalness', 'appropriate_resistance', 'absence_of_self_curing', 'factual_consistency'):
        eligible = [(results[s['id']][aid]['score'], s['id'], s) for s in inputs if results[s['id']][aid]['status'] == 'ok']
        if not eligible:
            continue
        _, sid, sample = min(eligible, key=lambda item: (item[0], item[1]))
        value = results[sid][aid]
        mapping = {m['message_id']: m for m in sample['messages']}
        evidence = next((e for e in value['evidence'] if mapping[e['message_id']]['role'] == 'client'), None)
        if not evidence:
            continue
        excerpt = {'session_id': sid, 'aspect': aid, 'score': value['score'], 'reasoning': value['reasoning'],
                   'message_id': evidence['message_id'], 'quote': evidence['quote'],
                   'result_source': value['result_source']}
        position = next(i for i, m in enumerate(sample['messages']) if m['message_id'] == evidence['message_id'])
        therapist = next((m for m in reversed(sample['messages'][:position]) if m['role'] == 'therapist'), None)
        excerpt['preceding_therapist'] = therapist
        excerpts.append(excerpt)
        lines += [f'**{LABELS[aid]}：{sid}，{value["score"]}分，{evidence["message_id"]}**', '',
                  f'Judge reasoning：{value["reasoning"]}', '']
        if therapist:
            lines += [f'前一条治疗师语境（{therapist["message_id"]}）：', '',
                      '> ' + therapist['content'].replace('\n', '\n> '), '']
        lines += [f'患者原话（{evidence["message_id"]}）：', '',
                  '> ' + evidence['quote'].replace('\n', '\n> '), '',
                  f'完整会谈与治疗师语境见 [采用的请求/响应]({value["result_source"]})。', '']
        if aid == 'factual_consistency':
            lines += ['事实示例用于暴露证据解释的局限，不能据所列原话直接确认Judge的概括。'
                      '特别是“脑子里的画面”并非绘画活动：冻结词面候选中的“画”可能误触发，'
                      '通过id和引用结构校验仍可能缺乏语义支持。完整采用证据及后续复核提示应一起查看；机器分数未事后人工改写。', '']
    save(output / 'report_excerpts.json', excerpts)
    semantic_flags = []
    for sample in inputs:
        value = results[sample['id']]['factual_consistency']
        if value['status'] != 'ok':
            continue
        mapping = {m['message_id']: m for m in sample['messages']}
        quotes = '\n'.join(e['quote'] for e in value['evidence'] if mapping[e['message_id']]['role'] == 'client')
        # Flags invite source review; never rewrite scores or pretend to be clinician judgments.
        tokens = [word for word in ('上课', '练习稿', '18岁', '校园误会')
                  if word in value['reasoning'] and word not in quotes]
        flags = ['reasoning_profile_words_not_in_cited_patient_text'] if tokens else []
        import re
        if ('F04' in value['profile_fact_ids'] and '画面' in quotes and not re.search(
                '绘画|画画|速写|素描|画稿|画作|画纸|画笔|画图|画一|画了|画的|画得|画到|画着|画完|画过|画出|还在画|在画|画人|画小', quotes)):
            flags.append('drawing_fact_mental_imagery_lexical_ambiguity')
        if flags:
            semantic_flags.append({'session_id': sample['id'], 'flags': flags,
                                   'words': tokens, 'reasoning': value['reasoning'],
                                   'result_source': value['result_source']})
    save(output / 'semantic_review_flags.json', semantic_flags)
    profile_word_count = sum('reasoning_profile_words_not_in_cited_patient_text' in f['flags'] for f in semantic_flags)
    imagery_count = sum('drawing_fact_mental_imagery_lexical_ambiguity' in f['flags'] for f in semantic_flags)
    lines += [f'共 {len(semantic_flags)} 场事实评分需源文本语义复核：{profile_word_count} 场reasoning含“上课/练习稿/18岁/校园误会”等词而所引患者文本未包含该词；'
              f'{imagery_count} 场引用F04但所引文本的“画面”可能只是心理意象（两类允许重叠）。'
              '已输出 `semantic_review_flags.json` 供核对。此为保守词面提示，不自动判错或改分，也不穷尽所有语义问题；'
              '特别需要区分背景相容、合理扩展与直接披露，不能把Judge概括当成患者新增原话。', '',
              '## 10. 结论边界与后续工作', '',
              '- 本批只有一个病例和5个outer runs/组，证据范围是冻结存档中患者表达的机器判断；不外推真人或其他病例。',
              '- Psychological Alignment仅为基线背景相容性；没有动态生成前临床状态对齐。Self-Consistency与Absence of Self-Curing只检验本场。',
              '- 单个Qwen Judge可能有模型/措辞/回复长度偏好；原仿真还存在forced LLM路由，不能仅凭默认模型名假定全部患者话语的实际来源。独立Judge/专家校准未执行。',
              '- 分数天花板、事实解释过度概括与词面coverage代理必须随结果一起汇报；零矛盾/高分不等于全病例事实遵循或临床有效性。',
              '- 外部Patient-Ψ/Eeyore/AnnaAgent/PatientAct baseline按既有计划后续统一病例、therapist、语言与预算后再加；本轮没有生成baseline数据。',
              '', '## 11. 图表选择与未生成项', '',
              '本次只生成6张canonical图，每张导出PNG和SVG（两种格式不算两张不同图）。评分图统一保留1–5全刻度，不靠截断纵轴放大差异。', '']
    for item in OMITTED:
        lines.append(f'- {item["figure"]}：{item["reason"]}。')
    lines += ['', '## 12. 输出与复现', '',
              f'实际输出目录：`{output.resolve()}`。', '',
              '- `manifest.json` / `launch.json`：统一数据、模型、rubric、代码身份与GPU分片；三个副本仍是一个Judge。',
              '- `inputs.json` / `rubric.json` / `code/`：完整数据视图、规则与评分代码快照。',
              '- `workers/`：每次实际request/response及原始失败；`sessions/`：合并的最终逐项结果与采用来源。',
              '- `summary.json`、四张汇总CSV：session、outer run、阶段、组的独立aspect结果。',
              '- `analysis.json`、统计CSV：组均值/区间、晚早差、描述性组间差值。',
              '- `attempt_audit.json`、`semantic_review_flags.json`：调用完整性及语义复核候选；未将失败省略。',
              '- `execution.json` / `progress.json`：修复后的最终状态；`ordinary_execution.json` / `ordinary_progress.json`保留常规重试结束时的历史状态。',
              '- `figures/`：6张PNG+SVG、绘图manifest；本报告的便携HTML副本为 `PATIENTHUB_0929_REPORT.html`。',
              '', '```bash',
              'python runshells/humanlike_validation/patienthub/run_patienthub_0929_full.py \\',
              f'  --output {output.relative_to(ROOT)} --gpus 0,2,6',
              '# 常规重试后仍有证据格式失败时，执行同模型具体约束修复；本批曾修复3项。',
              '/data/zyli/conda/envs/easysteer/bin/python runshells/humanlike_validation/patienthub/repair_patienthub_0929_errors.py \\',
              f'  --output {output.relative_to(ROOT)} --device cuda:0',
              '/data/zyli/conda/envs/llm-depression/bin/python runshells/humanlike_validation/patienthub/analyze_patienthub_0929.py \\',
              f'  --output {output.relative_to(ROOT)}', '```', '',
              '编排器自动续跑已有同身份分片，只重试失败项；改输入、模型、rubric或评分代码必须新建输出。',
              '', '## 参考与方法身份', '',
              '本九项取自 [PatientHub v1 §4.3/Table 3](https://arxiv.org/html/2602.11684v1)。'
              '[v2](https://arxiv.org/html/2602.11684v2) 的演示缩减为七项，不能与本项目九项版本混称。'
              '官方代码固定为 [54d5c876](https://github.com/Sahandfer/PatientHub/tree/54d5c8761a9055a1e86d153715607ef9fa26358a)，'
              '专项中文锚点、NA、词面候选及证据来源审计是项目适配。'
              '使用PatientHub-style协议不等于复现论文的Judge、病例或受控交互实验。', '']
    text = '\n'.join(lines)
    path = output / 'PATIENTHUB_0929_REPORT.md'
    path.write_text(text, encoding='utf-8')
    # Static portable HTML: no remote scripts; images embedded as data URIs.
    import base64
    body = markdown_html(text)
    for figure_id, _, _ in FIGURES:
        src = f'figures/{figure_id}.png'
        data = base64.b64encode((output / src).read_bytes()).decode('ascii')
        body = body.replace('src="' + src + '"', 'src="data:image/png;base64,' + data + '"')
    document = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>0929 PatientHub 类人验证</title>'
                '<style>body{max-width:1100px;margin:40px auto;font:16px/1.7 sans-serif;color:#172033;padding:0 24px}'
                'img{max-width:100%}table{border-collapse:collapse;width:100%;font-size:14px;margin:24px 0}'
                'td,th{padding:8px;border:1px solid #ccd3dd;text-align:left}th{background:#f1f5f9}'
                'pre{white-space:pre-wrap;background:#f1f5f9;padding:16px}blockquote{border-left:4px solid #64748b;'
                'padding-left:16px;color:#334155}@media print{body{margin:0}h2{break-before:auto}img{break-inside:avoid}}</style>'
                '<body>' + body + '</body></html>')
    (output / 'PATIENTHUB_0929_REPORT.html').write_text(document, encoding='utf-8')
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--plan-only', action='store_true')
    parser.add_argument('--bootstrap-draws', type=int, default=20000)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if args.bootstrap_draws < 1:
        parser.error('--bootstrap-draws must be positive')
    plan_figures(output)
    if args.plan_only:
        return 0
    inputs, results, rubric, manifest, attempts = collect(output)
    analysis = analyze(inputs, results, draws=args.bootstrap_draws, seed=args.seed)
    save(output / 'analysis.json', analysis)
    for name in ('group_statistics', 'phase_statistics', 'within_run_changes', 'group_contrasts'):
        from humanlike_validation.psi_bench_eval import write_csv
        write_csv(output / f'{name}.csv', analysis[name])
    render(output, analysis, inputs, results, rubric)
    report_path = report(output, analysis, inputs, results, rubric, manifest, attempts)
    save(output / 'analysis_manifest.json', {
        'code': {str(Path(__file__).relative_to(ROOT)): file_hash(__file__),
                 'runshells/humanlike_validation/patienthub/analyze_patienthub_0929.py': file_hash(
                     ROOT / 'runshells/humanlike_validation/patienthub/analyze_patienthub_0929.py')},
        'source_manifest_sha256': file_hash(output / 'manifest.json'),
        'analysis_sha256': file_hash(output / 'analysis.json'),
        'report_sha256': file_hash(report_path), 'bootstrap': analysis['design'],
        'libraries': {'numpy': __import__('numpy').__version__,
                      'matplotlib': __import__('matplotlib').__version__},
    })
    for source in (Path(__file__), ROOT / 'runshells/humanlike_validation/patienthub/analyze_patienthub_0929.py',
                   ROOT / 'runshells/humanlike_validation/patienthub/run_patienthub_0929_full.py'):
        target = output / 'code' / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    print(json.dumps({'output': str(output), 'status': manifest['status'],
                      'aspect_status_counts': manifest['aspect_status_counts'],
                      'figures': len(FIGURES), 'report': str(report_path)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
