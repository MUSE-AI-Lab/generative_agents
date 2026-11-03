"""Five-persona precomputed endpoint changes, split by scale."""
from pathlib import Path
import numpy as np
import pandas as pd
from ...shared.plotting import plt
from ...shared.simulation_handoff import PERSONAS, BATCHES, GROUPS, COLORS, save_paper_figure

def plot_persona_endpoint_change(rows: pd.DataFrame, out_dir: Path, scale: str) -> list[Path]:
    frame = rows.loc[rows.scale == scale] if not rows.empty else rows
    if frame.empty:
        return []
    if scale not in ('PHQ-9', 'BDI-II'):
        raise ValueError('Expected a long scale')
    fig, axes = plt.subplots(1, 5, figsize=(16.5, 5.8), sharey=True)
    low = min(-.5, frame.change_ci95_lower.min()) - .35
    high = max(.5, frame.change_ci95_upper.max()) + .35
    for ax, persona, batch in zip(axes, PERSONAS, BATCHES):
        part = frame.loc[frame.persona == persona].set_index('group').reindex(GROUPS)
        for index, group in enumerate(GROUPS):
            row = part.loc[group]
            value = float(row.change_s12_minus_t0)
            ax.errorbar(value, index, xerr=[[value-row.change_ci95_lower],[row.change_ci95_upper-value]], fmt='o', color=COLORS[group], capsize=3, markersize=6, linewidth=1.6)
        ax.axvline(0, color='#475569', linewidth=.8, linestyle='--')
        ax.set_xlim(low, high); ax.set_ylim(7.6, -.6)
        ax.set_yticks(range(8), GROUPS)
        ax.set_title(f'{persona}\n{batch} · 各组 n=5', fontsize=12, pad=12)
        ax.set_xlabel('S12 − T0（分）', fontsize=10)
        ax.grid(axis='x', alpha=.18); ax.spines[['top','right']].set_visible(False)
        ax.tick_params(axis='both', labelsize=10)
    fig.suptitle(f'{scale}：五个人设的终点变化与不确定性', fontsize=17, fontweight='bold', y=.98)
    fig.text(.5,.045,'点：同run变化的均值；横线：5个独立run的95% t CI。负值表示分数下降；未池化人设，未进行条件优越性检验。',ha='center',fontsize=10)
    fig.subplots_adjust(left=.045,right=.99,top=.80,bottom=.18,wspace=.18)
    return save_paper_figure(fig,out_dir,'simulation_phq9_endpoint_change' if scale=='PHQ-9' else 'simulation_bdi2_endpoint_change')
