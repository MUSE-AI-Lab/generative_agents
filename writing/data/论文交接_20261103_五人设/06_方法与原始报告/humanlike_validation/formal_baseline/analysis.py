"""Read and revalidate real receipts; aggregate sessions inside independent runs."""
from collections import Counter,defaultdict
from pathlib import Path
from statistics import mean

from .prepare import *
from .run import verify_sources
from humanlike_validation.auxiliary_v3 import runner as ar
from humanlike_validation.auxiliary_v3.analysis import js_distance,turn_distribution,full_distribution
from humanlike_validation.emotional_dynamics import session_metrics,run_metrics,LABELS as VALENCE_LABELS,SCALARS,PHASES
from humanlike_validation.patienthub_analysis import _mean_ci
from humanlike_validation.baseline_inputs.report import collect_runtime
from humanlike_validation.baseline_inputs.study import load_study
from humanlike_validation.baseline_inputs.patienthub import to_patienthub_samples


def stats(values):
    import numpy as np
    out=_mean_ci(values,np.random.default_rng(20261019),20000)
    out['min']=min((v for v in values if v is not None),default=None)
    out['max']=max((v for v in values if v is not None),default=None)
    return out


def patienthub(output):
    all_samples=[];all_results={};attempts=[];provenance=[];fingerprints=[]
    manifest=read(output/'manifest.json');config=manifest.get('study_config')
    if config:
        from .study import configured_inputs
        _,samples,_,_=configured_inputs(config);original={s['id']:s for s in samples}
        cohorts=[(output/'patienthub',output/'private/patienthub','study')]
    else:
        original={s['id']:s for s in to_patienthub_samples(load_study(Path(manifest['experiment']),include_real_quality_issues=True))}
        anchor=read(ROOT/'docs/02_实验分析与评估/类人验证/patienthub/deepseek_0929_r02_20261016/report_manifest.json')
        if sha(OLD_HUB/'results.json')!=anchor['results_sha256']:raise ValueError('published historical PatientHub results changed')
        cohorts=[(OLD_HUB,ph.PRIVATE,'0929'),(output/'patienthub',output/'private/patienthub','formal5')]
    for folder,private,cohort in cohorts:
        ph.verify(folder)
        ids=read(private/'identity_map.json');source_map=read(private/'source_map.json');samples=read(folder/'inputs.json');results=read(folder/'results.json')
        rubric=read(folder/'rubric.json');meta=read(folder/'judge_metadata.json');fingerprints.append(meta['fingerprint'])
        for s in samples:
            ident=ids[s['outer_run']]
            if cohort=='0929' and ident['group'] not in ['G1','G4','G7']:continue
            if cohort in ['formal5','study']:
                source=original[source_map[s['id']]['original_id']]
                speech=[{k:m[k] for k in ['message_id','role','content']} for m in source['messages']]
                if speech!=s['messages'] or source['profile']!=s['profile']:raise ValueError('blind PatientHub input differs from accepted source/profile')
            checked_by_path={}
            for cat in hub.CATEGORIES:
                paths=sorted((folder/'sessions'/s['id']/cat).glob('attempt_*.json'))
                if not 1<=len(paths)<=2:raise ValueError('PatientHub attempt bound violated')
                for p in paths:
                    event=read(p);payload=__import__('json').loads(event['request']['messages'][1]['content'])
                    if payload['messages']!=s['messages'] or payload['profile']!=s['profile']:raise ValueError('full speech/profile changed in request')
                    raw=event.get('response')
                    if raw is not None:
                        if (not event.get('no_think_verified') or ph.response_identity(raw)!=meta['identity']
                            or event['judge_fingerprint']!=meta['fingerprint']):raise ValueError('PatientHub Judge provenance differs')
                        aspects=[a['id'] for a in rubric['aspects'] if a['category']==cat]
                        checked=hub.validate_response(raw,s,aspects)
                        if checked!=event['validated']:raise ValueError('PatientHub raw verdict no longer validates')
                        checked_by_path[str(p.relative_to(folder))]=checked
                    u=event.get('usage') or {}
                    attempts.append({'cohort':cohort,'group':ident['group'],'session':s['id'],'category':cat,
                        'attempt':event['attempt'],'cost_cny':event.get('cost_cny'),
                        'no_think_verified':event.get('no_think_verified',False),**{k:u.get(k) for k in ['prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens']}})
            for aid,item in results[s['id']].items():
                source=item.get('result_source');checked=checked_by_path.get(source)
                if item['status'] in ['ok','na'] and checked is None:raise ValueError('PatientHub adopted result has no real receipt')
                if checked and {k:v for k,v in item.items() if k!='result_source'}!=checked[aid]:raise ValueError('adopted PatientHub aspect changed')
                provenance.append({'cohort':cohort,'group':ident['group'],'run':ident['run'],'session':s['id'],
                    'aspect':aid,'status':item['status'],'score':item['score'],'result_source':str(folder/source) if source else None,
                    'reasoning':item.get('reasoning'),'evidence':item.get('evidence',[])})
            sid=cohort+'_'+s['id'];decoded={**s,'id':sid,'group':ident['group'],'outer_run':ident['run']}
            all_samples.append(decoded);all_results[sid]=results[s['id']]
    if len(set(fingerprints))!=1:raise ValueError('PatientHub historical/current Judge differs')
    expected=manifest['patienthub']['sessions'] if config else 480
    if len(all_samples)!=expected:raise ValueError('PatientHub comparison session count differs from manifest')
    if config:
        from humanlike_validation.baseline_inputs.patienthub import summarize_declared_profiles
        summary=summarize_declared_profiles(all_samples,all_results)
    else:summary=hub.summarize(all_samples,all_results)
    groups=[];phases=[];dists=[]
    for g in config['groups'] if config else GROUPS:
        for aid in hub.ASPECT_IDS:
            runs=[r for r in summary['outer_run_aspects'] if r['group']==g and r['aspect']==aid]
            sessions=[r for r in summary['session_aspects'] if r['group']==g and r['aspect']==aid]
            groups.append({'group':g,'aspect':aid,**stats([r['score_mean'] for r in runs]),'sessions':len(sessions),
                **dict(Counter(r['status'] for r in sessions)),
                'score5_fraction':mean([r['score']==5 for r in sessions if r['status']=='ok']) if any(r['status']=='ok' for r in sessions) else None,
                'mean_factual_coverage':mean([r['factual_coverage'] for r in runs if r['factual_coverage'] is not None])
                    if aid=='factual_consistency' and any(r['factual_coverage'] is not None for r in runs) else None})
            for p in ['early','middle','late']:
                rows=[r for r in summary['outer_run_phase_aspects'] if r['group']==g and r['aspect']==aid and r['phase']==p]
                phases.append({'group':g,'aspect':aid,'phase':p,**stats([r['score_mean'] for r in rows])})
            for score in range(1,6):
                fractions=[]
                for r in runs:
                    values=[s['score'] for s in sessions if s['outer_run']==r['outer_run'] and s['status']=='ok']
                    if values:fractions.append(sum(v==score for v in values)/len(values))
                dists.append({'group':g,'aspect':aid,'score':score,'equal_run_fraction':mean(fractions) if fractions else None})
    return {'summary':summary,'groups':groups,'phases':phases,'score_distributions':dists,'attempts':attempts,
            'evidence':provenance,'judge_fingerprint':fingerprints[0]}


