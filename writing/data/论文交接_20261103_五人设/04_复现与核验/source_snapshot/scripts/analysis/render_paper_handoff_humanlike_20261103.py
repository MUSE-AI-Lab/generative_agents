#!/usr/bin/env python3
"""Offline figures from explicitly extracted handoff CSVs; never invokes models."""
import argparse
import json
import sys
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiment_eval.charts.coverage.paper_design import plot_paper_design
from experiment_eval.charts.coverage.paper_evaluation import plot_paper_evaluation
from experiment_eval.charts.humanlike.paper_patienthub import plot_paper_patienthub
from experiment_eval.charts.humanlike.paper_valence import plot_paper_valence
from experiment_eval.charts.humanlike.paper_ptc import plot_paper_ptc
from experiment_eval.charts.humanlike.paper_dynamics import plot_paper_dynamics
from experiment_eval.charts.humanlike.paper_imcs import plot_paper_imcs
from experiment_eval.charts.shared.paper_handoff import PERSONAS

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input-dir', type=Path, required=True)
    p.add_argument('--out-dir', type=Path, required=True)
    args = p.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=False)
    selection = {'F01':'独立生成与评价子集覆盖', 'F07':'PatientHub九构念', 'F08':'Valence主参考与敏感性', 'F09':'情绪构成与会谈内变化', 'F10':'PTC辅助风格', 'F11':'IMCS总体与疗程变化', 'F12':'NA/error及准入覆盖'}
    (args.out_dir/'figure_selection.json').write_text(json.dumps(selection,ensure_ascii=False,indent=2))
    def read(name):
        return pd.read_csv(args.input_dir/(name+'.csv'),dtype={'batch':str})
    quality = read('quality_summary')
    coverage = read('coverage')
    assert len(quality)==4 and quality.baseline_runs.sum()==100
    design = []
    for persona,batch in zip(PERSONAS,['0929','1024','1025','1101','1101']):
        row = {'persona':persona,'batch':batch,'simulation':40}
        if persona!='苏晴岚':
            q=quality[quality.persona==persona].iloc[0]
            row.update(baseline=int(q.baseline_runs),patienthub_ptc_emotion=int(coverage[coverage.persona==persona].outer_runs.sum()),imcs=int(q.imcs_complete_runs))
        design.append(row)
    pd.DataFrame(design).to_csv(args.out_dir/'design_coverage.csv',index=False,encoding='utf-8-sig')
    files = plot_paper_design(design,args.out_dir)
    for name,func in [('patienthub_group',plot_paper_patienthub),('alignment_group',plot_paper_valence),('alignment_group',plot_paper_ptc),('dynamics_group',plot_paper_dynamics),('imcs_group',plot_paper_imcs)]:
        files += func(read(name),args.out_dir)
    files += plot_paper_evaluation(coverage,quality,args.out_dir)
    assert len(files)==14 and all(f.stat().st_size>5000 for f in files)
    print(json.dumps({'status':'complete','figures':7,'formats':['PNG','PDF'],'api_calls':0},ensure_ascii=False))

if __name__=='__main__':
    main()
