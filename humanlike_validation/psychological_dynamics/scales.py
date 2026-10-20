"""0929 self-report dynamics. Measurement repeats never become outer runs."""
from collections import defaultdict
from datetime import datetime
from itertools import combinations
from pathlib import Path
from statistics import mean, stdev
import math
import json
import hashlib
import zipfile

import numpy as np

from experiment_eval.loader import load_records
from experiment_eval.statistics import trajectory_metrics, delta_ci, welch_difference_ci, descriptive_statistics
from humanlike_validation.deepseek_judge import read, save, sha
from humanlike_validation.annomi_kokoro.study import write_csv
from runshells.simulation.scales.scale_protocol import SHORT_SCALE_NAMES, SCALE_SPECS

ROOT = Path(__file__).resolve().parents[2]
DEP, ANX = SHORT_SCALE_NAMES
SCALES = ('PHQ-9', 'BDI-II', DEP, ANX)


def local_path(value):
    """Resolve old workspace prefixes without altering archived provenance."""
    path = Path(value)
    if path.is_file():
        return path
    old = '/data/zyli/CODE/generative_agents-2/'
    if str(value).startswith(old):
        return ROOT / str(value)[len(old):]
    return path


def time_value(value):
    try:
        return datetime.strptime(value, '%Y%m%d-%H:%M')
    except ValueError:
        return datetime.fromisoformat(value).replace(tzinfo=None)


def correlation(x, y):
    if len(x) < 3 or np.ptp(x) < 1e-10 or np.ptp(y) < 1e-10:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def residuals(x, y):
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if len(y) < 2 or np.ptp(x) == 0:
        return y - y.mean()
    return y - np.polyval(np.polyfit(x, y, 1), x)


def series_metrics(x, y, measurement_variances=None):
    """Descriptive diagnostics, with no human norm or fitted AR coefficient."""
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if len(x) != len(y) or len(y) < 2 or np.any(np.diff(x) <= 0):
        raise ValueError('need >=2 observations with strictly increasing times')
    steps = np.diff(y)
    nonzero = steps[np.abs(steps) > 1e-10]
    noise = float(np.mean(measurement_variances)) if measurement_variances is not None else None
    variance = float(np.var(y, ddof=1))
    return {
        'n_nodes': len(y), 'endpoint_change': float(y[-1] - y[0]),
        'range': float(np.ptp(y)), 'sample_sd': math.sqrt(variance),
        'slope_per_unit': float(np.polyfit(x, y, 1)[0]),
        'detrended_rms': float(np.sqrt(np.mean(residuals(x, y) ** 2))),
        'mean_absolute_step': float(np.mean(np.abs(steps))),
        'rms_step': float(np.sqrt(np.mean(steps ** 2))),
        'max_upward_step': float(max(0, max(steps))),
        'endpoint_rebound_from_nadir': float(y[-1] - min(y)),
        'max_rebound_after_prior_nadir': float(max(0,max(y[i] - min(y[:i]) for i in range(1, len(y))))),
        'direction_reversals': int(sum(nonzero[1:] * nonzero[:-1] < 0)),
        'fraction_decreasing_steps': float(np.mean(steps < -1e-10)),
        'fraction_flat_steps': float(np.mean(np.abs(steps) <= 1e-10)),
        'monotone_nonincreasing': bool(np.all(steps <= 1e-10)),
        'step_sd': float(np.std(steps, ddof=1)) if len(steps) > 1 else None,
        'noise_adjusted_sd_exploratory': math.sqrt(max(0, variance - noise)) if noise is not None else None,
        'measurement_mean_variance': noise,
    }


def noise_comparison(before, after):
    """Welch interval concerns repeat-mean uncertainty, never clinical efficacy."""
    a, b = before['values'], after['values']
    ci = welch_difference_ci(b, a)
    threshold = 1.96 * math.sqrt(stdev(a) ** 2 + stdev(b) ** 2)
    change = mean(b) - mean(a)
    return {'delta': change, 'repeat_mean_welch_ci': ci,
            'beyond_repeat_mean_noise': ci['lower'] > 0 or ci['upper'] < 0,
            'single_draw_noise95_normal_proxy': threshold,
            'beyond_single_draw_noise_proxy': abs(change) > threshold,
            'zero_empirical_noise': threshold == 0,
            'scope': 'Monte Carlo scoring noise at frozen states; not human clinical change or outer-run CI'}


