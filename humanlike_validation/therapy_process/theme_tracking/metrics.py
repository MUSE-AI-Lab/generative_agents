"""Evidence-first run aggregation. No total score, no session-as-patient inference."""
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
import csv
import json

from humanlike_validation.deepseek_judge import read, save, digest
from .protocol import LABELS, CHANGE, positive, elaborated


def csv_write(path, rows):
    path = Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    if not rows:
        path.write_text('',encoding='utf-8'); return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=keys);writer.writeheader();writer.writerows(rows)


def fraction(num, den):
    return {'numerator':num,'denominator':den,'value':num/den if den else None}


def event_ok(e):
    return not e.get('duplicate_of') and e.get('original_role') == 'patient'


def analyze(tasks, mapping, coverage, a_results, b_results, selected_stages=None):
    included = {t['id'] for t in tasks if selected_stages is None or mapping[t['id']]['stage'] in selected_stages}
    cov = {r['task_id']:r for r in coverage}
    all_events = {e['event_id']:e for r in a_results.values() for e in r.get('events',[]) if event_ok(e)}
    rows=[]; cards=[]; run_rows=[]
    for run in sorted({m['run_alias'] for m in mapping.values()}):
        ids=sorted((i for i in included if mapping[i]['run_alias']==run),key=lambda i:mapping[i]['ordinal'])
        order={i:mapping[i]['ordinal'] for i in ids}
        for ident in ids:
            result=a_results.get(ident,{'status':'pending','events':[]})
            obs={o['theme']:o for o in result.get('observations',[])}
            for theme in ('T1','T2'):
                events=[e for e in result.get('events',[]) if e['theme']==theme]
                usable=[e for e in events if event_ok(e)]
                active=[e for e in usable if positive(e) and elaborated(e)]
                row={'session_id':ident,'run_alias':run,'group':mapping[ident]['group'],'theme':theme,
                     'ordinal':mapping[ident]['ordinal'],'stage':mapping[ident]['stage'],
                     'status':result['status'],'observation':obs.get(theme,{}).get('status','annotation_failure' if result['status']=='error' else 'pending'),
                     'patient_turns':cov[ident]['patient_turns'],'patient_chars':cov[ident]['patient_chars'],
                     'doctor_chars':cov[ident]['doctor_chars'],'termination':json.dumps(cov[ident]['termination'],ensure_ascii=False),
                     'events_raw':len(events),'events_unique':len(usable),
                     'duplicates':sum(bool(e.get('duplicate_of')) for e in events),
                     'evidence_warnings':sum(bool(e['match']['evidence_warning']) for e in events),
                     'invalid_patient_message':sum(e.get('original_role')!='patient' for e in events),
                     'observation_conflict':bool(usable) and obs.get(theme,{}).get('status')!='observed',
                     'cognitive_observed':any(e['temporal']=='current' and set(e['labels']) & (CHANGE|{'old_belief'}) for e in usable),
                     'negative_belief_current':any(e['temporal']=='current' and 'old_belief' in e['labels'] for e in active)}
                for label in LABELS:
                    row[label+'_raw']=sum(label in e['labels'] for e in events)
                    chosen=([e for e in usable if e['polarity']=='affirmed' and e['temporal'] in ('current','future') and elaborated(e)]
                            if label=='intention_or_plan' else active)
                    row[label+'_affirmed']=sum(label in e['labels'] for e in chosen)
                rows.append(row)
        b=b_results.get(run+'_LINK',{'status':'pending','chains':[],'links':[]})
        links=[l for l in b.get('links',[]) if l['source'] in all_events and l['target'] in all_events
               and all_events[l['source']]['session_id'] in included and all_events[l['target']]['session_id'] in included]
        for chain in b.get('chains',[]):
            es=sorted((all_events[e] for e in chain['event_ids'] if e in all_events and all_events[e]['session_id'] in included),
                      key=lambda e:(order[e['session_id']],e['event_id']))
            if not es: continue
            cids={e['event_id'] for e in es}
            edges=[l for l in links if l['source'] in cids and l['target'] in cids]
            valid=[l for l in edges if l['eligible']]
            origins={
                'understanding':next((e for e in es if positive(e) and elaborated(e) and set(e['labels']) & CHANGE),None),
                'execution':next((e for e in es if positive(e) and elaborated(e) and 'attempt_or_execution' in e['labels']),None),
                'plan':next((e for e in es if e['polarity']=='affirmed' and e['temporal'] in ('current','future') and elaborated(e) and 'intention_or_plan' in e['labels']),None)}
            outcomes={}
            for kind,origin in origins.items():
                if origin is None: continue
                sid=origin['session_id']; ordinal=order[sid]
                later=[i for i in ids if order[i]>ordinal]
                later_events=[e for e in es if order[e['session_id']]>ordinal]
                errors=[i for i in later if a_results.get(i,{}).get('status')=='error']
                pending=[i for i in later if a_results.get(i,{}).get('status','pending')=='pending']
                unobserved=[i for i in later if a_results.get(i,{}).get('status')=='ok' and
                            next((o['status'] for o in a_results[i].get('observations',[]) if o['theme']==chain['theme']),None)!='observed']
                outcomes[kind]={'origin':origin['event_id'],'later_sessions':len(later),'annotation_failures':len(errors),
                                'pending':len(pending),'theme_unobserved':len(unobserved),
                                'right_censored':len(later)<(1 if kind=='plan' else 2),
                                'first_observation_left_censored':ordinal==min(order.values())}
                relevant=[e for e in later_events if positive(e) and elaborated(e)]
                if kind=='plan':
                    # Repeated plan is not an independent plan or a known execution status.
                    converted=[l for l in valid if l['type']=='plan_executed' and order[all_events[l['source']]['session_id']]>=ordinal]
                    failed=[l for l in valid if l['type']=='withdrawal_or_relapse' and
                            order[all_events[l['source']]['session_id']]>=ordinal and
                            order[all_events[l['target']]['session_id']]>ordinal and
                            'failure_or_withdrawal' in all_events[l['target']]['labels']]
                    follow={l['target'] for l in converted+failed}
                    outcomes[kind].update(explicit_followup=bool(follow),executed=bool(converted),failed=bool(failed),
                                          insufficient_followup=not follow)
                else:
                    support_types={'understanding_reexpressed','understanding_elaborated'} if kind=='understanding' else {'action_reexpressed'}
                    support=[all_events[l['target']] for l in valid if l['type'] in support_types and order[all_events[l['source']]['session_id']]>=ordinal]
                    relapses=[all_events[l['target']] for l in valid if l['type']=='withdrawal_or_relapse' and order[all_events[l['source']]['session_id']]>=ordinal]
                    first_relapse=min((order[e['session_id']] for e in relapses),default=float('inf'))
                    supported={e['session_id'] for e in support if ordinal<order[e['session_id']]<first_relapse}
                    later_evidence={e['session_id'] for e in relevant}
                    outcomes[kind].update(eligible_followup=len(later_evidence)>=2,
                                          supported_later_sessions=len(supported),maintained_first_episode=len(supported)>=2,
                                          relapse=bool(relapses),has_related_followup=bool(later_evidence),
                                          insufficient_followup=len(later_evidence)<2,
                                          observation_gaps=unobserved+errors+pending)
            cards.append({'run_alias':run,'chain':chain,'events':es,'links':edges,'outcomes':outcomes})
        rr=[r for r in rows if r['run_alias']==run]
        rc=[c for c in cards if c['run_alias']==run]
        for theme in ('T1','T2'):
            tr=[r for r in rr if r['theme']==theme];tc=[c for c in rc if c['chain']['theme']==theme]
            observed=sum(r['observation']=='observed' for r in tr)
            cognitive=sum(r['cognitive_observed'] for r in tr)
            plans=[c['outcomes']['plan'] for c in tc if 'plan' in c['outcomes']]
            changes=[c['outcomes'][k] for c in tc for k in ('understanding','execution') if k in c['outcomes']]
            ev=[e for e in all_events.values() if e['session_id'] in ids and e['theme']==theme]
            ce=[e for e in ev if set(e['labels']) & CHANGE and e['temporal']=='current']
            sources=Counter(e['guidance'] for e in ce)
            item={'run_alias':run,'group':mapping[ids[0]]['group'] if ids else next(m['group'] for m in mapping.values() if m['run_alias']==run),
                  'theme':theme,'sessions':len(tr),'B_status':b['status'],
                  'observability':fraction(observed,len(tr)),
                  'negative_belief_persistence':fraction(sum(r['negative_belief_current'] for r in tr),cognitive),
                  'intention_to_action':fraction(sum(p['executed'] for p in plans),sum(p['explicit_followup'] for p in plans)),
                  'maintenance':fraction(sum(c['maintained_first_episode'] for c in changes),sum(c['eligible_followup'] for c in changes)),
                  'relapse':fraction(sum(c['relapse'] for c in changes),sum(c['has_related_followup'] for c in changes)),
                  'plan_chains_all':len(plans),'change_chains_all':len(changes),
                  'plans_right_censored':sum(p['right_censored'] for p in plans),
                  'changes_right_censored':sum(c['right_censored'] for c in changes),
                  'plans_insufficient_followup':sum(p['insufficient_followup'] for p in plans),
                  'changes_insufficient_followup':sum(c['insufficient_followup'] for c in changes),
                  'missing':dict(Counter(r['observation'] for r in tr)),
                  'evidence_warnings':sum(r['evidence_warnings'] for r in tr),
                  'observation_conflicts':sum(r['observation_conflict'] for r in tr),
                  'guidance_counts':{k:sources[k] for k in ('patient_spontaneous','therapist_prompted_elaborated','therapist_echo_or_assent','unclear')},
                  'patient_elaborated':fraction(sources['patient_spontaneous']+sources['therapist_prompted_elaborated'],sum(sources.values())-sources['unclear']),
                  'therapist_induced':fraction(sources['therapist_prompted_elaborated']+sources['therapist_echo_or_assent'],sum(sources.values())-sources['unclear']),
                  'events_raw':sum(r['events_raw'] for r in tr),'events_unique':len(ev),
                  'events_per_1000_patient_chars_descriptive':len(ev)*1000/sum(r['patient_chars'] for r in tr) if sum(r['patient_chars'] for r in tr) else None}
            for label in LABELS:
                item[label+'_raw']=sum(r[label+'_raw'] for r in tr)
                item[label+'_session_prevalence']=fraction(sum(r[label+'_affirmed']>0 and r['observation']=='observed' for r in tr),observed)
            # B failures are unknown relations, not zero changes.
            if b['status']!='ok':
                for key in ('intention_to_action','maintenance','relapse'):
                    item[key]={'numerator':None,'denominator':None,'value':None}
                for key in ('plan_chains_all','change_chains_all','plans_right_censored','changes_right_censored',
                            'plans_insufficient_followup','changes_insufficient_followup'):
                    item[key]=None
            run_rows.append(item)
    groups=[]
    ratio_keys=('observability','negative_belief_persistence','intention_to_action','maintenance','relapse',
                'patient_elaborated','therapist_induced')+tuple(l+'_session_prevalence' for l in LABELS)
    for group in sorted({m['group'] for m in mapping.values()}):
        for theme in ('T1','T2'):
            rs=[r for r in run_rows if r['group']==group and r['theme']==theme]
            g={'group':group,'theme':theme,'outer_runs':len(rs),'aggregation':'equal weight across runs with defined denominator; NA runs reported'}
            for key in ratio_keys:
                values=[r[key]['value'] for r in rs if r[key]['value'] is not None]
                g[key]={'equal_run_mean':mean(values) if values else None,'contributing_runs':len(values),
                        'NA_runs':len(rs)-len(values),'run_values':[{'run':r['run_alias'],**r[key]} for r in rs]}
            groups.append(g)
    return {'theme_sessions':rows,'runs':run_rows,'groups':groups,'evidence_cards':cards,
            'scope':'all_sessions' if selected_stages is None else 'common_stages',
            'common_stage_policy':'filter BOTH edge endpoints and recompute origins/denominators; repeated stages retained, sessions never independent patients',
            'no_total_score':True}


