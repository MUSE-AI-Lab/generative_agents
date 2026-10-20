"""Compact panels with independent metric units; never a combined score."""
from pathlib import Path
from ...shared.plotting import plt, save_figure


def plot_baseline_comparison(rows: list[dict], out_dir: Path) -> Path | None:
    # This English-only export needs a Latin face; leave shared CJK defaults alone.
    with plt.rc_context({'font.family':'DejaVu Sans'}):
        return _plot(rows,out_dir)


def _plot(rows, out_dir):
    metrics=[('ptc_distance','emotion_distance','PTC / Emotion JS distance (lower = closer to ESC)',('PTC','Emotion')),
        ('core_accuracy','root_accuracy','Static recovery accuracy (random = 0.25)',('Core belief','Root anchor')),
        ('stable_contradiction_rate','fact_coverage_rate','Longitudinal contradiction and fact coverage',('Contradiction','Coverage')),
        ('state_conformity','state_accepted_coverage','State expression: conditional score; observable / accepted',('Conformity','Observable / accepted'))]
    if not any(r.get(key) is not None for r in rows for a,b,_,_ in metrics for key in (a,b)):
        return None
    fig,axes=plt.subplots(2,2,figsize=(15,9),constrained_layout=True)
    labels=[r['condition'].replace('Patient-Ψ','Patient-PSI') for r in rows]
    for ax,(a,b,title,legend) in zip(axes.flat,metrics):
        if a=='stable_contradiction_rate':
            # All observed values are zero; denominators show more than empty bars.
            ax.set_axis_off();ax.set_title('Longitudinal: claims and actual denominators',fontsize=10)
            def ratio(row,short):
                n,d=row.get(short+'_n'),row.get(short+'_d')
                return 'NA' if n is None or d is None else f'{n}/{d}'+(' (NA)' if d==0 else '')
            cells=[[labels[i],str(r.get('claims','NA')),ratio(r,'stable_contradiction'),
                    ratio(r,'cross_session'),ratio(r,'fact_coverage')] for i,r in enumerate(rows)]
            summary=ax.table(cellText=cells,colLabels=['Condition','Claims','Stable conflicts','Cross-session','Fact coverage'],
                cellLoc='center',colWidths=[.26,.12,.20,.20,.22],bbox=[0,.10,1,.80])
            summary.auto_set_font_size(False);summary.set_fontsize(8)
            for i,row in enumerate(rows,1):
                if row.get('historical'):
                    for j in range(5):summary[i,j].set_facecolor('#eeeeee')
            ax.text(.5,.025,'New runs: machine-only; historical: source-audited. Zero coverage is not proof of fidelity.',
                transform=ax.transAxes,ha='center',fontsize=8)
            continue
        for offset,key,color,label in [(-.18,a,'#2878B5',legend[0]),(.18,b,'#E78B37',legend[1])]:
            labelled=False
            for i,row in enumerate(rows):
                val=row.get(key)
                if val is not None:
                    ax.bar(i+offset,val,width=.32,color=color,alpha=.45 if row.get('historical') else 1,
                        label=label if not labelled else None)
                    labelled=True
                else:
                    ax.text(i+offset,.015,'NA',ha='center',va='bottom',fontsize=6,rotation=90,color='grey')
        ax.set_xticks(range(len(rows)),labels,rotation=35,ha='right')
        ax.set_xlim(-.6,len(rows)-.4)
        ax.set_title(title,fontsize=10);ax.set_ylim(0,.85 if a=='ptc_distance' else 1.05)
        ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
        handles,names=ax.get_legend_handles_labels()
        if handles:ax.legend(handles,names,fontsize=8)
        if a=='core_accuracy':ax.axhline(.25,color='grey',ls=':',lw=1)
    fig.suptitle('One run per new baseline; faded bars = historical 0929 reference\nIndependent axes and denominators; no overall human-likeness score',fontsize=12)
    return save_figure(fig,Path(out_dir)/'baseline_humanlike_comparison.png')
