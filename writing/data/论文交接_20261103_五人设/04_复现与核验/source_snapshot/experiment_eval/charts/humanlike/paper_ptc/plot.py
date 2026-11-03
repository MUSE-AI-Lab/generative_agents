from pathlib import Path
import pandas as pd
from ...shared.paper_handoff import alignment_figure

def plot_paper_ptc(frame: pd.DataFrame, out_dir: Path) -> list[Path]:
    return alignment_figure(frame, out_dir, 'ptc', 'F10_ptc_supplement', '补充材料：PTC 互动风格距离（不作类人总排名）')