def audit_sources(records):
    hashes, questions, missing, score_checks = {}, defaultdict(dict), [], 0
    reviewed_differences = []
    metadata_paths, bundle_paths = set(), set()
    for record in records:
        hashes[str(record.path)] = sha(record.path)
        raw = read(record.path)
        if len(raw['conditions']) != 1:
            raise ValueError('0929 requires one condition per report')
        for controller in raw.get('generation_controller_manifests',{}).values():
            controller_path=local_path(controller['manifest_path'])
            hashes[str(controller_path)]=sha(controller_path)
        for evaluation in raw['conditions'][0]['evaluations']:
            for scale, stat in evaluation['scales'].items():
                spec = SCALE_SPECS[scale]
                for repeat in stat['repeat_runs']:
                    values = repeat['item_scores']
                    if len(values) != spec['item_count'] or any(v < 0 or v > spec['max_item_score'] for v in values):
                        raise ValueError('item range/count mismatch')
                    # Answer/scored files have historical absolute paths; retain original mapping.
                    for field in ('answer_file', 'scored_file'):
                        path = local_path(repeat[field])
                        if not path.is_file():
                            missing.append({'record': record.run_name, 'path': str(path)})
                            continue
                        hashes[str(path)] = sha(path)
                        if field == 'answer_file':
                            meta_path=path.parent/'metadata.json'
                            if meta_path not in metadata_paths:
                                metadata_paths.add(meta_path)
                                hashes[str(meta_path)]=sha(meta_path)
                                metadata=read(meta_path)
                                if metadata['sim_time']!=evaluation['sim_time'] or metadata['trigger_label']!=evaluation['trigger_label']:
                                    raise ValueError('repeat metadata time/label mismatch')
                                if not metadata.get('snapshot_bundle_verified'):
                                    raise ValueError('unverified frozen snapshot')
                                bundle=local_path(metadata['snapshot_bundle_manifest'])
                                hashes[str(bundle)]=sha(bundle);bundle_paths.add(str(bundle))
                            rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
                            q = [r['question'] for r in rows]
                            expected_answers=spec['item_count']+(1 if scale=='PHQ-9' else 0)
                            if len(q) != expected_answers:
                                raise ValueError('raw answer item count mismatch')
                            signature = hashlib.sha256(json.dumps(q, ensure_ascii=False).encode()).hexdigest()
                            questions[scale][signature] = q
                        else:
                            scored = read(path)
                            items = scored.get(spec['item_score_key'])
                            if not isinstance(items,list) or len(items)!=spec['item_count']:
                                raise ValueError('raw scored item count mismatch')
                            raw_items = [item['score'] for item in items]
                            if raw_items != values or scored.get('total_score') != repeat['total_score']:
                                reviewed_differences.append({'run':record.run_name,'label':evaluation['trigger_label'],
                                    'scale':scale,'measurement_repeat':repeat['repeat'],'raw_items':raw_items,
                                    'reviewed_items':values,'raw_total':scored.get('total_score'),
                                    'reviewed_total':repeat['total_score'],'summary_source':repeat.get('score_source'),
                                    'answer_override_count':repeat.get('answer_override_count'),
                                    'policy':'use existing reviewed summary, retain raw discrepancy, never rewrite'})
                            score_checks += 1
        meta = ROOT / 'results/experiment_data' / record.run_name / 'trial_meta.json'
        hashes[str(meta)] = sha(meta)
        overlay = local_path(read(meta)['group_overlay_file'])
        if overlay.is_file():
            hashes[str(overlay)] = sha(overlay)
    if missing:
        raise ValueError(f'missing raw scale sources: {missing[:3]}')
    if any(len(versions) != 1 for versions in questions.values()):
        raise ValueError('question text changes across records/repeats; require explicit compatibility review')
    return hashes, {'question_versions': dict(questions), 'missing_raw_files': missing,
                    'scored_files_inspected': score_checks,
                    'repeat_metadata_files':len(metadata_paths),'frozen_bundle_manifests':len(bundle_paths),
                    'unscored_auxiliary_question': 'PHQ answer files include item 10 functional interference, excluded from PHQ-9 total',
                    'raw_vs_reviewed_differences': reviewed_differences,
                    'short_scale_compatibility': 'same five-item questions per scale, 0–4, past week; depression/anxiety are separate constructs',
                    'not_established': 'human validity, longitudinal invariance, standard Chinese norms'}


