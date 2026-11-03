"""Independent scale heatmaps of precomputed within-snapshot variability."""
from pathlib import Path
import numpy as np
import pandas as pd
from ...shared.plotting import plt
from ...shared.simulation_handoff import PERSONAS, GROUPS, save_paper_figure

def plot_persona_snapshot_stability(rows: pd.DataFrame, out_dir: Path) -> list[Path]:
    if rows.empty:
        return []
    scales = [('PHQ-9','PHQ-9 · K=10'),('BDI-II','BDI-II · K=10'),('总体抑郁水平及干扰程度量表','总体抑郁 · K=5'),('总体焦虑水平及干扰程度量表','总体焦虑 · K=5')]
    fig, axes=plt.subplots(2,2,figsize=(14,8.5))
    for ax,(scale,title) in zip(axes.flat,scales):
        matrix=rows.loc[rows.scale==scale].pivot(index='persona',columns='group',values='mean_snapshot_sd').reindex(index=PERSONAS,columns=GROUPS).to_numpy(float)
        maximum=max(.1,float(np.nanmax(matrix)))
        im=ax.imshow(matrix,cmap='YlGnBu',aspect='auto',vmin=0,vmax=maximum)
        ax.set_xticks(range(8),GROUPS);ax.set_yticks(range(5),PERSONAS);ax.set_title(title,fontsize=13,fontweight='bold')
        for i,j in np.ndindex(matrix.shape):
            if np.isfinite(matrix[i,j]):ax.text(j,i,f'{matrix[i,j]:.2f}',ha='center',va='center',fontsize=10,color='white' if matrix[i,j]>.58*maximum else '#0F172A')
        fig.colorbar(im,ax=ax,fraction=.037,pad=.025,label='平均快照内 SD（分）')
    fig.suptitle('冻结状态上的测量波动：四个量表分别呈现',fontsize=17,fontweight='bold')
    fig.text(.5,.025,'先在每个run内跨实际时点平均快照内SD，再跨5run平均。各panel色标独立；此值不是run间SD。',ha='center',fontsize=10)
    fig.subplots_adjust(left=.065,right=.96,top=.91,bottom=.10,hspace=.30,wspace=.22)
    return save_paper_figure(fig,out_dir,'simulation_snapshot_stability')
