"""Selected study conditions, precomputed short-scale trajectory CIs."""
from pathlib import Path
import numpy as np
import pandas as pd
from ...shared.plotting import plt
from ...shared.simulation_handoff import PERSONAS,BATCHES,COLORS,save_paper_figure

def plot_persona_short_trajectories(rows: pd.DataFrame,out_dir:Path)->list[Path]:
    if rows.empty:return []
    scales=('总体抑郁水平及干扰程度量表','总体焦虑水平及干扰程度量表')
    selected=('G1','G2','G4','G7')
    labels={'G1':'G1 完整模型','G2':'G2 无干预','G4':'G4 咨询室CBT','G7':'G7 去记忆'}
    times=[f'session_{n}' for n in (2,4,6,8,10)]
    fig,axes=plt.subplots(2,5,figsize=(17.5,8),sharex=True,sharey='row')
    for ri,scale in enumerate(scales):
        for col,(persona,batch) in enumerate(zip(PERSONAS,BATCHES)):
            ax=axes[ri,col]
            for group in selected:
                part=rows.loc[(rows.persona==persona)&(rows.scale==scale)&(rows.group==group)].set_index('timepoint').reindex(times)
                x=np.array([2,4,6,8,10]); y=part.mean_score.to_numpy(float)
                ax.plot(x,y,'o-',color=COLORS[group],label=labels[group],markersize=3.5,linewidth=1.6)
                ax.fill_between(x,part.ci95_lower.to_numpy(float),part.ci95_upper.to_numpy(float),color=COLORS[group],alpha=.10,linewidth=0)
            if ri==0:ax.set_title(f'{persona} · {batch}',fontsize=12,pad=10)
            if col==0:ax.set_ylabel(('总体抑郁' if ri==0 else '总体焦虑')+'（分）',fontsize=11)
            ax.set_xticks([2,4,6,8,10],['S2','S4','S6','S8','S10']);ax.grid(alpha=.17);ax.spines[['top','right']].set_visible(False);ax.tick_params(labelsize=9)
    handles,labels=axes[0,0].get_legend_handles_labels()
    fig.legend(handles,labels,ncol=4,loc='lower center',bbox_to_anchor=(.5,.055),frameon=False,fontsize=11)
    fig.suptitle('中间测量点的过程轨迹：完整模型、无干预、咨询室及去记忆',fontsize=17,fontweight='bold')
    fig.text(.5,.025,'均值及95% t CI基于每格5run；K=5仅为快照内测量重复。S为协议标签，非共同真实时间；另4条件完整数据保留于CSV。',ha='center',fontsize=10)
    fig.subplots_adjust(left=.045,right=.99,top=.90,bottom=.16,hspace=.22,wspace=.13)
    return save_paper_figure(fig,out_dir,'simulation_short_scale_trajectories')
