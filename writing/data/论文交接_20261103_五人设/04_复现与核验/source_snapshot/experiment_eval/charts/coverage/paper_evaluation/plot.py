from pathlib import Path
import pandas as pd
from ...shared.paper_handoff import plt, setup, finish, PERSONAS, GROUPS, LABELS

def plot_paper_evaluation(coverage: pd.DataFrame, quality: pd.DataFrame, out_dir: Path) -> list[Path]:
    if coverage.empty or quality.empty:
        return []
    setup()
    fig, axs = plt.subplots(1, 2, figsize=(13,6), constrained_layout=True, gridspec_kw={'width_ratios':[1,1.5]})
    q = quality.set_index('persona').reindex(PERSONAS[:4])
    left = q.patienthub_ok*0
    for c, color, label in [('patienthub_ok','#8bc3c9','ok'),('patienthub_na','#edc47b','NA'),('patienthub_errors','#bb665e','error')]:
        axs[0].barh(range(4),q[c],left=left,color=color,label=label); left += q[c]
    for y, p in enumerate(PERSONAS[:4]):
        axs[0].text(0,y+.29,f"ok {q.loc[p,'patienthub_ok']} / NA {q.loc[p,'patienthub_na']} / error {q.loc[p,'patienthub_errors']}",fontsize=8)
    axs[0].set_yticks(range(4),PERSONAS[:4]);axs[0].invert_yaxis(); axs[0].legend(loc='lower left',bbox_to_anchor=(0,1.01),ncol=3,frameon=False)
    axs[0].set_xlabel('PatientHub 评分项（每人设 4,320 项）')
    d = coverage.pivot(index='group',columns='persona',values='eligible_sessions').reindex(index=GROUPS,columns=PERSONAS[:4])
    im = axs[1].imshow(d,cmap='Blues',vmin=0,vmax=60,aspect='auto')
    for y in range(8):
        for x in range(4):
            axs[1].text(x,y,f'{int(d.iloc[y,x])}/60',ha='center',va='center',color='white' if d.iloc[y,x]>42 else '#162638')
    axs[1].set_yticks(range(8),LABELS);axs[1].set_xticks(range(4),PERSONAS[:4]);axs[1].set_title('PTC / Emotion 准入场数')
    return finish(fig,out_dir,'F12_evaluation_coverage','证据覆盖：有效评分与会谈准入同时报告','PatientHub覆盖全部会谈；PTC/Emotion仅纳入至少8条患者turn的会谈。缺失不补零，短场保留真实排除状态。\n每方法5个独立run，每run12场；评分项数和会谈数不能当作独立样本量。')
