"""Presentation helpers for the five-persona handoff (no data discovery)."""
from pathlib import Path
import numpy as np
from .plotting import plt, save_figure, configure_simplified_chinese_font

PERSONAS = ['林若宁', '周远航', '许芳华', '赵明远', '苏晴岚']
GROUPS = ['G1', 'G4', 'G7', 'patient_psi', 'roleplaydoh', 'anna_base', 'patientact', 'mindvoyager']
LABELS = ['G1 村庄 CBT', 'G4 咨询室 CBT', 'G7 去记忆写入', 'Patient-Ψ', 'RoleplayDoh', 'AnnaAgent-base', 'PatientAct', 'MindVoyager']
COLORS = ['#167d8d', '#dc853b']

def setup():
    family = configure_simplified_chinese_font()
    plt.rcParams['font.family'] = ['DejaVu Sans', family]
    plt.rcParams['font.sans-serif'] = ['DejaVu Sans', family]
    plt.rcParams.update({'font.size': 10, 'axes.spines.top': False, 'axes.spines.right': False, 'pdf.fonttype': 42})

def finish(fig, out_dir: Path, stem: str, title: str, note: str):
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.suptitle(title, fontsize=17, fontweight='bold')
    fig.text(.5, -.015, note, ha='center', va='top', fontsize=10, color='#465264')
    pdf = out_dir / (stem+'.pdf')
    fig.savefig(pdf, bbox_inches='tight')
    return [save_figure(fig, out_dir/(stem+'.png')), pdf]

def alignment_figure(frame, out_dir: Path, kind: str, stem: str, title: str):
    if frame.empty:
        return []
    setup()
    fig, axs = plt.subplots(1, 4, figsize=(15, 5.7), sharey=True, sharex=True, constrained_layout=True)
    for ax, persona in zip(axs, PERSONAS[:4]):
        d = frame[(frame.persona == persona) & (frame.kind == kind) & (frame.metric == 'turn1_8_js')]
        for j, reference in enumerate(['Eeyore', 'HOPE']):
            r = d[d.reference == reference].set_index('group').reindex(GROUPS)
            y = np.arange(8) + (j-.5)*.22
            ax.errorbar(r['mean'], y, xerr=[r['mean']-r.ci_low, r.ci_high-r['mean']], fmt='o', ms=4, capsize=2, color=COLORS[j], label=reference)
        ax.set_title(persona)
        ax.set_yticks(range(8), LABELS)
        ax.grid(axis='x', alpha=.2)
        ax.set_xlabel('JS distance（越低越接近参考）')
        ax.set_xlim(0, .7)
    axs[0].invert_yaxis()
    axs[-1].legend(loc='lower right')
    return finish(fig, out_dir, stem, title, '每条件 n=5 outer runs；点与区间沿用原报告的均值及 95% bootstrap CI。首 1–8 患者位置；只纳入至少 8 turn 的会谈。\nEeyore 为主参考、HOPE 为敏感性；跨人设并列描述，不合并样本。苏晴岚待补。')
