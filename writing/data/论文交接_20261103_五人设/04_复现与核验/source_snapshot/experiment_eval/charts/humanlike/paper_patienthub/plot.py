from pathlib import Path
import pandas as pd
from ...shared.paper_handoff import plt, setup, finish, PERSONAS, GROUPS, LABELS

def plot_paper_patienthub(frame: pd.DataFrame, out_dir: Path) -> list[Path]:
    if frame.empty:
        return []
    setup()
    aspects = ['factual_consistency','self_consistency','psychological_alignment','naturalness','emotional_depth','appropriate_resistance','absence_of_self_curing','feedback_quality','learning_opportunities']
    labels = ['事实一致','轮间连贯','背景相容','自然度','情绪深度','合理抵抗','无自愈','反馈质量','学习机会']
    fig, axs = plt.subplots(2, 2, figsize=(15, 10), constrained_layout=True)
    for ax, persona in zip(axs.flat, PERSONAS[:4]):
        d = frame[frame.persona == persona].pivot(index='group', columns='aspect', values='mean').reindex(index=GROUPS, columns=aspects)
        im = ax.imshow(d, vmin=1, vmax=5, cmap='YlGnBu', aspect='auto')
        for y in range(8):
            for x in range(9):
                ax.text(x, y, f'{d.iloc[y,x]:.2f}', ha='center', va='center', fontsize=8, color='white' if d.iloc[y,x]>3.8 else '#162638')
        ax.set_yticks(range(8), LABELS); ax.set_xticks(range(9), labels, rotation=45, ha='right'); ax.set_title(persona)
    fig.colorbar(im, ax=list(axs.flat), shrink=.7, label='原 rubric 均值（1–5；高值表示更符合该项要求）')
    return finish(fig, out_dir, 'F07_patienthub_dimensions', 'PatientHub：保留九项构念，不合成总分', '每格为同一人设内 5 个 run 的会谈均值再平均；各项有效分母不同，NA/error 未填零。\n95% CI、ok/NA/error、披露覆盖见配套 CSV；这些是模型评分，非人工验证准确率。')
