"""Precomputed item-level mean change; no inference or pooling of personas."""
from pathlib import Path
import numpy as np
import pandas as pd
from ...shared.plotting import plt
from ...shared.simulation_handoff import PERSONAS,save_paper_figure

def plot_persona_selected_item_changes(rows:pd.DataFrame,out_dir:Path)->list[Path]:
    if rows.empty:return []
    selected=('G1','G4','G7')
    order=pd.MultiIndex.from_product([PERSONAS,selected],names=['persona','group'])
    fig,axes=plt.subplots(1,2,figsize=(18,9),gridspec_kw={'width_ratios':[9,21]})
    for ax,scale,size in zip(axes,('PHQ-9','BDI-II'),(9,21)):
        matrix=rows.loc[rows.scale==scale].pivot(index=['persona','group'],columns='item_id',values='mean_change').reindex(index=order,columns=range(1,size+1)).to_numpy(float)
        limit=max(.1,float(np.nanmax(np.abs(matrix))))
        im=ax.imshow(matrix,aspect='auto',cmap='RdBu_r',vmin=-limit,vmax=limit)
        ax.set_xticks(range(size),range(1,size+1));ax.set_yticks(range(15),[f'{p} · {g}' for p,g in order]);ax.set_xlabel('原量表条目编号');ax.set_title(scale,fontsize=14,fontweight='bold')
        ax.tick_params(labelsize=9)
        for i,j in np.ndindex(matrix.shape):
            if np.isfinite(matrix[i,j]):ax.text(j,i,f'{matrix[i,j]:.1f}',ha='center',va='center',fontsize=8,color='white' if abs(matrix[i,j])>.60*limit else '#111827')
        for y in (2.5,5.5,8.5,11.5):ax.axhline(y,color='white',linewidth=2)
        fig.colorbar(im,ax=ax,location='bottom',fraction=.035,pad=.08,label='条目平均变化 S12 − T0（负值=下降）')
    fig.suptitle('G1 / G4 / G7：症状条目变化的分布',fontsize=17,fontweight='bold')
    fig.text(.5,.025,'每格为5个独立run的条目变化均值；每个快照K=10。各量表色标独立，仅作描述，未进行条目显著性检验。',ha='center',fontsize=10)
    fig.subplots_adjust(left=.075,right=.99,top=.92,bottom=.10,wspace=.25)
    return save_paper_figure(fig,out_dir,'simulation_selected_item_changes')
