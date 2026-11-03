from pathlib import Path
import pandas as pd
from ...shared.paper_handoff import alignment_figure

def plot_paper_valence(frame: pd.DataFrame, out_dir: Path) -> list[Path]:
    return alignment_figure(frame, out_dir, 'valence', 'F08_valence_reference', 'Emotional Distribution：参考选择与人设差异')
