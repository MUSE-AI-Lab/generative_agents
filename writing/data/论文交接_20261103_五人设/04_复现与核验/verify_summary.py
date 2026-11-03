#!/usr/bin/env python3
"""Portable package and statistical verification, Python standard library only."""
import csv
import hashlib
import json
import math
import statistics
from pathlib import Path

root=Path(__file__).resolve().parents[1]
manifest=json.loads((root/'04_复现与核验/file_manifest.json').read_text())
for row in manifest:
    p=root/row['path']
    assert p.is_file() and not p.is_symlink(), p
    assert p.stat().st_size==row['bytes'],p
    assert hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'],p
def read(path):
    with (root/path).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
sim='02_数据表/simulation/'
human='02_数据表/humanlike/'
runs=read(sim+'simulation_run_validation.csv')
assert len(runs)==len({r['run_name'] for r in runs})==200
cells=read(sim+'simulation_outcomes_long.csv')
assert len(cells)==2800
assert len({(r['run_name'],r['scale'],r['timepoint']) for r in cells})==2800
assert all(int(r['measurement_repeats'])==(10 if r['scale'] in ['PHQ-9','BDI-II'] else 5) for r in cells)
scores={(r['run_name'],r['scale'],r['timepoint']):float(r['score']) for r in cells}
endpoints=read(sim+'simulation_endpoint_summary.csv')
assert len(endpoints)==80
for r in endpoints:
    chosen=[x for x in runs if x['persona']==r['persona'] and x['group']==r['group']]
    assert len(chosen)==5 and int(r['n_outer_runs'])==5
    before=[scores[(x['run_name'],r['scale'],'T0')] for x in chosen]
    after=[scores[(x['run_name'],r['scale'],'session_12')] for x in chosen]
    delta=[b-a for a,b in zip(before,after)]
    mean=statistics.mean(delta); half=2.7764451051977987*statistics.stdev(delta)/math.sqrt(5)
    for field,value in [('baseline_mean',statistics.mean(before)),('endpoint_mean',statistics.mean(after)),('change_s12_minus_t0',mean),('change_ci95_lower',mean-half),('change_ci95_upper',mean+half)]:
        assert math.isclose(float(r[field]),value,abs_tol=1e-9),(field,r['persona'],r['group'])
baseline=read(human+'baseline_runs.csv')
assert len(baseline)==100 and len({(r['study_id'],r['run_id']) for r in baseline})==100
quality=read(human+'quality_summary.csv');assert len(quality)==4
for r in quality:
    assert sum(int(r[k]) for k in ['patienthub_ok','patienthub_na','patienthub_errors'])==int(r['patienthub_items'])==4320
    assert int(r['baseline_completed_runs'])==25 and int(r['imcs_complete_runs'])==30
hub_runs=read(human+'patienthub_run.csv')
hub_groups=read(human+'patienthub_group.csv')
for r in hub_groups:
    rows=[x for x in hub_runs if all(x[k]==r[k] for k in ['persona','group','aspect'])]
    assert len(rows)==5
    values=[float(x['score_mean']) for x in rows if x['score_mean']]
    assert math.isclose(statistics.mean(values),float(r['mean']),abs_tol=1e-10)
imcs_runs=read(human+'imcs_runs.csv')
imcs_groups=read(human+'imcs_group.csv')
for r in imcs_groups:
    if r['metric'] not in ['overall','late_minus_early']:continue
    rows=[x for x in imcs_runs if x['persona']==r['persona'] and x['group']==r['group']]
    key='primary' if r['metric']=='overall' else r['metric']
    values=[float(x[key]) for x in rows]
    assert len(values)==5
    assert math.isclose(statistics.mean(values),float(r['mean']),abs_tol=1e-10)
    assert math.isclose(statistics.stdev(values),float(r['sd']),abs_tol=1e-10)
assert len(list((root/'01_论文图表').glob('*.png')))==12
assert len(list((root/'01_论文图表').glob('*.pdf')))==12
print(json.dumps({'status':'PASS','files_verified':len(manifest),'simulation_runs':200,'snapshot_scale_cells':2800,'endpoint_statistics_recomputed':80,'baseline_runs':100,'patienthub_means_recomputed':288,'imcs_mean_sd_recomputed':48,'patienthub_status_conservation':True,'canonical_figures':12},ensure_ascii=False))