def annotations(output):
    coverage=[];labels={'ptc':{},'valence':{}};provenance=[];errors=[];attempts=[];fingerprints=[];hashes={}
    config=read(output/'manifest.json').get('study_config')
    old_aux=Path(config['reference_bundle']) if config else OLD_AUX
    for folder,cohort in [(old_aux,'reference' if config else '0929_reference'),(output/'ptc_valence','study' if config else 'formal5')]:
        aux.verify(folder);meta=read(folder/'judge_metadata.json');fingerprints.append(meta['fingerprint']);cfg=read(folder/'config.json')
        cc=read(folder/'private/coverage.json')
        if cohort=='0929_reference':cc=[c for c in cc if c['reference'] or c.get('group') in ['G1','G4','G7']]
        if cohort=='reference':cc=[c for c in cc if c['reference']]
        coverage.extend(cc);byid={c['id']:c for c in cc};sessions={s['id']:s for s in read(folder/'sessions.json')}
        for c in cc:
            mm=sessions[c['id']]['messages'];n=sum(m['role']=='patient' for m in mm)
            if n!=c['patient_turns'] or (n>=8)!=c['ptc_eligible']:raise ValueError('label source/admission mismatch')
            if cohort in ['formal5','study']:
                from .study import source_messages
                expected=[{k:m[k] for k in ['role','content']} for m in aux.merged(source_messages(c))]
                if expected!=mm or sha(Path(c['source_path']))!=c['source_sha256']:raise ValueError('blind label input differs from accepted source')
        tasks={t['id']:t for t in aux.iter_tasks(folder) if t['kind'] in labels}
        for tid,info in read(folder/'private/task_map.json').items():
            kind=info['kind'];sid=info['session']
            if kind not in labels or sid not in byid:continue
            c=byid[sid];key=(sid,info['patient_turn'])
            if not c['ptc_eligible'] or not c['selected_for_annotation']:raise ValueError('task outside original admission')
            task=tasks[tid];mm=sessions[sid]['messages'];ix=info['message_index']
            if task['prompt']!=protocol.prompt(kind,mm,ix,[]) or task['current']!=mm[ix]['content']:
                raise ValueError('PTC/Valence prompt/history/current changed')
            answer_path=folder/'answers'/f'{tid}.json'
            if not answer_path.exists():raise ValueError('unfinished annotation')
            answer=read(answer_path)
            paths=sorted((folder/'transport'/tid).glob('attempt_*.json'))
            if not 1<=len(paths)<=2:raise ValueError('label attempt bound violated')
            hashes[str(answer_path)]=sha(answer_path)
            for p in paths:
                e=read(p);u=e.get('usage') or {}
                if e['request']!=ar.request(task,cfg):raise ValueError('Judge request differs from frozen protocol')
                if e.get('response') is not None:
                    ident=ar.identity(e['response'],cfg)
                    if not e.get('no_think_verified') or digest(ident)!=meta['fingerprint'] or e['judge_fingerprint']!=meta['fingerprint']:
                        raise ValueError('label Judge provenance differs')
                attempts.append({'cohort':cohort,'kind':kind,'task_id':tid,'attempt':e['attempt'],
                    'cost_cny':e.get('cost_cny'),'no_think_verified':e.get('no_think_verified',False),
                    **{k:u.get(k) for k in ['prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens']}})
            if answer['status']=='ok':
                event_path=folder/'transport'/tid/f'attempt_{answer["attempt"]}.json';e=read(event_path)
                if e['response']['choices'][0]['finish_reason']!='stop':raise ValueError('accepted truncated label')
                value=protocol.strict_json(e['response']['choices'][0]['message']['content']);protocol.validate(value,kind,task['current'],[])
                if value!=answer['response'] or value!=e['validated']:raise ValueError('raw/validated/adopted label mismatch')
                if key in labels[kind]:raise ValueError('duplicate label identity')
                labels[kind][key]=value['label'];hashes[str(event_path)]=sha(event_path)
                provenance.append({'cohort':cohort,'kind':kind,'session':sid,'patient_turn':key[1],'group':c.get('group',c.get('source','reference')),
                    'run':c['run'],'task_id':tid,'label':value['label'],'answer_path':str(answer_path),'response_path':str(event_path)})
            else:errors.append({'cohort':cohort,'kind':kind,'session':sid,'patient_turn':key[1],'task_id':tid,'status':'NA_final_error'})
    if len(set(fingerprints))!=1:raise ValueError('PTC/Valence historical/reference/current Judge differs')
    old_hashes=read(ROOT/'docs/02_实验分析与评估/类人验证/emotional_dynamics_20261017/ANALYSIS_AUDIT.json')['source_hashes']
    if config:old_hashes={str((ROOT/Path(p)).resolve()):value for p,value in old_hashes.items()}
    for path,value in hashes.items():
        p=Path(path)
        if p.is_relative_to(old_aux) and old_hashes.get(str(p.resolve()) if config else str(p.relative_to(ROOT)))!=value:
            raise ValueError('reused label/raw response differs from published historical audit')
    return coverage,labels,provenance,errors,attempts,hashes,fingerprints[0]


