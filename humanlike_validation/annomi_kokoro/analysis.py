"""Zero-API structure audit and session/run-weighted process summaries."""
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import statistics as stats
import unicodedata

from humanlike_validation.patienthub_eval import save
from . import protocol
from .study import GROUPS, read, merge, kokoro, tasks_for, write_csv, digest


def mean(values):
    values = [v for v in values if v is not None]
    return stats.mean(values) if values else None


def norm(text):
    return ''.join(c.lower() for c in unicodedata.normalize('NFKC', text) if c.isalnum())


def chars(text):
    return sum(not c.isspace() for c in text)


def structure(output, simulated, annomi):
    rows = []; curves = []; prefixes = defaultdict(Counter); hashes = {}; n_kokoro = 0
    output = Path(output); folder = output / 'p0'; folder.mkdir()
    with (folder / 'raw_sessions.jsonl').open('w', encoding='utf-8') as rawfile, \
         (folder / 'merged_sessions.jsonl').open('w', encoding='utf-8') as mergedfile:
        def consume(s):
            nonlocal n_kokoro
            if s['group'] == 'KokoroChat': n_kokoro += 1
            hashes[s['source']['path']] = s['source']['sha256']
            base = {k: s[k] for k in ('id', 'group', 'run', 'reference', 'language', 'stage', 'ordinal', 'termination', 'source')}
            for representation, messages, stream in [('raw', s['messages'], rawfile), ('merged', merge(s['messages']), mergedfile)]:
                stream.write(json.dumps({**base, 'messages': messages}, ensure_ascii=False) + '\n')
                p = [m['content'] for m in messages if m['role'] == 'client']; d = [m['content'] for m in messages if m['role'] == 'therapist']
                lengths = [chars(t) for t in p]; doctor_lengths = [chars(t) for t in d]
                normalized = [norm(t) for t in p]; nonempty = [t for t in normalized if t]
                frequency = Counter(nonempty); avg = mean(lengths)
                prefix_freq = Counter(t[:12] for t in nonempty if len(t) >= 12)
                if representation == 'merged': prefixes[s['group']].update(t[:12] for t in nonempty if len(t) >= 12)
                row = {**{k: base[k] for k in ('id', 'group', 'run', 'reference', 'language', 'stage', 'ordinal')},
                       'representation': representation, 'patient_turns': len(p), 'doctor_turns': len(d),
                       'patient_chars': sum(lengths), 'doctor_chars': sum(doctor_lengths),
                       'patient_doctor_text_ratio': sum(lengths) / sum(doctor_lengths) if sum(doctor_lengths) else None,
                       'patient_mean_chars': avg, 'doctor_mean_chars': mean(doctor_lengths),
                       'patient_length_cv': stats.pstdev(lengths) / avg if lengths and avg else None,
                       'short_le5_fraction': mean([int(n <= 5) for n in lengths]),
                       'short_le10_fraction': mean([int(n <= 10) for n in lengths]),
                       'relative_short_le_quarter_mean_fraction': mean([int(n <= .25 * avg) for n in lengths]) if avg else None,
                       'exact_repeat_excess_fraction': (len(nonempty) - len(frequency)) / len(nonempty) if nonempty else None,
                       'adjacent_patient_repeat_fraction': mean([int(a == b and bool(a)) for a, b in zip(normalized, normalized[1:])]),
                       'repeated_12char_prefix_fraction': sum(n for n in prefix_freq.values() if n >= 2) / len(p) if p else None,
                       'starts_with': messages[0]['role'], 'ends_with': messages[-1]['role'],
                       'short_session_lt8_patient_turns': len(p) < 8,
                       'same_role_adjacent_edges': sum(a['role'] == b['role'] for a,b in zip(messages, messages[1:])),
                       'termination_reason': (s.get('termination') or {}).get('reason', 'unavailable'),
                       'termination_status': (s.get('termination') or {}).get('status', 'unavailable'),
                       'transition_action': (s.get('termination') or {}).get('transition_action'),
                       'treatment_completed': (s.get('termination') or {}).get('treatment_completed')}
                rows.append(row)
                for phase in ('early', 'middle', 'late'):
                    values = []
                    for i,n in enumerate(lengths):
                        position = i/(len(lengths)-1) if len(lengths)>1 else .5
                        label = 'early' if position < 1/3 else 'middle' if position < 2/3 else 'late'
                        if label == phase: values.append(n / avg)
                    curves.append({'id':s['id'], 'group':s['group'], 'run':s['run'], 'representation':representation,
                                   'phase':phase, 'n_patient_turns':len(values), 'relative_length':mean(values)})
        for s in simulated + annomi: consume(s)
        for s in kokoro(): consume(s)
    if n_kokoro != 6589: raise ValueError('KokoroChat source denominator changed')
    save(folder / 'reference_source_hashes.json', hashes)
    write_csv(folder / 'session_metrics.csv', rows); write_csv(folder / 'relative_length_by_session.csv', curves)
    metrics = ['patient_turns','doctor_turns','patient_doctor_text_ratio','patient_length_cv',
               'short_le5_fraction','short_le10_fraction','relative_short_le_quarter_mean_fraction',
               'exact_repeat_excess_fraction','adjacent_patient_repeat_fraction','repeated_12char_prefix_fraction']
    summary = []
    groups = ['AnnoMI_high','AnnoMI_low','KokoroChat'] + list(GROUPS)
    for g in groups:
        for representation in ('raw','merged'):
            rs = [r for r in rows if r['group']==g and r['representation']==representation]
            runs = sorted({r['run'] for r in rs})
            row = {'group':g,'representation':representation,'sessions':len(rs),'runs':len(runs) if g in GROUPS else None,
                   'patient_turns_total':sum(r['patient_turns'] for r in rs),
                   'doctor_turns_total':sum(r['doctor_turns'] for r in rs),
                   'short_sessions_lt8':sum(r['short_session_lt8_patient_turns'] for r in rs),
                   'termination_reasons':dict(Counter(r['termination_reason'] for r in rs))}
            for metric in metrics:
                row[metric+'_mean'] = mean([mean([r[metric] for r in rs if r['run']==run]) for run in runs])
                vals = [r[metric] for r in rs if r[metric] is not None]
                row[metric+'_median'] = stats.median(vals) if vals else None
                if metric in ('patient_turns','doctor_turns'):
                    row[metric+'_min'],row[metric+'_max'] = min(vals), max(vals)
            summary.append(row)
    curve_summary = []
    for g in groups:
        for representation in ('raw','merged'):
            for phase in ('early','middle','late'):
                rs = [r for r in curves if r['group']==g and r['representation']==representation and r['phase']==phase]
                curve_summary.append({'group':g,'representation':representation,'phase':phase,
                    'relative_length':mean([mean([r['relative_length'] for r in rs if r['run']==run]) for run in sorted({r['run'] for r in rs})]),
                    'sessions':sum(r['relative_length'] is not None for r in rs),
                    'patient_turns':sum(r['n_patient_turns'] for r in rs)})
    write_csv(folder / 'summary.csv', summary); save(folder / 'summary.json', summary)
    write_csv(folder / 'relative_length_summary.csv', curve_summary); save(folder / 'relative_length_summary.json',curve_summary)
    write_csv(folder / 'common_prefixes.csv', [{'group':g,'normalized_prefix':p,'count':n}
              for g,freq in prefixes.items() for p,n in freq.most_common(20)])
    expected = sorted({s['stage'] for s in simulated if s['group']=='G1'})
    coverage = []; stage_sets = []
    for g in GROUPS:
        for run in sorted({s['run'] for s in simulated if s['group']==g}):
            ss = sorted([s for s in simulated if s['group']==g and s['run']==run],key=lambda s:s['ordinal'])
            stages = [s['stage'] for s in ss]; stage_sets.append(set(stages))
            coverage.append({'group':g,'run':run,'sessions':len(ss),'unique_stages':len(set(stages)),
                'expected_stages':len(expected),'coverage':len(set(stages)&set(expected))/len(expected),
                'stage_sequence':stages,'missing_stages':sorted(set(expected)-set(stages)),
                'repeated_stages':{k:v for k,v in Counter(stages).items() if v>1},
                'termination_reasons':dict(Counter((s.get('termination') or {}).get('reason','unavailable') for s in ss)),
                'treatment_completion_available_sessions':sum('treatment_completed' in (s.get('termination') or {}) for s in ss),
                'treatment_completed_sessions':sum(bool((s.get('termination') or {}).get('treatment_completed')) for s in ss)
                    if any('treatment_completed' in (s.get('termination') or {}) for s in ss) else None})
    common = sorted(set.intersection(*stage_sets))
    save(folder / 'stage_coverage.json', {'expected_stages':expected,'common_stages':common,'runs':coverage})
    write_csv(folder / 'stage_coverage.csv',coverage)


