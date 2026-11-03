from pathlib import Path
import numpy as np
import pandas as pd
from ...shared.paper_handoff import plt, setup, finish, PERSONAS, GROUPS, LABELS

def plot_paper_dynamics(frame: pd.DataFrame, out_dir: Path) -> list[Path]:
    if frame.empty:
        return []
    setup()
    fig, axs = plt.subplots(2, 4, figsize=(16, 9), sharey=True, sharex='row', constrained_layout=True)
    for col, persona in enumerate(PERSONAS[:4]):
        d = frame[frame.persona == persona]
        left = np.zeros(8)
        for metric, color, label in [('full_negative','#b86659','negative'),('full_neutral','#c9cdd4','neutral'),('full_positive','#488f9a','positive')]:
            r = d[d.metric == metric].set_index('group').reindex(GROUPS)
            axs[0,col].barh(range(8), r['mean']*100, left=left, label=label, color=color, height=.65)
            left += r['mean'].to_numpy()*100
        r = d[d.metric=='delta_positive'].set_index('group').reindex(GROUPS)
        axs[1,col].errorbar(r['mean']*100, range(8), xerr=[(r['mean']-r.ci_low)*100,(r.ci_high-r['mean'])*100], fmt='o', capsize=3, color='#167d8d')
        axs[1,col].axvline(0,color='gray',ls='--',lw=1)
        axs[0,col].set_title(persona); axs[0,col].set_xlim(0,100)
        axs[0,col].set_xlabel('会谈全程效价分布（%）')
        axs[1,col].set_xlabel('会谈内 late − early positive（百分点）')
        for ax in axs[:,col]:
            ax.set_yticks(range(8), LABELS); ax.grid(axis='x',alpha=.15)
    axs[0,0].invert_yaxis()
    axs[0,-1].legend(loc='upper left', bbox_to_anchor=(1.01,1), fontsize=8, frameon=False)
    return finish(fig, out_dir, 'F09_emotional_dynamics', 'Emotional Dynamics：分布与会谈内变化分开解释', '先会谈等权、再 outer run 等权；n=5/人设/方法。下排为原报告均值及 95% bootstrap CI。\nearly/late 按每场患者 turn 相对位置划分，不能当作疗程早晚或临床改善；≥8 turn 准入覆盖见 F12。')