def analyze_labels(coverage,labels,groups=GROUPS):
    selected=[c for c in coverage if c['ptc_eligible'] and c['selected_for_annotation']]
    runs=defaultdict(list)
    for c in selected:
        if not c['reference']:runs[c['run']].append(c)
    refs={'Eeyore':[c for c in selected if c['reference']],
          'HOPE':[c for c in selected if c['reference'] and c['source']=='HOPE']}
    alignment=[];trajectory=[];session_rows=[];run_rows=[];matrices=[]
    populations=[(cc[0]['group'],rid,cc) for rid,cc in sorted(runs.items())]+[(name,'reference',cc) for name,cc in refs.items()]
    for group,rid,cc in populations:
        for kind,vocab in protocol.LABELS.items():
            full=full_distribution(cc,labels[kind],vocab)
            for t in range(1,17):
                point=turn_distribution(cc,labels[kind],t,vocab)
                trajectory.append({'group':group,'run':rid,'kind':kind,'patient_turn':t,**point})
            if group in refs:continue
            for reference,rr in refs.items():
                distances=[];valid_extension=0
                for t in range(1,17):
                    a=turn_distribution(cc,labels[kind],t,vocab);h=turn_distribution(rr,labels[kind],t,vocab)
                    dist=js_distance(a['distribution'],h['distribution']);distances.append(dist)
                    if t>8 and dist is not None:valid_extension+=1
                human=full_distribution(rr,labels[kind],vocab)
                alignment.append({'group':group,'run':rid,'kind':kind,'reference':reference,
                    'turn1_8_js':mean(distances[:8]) if all(d is not None for d in distances[:8]) else None,
                    'turn9_16_js_observed':mean([d for d in distances[8:] if d is not None]) if valid_extension else None,
                    'extension_valid_positions':valid_extension,'full_js':js_distance(full['distribution'],human['distribution']),
                    'full_agent_distribution':full['distribution'],'full_human_distribution':human['distribution'],
                    'eligible_sessions':len(cc),'full_valid_sessions':full['valid_sessions']})
        metrics=[]
        for c in cc:
            seq=[labels['valence'].get((c['id'],t)) for t in range(1,c['patient_turns']+1)]
            if any(v not in VALENCE_LABELS for v in seq):continue
            row={'group':group,'run':rid,'session':c['id'],**session_metrics(seq)};session_rows.append(row);metrics.append(row)
            for window,n in [('first8',8),('full',len(seq))]:
                edges=Counter(zip(seq[:n-1],seq[1:n]))
                for origin in VALENCE_LABELS:
                    den=sum(edges[origin,d] for d in VALENCE_LABELS)
                    for dest in VALENCE_LABELS:matrices.append({'group':group,'run':rid,'session':c['id'],'window':window,
                        'origin':origin,'destination':dest,'edge_count':edges[origin,dest],'origin_edges':den})
        complete=len(metrics)==len(cc)
        row={'group':group,'run':rid,'eligible_sessions':len(cc),'valid_sessions':len(metrics),'status':'ok' if complete else 'NA_incomplete_annotation'}
        row.update(run_metrics(metrics) if metrics and complete else {k:None for k in [*SCALARS,*[f'{p}_{l}' for p in PHASES for l in VALENCE_LABELS],*[f'full_{l}' for l in VALENCE_LABELS]]})
        run_rows.append(row)
    align_groups=[];dynamics=[];trajectory_groups=[]
    for g in groups:
        for reference in refs:
            for kind in protocol.LABELS:
                part=[a for a in alignment if a['group']==g and a['reference']==reference and a['kind']==kind]
                align_groups.append({'group':g,'reference':reference,'kind':kind,'outer_runs':len(part),
                    **{k:stats([r[k] for r in part]) for k in ['turn1_8_js','turn9_16_js_observed','full_js']}})
    for g in groups+list(refs):
        part=[r for r in run_rows if r['group']==g]
        dynamics.append({'group':g,'outer_runs':len(part) if g in groups else None,
            'eligible_sessions':sum(r['eligible_sessions'] for r in part),'valid_sessions':sum(r['valid_sessions'] for r in part),
            **{k:stats([r.get(k) for r in part]) for k in [*SCALARS,*[f'{p}_{l}' for p in PHASES for l in VALENCE_LABELS],*[f'full_{l}' for l in VALENCE_LABELS]]}})
        for kind in protocol.LABELS:
            for t in range(1,17):
                tt=[r for r in trajectory if r['group']==g and r['kind']==kind and r['patient_turn']==t]
                valid=[r for r in tt if r['distribution'] is not None]
                trajectory_groups.append({'group':g,'kind':kind,'patient_turn':t,'n_t':sum(r['n_t'] for r in tt),
                    'valid_n_t':sum(r['valid_n_t'] for r in tt),'contributing_runs':len(valid),
                    'distribution':[mean(r['distribution'][i] for r in valid) for i in range(len(protocol.LABELS[kind]))] if valid else None})
    return {'alignment_run':alignment,'alignment_groups':align_groups,'trajectory_run':trajectory,
        'trajectory_groups':trajectory_groups,'session_dynamics':session_rows,'run_dynamics':run_rows,
        'group_dynamics':dynamics,'transition_counts':matrices}


