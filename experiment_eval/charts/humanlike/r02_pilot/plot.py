"""Three selected descriptive R02 figures; no scoring, resampling or API."""
from pathlib import Path

from experiment_eval.charts.shared.plotting import plt, save_figure


def _bars(ax, labels, values, title, ylim=None):
    colors = ['#4675a3' if v is not None else '#cccccc' for v in values]
    ax.bar(range(len(labels)), [v if v is not None else 0 for v in values], color=colors)
    for i, v in enumerate(values):
        if v is None:
            ax.text(i, .02, 'NA', ha='center', transform=ax.get_xaxis_transform(), color='#666666')
    ax.set_xticks(range(len(labels)), labels, rotation=20, ha='right', fontsize=8)
    ax.set_title(title, fontsize=10)
    if ylim:
        ax.set_ylim(*ylim)
    ax.spines[['right', 'top']].set_visible(False)


def render(runs, scores, counts, labels, aliases, output):
    # These figures use English labels and Psi; the CJK-only fallback on this
    # host lacks Latin glyphs. Keep this local, without changing shared styling.
    plt.rcParams['font.family'] = 'DejaVu Sans'
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    names = [r['name'] for r in runs]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), constrained_layout=True)
    _bars(axes[0], names, [r['patient_turns'] for r in runs], 'Accepted patient turns (12 sessions / method)')
    _bars(axes[1], names, [r['cost_cny'] for r in runs], 'Known generation API cost (CNY; missing usage excluded)')
    fig.suptitle('R02 pilot: one outer run per method; RoleplayDoh revised within run', fontsize=11)
    save_figure(fig, output/'runtime.png')
    plt.close(fig)
    fig, axes = plt.subplots(2, 3, figsize=(13, 7), constrained_layout=True)
    for ax, key, title in zip(axes.flat,
        ['core_supported_accuracy', 'core_evidence_coverage', 'stable_fact_coverage',
         'state_conformity', 'state_aligned', 'state_observable'],
        ['Core: evidence-supported correct / 12', 'Core: supported or partial / 12', 'Longitudinal: stable fact coverage',
         'State: conformity conditional on observability', 'State: aligned native pre-states (count)', 'State: observable patient turns (count)']):
        vals = [r[key] for r in scores]
        # Counts for missing native state must not visually imply valid zero.
        if key in {'state_aligned', 'state_observable'}:
            vals = [r[key] if r['state_aligned'] else None for r in scores]
        _bars(ax, names, vals, title, (0, 1.05) if key not in {'state_aligned', 'state_observable'} else None)
    fig.suptitle('R02: outcomes have separate definitions and denominators; NA is unavailable', fontsize=11)
    save_figure(fig, output/'coverage_and_outcomes.png')
    plt.close(fig)
    fig, axes = plt.subplots(1, 2, figsize=(14, 5), constrained_layout=True)
    alias_order = [aliases[r['baseline_id']] for r in runs] + ['REF']
    display = names + ['ESC']
    palette = ['#3e6f9b', '#e4b34b', '#56a084', '#b7b9bf', '#b35e62', '#8771a8', '#a7b55b', '#6fbbc4', '#cf946b']
    for ax, kind in zip(axes, ['ptc', 'emotion']):
        base = [0.] * len(alias_order)
        part = {r['run']: r for r in counts if r['scope'] == 'first8' and r['kind'] == kind}
        for j, label in enumerate(labels[kind]):
            values = [part[a]['labels'].get(label, 0) / part[a]['expected'] if part[a]['expected'] else 0 for a in alias_order]
            ax.barh(display, values, left=base, color=palette[j], label=label)
            base = [a+b for a, b in zip(base, values)]
        missing = [1-b if part[a]['expected'] else 0 for a,b in zip(alias_order,base)]
        if any(v > 1e-9 for v in missing):
            ax.barh(display, missing, left=base, color='white', edgecolor='black', hatch='///', label='NA')
        ax.set_xlim(0, 1)
        ax.invert_yaxis()
        ax.set_title(f'{kind.upper()}: first8 valid labels / expected turns', fontsize=10)
        ax.set_xlabel('Proportion; no renormalization after failed labels')
        ax.legend(loc='upper center', bbox_to_anchor=(.5, -.15), ncol=3 if kind == 'emotion' else 4, fontsize=8)
    fig.suptitle('Frozen ESC: 52 sessions, 416 turns; identical DeepSeek no-think comparison Judge', fontsize=11)
    save_figure(fig, output/'first8_distributions.png')
    plt.close(fig)