def jsd(p, q):
    m = [(a+b)/2 for a,b in zip(p,q)]
    return sum(.5*x*math.log2(x/z) for dist in (p,q) for x,z in zip(dist,m) if x>0)


def aggregate(tasks, values, groups, behavior=None, phase=None, stages=None):
    """Equal sessions within each observed run/cell, then equal observed runs."""
    rows = []
    for group in groups:
        pool = [t for t in tasks if t['group']==group and (stages is None or t['stage'] in stages)]
        cells = defaultdict(list); valid_tasks=[]
        for t in pool:
            v = values.get(t['id'])
            if not v or v['client_status']!='target': continue
            if behavior is not None and (not t['has_therapist'] or v['therapist_status']!='target' or v['therapist_behavior']!=behavior): continue
            if phase is not None and t['phase']!=phase: continue
            cells[(t['run'],t['session_id'])].append(v['client_talk_type']);valid_tasks.append(t)
        run_dist = defaultdict(list)
        for (run, sid), labels in sorted(cells.items()):
            run_dist[run].append([labels.count(c)/len(labels) for c in protocol.CLIENT])
        run_means = {run:[mean([v[i] for v in ss]) for i in range(3)] for run,ss in run_dist.items()}
        dist = [mean([v[i] for v in run_means.values()]) for i in range(3)] if run_means else None
        rows.append({'group':group,'behavior':behavior,'phase':phase,
            'n_sessions':len(cells),'n_utterances':len(valid_tasks),'n_runs':len(run_means),
            'planned_sessions':len({t['session_id'] for t in pool}), 'planned_runs':len({t['run'] for t in pool}),
            'distribution':dict(zip(protocol.CLIENT,dist)) if dist else None,
            'run_distributions':{r:dict(zip(protocol.CLIENT,v)) for r,v in run_means.items()}})
    return rows