def build_data(output=DEFAULT):
    output=Path(output);verify_sources(output)
    if not (output/'EVALUATION_TASKS_COMPLETE.json').exists():raise ValueError('evaluation not yet finished')
    p=patienthub(output);coverage,labels,provenance,errors,attempts,hashes,fingerprint=annotations(output)
    manifest=read(output/'manifest.json')
    a=analyze_labels(coverage,labels,manifest.get('groups',GROUPS))
    experiment=Path(read(output/'manifest.json')['experiment']);runtime,sessions=collect_runtime(experiment)
    for row in runtime:row['repeat_id']=read(experiment/'experiment_manifest.json')['runs'][row['run_id']]['repeat_id']
    purpose_costs=defaultdict(list)
    for rid,e in read(experiment/'experiment_manifest.json')['runs'].items():
        for line in (experiment/'api_cost'/rid/'calls.jsonl').read_text().splitlines():
            event=__import__('json').loads(line);purpose_costs[e['baseline_id'],event['actor'],event['purpose'],event['route']].append(event)
    cost_rows=[]
    for (baseline,actor,purpose,route),events in sorted(purpose_costs.items()):
        cost_rows.append({'baseline':baseline,'actor':actor,'purpose':purpose,'route':route,'received_calls':len(events),
            'cost_cny':sum(e['cost_cny'] or 0 for e in events),'unknown_cost_calls':sum(e['cost_cny'] is None for e in events),
            'actual_models':dict(Counter(e.get('response_model') for e in events)),
            **{k:sum(e['tokens'].get(k) or 0 for e in events) for k in ['prompt','completion','reasoning','prompt_cache_hit','prompt_cache_miss']}})
    data={'patienthub':p,'coverage':coverage,'label_analysis':a,'label_errors':errors,'label_attempts':attempts,
          'label_provenance':provenance,'label_judge_fingerprint':fingerprint,'runtime_runs':runtime,'runtime_sessions':sessions,
          'generation_cost_by_purpose':cost_rows}
    save(output/'analysis.json',data);save(output/'private/label_source_hashes.json',hashes)
    verify_sources(output)
    return data