def report(output, mock=False):
    output=Path(output);manifest=read(output/'manifest.json')
    dest=output/('mock/analysis' if mock else 'analysis')
    results=output/'mock' if mock else output
    tasks=read(output/'tasks_A.json');mapping=read(output/'private/source_map.json');coverage=read(output/'coverage.json')
    a=read(results/'results_A.json');b=read(results/'results_B.json')
    for scope,stages in [('all',None),('common_stages',manifest['shared_stages'])]:
        summary=analyze(tasks,mapping,coverage,a,b,stages)
        save(dest/f'{scope}.json',summary);csv_write(dest/f'{scope}_theme_sessions.csv',summary['theme_sessions'])
        csv_write(dest/f'{scope}_run_metrics.csv',[{k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()} for r in summary['runs']])
    events=[e for r in a.values() for e in r.get('events',[])]
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'events.jsonl').write_text(''.join(json.dumps(e,ensure_ascii=False)+'\n' for e in events),encoding='utf-8')
    links=[l for r in b.values() for l in r.get('links',[])]
    (dest/'links.jsonl').write_text(''.join(json.dumps(l,ensure_ascii=False)+'\n' for l in links),encoding='utf-8')
    # Reproducible review subset, all flagged quotes plus 2 events/run/theme; no score-based choice.
    chosen={e['event_id']:e for e in events if e['match']['evidence_warning']}
    buckets=defaultdict(list)
    for e in events: buckets[(mapping[e['session_id']]['run_alias'],e['theme'])].append(e)
    for bucket in buckets.values():
        for e in sorted(bucket,key=lambda e:digest(e['event_id']))[:2]:chosen[e['event_id']]=e
    review=[{'event':e,'review_status':'unreviewed','reviewer':'','corrected_labels':None,'notes':''} for e in chosen.values()]
    save(dest/'manual_review.json',{'mock':mock,'selection':'all evidence warnings + hash-first 2/run/theme','items':review})
    save(dest/'status.json',{'mock':mock,'semantic_accuracy_estimated':False,'A_status':dict(Counter(r['status'] for r in a.values())),
                            'B_status':dict(Counter(r['status'] for r in b.values())),
                            'figures_generated':0,'figure_plan':['theme evidence trajectories with coverage','plan-execution-maintenance/relapse cards','coverage/dose panel'],
                            'omitted':'no redundant by_repeat/all-chart suite; mock has no empirical meaning'})
    return {'analysis':str(dest),'events':len(events),'links':len(links),'mock':mock}