def reference_values(tasks):
    return {t['id']:{**t['gold'], 'client_status':'target',
            'therapist_status':'target' if t['has_therapist'] else 'NA','target_status':'NA'} for t in tasks}


def all_reference_tasks(sessions):
    result=tasks_for(sessions)
    by_session={s['id']:s for s in sessions}
    for t in result:
        messages=by_session[t['session_id']]['messages']; message=next(m for m in messages if m['message_id']==t['id'].split('_')[-1])
        index=messages.index(message); prev=messages[index-1] if t['has_therapist'] else None
        t['gold']={'client_talk_type':message['client_talk_type'], 'therapist_behavior':prev['therapist_behavior'] if prev else None}
    return result


def calibration_report(tasks, values, answers):
    report={}
    for label, classes, status in [('client_talk_type',protocol.CLIENT,'client_status'),('therapist_behavior',protocol.BEHAVIOR,'therapist_status')]:
        columns=list(classes)+['NA','ambiguous','parsing_error','pending']
        matrix={gold:{pred:0 for pred in columns} for gold in classes}
        for t in tasks:
            v=values.get(t['id'])
            pred = v[label] if v and v[status]=='target' else v[status] if v else 'parsing_error' if t['id'] in answers else 'pending'
            matrix[t['gold'][label]][pred]+=1
        per_class={}
        for c in classes:
            tp=matrix[c][c];support=sum(matrix[c].values());predicted=sum(matrix[g][c] for g in classes)
            precision=tp/predicted if predicted else 0;recall=tp/support if support else 0
            per_class[c]={'precision':precision,'recall':recall,'f1':2*tp/(support+predicted) if support+predicted else 0,'support':support}
        report[label]={'macro_f1':mean([v['f1'] for v in per_class.values()]),'per_class':per_class,
            'confusion':matrix,'columns':columns,'n':len(tasks),'abstention_counts':{p:sum(matrix[g][p] for g in classes) for p in columns if p not in classes},
            'denominator':'all 200; NA/ambiguous/errors/pending count as false negatives; no dropped abstentions'}
    report['by_quality']={g:calibration_report([t for t in tasks if t['group']==g],values,answers)
                          for g in []}  # quality tables emitted separately by analyze
    return report


