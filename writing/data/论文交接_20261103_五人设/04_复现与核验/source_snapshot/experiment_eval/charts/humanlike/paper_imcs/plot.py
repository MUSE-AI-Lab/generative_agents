from pathlib import Path
import pandas as pd
from ...shared.paper_handoff import plt, setup, finish, PERSONAS, GROUPS, LABELS

def plot_paper_imcs(frame: pd.DataFrame, out_dir: Path) -> list[Path]:
    if frame.empty:
        return []
    setup()
    groups = [g for g in GROUPS if g not in ['G4','G7']]
    labels = [l for g,l in zip(GROUPS,LABELS) if g in groups]
    fig, axs = plt.subplots(2,4,figsize=(15,8),sharey=True,sharex='row', constrained_layout=True)
    for col, persona in enumerate(PERSONAS[:4]):
        for row, metric in enumerate(['overall','late_minus_early']):
            ax = axs[row,col]
            d = frame[(frame.persona==persona)&(frame.metric==metric)].set_index('group').reindex(groups)
            ax.errorbar(d['mean'],range(6),xerr=d.sd,fmt='o',capsize=3,color='#167d8d')
            ax.set_yticks(range(6),labels); ax.grid(axis='x',alpha=.2)
            ax.axvline(0,ls='--',lw=1,color='gray')
            ax.set_xlabel('IM salience（%）' if row==0 else '疗程 late − early（百分点）')
            if row==0: ax.set_title(persona)
    axs[0,0].invert_yaxis()
    return finish(fig,out_dir,'F11_imcs_process','IMCS v1.1：过程显著性与疗程变化不是同一结论','每条件 n=5 runs、60 场；点为均值，误差线为 run 间 ±1 SD（不是置信区间）。\n高阶 IM、语义审阅及开场方式限制见导读。赵明远固定语义抽查 0/18，不将自动完成等同语义验证。')
