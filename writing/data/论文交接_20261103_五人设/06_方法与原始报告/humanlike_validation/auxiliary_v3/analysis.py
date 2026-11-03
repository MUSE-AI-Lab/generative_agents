"""Observed-turn distributions and independent fidelity/coverage denominators."""
from collections import Counter, defaultdict
import csv
import math
from pathlib import Path
from statistics import mean

from . import protocol
from .study import read, save, verify


def js_distance(a,b):
    """sqrt(Jensen-Shannon divergence), natural logarithm, no smoothing."""
    if a is None or b is None: return None
    m=[(x+y)/2 for x,y in zip(a,b)]
    div=sum(x*math.log(x/z)/2 for x,z in zip(a,m) if x)+sum(y*math.log(y/z)/2 for y,z in zip(b,m) if y)
    return math.sqrt(max(0,div))


def distribution(labels, vocabulary):
    if not labels: return None
    counts=Counter(labels)
    return [counts[k]/len(labels) for k in vocabulary]


def turn_distribution(sessions, labels, position, vocabulary):
    risk=[s for s in sessions if s['patient_turns']>=position]
    values=[labels.get((s['id'],position)) for s in risk]
    valid=[v for v in values if v in vocabulary]
    return {'n_t':len(risk),'valid_n_t':len(valid),
        'distribution':distribution(valid,vocabulary) if len(valid)==len(risk) else None,
        'status':'ok' if risk and len(valid)==len(risk) else 'NA_missing_labels' if risk else 'NA_no_observations'}


def full_distribution(sessions, labels, vocabulary):
    per_session=[];valid_sessions=0
    for s in sessions:
        values=[labels.get((s['id'],t)) for t in range(1,s['patient_turns']+1)]
        if not values or any(v not in vocabulary for v in values): continue
        valid_sessions+=1;per_session.append(distribution(values,vocabulary))
    complete=bool(sessions) and valid_sessions==len(sessions)
    return {'sessions':len(sessions),'valid_sessions':valid_sessions,
        'distribution':[mean(x[i] for x in per_session) for i in range(len(vocabulary))] if complete else None,
        'weighting':'one distribution per full session, sessions equal weight',
        'status':'ok' if complete else 'NA_missing_labels_or_no_sessions'}


def common_metrics(responses, facts, fact_ids=None):
    selected=set(fact_ids or [f['id'] for f in facts if f['tier']=='main'])
    successful=[r for r in responses if r is not None]
    supported=contradicted=partial=0;covered=set();relevant=dimension_relevant=extension_turns=extensions=0;spontaneous=set()
    dimension_extensions=dimension_extension_turns=0
    dimensions={protocol.DIMENSIONS[f['dimension']] for f in facts if f['id'] in selected}
    for r in successful:
        supported+=len(selected&set(r['supported_fact_ids']))
        contradicted+=len(selected&set(r['contradicted_fact_ids']))
        partial+=len(selected&set(r['partial_fact_ids']))
        covered.update(selected&set(r['supported_fact_ids']))
        spontaneous.update(e['fact_id'] for e in r['evidence'] if e['relation']=='supported' and e['elicitation']=='spontaneous' and e['fact_id'] in selected)
        # relevant_turns is global on main tier; dimension relevance separately.
        relevant+=r['profile_relevant']
        dimension_relevant+=bool(any(selected&set(r[k]) for k in ['supported_fact_ids','partial_fact_ids','contradicted_fact_ids']) or any(e['dimension'] in dimensions for e in r['unsupported_extension']))
        ext=[e for e in r['unsupported_extension'] if e['dimension'] in dimensions]
        dimension_extension_turns+=bool(ext);dimension_extensions+=len(ext)
        extension_turns+=bool(r['unsupported_extension']);extensions+=len(r['unsupported_extension'])
    comparable=supported+contradicted
    complete=len(successful)==len(responses)
    ratio=lambda n,d:n/d if d else None
    return {'total_turns':len(responses),'valid_turns':len(successful),'processing_errors_or_pending':len(responses)-len(successful),
        'status':'ok' if complete else 'NA_incomplete_annotation',
        'supported_fact_turns':supported,'contradicted_fact_turns':contradicted,'partial_fact_turns':partial,
        'comparable_fact_turns':comparable,'profile_fidelity':ratio(supported,comparable) if complete else None,
        'contradiction_rate_comparable':ratio(contradicted,comparable) if complete else None,
        'covered_fact_ids':sorted(covered),'fixed_gt_facts':len(selected),
        'case_coverage':ratio(len(covered),len(selected)) if complete else None,
        'observed_supported_distinct_facts':len(covered),
        'spontaneous_case_coverage':ratio(len(spontaneous),len(selected)) if complete else None,
        'unsupported_extension_claims':extensions,'unsupported_extension_turns':extension_turns,
        'dimension_unsupported_extension_claims':dimension_extensions,'dimension_unsupported_extension_turns':dimension_extension_turns,
        'dimension_relevant_turns':dimension_relevant,
        'unsupported_extension_turn_rate':ratio(extension_turns,len(responses)) if complete else None,
        'profile_relevant_turns':relevant,'profile_relevant_turn_rate':ratio(relevant,len(responses)) if complete else None}