def analyze(output):
    output=Path(output);tasks=read(output/'tasks.json'); answers={};values={}
    for t in tasks:
        p=output/'answers'/f"{t['id']}.json"
        if p.exists():
            a=read(p);answers[t['id']]=a
            if a['parse_status']=='ok': values[t['id']]=protocol.validate(a['labels'],t)
    cal=[t for t in tasks if t['scope']=='calibration'];sim=[t for t in tasks if t['scope']=='simulation']
    folder=output/'p1';folder.mkdir(exist_ok=True)
    calibration=calibration_report(cal,values,answers)
    calibration['by_quality']={g:calibration_report([t for t in cal if t['group']==g],values,answers) for g in ('AnnoMI_high','AnnoMI_low')}
    save(folder/'calibration.json',calibration)
    write_csv(folder/'calibration_per_class.csv',[{'label':label,'class':c,**v} for label in ('client_talk_type','therapist_behavior') for c,v in calibration[label]['per_class'].items()])
    write_csv(folder/'calibration_confusion.csv',[{'label':label,'gold':g,'predicted':p,'count':n} for label in ('client_talk_type','therapist_behavior') for g,row in calibration[label]['confusion'].items() for p,n in row.items()])
    refs=all_reference_tasks(read(output/'annomi_sessions.json')); rv=reference_values(refs)
    all_tasks=sim+refs;all_values={**values,**rv};groups=list(GROUPS)+['AnnoMI_high','AnnoMI_low']
    distributions=aggregate(all_tasks,all_values,groups)
    conditional=[r for b in protocol.BEHAVIOR for r in aggregate(all_tasks,all_values,groups,behavior=b)]
    phases=[r for p in ('early','middle','late') for r in aggregate(all_tasks,all_values,groups,phase=p)]
    save(folder/'distributions.json',distributions);write_csv(folder/'distributions.csv',distributions)
    save(folder/'conditional.json',conditional);write_csv(folder/'conditional.csv',conditional)
    save(folder/'within_session.json',phases);write_csv(folder/'within_session.csv',phases)
    distances=distance_tables(conditional)
    save(folder/'jsd_by_behavior.json',distances);write_csv(folder/'jsd_by_behavior.csv',distances)
    high=[t for t in refs if t['group']=='AnnoMI_high' and t['has_therapist']]
    high_cells=defaultdict(list)
    for t in high: high_cells[t['session_id']].append(t['gold']['therapist_behavior'])
    weights={b:mean([labels.count(b)/len(labels) for labels in high_cells.values()]) for b in protocol.BEHAVIOR}
    save(folder/'fixed_behavior_weights.json',{'source':'AnnoMI_high, transcript-equal preceding-therapist marginal over raw adjacent pairs', 'weights':weights})
    config=read(output/'config.json');weighted=[]
    for g in GROUPS:
        cells=[r for r in conditional if r['group']==g]
        enough=all(r['n_sessions']>=config['minimum_weighted_distance_cell_sessions'] and r['n_utterances']>=config['minimum_weighted_distance_cell_pairs'] and r['n_runs']==r['planned_runs'] for r in cells)
        for ref in ('AnnoMI_high','AnnoMI_low'):
            ds={r['behavior']:r['jsd_bits'] for r in distances if r['group']==g and r['reference']==ref}
            weighted.append({'group':g,'reference':ref,'distance':sum(weights[b]*ds[b] for b in protocol.BEHAVIOR) if enough and all(ds[b] is not None for b in protocol.BEHAVIOR) else None,
                'coverage_sufficient':enough, 'gate':'each of 4 cells >=3 sessions and >=10 pairs, all planned method runs observed; no missing-cell renormalization'})
    save(folder/'weighted_distances.json',weighted);write_csv(folder/'weighted_distances.csv',weighted)
    coverage=[]
    for g in GROUPS:
        ts=[t for t in sim if t['group']==g];vs=[(t,values.get(t['id'])) for t in ts]
        valid_client=[t for t,v in vs if v and v['client_status']=='target']
        valid_pair=[t for t,v in vs if v and t['has_therapist'] and v['client_status']=='target' and v['therapist_status']=='target']
        coverage.append({'group':g,'planned_sessions':len({t['session_id'] for t in ts}),'outer_runs':len({t['run'] for t in ts}),
            'utterances':len(ts),'available_pairs':sum(t['has_therapist'] for t in ts),'no_visible_therapist_context':sum(not t['has_therapist'] for t in ts),
            'effective_sessions':len({t['session_id'] for t in valid_client}),'effective_pair_sessions':len({t['session_id'] for t in valid_pair}),
            'valid_client_utterances':len(valid_client),'valid_pairs':len(valid_pair),
            'client_coverage':len(valid_client)/len(ts),'pair_coverage':len(valid_pair)/sum(t['has_therapist'] for t in ts),
            'client_NA':sum(bool(v and v['client_status']=='NA') for _,v in vs),
            'client_ambiguous':sum(bool(v and v['client_status']=='ambiguous') for _,v in vs),
            'therapist_NA':sum(bool(v and v['therapist_status']=='NA') for _,v in vs),
            'therapist_ambiguous':sum(bool(v and v['therapist_status']=='ambiguous') for _,v in vs),
            'target_NA':sum(bool(v and v['target_status']=='NA') for _,v in vs),
            'target_ambiguous':sum(bool(v and v['target_status']=='ambiguous') for _,v in vs),
            'parsing_error':sum(t['id'] in answers and t['id'] not in values for t in ts),
            'pending':sum(t['id'] not in answers for t in ts)})
    save(folder/'coverage.json',coverage);write_csv(folder/'coverage.csv',coverage)
    common=read(output/'p0/stage_coverage.json')['common_stages']
    common_cond=[r for b in protocol.BEHAVIOR for r in aggregate(sim,values,GROUPS,behavior=b,stages=common)]
    ref_cond=[r for r in conditional if r['group'].startswith('AnnoMI')]
    save(folder/'common_stage_sensitivity.json',{'stages':common,'conditional':common_cond,'jsd':distance_tables(common_cond+ref_cond)})
    label_rows=[]
    for t in tasks:
        v=values.get(t['id']);a=answers.get(t['id'],{})
        empty={k:None for k in ('therapist_behavior','client_talk_type','target','target_status',
                               'therapist_status','client_status','evidence','reason')}
        label_rows.append({k:t[k] for k in ('id','scope','session_id','group','run','stage','patient_ordinal','position','phase','has_therapist')} |
                          {'parse_status':a.get('parse_status','pending'),**(v or empty),'gold':t.get('gold'),
                           'attempt_source':a.get('attempt_source'),'unvalidated_proposal':proposal(output,t) if not v else None})
    save(folder/'labels.json',label_rows);write_csv(folder/'labels.csv',label_rows)
    error_report={'terminal_errors':dict(Counter(a.get('error','unknown') for a in answers.values() if a['parse_status']!='ok')),
                  'calibration_selection_bias':[]}
    for g in ('AnnoMI_high','AnnoMI_low'):
        for label in protocol.CLIENT:
            ts=[t for t in cal if t['group']==g and t['gold']['client_talk_type']==label]
            error_report['calibration_selection_bias'].append({'quality':g,'gold_client':label,'total':len(ts),
                'valid':sum(t['id'] in values for t in ts), 'terminal_error':sum(t['id'] in answers and t['id'] not in values for t in ts)})
    save(folder/'error_diagnostics.json',error_report)
    checks={'reference_client_utterances':len(refs),'reference_pairs':sum(t['has_therapist'] for t in refs),
            'reference_high_pairs':sum(t['has_therapist'] for t in refs if t['group']=='AnnoMI_high'),
            'reference_low_pairs':sum(t['has_therapist'] for t in refs if t['group']=='AnnoMI_low'),
            'reference_raw_counts':dict(Counter(t['gold']['client_talk_type'] for t in refs)),
            'simulation_utterances':len(sim),'answered':len(answers),'valid_json':len(values),'pending':len(tasks)-len(answers)}
    if (checks['reference_client_utterances'],checks['reference_pairs'],checks['reference_high_pairs'],checks['reference_low_pairs'])!=(4817,4785,4367,418):
        raise ValueError('reference denominator drift')
    save(folder/'checks.json',checks)
    export_spotcheck(output,sim,values,answers)
    return checks


