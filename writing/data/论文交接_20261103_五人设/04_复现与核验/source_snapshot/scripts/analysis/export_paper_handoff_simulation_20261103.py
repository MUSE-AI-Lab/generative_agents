#!/usr/bin/env python3
"""Read-only frozen five-persona extraction; no model calls or source mutations."""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
import pandas as pd
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from experiment_eval.loader import load_records
from experiment_eval.workflows import render_0929 as shared
from experiment_eval.workflows import render_1024 as audit
from experiment_eval.workflows import compare_0929_1024_1025 as prior


def local_path(value):
    path = Path(value)
    marker = '/generative_agents-2/'
    if marker in str(path):
        return ROOT / str(path).split(marker, 1)[1]
    return path if path.is_absolute() else ROOT / path


def load_1101(code, persona):
    root = ROOT / 'results/archive/1101'
    collection_path = root / 'collection_manifest.json'
    collection = audit.read_json(collection_path)
    protocol_path = local_path(collection['current_protocol'])
    protocol = audit.read_json(protocol_path)
    assert protocol['status'] == 'complete' and protocol['independent_runs_expected'] == 80
    sources = [prior.source(collection_path, 'collection_manifest', batch='1101'), prior.source(protocol_path, 'effective_protocol', batch='1101')]
    paths, validations, semantics, recoveries = [], [], [], []
    for group in shared.GROUPS:
        g = protocol['groups'][f'{code}:{group}']
        assert g['status'] == 'complete' and g['archive_verified'] is True
        directory = local_path(g['archive_root'])
        mp = directory / 'archive_manifest.json'
        manifest = audit.read_json(mp)
        sources.append(prior.source(mp, 'archive_manifest', batch='1101', group=group, persona=persona))
        recovered = None
        if g.get('targeted_recovery'):
            rp = local_path(g['targeted_recovery']['manifest'])
            recovered = audit.read_json(rp)
            assert recovered['status'] == 'complete' and recovered['new_independent_runs'] == 0
            sources.append(prior.source(rp, 'recovery_manifest', batch='1101', group=group, persona=persona))
            recovered_path = local_path(recovered.get('summary') or recovered['effective_report'])
            expected_hash = recovered.get('summary_sha256') or recovered['report_sha256']
            assert audit.sha256(recovered_path) == expected_hash
            recoveries.append({'batch':'1101','persona':persona,'group':group,'run_name':recovered['run_name'],'parent_run_id':recovered['parent_run_id'],'new_independent_runs':0,'reason':recovered['reason'],'original_status':manifest['status'],'effective_status':'complete','recovery_manifest':str(rp),'effective_summary':str(recovered_path)})
        else:
            assert manifest['status'] == 'complete' and not manifest.get('failed_repeats')
        expected = [directory / name for name in manifest['expected_eval_reports']]
        assert len(expected) == 5
        for original_expected in expected:
            is_recovery = recovered is not None and original_expected.name == recovered_path.name
            path = recovered_path if is_recovery else original_expected
            frozen = expected_hash if is_recovery else prior.verify_archive_source(path, directory, manifest)
            summary = audit.read_json(path)
            completion = summary['completion']
            assert completion['status'] == 'complete' and completion['ready_for_final_report'] is True and completion['complete_scale_targets'] == completion['total_scale_targets'] == 14 and not completion['incomplete_scale_targets']
            assert len(summary['conditions']) == 1
            original_path = local_path(summary['source_original_summary'])
            original = audit.read_json(original_path)['conditions'][0]
            # Recovery originals may be separately reconstructed; their current hash is recorded,
            # not falsely labelled as covered by the original archive inventory.
            original_frozen = None
            if original_path.parent == directory / 'experiment_data/reports':
                original_frozen = prior.verify_archive_source(original_path, directory, manifest)
            condition = summary['conditions'][0]
            assert condition['run_name'] == original['run_name']
            assert condition['condition_name'] == f'Counsel-{code}-{group}-MOD'
            controller = original['controller_manifest']
            overlay = controller['group_overlay']
            assert Path(overlay['path']).name == audit.CONDITIONS[group][0]
            config = controller['resolved_config']['config']
            validations.append({'batch':'1101','persona':persona,'persona_code':code,'group':group,'run_name':condition['run_name'],'summary_path':str(path),'summary_ready':True,'complete_scale_targets':14,'frozen_inventory_verified':True,'seed':config.get('random_seed',config.get('seed')),'parent_run_id': recovered['parent_run_id'] if is_recovery else None,'recovery_applied':is_recovery,'controller':controller['controller_identity'],'overlay_sha256':overlay['sha256'],'resolved_config_sha256':controller['resolved_config']['sha256'],'git_head':controller.get('git',{}).get('head'),'agent_model':config['agent_base']['think']['llm']['model'],'embedding_model':config['agent_base']['associate']['embedding']['model'],'forced_llm_model':config['intervention']['forced_llm']['model'],'source_aggregation_version':summary['aggregation_method_version'],'source_evaluation_protocol':json.dumps(summary['evaluation_protocol'],ensure_ascii=False),'warnings':json.dumps(summary.get('warnings',[]),ensure_ascii=False),'total_score_arithmetic_mismatch_records':len(summary.get('scale_score_validation',{}).get('total_mismatches',[])),'answer_score_override_records':len(summary.get('scale_score_validation',{}).get('item_mismatches',[]))})
            sources.extend([prior.source(path,'repeat_summary',batch='1101',persona=persona,group=group,frozen_inventory_sha256=frozen),prior.source(original_path,'original_summary',batch='1101',persona=persona,group=group,frozen_inventory_sha256=original_frozen)])
            paths.append(path)
        semantics.append({'batch':'1101','persona':persona,'group':group,'label_zh':audit.CONDITIONS[group][1],'overlay_sha256':overlay['sha256'],'controller':controller['controller_identity'],'evidence_path':str(original_path)})
    raw, labels, scales = load_records(paths)
    records = audit.validate_records(raw,labels,scales,persona_code=code)
    return paths, records, sources, validations, semantics, recoveries


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out-dir',type=Path,required=True)
    args=parser.parse_args(); args.out_dir.mkdir(parents=True,exist_ok=False)
    frames=[]; runs=[]; sources=[]; semantics=[]; recovery_rows=[]; outcomes=[]; items=[]; trajectories=[]
    for batch,code,persona in [('0929','LRN','林若宁'),('1024','ZYH','周远航'),('1025','XFH','许芳华'),('1101','ZMY','赵明远'),('1101','SQL','苏晴岚')]:
        if batch=='1101':
            paths, records, src, vals, sem, recs=load_1101(code,persona);recovery_rows.extend(recs)
        else:
            paths, records, src, vals, sem, protocol=prior.load_batch(batch)
            for v in vals:v.update(persona_code=code,recovery_applied=(batch=='1025' and v['group']=='G6' and '-02-' in v['run_name']))
            for s in src:s['persona']=persona
            for s in sem:s['persona']=persona
            if batch == '1025':
                archive_manifest = ROOT / 'results/archive/1025/batch-1025-Counsel-XFH-G6-MOD--cbt-legacy--pilot-session12/archive_manifest.json'
                am = audit.read_json(archive_manifest)
                recovery_path = local_path(am['recovery']['manifest'])
                recovery = audit.read_json(recovery_path)
                assert recovery['status'] == 'complete' and recovery['new_independent_runs'] == 0 and recovery['archive_verified'] is True
                selected = next(v for v in vals if v['run_name'] == recovery['run_name'])
                selected['parent_run_id'] = recovery['parent_run_id']
                recovery_rows.append({'batch':batch,'persona':persona,'group':'G6','run_name':recovery['run_name'],'parent_run_id':recovery['parent_run_id'],'new_independent_runs':0,'reason':recovery['reason'],'original_status':am['recovery']['original_status'],'effective_status':'complete','recovery_manifest':str(recovery_path),'effective_summary':selected['summary_path']})
        print(f'{batch} {persona}: {len(records)} verified outer runs', flush=True)
        assert len(records)==40
        sources.extend(src);runs.extend(vals);semantics.extend(sem)
        frames.append(audit.endpoint_table(records).assign(batch=batch,persona=persona,persona_code=code))
        by_run,_=shared.item_tables(records);items.append(by_run.assign(batch=batch,persona=persona,persona_code=code))
        for (group,repeat),record in records.items():
            for scale,timepoints in record.series.items():
                for tp,cell in timepoints.items():
                    outcomes.append({'batch':batch,'persona':persona,'persona_code':code,'group':group,'condition_label_zh':audit.CONDITIONS[group][1],'run_name':record.run_name,'outer_run_id':repeat,'scale':scale,'timepoint':tp,'score':cell['score'],'within_snapshot_sd':cell['sample_sd'],'measurement_repeats':cell['n']})
    o=pd.DataFrame(outcomes)
    assert len(o)==2800 and len(set(x['run_name'] for x in runs))==200
    ep=pd.concat(frames,ignore_index=True)
    for keys,g in o.groupby(['batch','persona','persona_code','group','scale','timepoint'],sort=False):
        m,lo,hi=shared.mean_ci(g.score.to_numpy())
        trajectories.append(dict(zip(['batch','persona','persona_code','group','scale','timepoint'],keys),mean_score=m,ci95_lower=lo,ci95_upper=hi,n_outer_runs=len(g)))
    run_sd=o.groupby(['batch','persona','persona_code','group','run_name','scale'],sort=False).within_snapshot_sd.mean().reset_index()
    stability=run_sd.groupby(['batch','persona','persona_code','group','scale'],sort=False).within_snapshot_sd.agg(mean_snapshot_sd='mean',n_outer_runs='count').reset_index()
    export={'simulation_outcomes_long':o,'simulation_endpoint_summary':ep,'simulation_run_validation':pd.DataFrame(runs),'simulation_measurement_stability_summary':stability,'simulation_item_changes_by_run':pd.concat(items,ignore_index=True),'simulation_trajectory_summary':pd.DataFrame(trajectories),'simulation_condition_semantics':pd.DataFrame(semantics),'simulation_recovery_lineage':pd.DataFrame(recovery_rows),'source_files_sha256':pd.DataFrame(sources).drop_duplicates('path')}
    for name,frame in export.items():frame.to_csv(args.out_dir/(name+'.csv'),index=False,encoding='utf-8-sig')
    summary={'status':'complete','personas':5,'independent_outer_runs':200,'n_per_persona_group':5,'snapshot_scale_cells':2800,'long_scale_K':10,'short_scale_K':5,'api_calls':0,'source_hashes':len(export['source_files_sha256']),'output_rows':{k:len(v) for k,v in export.items()},'command':' '.join(sys.argv),'code_sha256':audit.sha256(Path(__file__)),'note':'No cross-persona pooling; 1101 uses authoritative recovered summaries, original errors retained in lineage. 0929 current hashes only, no same-format frozen per-group receipt.'}
    audit.write_json(args.out_dir/'extraction_verification.json',summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
