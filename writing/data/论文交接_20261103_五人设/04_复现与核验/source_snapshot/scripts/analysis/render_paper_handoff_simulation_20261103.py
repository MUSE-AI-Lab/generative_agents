#!/usr/bin/env python3
"""Render five fixed-selection paper figures from audited run-level CSVs."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import pandas as pd
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from experiment_eval.charts.shared.plotting import configure_simplified_chinese_font, plt
from experiment_eval.charts.outcomes.persona_endpoint_change import plot_persona_endpoint_change
from experiment_eval.charts.reliability.persona_snapshot_stability import plot_persona_snapshot_stability
from experiment_eval.charts.outcomes.persona_short_trajectories import plot_persona_short_trajectories
from experiment_eval.charts.symptoms.persona_selected_item_changes import plot_persona_selected_item_changes

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir',type=Path,required=True);p.add_argument('--figures-dir',type=Path,required=True)
    a=p.parse_args();a.figures_dir.mkdir(parents=True,exist_ok=True)
    if list(a.figures_dir.glob('simulation_*.png')):raise ValueError('Use a new figure directory; existing canonical figures are not overwritten')
    if not (a.figures_dir/'figure_selection.md').exists():raise ValueError('Write figure_selection.md before rendering')
    def read(name):return pd.read_csv(a.data_dir/name,dtype={'batch':str})
    endpoint=read('simulation_endpoint_summary.csv');stability=read('simulation_measurement_stability_summary.csv');trajectory=read('simulation_trajectory_summary.csv');items=read('simulation_item_changes_by_run.csv')
    assert len(endpoint)==80 and endpoint.n_outer_runs.eq(5).all()
    assert len(stability)==160 and stability.n_outer_runs.eq(5).all()
    assert len(trajectory)==560 and trajectory.n_outer_runs.eq(5).all()
    assert len(items)==6000
    # Statistics are prepared outside chart modules; each cell is one persona/condition/item.
    item_summary=items.groupby(['batch','persona','persona_code','group','scale','item_id'],sort=False).change_s12_minus_t0.agg(mean_change='mean',n_outer_runs='count').reset_index()
    assert item_summary.n_outer_runs.eq(5).all()
    item_summary.to_csv(a.data_dir/'simulation_item_change_summary.csv',index=False,encoding='utf-8-sig')
    configure_simplified_chinese_font()
    plt.rcParams["font.family"] = ["DejaVu Sans", "Droid Sans Fallback"]
    paths=[]
    for scale in ('PHQ-9','BDI-II'):paths+=plot_persona_endpoint_change(endpoint,a.figures_dir,scale)
    paths+=plot_persona_snapshot_stability(stability,a.figures_dir)
    paths+=plot_persona_short_trajectories(trajectory,a.figures_dir)
    paths+=plot_persona_selected_item_changes(item_summary,a.figures_dir)
    assert len(paths)==10 and all(path.is_file() and path.stat().st_size>1000 for path in paths)
    # Empty inputs must not render misleading placeholder figures.
    assert plot_persona_endpoint_change(pd.DataFrame(),a.figures_dir,'PHQ-9')==[]
    assert plot_persona_snapshot_stability(pd.DataFrame(),a.figures_dir)==[]
    assert plot_persona_short_trajectories(pd.DataFrame(),a.figures_dir)==[]
    assert plot_persona_selected_item_changes(pd.DataFrame(),a.figures_dir)==[]
    verification={'status':'complete','figures':5,'files':10,'data_n_per_persona_condition':5,'empty_input_checks':'passed','api_calls':0,'command':' '.join(sys.argv),'outputs':[{'path':str(path),'bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}for path in paths]}
    verification['code_files'] = ['scripts/analysis/render_paper_handoff_simulation_20261103.py', 'experiment_eval/charts/shared/simulation_handoff.py'] + [str(p.relative_to(ROOT)) for folder in ['outcomes/persona_endpoint_change','outcomes/persona_short_trajectories','reliability/persona_snapshot_stability','symptoms/persona_selected_item_changes'] for p in (ROOT/'experiment_eval/charts'/folder).glob('*.py')]
    (a.figures_dir/'figure_verification.json').write_text(json.dumps(verification,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(verification,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
