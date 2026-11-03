from pathlib import Path
import numpy as np
from ...shared.paper_handoff import plt, setup, finish

def plot_paper_design(rows: list[dict], out_dir: Path) -> list[Path]:
    if not rows:
        return []
    setup()
    columns = ['simulation', 'baseline', 'patienthub_ptc_emotion', 'imcs']
    values = np.array([[r.get(c, np.nan) for c in columns] for r in rows], dtype=float)
    fig, ax = plt.subplots(figsize=(10, 4.8), constrained_layout=True)
    cmap = plt.get_cmap('Blues').copy(); cmap.set_bad('#e4e7eb')
    ax.imshow(np.ma.masked_invalid(values), cmap=cmap, vmin=0, vmax=50, aspect='auto')
    for y, row in enumerate(values):
        for x, value in enumerate(row):
            ax.text(x, y, '待补' if np.isnan(value) else f'{int(value)} runs', ha='center', va='center', fontsize=14, color='white' if value>=35 else '#152b3b')
    ax.set_yticks(range(len(rows)), [r['persona']+' / '+r['batch'] for r in rows])
    ax.set_xticks(range(4), ['仿真：8 条件', 'baseline：5 方法', 'PatientHub / PTC / Emotion', 'IMCS v1.1'])
    return finish(fig, out_dir, 'F01_design_coverage', '研究覆盖：五个人设仿真，四个人设行为验证', '200 个仿真 runs + 100 个 baseline runs = 300 个独立生成 runs。\n后两列是前两列的评价子集，不可再相加；每个 persona × 条件/方法 n=5，非 300 位真人患者。')
