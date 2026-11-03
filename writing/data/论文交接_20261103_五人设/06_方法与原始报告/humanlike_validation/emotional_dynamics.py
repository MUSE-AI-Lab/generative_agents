"""Offline analysis of frozen v3 direct-Valence labels; no API/client imports.

Run: python -m humanlike_validation.emotional_dynamics
Only the new report directory is written. Original answers and transports are
verified against their raw responses and hashed again after report generation.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from statistics import mean

from .auxiliary_v3 import protocol
from .auxiliary_v3.analysis import csv_write, distribution, js_distance
from .auxiliary_v3.study import DEFAULT, ROOT, digest, read, save, sha, verify

OUT = ROOT / 'docs/02_实验分析与评估/类人验证/emotional_dynamics_20261017'
PRIOR = ROOT / 'docs/02_实验分析与评估/类人验证/auxiliary_v3_recovery02_20261017/results.json'
ORDER = ['G1', 'G4', 'G7', 'patient_psi', 'roleplaydoh', 'anna_base', 'patientact', 'mindvoyager']
NAMES = dict(zip(ORDER, ['0929 G1', '0929 G4', '0929 G7', 'Patient-Ψ', 'RoleplayDoh',
                       'AnnaAgent-base', 'PatientAct', 'MindVoyager']))
NAMES.update(Eeyore='Eeyore', HOPE='HOPE-only')
LABELS = ('positive', 'neutral', 'negative')
PHASES = ('early', 'middle', 'late')
SCALARS = ('transition_rate', 'entropy_bits', 'first8_transition_rate', 'first8_entropy_bits',
           'negative_streak_fraction', 'all_negative',
           'constant_label', 'np_edge_rate', 'first8_np', 'early_sustained_positive',
           'monotone_np', 'delta_positive', 'delta_neutral', 'delta_negative')


def avg(values):
    values = [v for v in values if v is not None]
    return mean(values) if values else None


def phase_indices(n):
    """Partition actual turns by midpoint (i+.5)/n, using exact integers."""
    return [[i for i in range(n) if min(2, (3 * (2 * i + 1)) // (2 * n)) == p]
            for p in range(3)]


def session_metrics(labels):
    if len(labels) < 8 or any(v not in LABELS for v in labels):
        raise ValueError('complete eligible sessions required')
    n = len(labels)
    probs = distribution(labels, LABELS)
    phases = [distribution([labels[i] for i in ix], LABELS) for ix in phase_indices(n)]
    edges = Counter(zip(labels, labels[1:]))
    streak = longest = 0
    for label in labels:
        streak = streak + 1 if label == 'negative' else 0
        longest = max(longest, streak)
    first_positive = next((i for i, v in enumerate(labels[:4]) if v == 'positive'), None)
    # At least turns p..8 (>=5 observed turns) stay positive after entry by t4.
    sustained = (labels[0] == 'negative' and first_positive is not None
                 and all(v == 'positive' for v in labels[first_positive:8]))
    rank = {'negative': 0, 'neutral': 1, 'positive': 2}
    monotone = ('negative' in labels and 'positive' in labels
                and all(rank[b] >= rank[a] for a, b in zip(labels, labels[1:])))
    out = {'patient_turns': n, 'full': probs, 'phases': phases,
           'phase_turn_counts': [len(ix) for ix in phase_indices(n)],
           'transition_count': sum(a != b for a, b in zip(labels, labels[1:])),
           'edge_count': n - 1, 'np_edge_count': edges['negative', 'positive'],
           'negative_origin_edges': sum(a == 'negative' for a in labels[:-1]),
           'max_negative_streak_turns': longest,
           'entropy_bits': -sum(p * math.log2(p) for p in probs if p),
           'negative_streak_fraction': longest / n,
           'all_negative': float(all(v == 'negative' for v in labels)),
           'constant_label': float(len(set(labels)) == 1),
           'np_edge_rate': edges['negative', 'positive'] / (n - 1),
           'first8_np': float(any(a == 'negative' and b == 'positive'
                                  for a, b in zip(labels[:7], labels[1:8]))),
           'early_sustained_positive': float(sustained), 'monotone_np': float(monotone)}
    out['transition_rate'] = out['transition_count'] / (n - 1)
    first8_probs = distribution(labels[:8], LABELS)
    out['first8_transition_rate'] = sum(a != b for a, b in zip(labels[:7], labels[1:8])) / 7
    out['first8_entropy_bits'] = -sum(p * math.log2(p) for p in first8_probs if p)
    out.update({f'delta_{label}': phases[2][i] - phases[0][i] for i, label in enumerate(LABELS)})
    return out


def run_metrics(rows):
    """All session metrics are session-equal inside each outer run."""
    return {'sessions': len(rows), 'patient_turns': sum(r['patient_turns'] for r in rows),
            **{k: mean(r[k] for r in rows) for k in SCALARS},
            **{f'{phase}_{label}': mean(r['phases'][p][l] for r in rows)
               for p, phase in enumerate(PHASES) for l, label in enumerate(LABELS)},
            **{f'full_{label}': mean(r['full'][l] for r in rows) for l, label in enumerate(LABELS)},
            'np_edge_count': sum(r['np_edge_count'] for r in rows),
            'negative_origin_edges': sum(r['negative_origin_edges'] for r in rows)}


def read_labels(bundle):
    """Require exact expected task sets and matching frozen requests/raw labels."""
    verify(bundle)
    coverage = read(bundle / 'private/coverage.json')
    mapping = read(bundle / 'private/task_map.json')
    sessions = {s['id']: s for s in read(bundle / 'sessions.json')}
    metadata = read(bundle / 'judge_metadata.json')
    config = read(bundle / 'config.json')
    by_id = {s['id']: s for s in coverage}
    eligible = [s for s in coverage if s['ptc_eligible'] and s['selected_for_annotation']]
    expected = {(s['id'], t) for s in eligible for t in range(1, s['patient_turns'] + 1)}
    labels = {'valence': {}, 'ptc': {}}
    provenance = []
    source_hashes = {}
    for rel in ['manifest.json', 'private/coverage.json', 'private/task_map.json',
                'sessions.json', 'reference_sampling.json', 'judge_metadata.json']:
        source_hashes[str(bundle / rel)] = sha(bundle / rel)
    for s in coverage:
        actual = sum(m['role'] == 'patient' for m in sessions[s['id']]['messages'])
        if actual != s['patient_turns'] or s['ptc_eligible'] != (actual >= 8):
            raise ValueError('coverage/transcript/admission mismatch')
    for tid, info in mapping.items():
        kind = info['kind']
        if kind not in labels:
            continue
        key = (info['session'], info['patient_turn'])
        if key not in expected or key in labels[kind]:
            raise ValueError('unexpected or duplicate label')
        if tid != 'Q' + digest([protocol.VERSION, *key, kind])[:20]:
            raise ValueError('task identity mismatch')
        answer_path = bundle / 'answers' / f'{tid}.json'
        answer = read(answer_path)
        if answer['status'] != 'ok' or answer['task_id'] != tid:
            raise ValueError('missing or failed annotation')
        event_path = bundle / 'transport' / tid / f"attempt_{answer['attempt']}.json"
        event = read(event_path)
        messages = sessions[info['session']]['messages']
        ix = info['message_index']
        if messages[ix]['role'] != 'patient' or sum(m['role'] == 'patient' for m in messages[:ix+1]) != key[1]:
            raise ValueError('patient position mismatch')
        expected_request = {'model': config['model'],
                            'messages': [{'role': 'user', 'content': protocol.prompt(kind, messages, ix, [])}],
                            'temperature': 0, 'max_tokens': 64,
                            'response_format': {'type': 'json_object'},
                            'extra_body': {'thinking': {'type': 'disabled'}}}
        value = protocol.strict_json(event['response']['choices'][0]['message']['content'])
        protocol.validate(value, kind, messages[ix]['content'], [])
        if (event['request'] != expected_request or not event['no_think_verified']
                or event['response']['model'] != metadata['identity']['model']
                or event['judge_fingerprint'] != metadata['fingerprint']
                or value != answer['response'] or value != event['validated']):
            raise ValueError('request/raw/validated/answer provenance mismatch')
        labels[kind][key] = value['label']
        for path in [answer_path, event_path]:
            source_hashes[str(path)] = sha(path)
        s = by_id[key[0]]
        provenance.append({'task_id': tid, 'kind': kind, 'session': key[0], 'patient_turn': key[1],
                           'group': s.get('group', s.get('source')), 'run': s['run'],
                           'label': value['label'], 'answer_path': str(answer_path.relative_to(ROOT)),
                           'answer_sha256': source_hashes[str(answer_path)],
                           'transport_path': str(event_path.relative_to(ROOT)),
                           'transport_sha256': source_hashes[str(event_path)]})
    for values in labels.values():
        if set(values) != expected:
            raise ValueError('eligible corpus not completely annotated')
    return coverage, labels, provenance, source_hashes


def analyze(coverage, labels):
    selected = [s for s in coverage if s['ptc_eligible'] and s['selected_for_annotation']]
    synthetic = [s for s in selected if not s['reference']]
    groups = defaultdict(list)
    for s in synthetic:
        groups[s['run']].append(s)
    populations = [(ss[0]['group'], run, ss) for run, ss in sorted(groups.items())]
    populations += [('Eeyore', 'reference', [s for s in selected if s['reference']]),
                    ('HOPE', 'reference', [s for s in selected if s['reference'] and s['source'] == 'HOPE'])]
    session_rows, runs, trajectory, matrices, alignment = [], [], [], [], []
    for group, run, ss in populations:
        sr = []
        for s in ss:
            sequence = [labels['valence'][s['id'], t] for t in range(1, s['patient_turns'] + 1)]
            sr.append({'group': group, 'run': run, 'session': s['id'],
                       'source_id': s['source_id'], **session_metrics(sequence)})
        session_rows.extend(sr)
        runs.append({'group': group, 'run': run, **run_metrics(sr)})
        for t in range(1, 17):
            risk = [s for s in ss if s['patient_turns'] >= t]
            dist = distribution([labels['valence'][s['id'], t] for s in risk], LABELS)
            trajectory.append({'group': group, 'run': run, 'patient_turn': t,
                               'window': 'main_1_8' if t <= 8 else 'extension_9_16',
                               'n_t': len(risk), 'valid_n_t': len(risk),
                               **{label: dist[i] if dist else None for i, label in enumerate(LABELS)}})
        for window in ['first8', 'full']:
            edges = Counter()
            for s in ss:
                n = min(8, s['patient_turns']) if window == 'first8' else s['patient_turns']
                seq = [labels['valence'][s['id'], t] for t in range(1, n+1)]
                edges.update(zip(seq, seq[1:]))
            for origin in LABELS:
                denominator = sum(edges[origin, dest] for dest in LABELS)
                for dest in LABELS:
                    matrices.append({'group': group, 'run': run, 'window': window,
                                     'origin': origin, 'destination': dest,
                                     'edge_count': edges[origin, dest], 'origin_edges': denominator,
                                     'conditional_probability': edges[origin, dest] / denominator if denominator else None})
    group_trajectory = []
    group_metrics = {}
    for group in ORDER + ['Eeyore', 'HOPE']:
        rr = [r for r in runs if r['group'] == group]
        metrics = list(SCALARS) + [f'{p}_{l}' for p in PHASES for l in LABELS] + [f'full_{l}' for l in LABELS]
        group_metrics[group] = {'group': group, 'outer_runs': len(rr) if group in ORDER else None,
                                'sessions': sum(r['sessions'] for r in rr),
                                'patient_turns': sum(r['patient_turns'] for r in rr),
                                **{k: avg(r[k] for r in rr) for k in metrics},
                                'run_ranges': {k: [min(r[k] for r in rr), max(r[k] for r in rr)] for k in metrics}}
        for t in range(1, 17):
            rows = [r for r in trajectory if r['group'] == group and r['patient_turn'] == t]
            valid = [r for r in rows if r['n_t']]
            group_trajectory.append({'group': group, 'patient_turn': t,
                                     'n_t': sum(r['n_t'] for r in rows),
                                     'contributing_runs': len(valid) if group in ORDER else None,
                                     'total_outer_runs': len(rows) if group in ORDER else None,
                                     **{l: avg(r[l] for r in valid) for l in LABELS}})
    # Preserve original JS definition and label order (P / N / U for Valence).
    js_trajectory = []
    for reference in ['Eeyore', 'HOPE']:
        human = next(ss for g, _, ss in populations if g == reference)
        for kind, vocab in protocol.LABELS.items():
            for group, run, ss in populations:
                if group not in ORDER:
                    continue
                ds = []
                for t in range(1, 17):
                    ad = distribution([labels[kind][s['id'], t] for s in ss if s['patient_turns'] >= t], vocab)
                    hd = distribution([labels[kind][s['id'], t] for s in human if s['patient_turns'] >= t], vocab)
                    dist = js_distance(ad, hd)
                    ds.append(dist)
                    js_trajectory.append({'reference': reference, 'kind': kind, 'group': group, 'run': run,
                                          'patient_turn': t, 'js_distance_ln': dist,
                                          'agent_n_t': sum(s['patient_turns'] >= t for s in ss),
                                          'human_n_t': sum(s['patient_turns'] >= t for s in human),
                                          'agent_distribution': ad, 'human_distribution': hd})
                def full(sessions):
                    dists = [distribution([labels[kind][s['id'], t] for t in range(1, s['patient_turns']+1)], vocab)
                             for s in sessions]
                    return [mean(d[i] for d in dists) for i in range(len(vocab))]
                alignment.append({'reference': reference, 'kind': kind, 'group': group, 'run': run,
                                  'turn1_8_js': mean(ds[:8]),
                                  'turn9_16_js_observed': avg(ds[8:]),
                                  'extension_valid_positions': sum(d is not None for d in ds[8:]),
                                  'full_js': js_distance(full(ss), full(human)),
                                  'full_agent_distribution': full(ss), 'full_human_distribution': full(human)})
    return {'group_metrics': group_metrics, 'session_metrics': session_rows, 'run_metrics': runs,
            'trajectory_run': trajectory, 'trajectory_group': group_trajectory,
            'transition_matrix_run': matrices, 'alignment_run': alignment,
            'js_trajectory_run': js_trajectory}


def crosscheck_prior(result, prior):
    checks = 0
    for r in result['alignment_run']:
        old = next(x for x in prior['psi_run'] if all(x[k] == r[k] for k in ['reference', 'kind', 'group', 'run']))
        old_full = next(x for x in prior['full_dialogue'] if all(x[k] == r[k] for k in ['reference', 'kind', 'group', 'run']))
        if abs(r['turn1_8_js'] - old['turn1_8_mean_js_distance_ln']) > 1e-12 or abs(r['full_js'] - old_full['js_distance_ln']) > 1e-12:
            raise ValueError('recomputed JS differs from completed v3 report')
        checks += 2
    for r in result['js_trajectory_run']:
        old = next(x for x in prior['trajectories'] if all(x[k] == r[k] for k in ['reference', 'kind', 'group', 'run', 'patient_turn']))
        a, b = r['js_distance_ln'], old['js_distance_ln']
        if (a is None) != (b is None) or (a is not None and abs(a-b) > 1e-12):
            raise ValueError('recomputed trajectory differs from completed v3 report')
        if r['agent_n_t'] != old['agent_n_t'] or r['human_n_t'] != old['human_n_t']:
            raise ValueError('risk set differs from completed v3 report')
        checks += 1
    return checks


FIGURES = [
    ('valence_turn1_16.png', '逐位置三类效价与Eeyore对照；分界8/9，逐位置有效样本另有热图'),
    ('turn_position_coverage.png', '所有位置的n_t和贡献run数，显式展示后段样本减少'),
    ('phase_distribution.png', '实际会谈长度三等分的情绪分布，与两个reference比较'),
    ('shift_and_variability.png', 'run级early→late变化、相邻标签变化率、entropy及快速转正'),
    ('reference_sensitivity.png', 'Eeyore/HOPE逐位置分布及1–8/full JS敏感性'),
]


def plot(result, out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    import numpy as np
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 9, 'axes.spines.top': False,
                         'axes.spines.right': False, 'savefig.dpi': 180})
    colors = {'positive': '#269974', 'neutral': '#83919e', 'negative': '#cf6057'}
    g = result['group_metrics']
    lookup = {(r['group'], r['patient_turn']): r for r in result['trajectory_group']}
    def finish(fig, filename):
        fig.savefig(out / 'figures' / filename, bbox_inches='tight')
        plt.close(fig)
    fig, axes = plt.subplots(4, 2, figsize=(13, 12), sharex=True, sharey=True)
    for ax, group in zip(axes.flat, ORDER):
        for label in LABELS:
            for source, style, alpha in [(group, '-', 1), ('Eeyore', '--', .65)]:
                ax.plot(range(1, 17), [lookup[source, t][label] for t in range(1, 17)],
                        style, color=colors[label], alpha=alpha, linewidth=1.7)
        ax.axvspan(8.5, 16.5, color='#f0ede5', alpha=.6)
        ax.axvline(8.5, color='black', linewidth=.7)
        n = g[group]['outer_runs']
        ax.set_title(f"{NAMES[group]} | {n} outer run{'s' if n > 1 else ''}")
        ax.set(ylim=(-.03, 1.03), xticks=[1, 4, 8, 12, 16], xlim=(1, 16))
        ax.grid(alpha=.15)
    for ax in axes[:, 0]: ax.set_ylabel('Label proportion')
    for ax in axes[-1, :]: ax.set_xlabel('Patient turn (observed sessions only)')
    fig.legend(handles=[Line2D([0], [0], color=colors[l], label=l) for l in LABELS]
               + [Line2D([0], [0], color='black', label='Synthetic: run-equal mean'),
                  Line2D([0], [0], color='black', linestyle='--', label='Eeyore reference')],
               loc='upper center', ncol=5, bbox_to_anchor=(.5, 1.01))
    fig.tight_layout(rect=(0, 0, 1, .98))
    finish(fig, 'valence_turn1_16.png')
    all_groups = ORDER + ['Eeyore', 'HOPE']
    ns = np.array([[lookup[k, t]['n_t'] for t in range(1, 17)] for k in all_groups])
    fig, ax = plt.subplots(figsize=(14, 6))
    ax.imshow(np.log1p(ns), cmap='Blues', aspect='auto')
    for i, k in enumerate(all_groups):
        for j in range(16):
            run = lookup[k, j+1]['contributing_runs']
            text = str(ns[i, j]) + (f'\n({run}r)' if k in ORDER[:3] else '')
            ax.text(j, i, text, ha='center', va='center', fontsize=8,
                    color='white' if ns[i, j] > 65 else 'black')
    ax.set(xticks=range(16), xticklabels=range(1, 17), yticks=range(10),
           yticklabels=[NAMES[k] for k in all_groups], xlabel='Patient turn',
           title='Observed n_t; (r) = contributing outer runs. References are released fragments, not patients.')
    ax.axvline(7.5, color='black', linewidth=1.3)
    finish(fig, 'turn_position_coverage.png')
    fig, axes = plt.subplots(1, 3, figsize=(14, 6), sharey=True)
    for ax, phase in zip(axes, PHASES):
        left = np.zeros(10)
        for label in LABELS:
            values = np.array([g[k][f'{phase}_{label}'] for k in all_groups])
            ax.barh(range(10), values, left=left, color=colors[label], label=label)
            left += values
        ax.set(xlim=(0, 1), title=phase, xlabel='Session-equal, then outer-run-equal proportion')
    axes[0].set(yticks=range(10), yticklabels=[NAMES[k] for k in all_groups])
    axes[0].invert_yaxis()
    handles, legend_labels = axes[-1].get_legend_handles_labels()
    fig.legend(handles, legend_labels, loc='upper center', ncol=3)
    fig.tight_layout(rect=(0, 0, 1, .95))
    finish(fig, 'phase_distribution.png')
    fig, axes = plt.subplots(1, 5, figsize=(18, 6), sharey=True)
    metrics = ['delta_negative', 'delta_positive', 'transition_rate', 'entropy_bits', 'first8_np']
    titles = ['Late - early negative', 'Late - early positive', 'Adjacent label change',
              'Within-session entropy (bits)', 'Any direct N to P, turns 1-8']
    for ax, metric, title in zip(axes, metrics, titles):
        for ref, color, style in [('Eeyore', '#614ca2', '--'), ('HOPE', '#aa7a21', ':')]:
            ax.axvline(g[ref][metric], color=color, linestyle=style, label=NAMES[ref])
        for i, group in enumerate(ORDER):
            rr = [r for r in result['run_metrics'] if r['group'] == group]
            offsets = np.linspace(-.13, .13, len(rr)) if len(rr) > 1 else [0]
            ax.scatter([r[metric] for r in rr], i + np.array(offsets), color='#426a94', s=20, alpha=.6)
            ax.scatter([g[group][metric]], [i], marker='D', color='#213b57', s=32, zorder=5)
        ax.set_title(title, fontsize=9)
        ax.grid(axis='x', alpha=.2)
    axes[0].set(yticks=range(8), yticklabels=[NAMES[k] for k in ORDER])
    axes[0].invert_yaxis()
    axes[-1].legend(loc='lower right')
    fig.suptitle('Dots: outer runs; diamond: run-equal mean. No significance tests or method ranking.', fontsize=11)
    fig.tight_layout()
    finish(fig, 'shift_and_variability.png')
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    for label in LABELS:
        for ref, style in [('Eeyore', '-'), ('HOPE', '--')]:
            axes[0].plot(range(1, 17), [lookup[ref, t][label] for t in range(1, 17)],
                         style, color=colors[label], label=f'{ref} {label}')
    axes[0].axvline(8.5, color='black', linewidth=.7)
    axes[0].set(title='Reference trajectories', xlabel='Patient turn', ylabel='Label proportion', ylim=(0, 1))
    axes[0].legend(fontsize=7)
    for ax, metric, title in zip(axes[1:], ['turn1_8_js', 'full_js'], ['Turn 1-8 JS distance', 'Full-dialogue JS distance']):
        for ref, marker, color in [('Eeyore', 'o', '#614ca2'), ('HOPE', 's', '#aa7a21')]:
            values = [mean(r[metric] for r in result['alignment_run']
                           if r['group'] == k and r['kind'] == 'valence' and r['reference'] == ref) for k in ORDER]
            ax.scatter(values, range(8), label=ref, marker=marker, color=color)
        ax.set(yticks=range(8), yticklabels=[NAMES[k] for k in ORDER], title=title,
               xlabel='Natural-log JS distance')
        ax.invert_yaxis()
        ax.grid(axis='x', alpha=.2)
        ax.legend(fontsize=8)
    fig.tight_layout()
    finish(fig, 'reference_sensitivity.png')


def table(headers, rows):
    def cell(value):
        return str(value).replace('|', r'\|')
    return ['| ' + ' | '.join(map(cell, headers)) + ' |', '| ' + ' | '.join(['---'] * len(headers)) + ' |'] + [
        '| ' + ' | '.join(map(cell, row)) + ' |' for row in rows]


def pct(x):
    return 'NA' if x is None else f'{100*x:.1f}%'


def pp(x):
    return f'{100*x:+.1f}'


def report(result, coverage, out, audit):
    g = result['group_metrics']
    lines = ['# Emotional Dynamics：direct-Valence 离线分析与 PTC / Valence 论文定位', '',
             '日期：2026-10-17。**Valence 为主辅助指标（Emotional Distribution & Dynamics）；PTC 为 supplementary interaction-style distribution diagnostic。**', '',
             '**本轮新增 API 请求 0，新增 DeepSeek 费用 ¥0；不重标、不改标签、不改 reference / 窗口。** 数据足够完成本报告；所有结果均由已完成 auxiliary_v3 新版直接三分类标签离线计算。', '',
             '核心结果：当前数据不支持“simulator普遍比human更快变积极”。所有方法的early→late positive增幅都小于Eeyore的+38.4 pp，且没有synthetic会谈满足本报告的早期持续转正诊断。更常见的是negative转neutral、正向表达偏少，另有RoleplayDoh的持续负面和PatientAct的过度中性。HOPE本身的positive增幅只有+9.9 pp，故不能把相对Eeyore的结果概括成适用于所有human reference。', '',
             '## 1. Annotation 完整性与数据范围', '',
             '核对冻结 manifest、coverage、会谈原文中的 patient-turn 数、task map、原始 request / response、最终 answer 与 Judge fingerprint；PTC / Valence 的预期键集合均逐项完全相等，无缺失、无重复、无非法标签。', '',
             '**答案：当前 direct Valence 覆盖新版协议选定 eligible corpus 的全部患者 turns（不是仅前8轮）；不覆盖所有原始会谈，也不覆盖整个 Eeyore eligible pool。** synthetic 全部 ≥8 会谈纳入；human 先 ≥8 准入，再按 ESC/HOPE/AnnoMI 固定分层抽约 1/5，仅对选中片段全 turn 标注。', '']
    rows = []
    for name in ORDER + ['ESC', 'HOPE', 'AnnoMI']:
        ss = [s for s in coverage if (s.get('group') == name if name in ORDER else s.get('source') == name)]
        eligible = [s for s in ss if s['ptc_eligible']]
        included = [s for s in eligible if s['selected_for_annotation']]
        rows.append([NAMES.get(name, name), len({s['run'] for s in ss}) if name in ORDER else 'reference片段',
                     f"{len(ss)} / {sum(s['patient_turns'] for s in ss)}",
                     f"{len(eligible)} / {sum(s['patient_turns'] for s in eligible)}",
                     f"{len(included)} / {sum(s['patient_turns'] for s in included)}",
                     f"{len(ss)-len(eligible)} / {sum(s['patient_turns'] for s in ss if not s['ptc_eligible'])}"])
    lines += table(['条件/来源', 'outer runs', '原始 conversations / turns', '≥8 eligible / turns',
                    '实际全量标注 conversations / turns', '<8排除 conversations / turns'], rows)
    lines += ['', '**6195 annotations 的组成：2399 synthetic + 2045 ESC + 1079 HOPE + 672 AnnoMI = 6195。** 每项是一个患者turn的一次最终有效Valence标签，不是6195个独立患者或API尝试数；PTC另外也有同样6195项。HOPE sensitivity复用1079项，不再次加入6195。', '',
              '按标签取值计数：positive 934、neutral 2991、negative 2270，共6195；这是标签数量审计，不把这些turn汇池比例当方法对比的统计估计量。', '',
              'synthetic：原始240场/2637 turns → eligible **202场/2399 turns**，排除38场/238 turns。human Eeyore：原始1398片段/19297 turns → eligible 1332片段/18887 turns → 固定抽样**266片段/3796 turns**。66个短片段/410 turns因准入排除；另1066个eligible片段/15091 turns因固定1/5抽样未送标。', '',
              f"选中Eeyore有{audit['reference_source_clusters']}个source:id_source簇，HOPE有{audit['hope_source_clusters']}个；发布片段与来源簇都不能冒充独立真人患者。完整覆盖表见[coverage.csv](coverage.csv)，全部短会谈清单（synthetic 38 + human 66）见[excluded_short_sessions.csv](excluded_short_sessions.csv)；未抽中eligible片段见[unselected_eligible_reference.csv](unselected_eligible_reference.csv)。", '',
              '### 被排除的 synthetic 短会谈（原冻结匿名 source ID；括号内为患者turn数）', '']
    for group in ORDER:
        short = [s for s in coverage if s.get('group') == group and not s['ptc_eligible']]
        lines.append(f"- {NAMES[group]}：" + ('；'.join(f"{s['source_id']} ({s['patient_turns']})" for s in short) if short else '无') + '。')
    lines += ['', 'human短片段分布：ESC 37个（4轮×2、5轮×4、6轮×9、7轮×22）；HOPE 17个（5轮×2、6轮×8、7轮×7）；AnnoMI 12个（3轮×2、4轮×1、6轮×6、7轮×3）。这批短会谈没有当前Valence标签，不推测其情绪；本报告结论始终条件化于准入和抽样。', '',
              '## 2. 最终论文定位', '',
              '- **Valence：主辅助指标。** 用于 Emotional Distribution & Dynamics：患者情绪正负性分布、会谈内变化、相邻轮波动，以及相对 human counseling reference 的差异。保留 Eeyore / HOPE、turn1–8 / full-dialogue JS；Dynamics解释距离差异，不合成新总分。',
              '- **PTC：Supplementary。** 保留turn1–8 JS、turn9–16 trajectory和full-dialogue distribution。PTC对counselor policy、提问方式和CBT protocol较敏感；只作为 interaction-style distribution diagnostic，不能据此宣称总体human-likeness排名。不为改善PTC排序更换reference、窗口或标签定义。',
              '- PTC中的Change与正向Valence是不同构念；更积极、更接近参考均不等价于治疗更好。', '',
              '## 3. 计算规则与统计单位', '',
              '统计单位是 **outer run**。synthetic每个run内先计算会谈指标并会谈等权，再对同一条件的outer runs等权；G1/G4/G7各5 runs，R02每法仅1 run。reference仅按发布片段等权描述，不制造human outer run、患者数或显著性。图上小点表示真实run；range是5个run的min–max，不是置信区间。', '',
              '逐位置分布在每个run内取真实到达位置t的会谈；同条件按该位置有效run等权，并列出pooled会谈数n_t及贡献run数。n_t只是暴露量，不能当独立患者样本量；当run在后段无样本时不补零或前值填充，其退出会改变均值组成。', '',
              'early/middle/late只按**每场会谈实际patient-turn顺序和长度**划分：第i轮（1-based）的归一化中点u=(i−0.5)/T，按[0,1/3)、[1/3,2/3)、[2/3,1)分组。8轮为3/2/3，10轮为3/4/3。不按CBT stage，不把多个会谈拼成一条跨会谈轨迹。每会谈先在各phase内归一化。', '',
              '“快速转正”使用透明的离散标签诊断，不是临床恢复速度：①前8轮内出现至少一次相邻negative→positive的会谈比例（统一观察7条边）；②首轮negative、首次positive在第2–4轮、此后至第8轮全部positive的会谈比例。阈值在本分析代码中固定，仅作描述，未用结果调阈值；这是事后描述性诊断，不是预注册疗效阈值。它不测量轮内情绪强度，也无法证明症状恢复。', '',
              'variability：相邻标签变化次数/(T−1)即valence transition rate，两者是**同一指标**，不重复计证据；会谈内三类entropy=−Σp log₂p（0至log₂3≈1.585 bits），只衡量分布多样性，不包含时间顺序。最长连续negative段/T、全negative会谈比例、任意单标签会谈比例用于稳定/持续负面诊断。另报告相邻N→P边率和仅N-origin边条件转移概率；完整3×3矩阵另存，边不能跨会谈。', '',
              '“单调N→P”辅助模式定义：全会谈包含N和P，标签序在N<neutral<P下从不倒退。它只识别形状，不能单独认定机械生成；短会谈长度与reference发布片段边界也会影响模式频率。', '',
              '## 4. Turn-level Valence Trajectory（1–16）', '',
              '实线是方法的run等权分布，虚线是固定Eeyore；绿色positive、灰色neutral、红色negative。1–8为主要比较区间，阴影9–16为扩展。该图展示标签分布，不把正负标签编码为一个平均情绪分数。', '',
              '![Valence trajectory](figures/valence_turn1_16.png)', '',
              '![逐位置有效会谈数](figures/turn_position_coverage.png)', '',
              '### 每个位置的有效样本数 n_t', '']
    lookup = {(r['group'], r['patient_turn']): r for r in result['trajectory_group']}
    lines += table(['条件'] + [str(t) for t in range(1, 17)],
                   [[NAMES[k]] + [lookup[k, t]['n_t'] for t in range(1, 17)] for k in ORDER + ['Eeyore', 'HOPE']])
    lines += ['', '每个位置的positive/neutral/negative比例见[trajectory_group.csv](trajectory_group.csv)，全部run分布和valid_n_t见[trajectory_run.csv](trajectory_run.csv)。以下压缩表便于读出主要区间的起终点（P / U / N）：', '']
    lines += table(['条件', 'turn1 P/U/N', 'turn8 P/U/N', 'turn16 P/U/N'],
                   [[NAMES[k]] + [' / '.join(pct(lookup[k, t][l]) for l in LABELS) for t in [1, 8, 16]]
                    for k in ORDER + ['Eeyore', 'HOPE']])
    lines += ['', '扩展区间必须结合coverage解释；后段均值的改变可能来自存活会谈/run构成变化，不能解释成同一批患者持续恢复。HOPE逐位置对照另见第8节。', '',
              '## 5. Early / Middle / Late Emotional Distribution', '',
              '每格依次为 positive / neutral / negative；会谈等权后run等权，reference片段等权。', '']
    lines += table(['条件', 'early P/U/N', 'middle P/U/N', 'late P/U/N'],
                   [[NAMES[k]] + [' / '.join(pct(g[k][f'{p}_{l}']) for l in LABELS) for p in PHASES]
                    for k in ORDER + ['Eeyore', 'HOPE']])
    lines += ['', '![三阶段分布](figures/phase_distribution.png)', '',
              '## 6. Emotional Shift 与快速转积极', '',
              'Δ=late−early，单位percentage points（pp）。每个run内部先做paired会谈差，再run等权；三类Δ之和为0。快速比例是会谈事件率的run等权均值，不将turn/session作为独立患者检验。', '']
    lines += table(['条件', 'Δnegative pp', 'Δpositive pp', 'Δneutral pp', '前8轮出现直接N→P', '早期持续转正'],
                   [[NAMES[k], pp(g[k]['delta_negative']), pp(g[k]['delta_positive']), pp(g[k]['delta_neutral']),
                     pct(g[k]['first8_np']), pct(g[k]['early_sustained_positive'])] for k in ORDER + ['Eeyore', 'HOPE']])
    lines += ['', '0929的真实run范围如下；不作显著性检验。baseline只有一个run，没有可估计的方法稳定性区间。', '']
    lines += table(['条件', 'Δnegative pp min–max', 'Δpositive pp min–max', 'transition rate min–max'],
                   [[NAMES[k], ' 至 '.join(pp(v) for v in g[k]['run_ranges']['delta_negative']),
                     ' 至 '.join(pp(v) for v in g[k]['run_ranges']['delta_positive']),
                     ' 至 '.join(pct(v) for v in g[k]['run_ranges']['transition_rate'])] for k in ORDER[:3]])
    lines += ['', '负面下降不等于转积极：G1/G4/G7的neutral分别增加22.6/24.0/27.8 pp，Patient-Ψ增加50.8 pp。Patient-Ψ的negative下降58.1 pp、MindVoyager下降40.9 pp，在数值上大于Eeyore的32.9 pp；但其early负面起点更高，且主要去向是neutral，不能据此称为“过快恢复”。', '',
              '前8轮直接N→P：所有方法的会谈事件率均低于Eeyore的27.1%；G7的17.9%及AnnaAgent-base的22.2%却高于HOPE的5.2%。没有synthetic会谈满足“第2–4轮进入positive并持续到第8轮”；这只否定该严格模式的观察证据，不能证明所有更宽松的快速转变都不存在。', '']
    lines += ['', '![变化与波动（每点为outer run）](figures/shift_and_variability.png)', '',
              '## 7. Emotional Variability / Transition', '']
    lines += table(['条件', '相邻标签变化率', '会谈entropy bits', '最长N段/T', '全negative会谈', '任意单标签会谈', '单调N→P模式'],
                   [[NAMES[k], pct(g[k]['transition_rate']), f"{g[k]['entropy_bits']:.3f}",
                     pct(g[k]['negative_streak_fraction']), pct(g[k]['all_negative']),
                     pct(g[k]['constant_label']), pct(g[k]['monotone_np'])] for k in ORDER + ['Eeyore', 'HOPE']])
    lines += ['', '### 统一前8轮的variability敏感性', '',
              '对相同8轮重新计算，每场恰有7条边，避免完整会谈长度不同直接混入变化频率/entropy。会谈等权、再run等权，仍不进行显著性检验。', '']
    lines += table(['条件', 'first8相邻标签变化率', 'first8会谈entropy bits'],
                   [[NAMES[k], pct(g[k]['first8_transition_rate']), f"{g[k]['first8_entropy_bits']:.3f}"]
                    for k in ORDER + ['Eeyore', 'HOPE']])
    lines += ['', '相邻N→P转移的两个分母不可混用：左列先每会谈计算N→P/(T−1)再会谈等权；条件转移概率在每run内汇总N→P边 / 所有N-origin边，再run等权，有效run数另列。reference同样按其完整片段边汇总；这是描述性transition matrix，不将边当独立观测。', '']
    cond = {}
    for k in ORDER + ['Eeyore', 'HOPE']:
        rr = [r for r in result['transition_matrix_run'] if r['group'] == k and r['window'] == 'full'
              and r['origin'] == 'negative' and r['destination'] == 'positive']
        vv = [r['conditional_probability'] for r in rr if r['conditional_probability'] is not None]
        cond[k] = avg(vv)
    lines += table(['条件', '每会谈N→P边率', 'P(next=P | current=N)', '有效/全部runs或reference集合'],
                   [[NAMES[k], pct(g[k]['np_edge_rate']), pct(cond[k]),
                     f"{sum(r['conditional_probability'] is not None for r in result['transition_matrix_run'] if r['group']==k and r['window']=='full' and r['origin']=='negative' and r['destination']=='positive')}/{g[k]['outer_runs'] or 1}"]
                    for k in ORDER + ['Eeyore', 'HOPE']])
    lines += ['', '每会谈的原始变化次数、T−1、最长N段轮数、entropy及三阶段分母保存在[session_metrics.csv](session_metrics.csv)；每run所有指标见[run_metrics.csv](run_metrics.csv)。first8/full完整3×3转移矩阵及分母见[transition_matrix_run.csv](transition_matrix_run.csv)。entropy高可能只是三种标签占比均衡，不能当作自然或更类人的充分证据。', '',
              '## 8. Eeyore / HOPE-only Alignment 与 Sensitivity', '',
              'JS distance=sqrt(JS divergence)，自然对数、无平滑，范围[0,sqrt(ln2)]。turn1–8先在每run平均8个逐位置JS，再run等权；full先每会谈归一化标签分布、会谈等权，再与同权reference算JS，最后run等权。不是先跨run合并分布再算JS。', '',
              f"本轮独立重算并与最终实验报告逐项核对通过 **{audit['prior_js_checks']}项JS/coverage检查**；旧PTC/Valence主值、full值及全部逐位置轨迹不变。", '']
    js = {}
    for kind in ['valence', 'ptc']:
        for ref in ['Eeyore', 'HOPE']:
            for k in ORDER:
                rr = [r for r in result['alignment_run'] if r['kind'] == kind and r['reference'] == ref and r['group'] == k]
                js[kind, ref, k] = {m: avg(r[m] for r in rr) for m in ['turn1_8_js', 'full_js', 'turn9_16_js_observed']}
    lines += table(['条件', 'Eeyore Valence 1–8 JS', 'HOPE Valence 1–8 JS', 'Eeyore Valence full JS', 'HOPE Valence full JS'],
                   [[NAMES[k]] + [f"{js['valence', ref, k][m]:.4f}" for m, ref in
                                 [('turn1_8_js', 'Eeyore'), ('turn1_8_js', 'HOPE'), ('full_js', 'Eeyore'), ('full_js', 'HOPE')]] for k in ORDER])
    lines += ['', '![Reference sensitivity](figures/reference_sensitivity.png)', '',
              'HOPE-only是Eeyore选定池内的58片段/1079 turns，既不独立、也不替换主reference。两个reference自身的负面下降、正面增加与波动率不同；敏感性变化表明结论依赖咨询语料构成，不能按较小的JS挑选reference。Eeyore/HOPE片段起点未知，turn1不保证是真实咨询开头，late不保证是疗程结束。', '',
              '具体敏感性：Eeyore的early→late negative/positive为−32.9/+38.4 pp，HOPE为−8.3/+9.9 pp；full变化率42.7% vs 38.3%，entropy 1.217 vs 0.948 bits。G7的Eeyore 1–8 JS=0.1821，在0929三条件中数值较小；换HOPE后G4=0.1907小于G7=0.2059。PatientAct的full JS从0.3471降至0.2367，但其positive始终为0，说明较接近中性较多的proxy不能替代动态诊断。上述仅描述数值和reference依赖，不建立方法排名。', '',
              '## 9. 各方法直白结果总结', '']
    interpretations = {
        'G1': '主要偏差是正向表达不足，而非过快变积极：negative下降后主要转成neutral，positive反而下降3.3 pp。full分布neutral为58.6%，高于Eeyore的40.3%、接近HOPE的57.1%；相对Eeyore更稳定、entropy更低。5个run仍有差异，不能只用均值覆盖run范围。',
        'G4': '同样以negative→neutral为主，positive仅增加1.6 pp；相邻变化率接近Eeyore，但标签占比多样性较低，不能把“变化次数差不多”理解为情绪轨迹完全一致。HOPE的1–8 JS数值更小，不能反推更好的治疗或总体类人性。',
        'G7': '在0929三条件中正向表达相对更多，negative下降34.9 pp接近Eeyore的32.9 pp，但positive只增加7.1 pp，远低于Eeyore的38.4 pp，多数变化仍流向neutral。entropy高于G1/G4，first8 N→P事件率也更高；该事件率低于Eeyore却高于HOPE，不能泛称“恰好像真人”。后段16轮仅4场、3个run参与。',
        'patient_psi': '最显眼的是很高的early负面起点与其后转中性；negative下降58.1 pp，neutral增加50.8 pp，positive只增加7.3 pp。最长连续N段占会谈45.7%，高于两个reference。没有first8直接N→P事件；不能把较大的negative下降称为过快转积极。这里只剩8场eligible会谈、1个run，4场短会谈被准入排除。',
        'roleplaydoh': '持续负面是主要问题：full negative为85.7%，late仍80.3%，最长N段占63.3%；11场中2场全negative。变化率与entropy都明显低于两个reference，没有first8 N→P事件。当前更像负面表达难以变化，不支持快速转积极解释。仅1 run。',
        'anna_base': '存在较多N→P局部跳转，first8事件率22.2%，高于HOPE但低于Eeyore；没有早期持续转正，也没有全会谈单调N→P。full变化率略高于Eeyore，entropy却更低，表示局部变换与整体分布多样性不一致。positive增加10.2 pp接近HOPE的9.9 pp，仍远低于Eeyore。只有9场eligible、1 run，3场短会谈排除。',
        'patientact': '偏差是过度中性与缺乏正向标签：197个eligible患者turn没有positive；full neutral为77.9%。变化率21.0%、entropy 0.644均低于两个reference；negative反而上升5.1 pp。不能把较低PTC距离或更接近HOPE的Valence距离解释成情绪动态良好。仅1 run。',
        'mindvoyager': 'early负面很高，后期negative下降40.9 pp，主要转neutral（+29.3 pp），positive增加11.6 pp；full negative仍65.2%，最长N段占46.9%。前8轮没有直接N→P，不能因整体negative下降较大宣称过快转积极。变化率略低于两个reference；仅1 run。',
    }
    for k in ORDER:
        r = g[k]
        lines += [f"### {NAMES[k]}", '',
                  f"{r['outer_runs']}个outer run、{r['sessions']}场eligible会谈。positive从early {pct(r['early_positive'])}到late {pct(r['late_positive'])}（{pp(r['delta_positive'])} pp）；negative从{pct(r['early_negative'])}到{pct(r['late_negative'])}（{pp(r['delta_negative'])} pp）。前8轮直接N→P会谈率{pct(r['first8_np'])}，早期持续转正{pct(r['early_sustained_positive'])}。",
                  '', f"相邻变化率{pct(r['transition_rate'])}（Eeyore {pct(g['Eeyore']['transition_rate'])}，HOPE {pct(g['HOPE']['transition_rate'])}）；会谈entropy {r['entropy_bits']:.3f} bits；全negative会谈{pct(r['all_negative'])}，单调N→P形状{pct(r['monotone_np'])}。Eeyore / HOPE的1–8 JS为{js['valence','Eeyore',k]['turn1_8_js']:.4f} / {js['valence','HOPE',k]['turn1_8_js']:.4f}。", '',
                  interpretations[k], '']
    lines += [
              '## 10. Supplementary：保留 PTC diagnostic', '',
              '以下为原冻结定义的PTC，不以其较小距离宣称整体human-likeness。1–8、9–16逐位置分布与n_t均见[ptc_valence_js_trajectory_run.csv](ptc_valence_js_trajectory_run.csv)；full-dialogue的完整P/T/C/F分布见[alignment_run.csv](alignment_run.csv)中的kind=ptc行。9–16仅观察性扩展；不把有效位置不同的run扩展均值做稳定方法排名。', '']
    lines += table(['条件', 'Eeyore PTC 1–8 JS', 'HOPE PTC 1–8 JS', 'Eeyore PTC full JS', 'HOPE PTC full JS'],
                   [[NAMES[k]] + [f"{js['ptc', ref, k][m]:.4f}" for m, ref in
                                 [('turn1_8_js', 'Eeyore'), ('turn1_8_js', 'HOPE'), ('full_js', 'Eeyore'), ('full_js', 'HOPE')]] for k in ORDER])
    lines += ['', '保留full-dialogue interaction-style分布如下（先会谈等权、再run等权；P/T/C/F顺序）。PTC的C比例不是positive Valence比例，也不是疗效。', '']
    ptc_rows = []
    for k in ORDER + ['Eeyore', 'HOPE']:
        if k in ORDER:
            rr = [r['full_agent_distribution'] for r in result['alignment_run']
                  if r['kind'] == 'ptc' and r['group'] == k and r['reference'] == 'Eeyore']
            d = [mean(x[i] for x in rr) for i in range(4)]
        else:
            d = next(r['full_human_distribution'] for r in result['alignment_run']
                     if r['kind'] == 'ptc' and r['reference'] == k)
        ptc_rows.append([NAMES[k]] + [pct(v) for v in d])
    lines += table(['条件', 'P', 'T', 'C', 'F'], ptc_rows)
    lines += ['', '## 11. 论文放置与解释边界', '',
              '**适合主文：** Valence的Emotional Distribution & Dynamics定位；eligible corpus与n_t范围说明；精简的1–8三类trajectory（图1的主区间）；early/middle/late分布；early→late三类shift和相邻变化率/entropy的关键差异；Eeyore的1–8 JS作为分布alignment摘要。主文使用“表达情绪分布/轨迹偏差”，不使用“治疗恢复效果”或总体human-likeness冠军。', '',
              '**适合supplementary：** 完整1–16与n_t/贡献run数；全部会谈/run统计；最长N段、单标签会谈、快速转正/单调形状诊断和3×3 transition matrix；HOPE-only全部敏感性（主文用一句话提示依赖reference）；full-dialogue JS；全部PTC 1–8/9–16/full分布和距离；准入排除、原始标签provenance与复算记录。五baseline只有1 run，正文如展示也必须写明描述性个案证据。', '',
              '- 不将session或turn当独立患者；不做基于这些数量的显著性/CI，也不做稳定方法排名。0929与R02生成协议不同，只作描述性比较。5个run仅代表当前冻结病例与配置下的重复，不是5个真人患者。',
              '- Eeyore/HOPE是跨语言counseling proxy，不等价于中文真实CBT抑郁患者；reference包含不同咨询任务/片段/来源，构成与source cluster限制保留。',
              '- direct-Valence是同一Judge的dominant-label判断，mixed无主导也可能neutral；没有独立双人情绪标签准确率检验。本轮不校正或重标语言/语域偏差。',
              '- 更接近reference、更积极或更频繁变化都不意味着治疗更好。缺少时间间隔、临床症状变化与真人疗程起止定位，不能计算真实恢复速度或临床效果。',
              '- full/phase指标使用各自完整会谈，而不同组长度不同；统一first8快速指标和first8 transition matrix用于暴露长度敏感性，不能消除所有生成协议差异。eligible selection排除了38场synthetic短会谈，可能存在选择性；不把本报告外推到被排除样本。', '',
              '## 12. 图表取舍、复现与审计', '',
              '本轮只生成5张canonical PNG，每张回答不同问题；未生成：', '',
              '- by_repeat / 按每个run批量出图：汇报价值低；用同图run点及CSV保留重复差异。',
              '- 重复full-distribution柱图、额外JS排名图、旧九类Emotion图：前者与phase表/JS表重复，后者不属于本次direct-Valence构念。',
              '- 方法显著性、方法CI、稳定排名或跨协议head-to-head图：baseline各1 outer run，设计不支持。',
              '- CBT-stage对齐、真实恢复时长和临床结局图：缺少可比stage progression/真实时间与临床结局字段，且本轮按会谈顺序而非stage切分。', '',
              '离线复现（无网络或API客户端路径）：', '',
              '```bash', 'python -m humanlike_validation.emotional_dynamics',
              'python -m pytest -q tests/humanlike_validation/test_emotional_dynamics.py', '```', '',
              f"输入：`{DEFAULT.relative_to(ROOT)}`；原最终报告：`{PRIOR.parent.relative_to(ROOT)}`。新实现：`humanlike_validation/emotional_dynamics.py`；不调用原API runner或修改原analysis目录。", '',
              '审计：[ANALYSIS_AUDIT.json](ANALYSIS_AUDIT.json)记录label组成、各类数、JS复核数、原始answer/receipt哈希和输入前后不变检查；逐标签及原始回执provenance见[label_provenance.csv](label_provenance.csv)。[analysis.json](analysis.json)与CSV包含全部派生量。[FIGURE_PLAN.json](FIGURE_PLAN.json)记录图表选择及省略原因。', '']
    (out / 'EMOTIONAL_DYNAMICS_ANALYSIS_20261017.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def build(bundle=DEFAULT, out=OUT, prior=PRIOR):
    bundle, out, prior = Path(bundle).resolve(), Path(out).resolve(), Path(prior).resolve()
    if out == bundle or bundle in out.parents or out in bundle.parents or out == prior.parent:
        raise ValueError('output must be separate from frozen inputs and earlier reports')
    coverage, labels, provenance, source_hashes = read_labels(bundle)
    source_hashes[str(prior)] = sha(prior)
    result = analyze(coverage, labels)
    checks = crosscheck_prior(result, read(prior))
    selected = [s for s in coverage if s['reference'] and s['ptc_eligible'] and s['selected_for_annotation']]
    audit = {'status': 'complete', 'api_calls': 0, 'new_deepseek_cost_cny': 0,
             'input_bundle': str(bundle.relative_to(ROOT)), 'prior_results': str(prior.relative_to(ROOT)),
             'ptc_annotations': len(labels['ptc']), 'valence_annotations': len(labels['valence']),
             'valence_class_counts': dict(Counter(labels['valence'].values())),
             'valence_composition': dict(Counter(p['group'] for p in provenance if p['kind'] == 'valence')),
             'reference_source_clusters': len({s['source_cluster'] for s in selected}),
             'hope_source_clusters': len({s['source_cluster'] for s in selected if s['source'] == 'HOPE'}),
             'prior_js_checks': checks, 'source_hashes': {str(Path(k).relative_to(ROOT)): v for k, v in source_hashes.items()},
             'code_sha256': sha(Path(__file__)), 'labels_modified': False}
    out.mkdir(parents=True, exist_ok=True)
    (out / 'figures').mkdir(exist_ok=True)
    omitted = [
        {'category': 'low_report_value', 'figure': 'by_repeat / per-run batches', 'reason': 'same-figure run dots and CSV suffice'},
        {'category': 'duplicate', 'figure': 'full-distribution bars / JS ranking / Emotion9', 'reason': 'tables cover full; no rank or old emotion construct'},
        {'category': 'unsupported_design', 'figure': 'method CI / significance / stable ranking', 'reason': 'baseline n_outer_run=1, different generation protocols'},
        {'category': 'missing_fields', 'figure': 'CBT-stage / clinical recovery time / clinical outcomes', 'reason': 'no comparable stage/timing/clinical outcome'}]
    save(out / 'FIGURE_PLAN.json', {'canonical_png': [{'file': f, 'question': q} for f, q in FIGURES], 'omitted': omitted})
    save(out / 'analysis.json', result)
    for name, key in [('session_metrics', 'session_metrics'), ('run_metrics', 'run_metrics'),
                      ('trajectory_run', 'trajectory_run'), ('trajectory_group', 'trajectory_group'),
                      ('transition_matrix_run', 'transition_matrix_run'), ('alignment_run', 'alignment_run'),
                      ('ptc_valence_js_trajectory_run', 'js_trajectory_run')]:
        csv_write(out / f'{name}.csv', result[key])
    csv_write(out / 'group_metrics.csv', list(result['group_metrics'].values()))
    # Harmonize field sets across human/synthetic coverage records.
    fields = sorted({k for s in coverage for k in s})
    normalized = [{k: s.get(k) for k in fields} for s in coverage]
    csv_write(out / 'coverage.csv', normalized)
    csv_write(out / 'excluded_short_sessions.csv', [s for s in normalized if not s['ptc_eligible']])
    csv_write(out / 'unselected_eligible_reference.csv', [s for s in normalized
                                                        if s['reference'] and s['ptc_eligible'] and not s['selected_for_annotation']])
    csv_write(out / 'label_provenance.csv', provenance)
    plot(result, out)
    report(result, coverage, out, audit)
    (out / 'README.md').write_text('# Emotional Dynamics（2026-10-17）\n\n'
                                 '[完整报告](EMOTIONAL_DYNAMICS_ANALYSIS_20261017.md)：direct-Valence为主辅助指标，PTC为supplementary。'
                                 '既有标签离线复用，新增API/费用0。图表计划、CSV、逐标签provenance和输入不变审计同目录。\n', encoding='utf-8')
    verify(bundle)
    for path, expected in source_hashes.items():
        if sha(path) != expected:
            raise ValueError('input modified during offline analysis: ' + path)
    audit['inputs_unchanged_after_analysis'] = True
    audit['output_sha256'] = {str(p.relative_to(out)): sha(p) for p in sorted(out.rglob('*'))
                              if p.is_file() and p.name != 'ANALYSIS_AUDIT.json'}
    save(out / 'ANALYSIS_AUDIT.json', audit)
    return {'report': str(out / 'EMOTIONAL_DYNAMICS_ANALYSIS_20261017.md'),
            'valence_annotations': len(labels['valence']), 'prior_js_checks': checks,
            'canonical_figures': len(FIGURES), 'api_calls': 0, 'new_deepseek_cost_cny': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', type=Path, default=DEFAULT)
    parser.add_argument('--out', type=Path, default=OUT)
    parser.add_argument('--prior-results', type=Path, default=PRIOR)
    args = parser.parse_args()
    print(json.dumps(build(args.bundle, args.out, args.prior_results), ensure_ascii=False, indent=2))