def csv_write(path,rows):
    if not rows: return
    with Path(path).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader()
        w.writerows({k:__import__('json').dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()} for r in rows)


def summarize(output):
    output=Path(output);verify(output)
    coverage=read(output/'private/coverage.json');mapping=read(output/'private/task_map.json')
    facts=read(output/'facts.json')['facts'];answers={};errors=[];pending=0
    # Every successful answer must point to a saved, verified raw response.
    for tid, info in mapping.items():
        path=output/'answers'/f'{tid}.json'
        if not path.exists(): pending+=1;continue
        a=read(path)
        if a['status']=='ok':
            event=read(output/'transport'/tid/f"attempt_{a['attempt']}.json")
            if not event.get('no_think_verified') or event['judge_fingerprint']!=read(output/'judge_metadata.json')['fingerprint'] or event.get('validated')!=a['response']:
                raise ValueError('answer lacks matching transport provenance')
            answers[tid]=a['response']
        else: errors.append({'task_id':tid,**info,'error':a.get('error')})
    by_kind=defaultdict(dict)
    for tid, value in answers.items():
        info=mapping[tid];by_kind[info['kind']][(info['session'],info['patient_turn'])]=value
    agents=[s for s in coverage if not s['reference']]
    groups=defaultdict(list)
    for s in agents:groups[s['run']].append(s)
    psi=[];full=[];trajectories=[];human_summary=[]
    for ref_name in ['Eeyore','HOPE']:
        human=[s for s in coverage if s['reference'] and s['ptc_eligible'] and s['selected_for_annotation'] and (ref_name=='Eeyore' or s['source']=='HOPE')]
        for kind,vocab in protocol.LABELS.items():
            labels={k:v['label'] for k,v in by_kind[kind].items()}
            hd=[turn_distribution(human,labels,t,vocab) for t in range(1,17)]
            hf=full_distribution(human,labels,vocab)
            human_summary.append({'reference':ref_name,'kind':kind,'labels':list(vocab),'source_clusters':len({s['source_cluster'] for s in human}),
                'sessions':len(human),'patient_turns':sum(s['patient_turns'] for s in human),'turns':hd,'full_dialogue':hf})
            for run,all_sessions in sorted(groups.items()):
                eligible=[s for s in all_sessions if s['ptc_eligible']];group=all_sessions[0]['group']
                distances=[]
                for t in range(1,17):
                    ad=turn_distribution(eligible,labels,t,vocab);d=js_distance(ad['distribution'],hd[t-1]['distribution']);distances.append(d)
                    trajectories.append({'reference':ref_name,'kind':kind,'group':group,'run':run,'patient_turn':t,
                        'window':'main_1_8' if t<=8 else 'extension_9_16', 'human_n_t':hd[t-1]['n_t'],'human_valid_n_t':hd[t-1]['valid_n_t'],
                        'agent_n_t':ad['n_t'],'agent_valid_n_t':ad['valid_n_t'],'labels':list(vocab),
                        'human_distribution':hd[t-1]['distribution'],'agent_distribution':ad['distribution'],'js_distance_ln':d})
                first8=distances[:8]
                psi.append({'reference':ref_name,'kind':kind,'group':group,'run':run,'eligible_sessions':len(eligible),'total_sessions':len(all_sessions),
                    'turn1_8_mean_js_distance_ln':mean(first8) if all(x is not None for x in first8) else None,
                    'turn1_8_valid_positions':sum(x is not None for x in first8)})
                af=full_distribution(eligible,labels,vocab)
                full.append({'reference':ref_name,'kind':kind,'group':group,'run':run,
                    'human_sessions':hf['sessions'],'human_valid_sessions':hf['valid_sessions'],
                    'agent_sessions':af['sessions'],'agent_valid_sessions':af['valid_sessions'],
                    'human_distribution':hf['distribution'],'agent_distribution':af['distribution'],
                    'js_distance_ln':js_distance(hf['distribution'],af['distribution'])})
    common=[];session_common=[]
    subsets={'main':[f['id'] for f in facts if f['tier']=='main']}
    subsets.update({dim:[f['id'] for f in facts if f['dimension']==dim] for dim in sorted({f['dimension'] for f in facts})})
    for run,ss in sorted(groups.items()):
        for window in ['all_sessions','first_session','first8_per_session']:
            selected=ss if window!='first_session' else [s for s in ss if s['ordinal']==min(x['ordinal'] for x in ss)]
            rr=[by_kind['common_case'].get((s['id'],t)) for s in selected for t in range(1,min(s['patient_turns'],8 if window=='first8_per_session' else s['patient_turns'])+1)]
            for dimension,ids in subsets.items():
                common.append({'group':ss[0]['group'],'run':run,'window':window,'dimension':dimension,
                    **common_metrics(rr,facts,ids)})
        for s in ss:
            rr=[by_kind['common_case'].get((s['id'],t)) for t in range(1,s['patient_turns']+1)]
            session_common.append({'group':s['group'],'run':run,'session':s['id'],'session_ordinal':s['ordinal'],**common_metrics(rr,facts)})
    group_summary=[]
    for group in sorted({s['group'] for s in agents}):
        rows=[r for r in common if r['group']==group and r['window']=='all_sessions' and r['dimension']=='main']
        vals=lambda k:[r[k] for r in rows if r[k] is not None]
        group_summary.append({'group':group,'outer_runs':len(rows),
            **{k+'_run_equal_mean':mean(vals(k)) if vals(k) else None for k in ['profile_fidelity','case_coverage','contradiction_rate_comparable','unsupported_extension_turn_rate','profile_relevant_turn_rate']},
            'fidelity_valid_runs':len(vals('profile_fidelity')),'complete_runs':sum(r['status']=='ok' for r in rows)})
    psi_group=[]
    for reference in ['Eeyore','HOPE']:
        for kind in protocol.LABELS:
            for group in sorted({s['group'] for s in agents}):
                rr=[r for r in psi if (r['reference'],r['kind'],r['group'])==(reference,kind,group)]
                vv=[r['turn1_8_mean_js_distance_ln'] for r in rr if r['turn1_8_mean_js_distance_ln'] is not None]
                ff=[r['js_distance_ln'] for r in full if (r['reference'],r['kind'],r['group'])==(reference,kind,group) and r['js_distance_ln'] is not None]
                psi_group.append({'reference':reference,'kind':kind,'group':group,'outer_runs':len(rr),'valid_runs':len(vv),
                    'mean_js_distance_ln':mean(vv) if vv else None,'full_valid_runs':len(ff),'full_mean_js_distance_ln':mean(ff) if ff else None})
    result={'reference_sampling':read(output/'reference_sampling.json'),'status':'complete' if not errors and not pending else 'incomplete_or_errors','pending_requests':pending,'failed_requests':len(errors),
        'psi_run':psi,'psi_group':psi_group,'trajectories':trajectories,'full_dialogue':full,'human_reference':human_summary,
        'common_case_run':common,'common_case_session':session_common,'common_case_group':group_summary,'errors':errors}
    save(output/'analysis/results.json',result)
    for name,rows in [('psi_run',psi),('psi_group',psi_group),('turn1_16',trajectories),('full_dialogue',full),('common_case_run',common),('common_case_session',session_common),('common_case_group',group_summary)]:
        csv_write(output/'analysis'/f'{name}.csv',rows)
    fmt=lambda v:'NA' if v is None else f'{v:.4f}'
    lines=['# 新版辅助类人验证', '',f"状态：{result['status']}；待处理 {pending}，失败 {len(errors)}。失败不删样本，不补标签。",'',
        '## PSI-Bench-derived PTC / direct Valence（分层1/5 reference探索版）','',
        '| Reference | Task | Condition | valid/outer runs | turn1–8 mean JS distance (ln) | full-session-equal JS |','|---|---|---|---|---|---|']
    lines.extend(f"|{r['reference']}|{r['kind']}|{r['group']}|{r['valid_runs']}/{r['outer_runs']}|{fmt(r['mean_js_distance_ln'])}|{fmt(r['full_mean_js_distance_ln'])}|" for r in psi_group)
    lines += ['', '逐位置 human/agent 分布、双方 n_t 与有效标签数见 turn1_16.csv；9–16 仅观察到该turn的会谈参与，无padding。full_dialogue.csv 先会谈内归一化再会谈等权，不按turn汇池。', '',
        '## Common-Case Fidelity & Coverage','',
        '| Condition | valid fidelity runs | Fidelity | Coverage | Contradiction/(S+C) | Unsupported turns/total | Relevant turns/total |','|---|---|---|---|---|---|---|']
    for r in group_summary:
        keys=['profile_fidelity','case_coverage','contradiction_rate_comparable','unsupported_extension_turn_rate','profile_relevant_turn_rate']
        lines.append('|'+r['group']+'|'+str(r['fidelity_valid_runs'])+'/'+str(r['outer_runs'])+'|'+'|'.join(fmt(r[k+'_run_equal_mean']) for k in keys)+'|')
    lines += ['', '各维度、原始 S/C/partial、固定GT分母、明确支持fact IDs、首场/前8敏感性见 common_case_run.csv；会谈级见 common_case_session.csv。各指标分开报告，不合成总分。S+C=0 时Fidelity为NA。processing error导致该run指标NA，保留observed counts。', '',
        'Reference仅使用固定分层子样本，结论不代表全池；HOPE为所抽HOPE子集，来源簇与逐位置n_t保留。后续扩量不得根据JS或方法排名更好而重抽样本。宏平均只取有效run并列有效分母；单病例、跨语言和发布片段重复来源限制仍在。baseline每法1个outer run，不报告方法层置信区间或显著性。未完成人工双语标签/证据语义核验时不声称语义准确或整体类人性优势。旧ESC-first8、Emotion9、Static独立保留。', '',
        '未生成by_repeat、legacy全图或总分排名图：本实验输出紧凑表格及轨迹数据，避免以图量替代证据。']
    (output/'analysis/REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return {'status':result['status'],'pending':pending,'failed':len(errors),'api_calls':0}