def proposal(output,task):
    """Expose rejected raw proposals for manual audit, never aggregate them."""
    for path in sorted((output/'transport'/task['id']).glob('attempt_*.json'),reverse=True):
        raw=read(path).get('response')
        if not raw:continue
        try:
            value=json.loads(raw['choices'][0]['message']['content'])
            if isinstance(value,dict):return value
        except (ValueError,KeyError,IndexError):pass
    return None


def distance_tables(conditional):
    result=[]
    for r in conditional:
        if r['group'] not in GROUPS:continue
        for reference in ('AnnoMI_high','AnnoMI_low'):
            ref=next(v for v in conditional if v['group']==reference and v['behavior']==r['behavior'])
            p,q=r['distribution'],ref['distribution']
            result.append({'group':r['group'],'behavior':r['behavior'],'reference':reference,
                'jsd_bits':jsd(list(p.values()),list(q.values())) if p and q else None,
                'n_sessions':r['n_sessions'],'n_pairs':r['n_utterances'],'n_runs':r['n_runs'],
                'planned_runs':r['planned_runs'],'reference_sessions':ref['n_sessions'],'reference_pairs':ref['n_utterances']})
    return result


def export_spotcheck(output,tasks,values,answers):
    selected=[]
    for g in GROUPS:
        pool=sorted([t for t in tasks if t['group']==g and t['has_therapist']],key=lambda t:digest([20261017,'spotcheck',t['id']]))
        # Fixed selection from the input pool, before examining any predicted labels.
        for t in pool[:10]:
            v=values.get(t['id'],{})
            raw=proposal(output,t) if not v else None
            selected.append({'id':t['id'],'group':g,'run':t['run'],'stage':t['stage'],
                'therapist_text':t['payload']['recent_history'][-1]['content'],
                'client_text':t['payload']['current_client']['content'],
                'therapist_behavior':v.get('therapist_behavior'),'client_talk_type':v.get('client_talk_type'),
                'target':v.get('target'),'target_status':v.get('target_status'),'therapist_status':v.get('therapist_status'),
                'client_status':v.get('client_status'),'evidence':v.get('evidence'),
                'unvalidated_proposal':raw,
                'parse_status':answers.get(t['id'],{}).get('parse_status','pending'),
                'human_therapist_label':'','human_client_label':'','human_notes':''})
    write_csv(output/'spotcheck/samples.csv',selected)
    md=['# 固定事后人工抽查材料','', '每条件10条，输入SHA顺序固定抽取；未进行人工标注，不阻塞全量实验。人工列留空。','']
    for r in selected:
        md += [f"## {r['group']} · {r['id']} · {r['stage']}",'','**医生原话**','',r['therapist_text'],'','**患者原话**','',r['client_text'],'',
               f"自动标签：therapist={r['therapist_behavior']}；client={r['client_talk_type']}；target={r['target']}；parse={r['parse_status']}",'',
               'Evidence: '+json.dumps(r['evidence'],ensure_ascii=False),'','人工核验：________','']
        if r['unvalidated_proposal']:
            md += ['被拒绝的原始自动提案（未进入统计，供核验错误原因）：','',
                   '```json',json.dumps(r['unvalidated_proposal'],ensure_ascii=False,indent=2),'```','']
    path=output/'spotcheck/samples.md';path.parent.mkdir(exist_ok=True);path.write_text('\n'.join(md),encoding='utf-8')
