"""Shared labels and export for the five-persona simulation figures."""
from pathlib import Path
from .plotting import save_figure
from ...schema import GROUP_COLORS

PERSONAS = ['林若宁', '周远航', '许芳华', '赵明远', '苏晴岚']
BATCHES = ['0929', '1024', '1025', '1101', '1101']
GROUPS = ['G1', 'G2', 'G3', 'G4', 'G5', 'G6', 'G7', 'G9']
COLORS = {group: GROUP_COLORS[group] for group in GROUPS}

def save_paper_figure(fig, out_dir: Path, stem: str) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf = out_dir / (stem + '.pdf')
    fig.savefig(pdf, bbox_inches='tight')
    return [save_figure(fig, out_dir / (stem + '.png')), pdf]