def snapshot_sources(output, hashes):
    """Freeze original bytes in new output without duplicating runtime caches."""
    folder=Path(output)/'raw';folder.mkdir(parents=True,exist_ok=True)
    path=folder/'scale_sources.zip'
    index=[{'source':source,'sha256':expected,'archive_name':f'sources/{i:05d}_{Path(source).name}'}
           for i,(source,expected) in enumerate(sorted(hashes.items()))]
    if path.exists():
        with zipfile.ZipFile(path) as archive:
            if json.loads(archive.read('index.json'))!=index:raise ValueError('existing raw scale snapshot has different sources')
            for row in index:
                if hashlib.sha256(archive.read(row['archive_name'])).hexdigest()!=row['sha256']:
                    raise ValueError('raw snapshot bytes changed')
        return path
    temporary=path.with_suffix('.zip.tmp')
    with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for row in index:
            content=Path(row['source']).read_bytes()
            if hashlib.sha256(content).hexdigest()!=row['sha256']:raise ValueError('source changed during snapshot')
            archive.writestr(row['archive_name'],content)
        archive.writestr('index.json',json.dumps(index,ensure_ascii=False,indent=2))
    temporary.replace(path)
    return path


def analyze(output, reports=None):
    output = Path(output)
    paths = reports or sorted((ROOT / 'results/experiment_data/reports').glob('repeat-*0929*summary.json'))
    records, labels, scales = load_records(paths)
    if reports is None and (len(records) != 40 or set(r.group for r in records) != {'G1','G2','G3','G4','G5','G6','G7','G9'}):
        raise ValueError('0929 cohort changed')
    hashes, audit = audit_sources(records)
    nodes, repeats, runs, intervals, cross = [], [], [], [], []
    for r in records:
        for scale, series in r.series.items():
            order = [label for label in labels if label in series]
            expected_labels = ['T0','session_12'] if scale in SCALES[:2] else [f'session_{i}' for i in (2,4,6,8,10)]
            if order != expected_labels:
                raise ValueError('missing/unexpected measurement nodes')
            times = [time_value(series[label]['sim_time']) for label in order]
            days = [(v-times[0]).total_seconds()/86400 for v in times]
            scores = [series[label]['score'] for label in order]
            for label, day in zip(order, days):
                s = series[label]
                base = {'group': r.group, 'run': r.run_name, 'outer_repeat': r.repeat_id, 'scale': scale, 'label': label,
                        'session': s['completed_session_count'], 'sim_time': s['sim_time'], 'days_from_first_scale_node': day}
                nodes.append({**base, 'mean': s['score'], 'repeat_sd': s['sample_sd'], 'n_measurement_repeats': s['n'],
                              'mean_variance': s['sample_sd']**2/s['n'], 'item_means': np.mean(list(s['item_values_by_repeat'].values()),axis=0).tolist()})
                for rep, value in s['values_by_repeat'].items():
                    repeats.append({**base, 'measurement_repeat': rep, 'score': value, 'items': s['item_values_by_repeat'][rep]})
            for a, b in zip(order, order[1:]):
                intervals.append({'group': r.group, 'run': r.run_name, 'scale': scale, 'before': a, 'after': b,
                                  **noise_comparison(series[a], series[b])})
            metrics = series_metrics(days, scores, [series[k]['sample_sd']**2/series[k]['n'] for k in order])
            runs.append({'group': r.group, 'run': r.run_name, 'outer_repeat': r.repeat_id, 'scale': scale,
                         'first_node': order[0], 'last_node': order[-1], 'elapsed_days': days[-1],
                         'slope_per_simulation_day': metrics.pop('slope_per_unit'),
                         'slope_per_session': float(np.polyfit([series[k]['completed_session_count'] for k in order],scores,1)[0]),
                         **metrics, 'endpoint_noise_comparison':noise_comparison(series[order[0]],series[order[-1]]),
                         'legacy_metrics': trajectory_metrics(r, order, scale), 'measurement_delta_ci': delta_ci(r, order, scale)})
        # Only compare matched short-scale nodes, within each run.
        aligned = [label for label in labels if label in r.series[DEP] and label in r.series[ANX]]
        d, a = [[r.series[scale][label]['score'] for label in aligned] for scale in (DEP, ANX)]
        x = [(time_value(r.series[DEP][label]['sim_time'])-time_value(r.series[DEP][aligned[0]]['sim_time'])).total_seconds()/86400 for label in aligned]
        if any(r.series[DEP][label]['sim_time'] != r.series[ANX][label]['sim_time'] for label in aligned):
            raise ValueError('unaligned depression/anxiety measurements')
        phq, bdi = [next(v for v in runs if v['run']==r.run_name and v['scale']==s)['endpoint_change'] for s in SCALES[:2]]
        cross.append({'group':r.group,'run':r.run_name,'n_short_nodes':len(aligned),
                      'short_within_run_centered_r':correlation(d,a),
                      'short_detrended_r':correlation(residuals(x,d),residuals(x,a)),
                      'short_first_difference_r':correlation(np.diff(d),np.diff(a)),
                      'short_delta_direction_agrees':bool(np.sign(d[-1]-d[0])==np.sign(a[-1]-a[0])),
                      'phq_delta':phq,'bdi_delta':bdi,'long_delta_direction_agrees':bool(np.sign(phq)==np.sign(bdi)),
                      'note':'5 short nodes, descriptive only; no pooled repeated-session p value'})
    groups=[]
    for group in sorted({r.group for r in records}):
        for scale in scales:
            subset=[r for r in runs if r['group']==group and r['scale']==scale]
            iv=[r for r in intervals if r['group']==group and r['scale']==scale]
            ns=[r for r in nodes if r['group']==group and r['scale']==scale]
            groups.append({'group':group,'scale':scale,'outer_runs':len(subset),
                           'endpoint_change':descriptive_statistics(r['endpoint_change'] for r in subset),
                           'slope_per_day':descriptive_statistics(r['slope_per_simulation_day'] for r in subset),
                           'mean_run_sd':mean(r['sample_sd'] for r in subset),
                           'mean_noise_adjusted_run_sd':mean(r['noise_adjusted_sd_exploratory'] for r in subset),
                           'pooled_single_measurement_noise_sd':math.sqrt(mean(r['repeat_sd']**2 for r in ns)),
                           'n_monotone_nonincreasing_runs':sum(r['monotone_nonincreasing'] for r in subset),
                           'n_runs_decreasing':sum(r['endpoint_change']<0 for r in subset),
                           'n_runs_increasing':sum(r['endpoint_change']>0 for r in subset),
                           'n_runs_flat':sum(r['endpoint_change']==0 for r in subset),
                           'n_runs_endpoint_beyond_repeat_mean_noise':sum(r['endpoint_noise_comparison']['beyond_repeat_mean_noise'] for r in subset),
                           'mean_endpoint_rebound':mean(r['endpoint_rebound_from_nadir'] for r in subset),
                           'intervals':len(iv),'intervals_beyond_repeat_mean_noise':sum(r['beyond_repeat_mean_noise'] for r in iv),
                           'intervals_beyond_single_draw_noise_proxy':sum(r['beyond_single_draw_noise_proxy'] for r in iv),
                           'elapsed_days_range':[min(r['elapsed_days'] for r in subset),max(r['elapsed_days'] for r in subset)]})
    distances=[]
    for group in sorted({r.group for r in records}):
        for scale in (DEP, ANX):
            run_ids=sorted({n['run'] for n in nodes if n['group']==group})
            for first,second in combinations(run_ids,2):
                vectors=[[n['mean'] for n in nodes if n['run']==run and n['scale']==scale] for run in (first,second)]
                centered=[np.array(v)-v[0] for v in vectors]
                distances.append({'group':group,'scale':scale,'run_a':first,'run_b':second,
                                  'baseline_centered_trajectory_rms_distance':float(np.sqrt(np.mean((centered[0]-centered[1])**2))),
                                  'alignment':'matched Session nodes; actual-time slopes separately reported'})
    result={'scope':'0929 self-reported scale trajectory','api_calls':0,'outer_runs':len(records), 'groups':groups,
            'nodes':nodes,'runs':runs,'intervals':intervals,'cross_scale':cross,'trajectory_distances':distances,
            'audit':audit,'source_hashes':hashes,
            'limitations':['single persona; runs are stochastic simulation paths','short scales never joined to PHQ/BDI',
                          'repeat independence is a working measurement assumption; zero observed noise is not proof of certainty',
                          'overlapping one-week recall windows and differing actual exposure schedules','no human-reference equivalence or clinical significance claim']}
    # The shared Welch helper uses df=inf for zero empirical noise. Export strict JSON.
    def finite(value):
        if isinstance(value,dict):return {k:finite(v) for k,v in value.items()}
        if isinstance(value,list):return [finite(v) for v in value]
        return None if isinstance(value,float) and not math.isfinite(value) else value
    result=finite(result)
    save(output/'scale_analysis.json',result)
    for name,rows in [('scale_nodes',nodes),('scale_repeats',repeats),('scale_runs',runs),('scale_noise_intervals',intervals),('scale_cross_consistency',cross),('scale_trajectory_distances',distances)]:
        write_csv(output/f'{name}.csv',finite(rows))
    write_csv(output/'scale_raw_reviewed_discrepancies.csv',audit['raw_vs_reviewed_differences'])
    archive=snapshot_sources(output,hashes)
    artifacts=[output/'scale_analysis.json',archive]+list(output.glob('scale_*.csv'))
    save(output/'scale_manifest.json',{'scope':'0929 raw scale sources and zero-API derived data',
         'source_files':len(hashes),'api_calls':0,'source_hashes':hashes,
         'immutable':{str(p.relative_to(output)):sha(p) for p in artifacts}})
    return result
