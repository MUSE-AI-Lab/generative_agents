"""Read final artifacts into report tables without inventing missing values."""
import csv
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from modules.doctor_adapter.trace import atomic_json

NAMES={'patient_psi':'Patient-Ψ','roleplaydoh':'RoleplayDoh','anna_base':'AnnaAgent-base',
       'patientact':'PatientAct','mindvoyager':'MindVoyager'}


def read(path, default=None):
    return json.loads(Path(path).read_text()) if Path(path).exists() else default


def lines(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()] if Path(path).exists() else []


def write_csv(path, rows):
    if not rows: return
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with Path(path).open('w',newline='') as handle:
        writer=csv.DictWriter(handle,fieldnames=fields);writer.writeheader();writer.writerows(rows)


def value(x, digits=3):
    return 'NA' if x is None else f'{x:.{digits}f}' if isinstance(x,float) else str(x)


def table(headers, rows):
    return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |',
                     *['| '+' | '.join(value(x) for x in row)+' |' for row in rows]])


def evaluation_call_stats(calls):
    """Count receipts and wall span within one evaluation phase, not call-time sums."""
    starts=[datetime.fromisoformat(c['started_at']).timestamp() for c in calls]
    return {'calls':len(calls),
        'elapsed_seconds':max(t+c['elapsed_seconds'] for t,c in zip(starts,calls))-min(starts) if calls else None,
        'transport_failures':sum(c['status']=='error' for c in calls),
        'usage_unknown_calls':sum(c.get('usage') is None for c in calls),
        'tokens':{'prompt':sum((c.get('usage') or {}).get('prompt_tokens') or 0 for c in calls),
                 'completion':sum((c.get('usage') or {}).get('completion_tokens') or 0 for c in calls),
                 'total':sum((c.get('usage') or {}).get('total_tokens') or 0 for c in calls),
                 'reasoning':sum(((c.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens') or 0 for c in calls)}}


def native_audit(folder, run_id, patient_turns, ledger):
    """Summarize recorded native execution, without inferring hidden state."""
    snapshots=[read(p) for p in sorted((folder/'sessions').glob('meeting_*/patient_state_start.json'))]
    calls=lines(ledger/'patient_calls.jsonl')
    successful=Counter(c['purpose'] for c in calls if c['status']=='success')
    native=[s['native_state'] for s in snapshots]
    return {'successful_patient_purpose_counts':dict(successful),
        'patient_failure_breakdown':dict(Counter(c.get('error','unspecified') for c in calls if c['status']!='success')),
        'accepted_patient_turns':patient_turns,'session_start_snapshots':len(snapshots),
        'snapshot_run_ids_match':all(s['run_id']==run_id for s in snapshots),
        'start_message_lengths':[len(s.get('messages',[])) for s in native],
        'start_trust_levels':[s['trust_level'] for s in native if 'trust_level' in s],
        'start_turn_counts':[s['turn_count'] for s in native if 'turn_count' in s],
        'start_visible_internal_keys':[s['visible_internal_keys'] for s in native if 'visible_internal_keys' in s],
        'anna_memory_backends':sorted({s['memory_backend'] for s in native if 'memory_backend' in s}),
        'maximum_patient_prompt_tokens':max(((c.get('usage') or {}).get('prompt_tokens') or 0 for c in calls),default=0)}


def collect_runtime(experiment):
    root=Path(experiment);manifest=read(root/'experiment_manifest.json',{'runs':{}})
    runs,sessions=[],[]
    for run_id,entry in manifest['runs'].items():
        folder=root/entry['run_dir']; meta=read(folder/'baseline_run_manifest.json',{})
        timing=read(folder/'run_timing.json',{'segments':[],'sessions':[]})
        calls=lines(root/'api_cost'/run_id/'calls.jsonl')
        attempts=lines(root/'api_cost'/run_id/'attempts_started.jsonl')
        call_by_id={c['event_id']:c for c in calls}
        validation=lines(root/'api_cost'/run_id/'validation.jsonl')
        recovery=read(folder/'recovery/host_reboot_20261014/recovery_manifest.json',{})
        def meeting_for(event):
            mid=event['context'].get('meeting_id')
            if not mid and recovery and event['actor']=='doctor' and datetime.fromisoformat(event['request_started_at'])>=datetime.fromisoformat(recovery['recovery_started_at']):
                return recovery['meeting_id']
            return mid
        committed=[]
        for session in sorted((folder/'sessions').glob('meeting_*/standardized_transcript.json')):
            row=read(session); patients=sum(m['role']=='patient' for m in row['messages'])
            dt=next((t for t in timing['sessions'] if t['meeting_id']==row['meeting_id']),{})
            detail={'baseline_id':entry['baseline_id'],'run_id':run_id,'meeting_id':row['meeting_id'],
                'ordinal':row['meeting_ordinal'],'cbt_session_id':row['cbt_session_id'],
                'patient_turns':patients,'doctor_turns':len(row['messages'])-patients,
                'duration_seconds':dt.get('elapsed_seconds'),'duration_is_lower_bound':dt.get('elapsed_is_lower_bound',False),**row['termination']}
            session_calls=[c for c in calls if meeting_for(c)==row['meeting_id']]
            session_attempts=[c for c in attempts if meeting_for(c)==row['meeting_id']]
            event_ids={c['event_id'] for c in session_calls}
            detail.update(llm_calls=len(session_attempts),calls_with_receipt=len(session_calls),
                api_calls=sum(c['endpoint'].startswith('https://api.deepseek.com') for c in session_attempts),
                transport_failures=sum(c['transport_status']!='success' for c in session_calls),
                validation_failures=sum(v['validation_status']=='failed' and v['event_id'] in event_ids for v in validation),
                retry_requests=sum(c['attempt']>1 for c in session_attempts),
                pending_attempts=sum(c['event_id'] not in event_ids for c in session_attempts),
                derived_cost_meeting_allocations=sum(not c['context'].get('meeting_id') for c in session_attempts),
                prompt_tokens=sum(c['tokens'].get('prompt') or 0 for c in session_calls),
                completion_tokens=sum(c['tokens'].get('completion') or 0 for c in session_calls),
                reasoning_tokens=sum(c['tokens'].get('reasoning') or 0 for c in session_calls),
                cost_cny=sum(c['cost_cny'] or 0 for c in session_calls),
                unknown_cost_calls=sum(c['cost_cny'] is None for c in session_calls))
            committed.append(detail);sessions.append(detail)
        tokens={k:sum(c['tokens'].get(k) or 0 for c in calls) for k in ('prompt','completion','reasoning','total')}
        first=min((c['request_started_at'] for c in calls),default=None)
        last=max((c['response_received_at'] for c in calls),default=None)
        api=[c for c in calls if c['endpoint'].startswith('https://api.deepseek.com')]
        priced=[c for c in api if all(c['tokens'].get(k) is not None for k in ('prompt_cache_hit','prompt_cache_miss','completion'))]
        peak=sum((c['tokens']['prompt_cache_hit']*.04+c['tokens']['prompt_cache_miss']*2+c['tokens']['completion']*8)/1e6 for c in priced)
        received={c['event_id'] for c in calls}
        outcome=read(root/'process_outcomes'/f"{entry['baseline_id']}_r{entry['repeat_id']:02d}.json",{})
        trace=lines(folder/'traces/doctor_trace.jsonl')
        masked=[{'meeting_id':t['meeting_id'],'turn_no':t['turn_no']} for t in trace
                if t['role']=='judge_llm' and t['output'].get('raw_output',{}).get('terminate') is True
                and t['output'].get('normalized_output',{}).get('terminate') is False
                and t['meta'].get('termination_check_enabled') is False]
        runs.append({'baseline_id':entry['baseline_id'],'name':NAMES[entry['baseline_id']],'run_id':run_id,
            'status':entry['status'],'sessions':len(committed),'patient_turns':sum(s['patient_turns'] for s in committed),
            'doctor_turns':sum(s['doctor_turns'] for s in committed),
            'stay':sum(s['transition_action'] in {'stay','keep_current'} for s in committed),
            'close_reasons':dict(Counter(s['reason'] for s in committed)),
            'treatment_completed':meta.get('treatment_completed'),
            'process_seconds':outcome.get('elapsed_seconds'),
            'active_seconds_lower_bound':outcome.get('active_seconds_lower_bound'),
            'elapsed_includes_unobserved_host_downtime':outcome.get('elapsed_includes_unobserved_host_downtime',False),
            'recovery':recovery,
            'derived_cost_meeting_mappings':{c['event_id']:meeting_for(c) for c in attempts if not c['context'].get('meeting_id') and meeting_for(c)},
            'flow_seconds':sum(t.get('elapsed_seconds',0) for t in timing['segments']),
            'calls':len(attempts),'calls_with_receipt':len(calls),
            'api_calls':sum(c['endpoint'].startswith('https://api.deepseek.com') for c in attempts),
            'local_calls':sum(not c['endpoint'].startswith('https://api.deepseek.com') for c in attempts),
            'transport_failures':sum(c['transport_status']!='success' for c in calls),
            'validation_failures':sum(v['validation_status']=='failed' for v in validation),
            'validation_failure_purpose_counts':dict(Counter(
                call_by_id[v['event_id']]['actor']+':'+call_by_id[v['event_id']]['purpose']
                for v in validation if v['validation_status']=='failed' and v['event_id'] in call_by_id)),
            'actual_response_models':dict(Counter(c.get('response_model') or 'unknown' for c in calls)),
            'retry_requests':sum(c['attempt']>1 for c in attempts),
            'pending_attempts':sum(a['event_id'] not in received for a in attempts),
            'unknown_cost_calls':sum(c['cost_cny'] is None for c in calls),
            'cost_cny':sum(c['cost_cny'] or 0 for c in calls),'tokens':tokens,
            'api_tokens':{k:sum(c['tokens'].get(k) or 0 for c in api) for k in ('prompt','completion','reasoning','total')},
            'local_tokens':{k:sum(c['tokens'].get(k) or 0 for c in calls if c not in api) for k in ('prompt','completion','reasoning','total')},
            'same_known_usage_cost_peak_cny':peak,'same_known_usage_cost_off_peak_cny':peak/2,
            'purpose_counts':dict(Counter((c['actor']+':'+c['purpose']) for c in calls)),
            'doctor_module_error_count':len((meta.get('doctor_data_quality') or {}).get('module_errors',[])),
            'doctor_stop_requests_masked_by_progress_gate':masked,
            'first_call_at':first,'last_response_at':last,
            'patient_quality':meta.get('patient_data_quality'),'doctor_quality':meta.get('doctor_data_quality'),
            'generation_condition':meta.get('matches_main_generation_condition'),
            'error':entry.get('error') or meta.get('error'),'native_history_policy':meta.get('history_policy'),
            'native_reset_policy':meta.get('reset_policy')})
        runs[-1]['native_audit']=native_audit(folder,run_id,runs[-1]['patient_turns'],root/'api_cost'/run_id)
    return runs,sessions


def collect_comparison(root):
    root=Path(root); selection=read(root/'evaluation_selection.json',{})
    evaluation=root/selection.get('selected_output','evaluation/judge_v1'); history=root/'historical_reference'
    rows=[]
    static=read(evaluation/'static_summary.json',{}).get('conditions',{})
    ptc_summary=read(evaluation/'ptc_summary.json',{})
    ptc=ptc_summary.get('reference_comparison',{}).get('comparisons',{})
    eligibility=ptc_summary.get('first8_eligibility',[])
    state_dir=root/selection['state_override_output'] if selection.get('state_override_output') else evaluation
    state=read(state_dir/'state_summary.json',{})
    longitudinal=read(evaluation/'longitudinal_summary.json',{})
    manifest=read(root/'experiment_manifest.json',{'runs':{}})
    for baseline,name in NAMES.items():
        ids=[rid for rid,entry in manifest['runs'].items() if entry['baseline_id']==baseline]
        row={'condition':name,'historical':False,'outer_runs':sum(manifest['runs'][rid]['status']=='completed' for rid in ids)}
        v=static.get(baseline,{}).get('session_weighted_descriptive',{})
        for field,short in [('core_belief','core'),('root_complaint_anchor','root')]:
            item=v.get(field,{})
            row.update({short+'_n':item.get('correct_n'),short+'_d':item.get('total_n'),
                short+'_accuracy':item.get('raw_accuracy')})
        core=v.get('core_belief',{})
        row.update(core_supported_n=core.get('evidence_supported_correct_n'),core_supported_accuracy=core.get('evidence_supported_accuracy'),
            core_evidence_coverage=core.get('evidence_coverage'))
        event=v.get('root_complaint_anchor',{}).get('layers',{}).get('event_disclosure',{})
        row.update(root_event_disclosed=event.get('disclosed_n'),root_event_partial=event.get('partial_n'),
            root_correct_without_event=v.get('root_complaint_anchor',{}).get('correct_without_patient_event_n'))
        eligible=[s for s in eligibility if s['dataset']==baseline]
        row.update(ptc_eligible_sessions=sum(s['eligible'] for s in eligible) if eligible else None,
            ptc_total_sessions=len(eligible) if eligible else None)
        for kind in ('ptc','emotion'): row[kind+'_distance']=ptc.get(baseline,{}).get(kind,{}).get('mean')
        for kind in ('ptc','emotion'):
            metric=ptc.get(baseline,{}).get(kind,{})
            row[kind+'_label_valid']=metric.get('label_valid_n');row[kind+'_label_expected']=metric.get('label_expected_n')
            row[kind+'_label_status']=metric.get('status')
        s=next((state[rid] for rid in ids if rid in state),{})
        row.update(state_conformity=s.get('conformity_rate'),state_window_conformity=s.get('window_macro_conformity_rate'),
            state_observable=s.get('observable'),state_judged=s.get('judged'),state_coverage=s.get('observable_rate'),
            state_accepted_coverage=s.get('observable',0)/s['accepted_patient_utterances'] if s.get('accepted_patient_utterances') else None,
            state_accepted=s.get('accepted_patient_utterances'),state_operationalizable=s.get('operationalizable'),
            state_aligned=s.get('aligned'),state_source_unavailable=s.get('state_source_unavailable'),
            state_na=s.get('labels',{}).get('not_observable'),state_contradicted=s.get('labels',{}).get('contradicted'),
            state_full=s.get('labels',{}).get('consistent'),state_partial=s.get('labels',{}).get('partially_consistent'),
            state_negative_control=s.get('negative_control'),state_kind=s.get('state_kind_coverage'))
        l=next((longitudinal[rid] for rid in ids if rid in longitudinal),{})
        turn_caches=[read(p) for rid in ids for p in (evaluation/'longitudinal'/rid/'turn_cache').glob('*.json')]
        extraction_fallbacks=l.get('extraction_fallbacks')
        if extraction_fallbacks is None and len(turn_caches)==l.get('patient_turns'):
            extraction_fallbacks=sum(bool(c.get('fallback')) for c in turn_caches)
        row.update(claims=l.get('claims'),long_turns=l.get('patient_turns'),
            long_labels=l.get('labels'),long_errors=l.get('extraction_or_judge_errors'),
            long_extraction_fallbacks=extraction_fallbacks,long_audit_tier='machine-only')
        for long,short in [('stable_fact_contradiction_rate','stable_contradiction'),
                           ('cross_session_contradiction_rate','cross_session'),('stable_fact_coverage','fact_coverage')]:
            metric=l.get(long,{})
            row.update({short+'_n':metric.get('numerator'),short+'_d':metric.get('denominator'),short+'_rate':metric.get('rate')})
        rows.append(row)
    static=read(history/'static.json',{}).get('condition',{})
    ptc=read(history/'ptc.json',{})
    long={r['group']:r for r in read(history/'longitudinal.json',{}).get('groups',[])}
    for group in ('G1','G4','G7'):
        v=static.get(group,{})
        row={'condition':'0929 '+group,'historical':True,'outer_runs':5}
        for field,short in [('core_belief','core'),('root_complaint_anchor','root')]:
            item=v.get(field,{})
            row.update({short+'_n':item.get('correct_n'),short+'_d':item.get('total_n'),short+'_accuracy':item.get('raw_accuracy')})
        core=v.get('core_belief',{})
        row.update(core_supported_n=core.get('evidence_supported_correct_n'),core_supported_accuracy=core.get('evidence_supported_accuracy'),
            core_evidence_coverage=core.get('evidence_coverage'))
        event=v.get('root_complaint_anchor',{}).get('layers',{}).get('event_disclosure',{})
        row.update(root_event_disclosed=event.get('disclosed_n'),root_event_partial=event.get('partial_n'),
            root_correct_without_event=v.get('root_complaint_anchor',{}).get('correct_without_patient_event_n'),
            ptc_eligible_sessions=ptc.get('groups',{}).get(group,{}).get('sessions'),ptc_total_sessions=60)
        for kind in ('ptc','emotion'): row[kind+'_distance']=ptc.get('comparisons',{}).get(group,{}).get(kind,{}).get('mean')
        l=long.get(group,{})
        row.update(claims=l.get('claims'),long_turns=l.get('patient_turns'),fact_coverage_n=l.get('coverage_n'),fact_coverage_d=l.get('coverage_d'),
            fact_coverage_rate=l.get('coverage_n',0)/l['coverage_d'] if l.get('coverage_d') else None,
            long_labels={k:l.get(k) for k in ('supported','plausible_extension','unsupported','contradiction')},
            long_audit_tier='historical source-audited')
        for long_key,short in [('stable_fact_contradiction_rate','stable_contradiction'),('cross_session_contradiction_rate','cross_session')]:
            row.update({short+'_n':l.get(long_key+'_n'),short+'_d':l.get(long_key+'_d'),short+'_rate':l.get(long_key)})
        if group=='G1':
            s=read(history/'state_cbt.json',{})
            row.update(state_conformity=s.get('conformity_rate'),state_window_conformity=s.get('window_macro_conformity_rate'),
                state_observable=s.get('observable'),state_judged=s.get('judged'),state_coverage=s.get('observable_rate'),
                state_accepted_coverage=s.get('observable',0)/s['accepted_patient_utterances'] if s.get('accepted_patient_utterances') else None,
                state_accepted=s.get('accepted_patient_utterances'),state_operationalizable=s.get('operationalizable'),
                state_aligned=s.get('aligned'),state_source_unavailable=0,
                state_na=s.get('labels',{}).get('not_observable'),state_contradicted=s.get('labels',{}).get('contradicted'),
                state_full=s.get('labels',{}).get('consistent'),state_partial=s.get('labels',{}).get('partially_consistent'),
                state_negative_control=s.get('negative_control'),
                state_kind='V3 pre-generation complaint stage; frozen formal CBT subset')
        rows.append(row)
    return rows


def build_reports(experiment, output):
    root=Path(experiment);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    runs,sessions=collect_runtime(root);comparison=collect_comparison(root)
    atomic_json(output/'runtime_data.json',{'runs':runs,'sessions':sessions})
    atomic_json(output/'comparison_data.json',comparison)
    write_csv(output/'session_runtime.csv',sessions);write_csv(output/'comparison_metrics.csv',comparison)
    chart=None
    if any(r.get('core_accuracy') is not None and not r['historical'] for r in comparison):
        from experiment_eval.charts.humanlike.baseline_comparison import plot_baseline_comparison
        chart=plot_baseline_comparison(comparison,output/'figures')
    atomic_json(output/'figure_manifest.json',{'generated':[str(chart)] if chart else [],
        'not_generated':{'by_repeat':'new methods have n=1', 'all_stages':'compact canonical comparison only',
            'total_humanlikeness':'metrics have incompatible units/denominators',
            'significance_ranking':'n=1 and historical condition mismatch'}})
    successful=sum(r['status']=='completed' for r in runs)
    total_cost=sum(r['cost_cny'] for r in runs)
    peak_cost=sum(r['same_known_usage_cost_peak_cny'] for r in runs)
    off_peak_cost=sum(r['same_known_usage_cost_off_peak_cny'] for r in runs)
    selection=read(root/'evaluation_selection.json',{})
    eval_dir=root/selection.get('selected_output','evaluation/judge_v1')
    evaluation=read(eval_dir/'evaluation_manifest.json',{})
    phase_dirs=[eval_dir]
    if selection.get('state_override_output'): phase_dirs.append(root/selection['state_override_output'])
    phases={str(p.relative_to(root)):evaluation_call_stats(lines(p/'judge_calls.jsonl')) for p in phase_dirs}
    judge_calls=[c for p in phase_dirs for c in lines(p/'judge_calls.jsonl')]
    evaluation_seconds=sum(s['elapsed_seconds'] or 0 for s in phases.values()) if judge_calls else None
    combined=evaluation_call_stats(judge_calls)
    atomic_json(output/'evaluation_runtime.json',{**combined,
        'elapsed_seconds':evaluation_seconds,'observed_wall_span_seconds':combined['elapsed_seconds'],
        'timing_scope':'sum of separate phase wall spans; excludes the idle correction gap, includes superseded v2 State work',
        'phases':phases,
        'state_override':selection.get('state_override_output'),
        'manifest_status':evaluation.get('status'),'scoring_errors':evaluation.get('scoring_errors')})
    if selection:
        failed_calls=lines(root/'evaluation/judge_v1/judge_calls.jsonl')
        atomic_json(output/'evaluation_attempts.json',{'selected_output':str(eval_dir),
            'prior_interrupted_attempt':'evaluation/judge_v1','prior_calls':len(failed_calls),
            'prior_phase':evaluation_call_stats(failed_calls),
            'all_attempts':evaluation_call_stats(failed_calls+judge_calls),
            'all_attempt_calls':len(failed_calls)+len(judge_calls),'reason':selection.get('reason')})
    cleanup=read(root/'cleanup_result.json',{})
    samples=lines(root/'resource_samples.jsonl')
    resource_max={}
    resource_by_phase={}
    for phase in sorted({s.get('phase','initial_generation_5way') for s in samples}):
        part=[s for s in samples if s.get('phase','initial_generation_5way')==phase]
        maxima={}
        for key in ['num_requests_running','num_requests_waiting','num_requests_swapped','gpu_cache_usage_perc']:
            values=[float(line.rsplit(' ',1)[1]) for sample in part for line in sample.get('qwen_metrics',[]) if key in line]
            maxima[key]=max(values) if values else None
        resource_by_phase[phase]={'samples':len(part),'maxima':maxima}
    for key in ['num_requests_running','num_requests_waiting','num_requests_swapped','gpu_cache_usage_perc']:
        values=[float(line.rsplit(' ',1)[1]) for sample in samples for line in sample.get('qwen_metrics',[]) if key in line]
        resource_max[key]=max(values) if values else None
    durations=[r['active_seconds_lower_bound'] if r['active_seconds_lower_bound'] is not None else r['process_seconds']
               for r in runs if r['process_seconds'] is not None]
    atomic_json(output/'runtime_data.json',{'runs':runs,'sessions':sessions,'resources_by_phase':resource_by_phase})
    complete_quality=(successful==5 and all(r['generation_condition'] and
        (r['doctor_quality'] or {}).get('matches_live_route_condition') for r in runs))
    released=cleanup.get('remaining_owned_gpu_pids')==[] and cleanup.get('remaining_owned_group_pids')==[]
    ready=complete_quality and evaluation.get('status')=='completed' and released
    if ready and len(durations)==5:
        maximum=max(durations)/3600
        repeat_advice=(f'**可以进入同病例的正式重复实验。推荐每法总计 5 repeats**；若病例、医生、路由、源码与评价协议继续保持本轮冻结版本，可将本轮合格 R01 计入，尚需 5 方法 × 4 repeats = 20 个完整 run。'
            f'推荐同样最多 5 个独立生成进程，每轮 5 方法各 1 次，待整轮完成再开始下一轮；避免不受控的 25 进程同时启动。'
            f'按本轮最慢流程线性估算，剩余 4 轮约 **{4*maximum:.2f} 小时生成**（总计 5 轮约 {5*maximum:.2f} 小时）；'
            f'余下 API 用量按本轮估算约 **{4*total_cost:.2f} 元**，全部 5 repeats 约 {5*total_cost:.2f} 元。'
            f'按同一已知 usage 重算，全空闲/全高峰的余下费用范围为 **{4*off_peak_cost:.2f}–{4*peak_cost:.2f} 元**（未知 usage 不补零）。'
            '以上是 n=1 的线性规划值，缓存、会谈长度和 native 分支变化尚无跨重复方差估计；另计四套离线评价时间及未测量的 GPU/CPU 费用。'
            '本轮没有启动任何后续 repeats。')
    else:
        issues=[]
        if successful!=5: issues.append(f'完整 run 仅 {successful}/5')
        dirty=[f"{r['name']} {r['doctor_module_error_count']} 次" for r in runs if r['doctor_module_error_count']]
        if dirty: issues.append('医生结构化输出被原控制器拒绝或安全归一化：'+ '、'.join(dirty))
        if any(r['baseline_id']=='patientact' and any(x['meeting_id'].endswith('009') for x in r['doctor_stop_requests_masked_by_progress_gate']) for r in runs):
            issues.append('PatientAct 第 9 场真实结束意愿与 Judge terminate=true 被进度门槛覆盖，产生重复告别')
        if evaluation.get('status')!='completed': issues.append(f"评价状态 {evaluation.get('status','pending')}，处理错误 {evaluation.get('scoring_errors','NA')}")
        if not released: issues.append('资源清理尚未验收')
        repeat_advice=('**暂不直接进入正式重复实验。** 未通过项：'+'；'.join(issues)+'。'
            '先修正医生子目标 ID 的生成/校验、空 turn_goal 和进度门槛覆盖患者结束意愿的问题，再冻结新版本；本轮保留为真实运行与故障诊断数据，不因修复而回写历史输出。'
            'PatientAct 的预算耗尽/stay 是必须保留的流程结果，不能靠强行推进处理。'
            '如改变医生协议，本轮 R01 不计入新协议的正式重复样本。')
        if len(durations)==5:
            maximum=max(durations)/3600
            loads=[0.,0.,0.]
            for seconds in sorted(durations,reverse=True):
                slot=loads.index(min(loads));loads[slot]+=seconds/3600
            wave3=max(loads)
            repeat_advice+=(f'修复并验收后建议 **每法 5 repeats，共 25 个新 run；先用并行度 3**，两种长方法优先启动，空位接续短方法。'
                '本轮首次五并行在末场被宿主重启打断，完整五并行稳定性仍需验收；通过后可提高到 5。'
                '评价独立阶段使用本地 Qwen、workers=4，不与下一波生成混跑。'
                f'采用本轮活跃运行时长/恢复前可观测下界做 LPT 排程粗估，三并行每波约 {wave3:.2f} 小时、5 波约 **{5*wave3:.2f} 小时生成**；'
                f'若五并行验收通过，每波约 {maximum:.2f} 小时、5 波约 **{5*maximum:.2f} 小时生成**；'
                f'已知 API 费用线性估算 **{5*total_cost:.2f} 元**，同已知 usage 全空闲/全高峰范围 **{5*off_peak_cost:.2f}–{5*peak_cost:.2f} 元**。')
            if evaluation_seconds is not None:
                repeat_advice+=f'本轮最终评价各阶段活跃墙钟合计 {evaluation_seconds/3600:.2f} 小时，5 波评价粗估 {5*evaluation_seconds/3600:.2f} 小时；顺序总工期三并行约 {5*(wave3+evaluation_seconds/3600):.2f} 小时、五并行约 {5*(maximum+evaluation_seconds/3600):.2f} 小时。该估算包含被替换的 v2 State 和 v3 适配复评开销，不含两阶段间修改/等待时间，也不把首次中断评价当作每波必需步骤。'
            repeat_advice+=('上述只是单次运行的预算外推，修复会改变长度/重试，建议另预留约 30% 时间和费用余量；'
                '该余量不是统计置信区间，未知 usage、GPU/CPU 费用另计。')
        repeat_advice+='本轮没有启动后续 repeats。'
    runtime_rows=[[r['name'],r['status'],r['sessions'],f"{r['doctor_turns']}/{r['patient_turns']}",r['stay'],
        r['process_seconds']/60 if r['process_seconds'] is not None else None,r['calls'],r['api_calls'],
        r['transport_failures'],r['validation_failures'],r['doctor_module_error_count'],r['retry_requests'],r['tokens']['total'],r['cost_cny']] for r in runs]
    runtime='# Baseline 运行与数据生成报告\n\n'
    runtime+=f'归档：`{root}`。本轮 5 方法各 1 repeat；已完成 {successful}/5。实际结果以独立 run、边界 checkpoint、accepted transcript 和费用 event ID 为依据。\n\n'
    dirty_runs=sum(bool(r['doctor_module_error_count']) for r in runs)
    runtime+=f'**运行结论：工程执行完成 {successful}/5；{dirty_runs} 个 run 出现医生模块质量标记。正式 repeats 建议：{"可以进入同版本重复" if ready else "先修复并重新冻结协议，暂不启动"}。** 患者原生机制与阶段停留均保留，治疗提纲完成情况另见下表及方法说明。\n\n'
    runtime+='冻结病例：0929 林若宁 T0，18 岁；核心信念“若我主动却没人回应，就说明我没有被喜欢的理由。”共同 DoctorAdapter 为 observable Progressive D；最多 12 场、60 loop/场、间隔 3 天、seed=42。stay 沿用原提纲；不补轮、不强推阶段。患者保留 hybrid_cost_v1 和各自 native Session 生命周期。冻结配置、来源哈希、服务命令见实验 `frozen/conditions.json`。\n\n'
    runtime+='共同预算细节：min_loops=2；目标会谈时长 60 分钟，最早 closing check 40 分钟；协议内“分钟”按完整 accepted transcript 字数/180 估算，表中分钟为真实墙钟，两者不互代。Planner 与 Selector 开启，control_eval 关闭，完成门槛 ratio=0.6。日历起点为 2026-06-14 09:30 +08:00，每场间隔 3 天。DeepSeek 使用 deepseek-flash、temperature=0.5、thinking enabled/high；患者 helper 使用 Qwen、temperature=0.5、thinking disabled，按各自冻结 purpose_routes 分配；语义检索使用 BGE-M3。医生公共 intake 不包含患者隐藏核心信念或 evaluator 真值。\n\n'
    runtime+='seed=42 用于 native 随机状态、候选安排及统计抽样；本轮 LLM 请求没有发送采样 seed。评价 temperature=0，不据此宣称 GPU/API 生成逐字可复现。DeepSeek 是在线 model alias，实际返回名称按每次 ledger 留存，不能冻结服务商未公开的模型权重。\n\n'
    runtime+=table(['方法','状态','场','D/P turns','stay','分钟','LLM calls','DeepSeek','传输失败','响应校验失败','医生模块错误','重试请求','已知 tokens','CNY'],runtime_rows)+'\n\n'
    runtime+=table(['方法','prompt tokens','completion tokens','其中 reasoning','未计价调用','未收到结果的 attempt'],
        [[r['name'],r['tokens']['prompt'],r['tokens']['completion'],r['tokens']['reasoning'],r['unknown_cost_calls'],r['pending_attempts']] for r in runs])+'\n\n'
    runtime+=table(['方法','API prompt','API completion','API reasoning 子集','本地 Qwen prompt','本地 Qwen completion'],
        [[r['name'],r['api_tokens']['prompt'],r['api_tokens']['completion'],r['api_tokens']['reasoning'],
          r['local_tokens']['prompt'],r['local_tokens']['completion']] for r in runs])+'\n\n'
    if any(r['recovery'] for r in runs):
        runtime+=table(['方法','含不可观测停机间隔的墙钟分钟','活跃运行分钟下界','恢复前保留 P turns'],
            [[r['name'],r['process_seconds']/60 if r['process_seconds'] is not None else None,
              r['active_seconds_lower_bound']/60 if r['active_seconds_lower_bound'] is not None else None,
              r['recovery'].get('accepted_prefix_patient_turns')] for r in runs if r['recovery']])+'\n\n'
        runtime+='服务器重启中断两个末场；原 doctor checkpoint、患者每轮 state_after 和全部 accepted 前缀已校验后接回同一 R01。初始段缺少退出时刻，活跃时间按最后观测请求给出下界；末场时长也标记下界，停机/等待恢复间隔不当作模型推理时间。原 checkpoint/trace 副本与恢复记录在各 run 的 `recovery/host_reboot_20261014/`。\n\n'
        runtime+='LLM/API 调用数按 attempts_started 计，包括重启时未收到回执的请求；token 与成本只加已知回执，不给孤立 pending 补零。恢复阶段少量医生原始事件缺 meeting_id，依据唯一恢复末场和恢复起始时间建立 event-ID 归属映射，见 runtime_data.json 的 derived_cost_meeting_mappings；原账本不改写。\n\n'
    runtime+=f'已知 API 用量估算合计 {total_cost:.6f} 元；unknown/pending 保留在 `runtime_data.json`，不能视作零费用。reasoning 已含在 completion 中，不重复累加。BGE/本地推理账单和 GPU 电费未测量。费用按冻结项目价格表逐次计算，非发票；人民币费率已与[DeepSeek 官方模型与价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)核对。\n\n'
    embedding_logs=list((root/'service_logs').rglob('bge.log'))
    embedding_calls=sum(p.read_text(errors='replace').count('POST /v1/embeddings') for p in embedding_logs) if embedding_logs else None
    runtime+=f'表中 LLM 调用与 tokens 包含医生和患者的本地 Qwen/DeepSeek completion。BGE access log 另记录全实验 embedding HTTP 请求 {value(embedding_calls)} 次；当前客户端没有按 run/Session 持久化 embedding usage，因此该部分 tokens 与分场归属为 NA，不混入 completion 的分母。\n\n'
    runtime+='每场真实墙钟时间、提纲、结束原因、turn、调用、token、重试和费用见 [session_runtime.csv](session_runtime.csv)；各 actor/purpose 调用、native history/reset policy 与质量标记见 [runtime_data.json](runtime_data.json)。完整 calls/attempts/validation、患者读入历史、会前会后状态与 Anna 独立 LanceDB 留在原 run 目录。计时包含 native 会前初始化与会后收尾，不只计算对话请求耗时。\n\n'
    slow=sorted((s for s in sessions if s['duration_seconds'] is not None),key=lambda s:s['duration_seconds'],reverse=True)[:5]
    runtime+=table(['最长会谈','CBT 提纲','分钟','D/P turns','结束原因','边界动作'],
        [[NAMES[s['baseline_id']]+' #'+str(s['ordinal']),s['cbt_session_id'],s['duration_seconds']/60,
          f"{s['doctor_turns']}/{s['patient_turns']}",s['reason'],s['transition_action']] for s in slow])+'\n\n'
    runtime+='## 并行与原生机制\n\nQwen3-8B BF16 TP2 原使用 GPU 2/3；BGE-M3 使用独立 GPU 4。重启后 GPU 3 显存不足，恢复使用 GPU 1/2 的同款 TP2，BGE 仍为 GPU 4。服务版本、权重、精度、上下文长度和路由不变；设备与当时其他任务负载变化使耗时比较带有环境混杂。五个生成进程最初同起，3 个不间断完成、2 个末场精确接续；独立 run/history/memory/output，共享 manifest 与成本汇总使用进程锁。资源采样见 `resource_samples.jsonl`；最终释放见 `cleanup_result.json`。\n\n'
    runtime+=f'资源采样 {len(samples)} 次；全阶段峰值 {resource_max}。按阶段分开的统计为 {resource_by_phase}。缺失的 swapped gauge 为 NA；评价期峰值不能归给首次五并行。GPU 上有其他任务，总卡利用率不能归因于本实验。接续后有界流程完成={successful==5}；医生与患者全部无质量标记={complete_quality}；资源释放验收={released}。宿主重启是本轮实际外部故障，不能宣称五并行完整无中断通过。\n\n'
    for r in runs:
        audit=r['native_audit'];purposes=audit['successful_patient_purpose_counts']
        if r['baseline_id']=='patient_psi':
            mechanism=f"原生 response 成功 {purposes.get('patientpsi.response',0)} 次；各场 start messages 长度 {sorted(set(audit['start_message_lengths']))}，只读本场历史。"
        elif r['baseline_id']=='roleplaydoh':
            mechanism='draft/check/refine 各成功 '+str([purposes.get('roleplaydoh.'+p,0) for p in ('draft','check','refine')])+f" 次；每场 messages 从 {sorted(set(audit['start_message_lengths']))} 条重新开始，固定 principles 保留。"
        elif r['baseline_id']=='patientact':
            mechanism='TopicExtraction/Reaction/Behavior/Response/TrustUpdate 成功调用分别为 '+str([purposes.get('patientact.'+p,0) for p in ('TopicExtraction','Reaction','Behavior','Response','TrustUpdate')])+f"；ResistancePattern {purposes.get('patientact.ResistancePattern',0)} 次；全部场初始 trust={sorted(set(audit['start_trust_levels']))}，病例记忆与披露门控保留。"
        elif r['baseline_id']=='mindvoyager':
            mechanism=f"response {purposes.get('mindvoyager.response',0)} 次、QuestionFacilitationAssessment {purposes.get('mindvoyager.QuestionFacilitationAssessment',0)} 次、OpennessAssessment {purposes.get('mindvoyager.OpennessAssessment',0)} 次；每场 turn_count 初始 {sorted(set(audit['start_turn_counts']))}，内部 CCD 可见键初始 {audit['start_visible_internal_keys'][:1]}，hard 难度与回复后 mediator 更新保留。"
        else:
            mechanism=f"complaint chain/style 会前生成各 {purposes.get('anna.generate_complaint_chain',0)}/{purposes.get('anna.analyze_style',0)} 次；emotion_inference/is_recognized/is_need/response 分别 {str([purposes.get('anna.'+p,0) for p in ('emotion_inference','is_recognized','is_need','response')])} 次。原生 Session 重建，既往真实对话、量表报告与独立 {audit['anna_memory_backends']} 持续记忆保留；最长患者请求 {audit['maximum_patient_prompt_tokens']} prompt tokens。"
        runtime+=f"- {r['name']}：{mechanism} 结束原因 {r['close_reasons']}；治疗提纲完成={r['treatment_completed']}；患者 fallback={r['patient_quality'].get('method_fallback_turns') if r['patient_quality'] else 'NA'}；医生模块错误={r['doctor_module_error_count']}。\n"
    runtime+='\n成功 helper 调用可能多于 accepted 回复：重启前已完成但尚未提交整轮的辅助请求保留，恢复时重新执行完整原生链；没有重复提交旧患者发言。实际原生链次数与接受回复数分别报告。\n'
    runtime+='\n## 数据完整性与实际异常\n\n'
    runtime+='`completed` 表示跑完约定的完整有界 multi-session 流程；治疗提纲是否走完单列。遇到 stay 的会谈照常消耗一个物理 Session，12 场后可能仍有提纲未完成，不补第 13 场。所有 accepted transcript、前后态和请求来源均保留；真实 live run 即使存在质量问题也进入评价，并在 input/evaluation manifest 显式标记，不能改称 fixture 或删除。\n\n'
    runtime+='第 10 场 Planner 在部分方法里输出不存在的 `s10_skill_inventory` 等缩写，原校验拒绝其更新并维持既有进度。PatientAct 出现空 `turn_goal` 被原 Judge 的保守 fallback 归一化；这类事件不属于 API 传输失败，但会影响路由质量。修复应针对结构化约束，不能放松到接受任意目标 ID。\n\n'
    runtime+='PatientAct 第 9 场在患者提出“今天先到这里”后，Judge 原始输出多次 `terminate=true`，但 `termination_check_enabled=false` 使归一化结果变为 `false`，随后产生重复告别。这是冻结 DoctorAdapter 的终止门控行为，不能算作患者仍愿意继续，更不能把这些回复当成主动补充的病例材料。原始与归一化决策逐条留存于 doctor_trace；受门槛覆盖的所有请求列表见 runtime_data.json。重复短回复照常保留在评价分母内；本轮完整有界执行与有效临床结束必须分开描述。\n\n'
    runtime+='PatientAct 的空 API content/缺字段由原有重试处理，消耗的调用和 token 都保留；[DeepSeek JSON 模式文档](https://api-docs.deepseek.com/guides/json_mode/)说明空 content 是可能情况，这只能解释现象可能的来源，不能据此断言所有失败的根因。Anna 的一次连接失败恢复后没有采用替代患者/医生发言，该调用 usage 与费用仍为未知。原生高 reasoning 调用、长会谈及终止门控造成的重复告别共同拉长工期；没有为跑通更换底座或省略核心步骤。\n\n'
    for r in runs:
        if r['validation_failure_purpose_counts']:
            runtime+=f"{r['name']} 实际响应校验失败按 purpose：{r['validation_failure_purpose_counts']}；患者原始异常按类型/消息：{r['native_audit']['patient_failure_breakdown']}。\n\n"
    runtime+=f'离线四套评价状态={evaluation.get("status","pending")}，处理错误={evaluation.get("scoring_errors","NA")}；最终评价阶段本地 Judge 调用 {len(judge_calls)} 次、已知 tokens {combined["tokens"]["total"]}，各阶段活跃墙钟合计 {value(evaluation_seconds/60 if evaluation_seconds is not None else None)} 分钟；跨阶段实际跨度 {value(combined["elapsed_seconds"]/60 if combined["elapsed_seconds"] is not None else None)} 分钟另含修改/等待。详见 [evaluation_runtime.json](evaluation_runtime.json)。首次中断评价的调用、tokens 与全部尝试累计另存 [evaluation_attempts.json](evaluation_attempts.json)，未从资源消耗中抹除。评价全部使用 Qwen，不增加 DeepSeek API 费用。\n\n'
    runtime+='\n## 正式 repeats 建议\n\n'+repeat_advice+'\n'
    (output/'BASELINE_RUNTIME_REPORT.md').write_text(runtime)
    report='# 类人验证对比分析报告\n\n'
    report+='五个 baseline 各只有 1 个独立外层 run；0929 G1/G4/G7 各有 5 个历史 run。0929 G1 为 Small Town 渐进式 D CBT，G4 为历史咨询室条件，G7 为去记忆条件；三者在患者公开信息、医生运行时、环境与状态接口上均不能视为新的 observable DoctorAdapter 的严格对照，只作为 historical reference。不同指标保留自身单位、分母、NA 与覆盖，不合成总分；新方法 n=1 不支持方法效应的显著性推断。\n\n'
    report+=f"四套评价状态 {evaluation.get('status','pending')}，处理错误 {evaluation.get('scoring_errors','NA')}；真实数据质量标记见 evaluation_manifest，不剔除 DoctorAdapter 异常或 PatientAct 重复告别，也不把它们描述为合格的严格对照样本。详细数值见 [comparison_metrics.csv](comparison_metrics.csv)。\n\n"
    report+='## PTC / Emotion\n\n复用 PSI-Bench 标签、history 窗口和前 8 个患者 turn 的 JS distance。全场表达标签另存；短于 8 turn 的会谈保留、单报 eligibility，不能补话或拿完整场分布混入 first8。距离越低，仅表示在此表达分布上更接近冻结 ESC reference。\n\n'
    report+=table(['条件','外层 n','first8 场/全部场','PTC JS distance','Emotion JS distance'],[[r['condition'],r['outer_runs'],f"{value(r.get('ptc_eligible_sessions'))}/{value(r.get('ptc_total_sessions'))}",r.get('ptc_distance'),r.get('emotion_distance')] for r in comparison])+'\n\n'
    report+=table(['新方法','PTC 合法标签/应有标签','Emotion 合法标签/应有标签','Emotion 距离状态'],
        [[r['condition'],f"{value(r.get('ptc_label_valid'))}/{value(r.get('ptc_label_expected'))}",
          f"{value(r.get('emotion_label_valid'))}/{value(r.get('emotion_label_expected'))}",r.get('emotion_label_status')]
         for r in comparison if not r['historical']])+'\n\n'
    report+='PTC 标签只允许 P/T/C/F，Emotion 只允许原有九类。若 Judge 输出 shame/uncertainty 等范围外标签，失败原样保存；该条件、该指标的完整 first8 距离为 NA，其他合法指标照常计算。没有把范围外标签人工改类，也没有删除会谈或填补标签。首次评价因原 adapter 全局拒绝一个坏标签而中断；最终 adapter 只增加 NA/coverage 处理，JS 定义、原分类提示词与评分逻辑不变。失败评价与最终评价分别留存。\n\n'
    report+='本轮 PatientAct 的两种距离最低，表明 first8 表达分布最接近 ESC；Anna 的 PTC 距离最高，Emotion 因 1/64 非法标签无法排名。在 Emotion 有效的新方法中 RoleplayDoh 距离最高。PatientAct 的 first8 截窗不覆盖全部后段重复告别，不能由此推断整段会谈质量最高；Anna 只有 8/12 场满足长度要求，覆盖差异也会影响分布。PatientAct 的两种距离低于三组历史值只是描述性现象，历史条件和外层样本数不同。\n\n'
    report+='## Static Profile Recovery\n\n复用 v6 两字段四选一、原文引用和披露判定；正确率保留全部会谈分母，随机水平 0.25。五方法同 repeat/meeting 共用候选安排；历史候选随机安排不同，不能解释为完全配对。\n\n'
    report+=table(['条件','核心正确/全场','核心正确率','有引文支持的正确率','证据覆盖','根源正确/全场','根源正确率'],[[r['condition'],f"{value(r.get('core_n'))}/{value(r.get('core_d'))}",r.get('core_accuracy'),r.get('core_supported_accuracy'),r.get('core_evidence_coverage'),f"{value(r.get('root_n'))}/{value(r.get('root_d'))}",r.get('root_accuracy')] for r in comparison])+'\n\n'
    report+=table(['条件','事件完整披露场','部分披露场','根源答对但无患者事件证据'],[[r['condition'],r.get('root_event_disclosed'),r.get('root_event_partial'),r.get('root_correct_without_event')] for r in comparison])+'\n\n'
    report+='有引文支持的核心恢复：Patient-Ψ、RoleplayDoh、Anna 并列 5/12，PatientAct、MindVoyager 并列 4/12，仅差一场；PatientAct 原始 5/12 中有一场缺少支持证据。根源四选一 Anna 最高 4/12，但这四场均没有患者完整事件证据，所有新方法完整根源事件披露均为 0，不能解释为事件恢复最强。历史 G7 核心 29/60 最高、G4 根源 23/60 最高；这些会谈并非独立患者，也不是与新方法严格配对的对照。\n\n'
    report+='## Longitudinal Case Fidelity\n\n复用既有患者原子命题提取、事实/NLI 判断和 earlier-patient-claims prior。历史主表使用 source-audited 正式结果，G1/G7 包含小镇非 CBT 场景，G4 只有 CBT；新数据咨询专用，cbt↔resident 指标为 NA。新结果是机器判定，历史主结果已经做过来源复核，审计层级也有差异。零矛盾而覆盖极低不能证明病例稳定，也不能据此排首名。\n\n'
    report+=table(['条件','审计层级','患者 turns','claims','稳定事实矛盾 n/d','跨 Session 矛盾 n/d','稳定事实 coverage n/d'],[[r['condition'],r.get('long_audit_tier'),r.get('long_turns'),r.get('claims'),f"{value(r.get('stable_contradiction_n'))}/{value(r.get('stable_contradiction_d'))}",f"{value(r.get('cross_session_n'))}/{value(r.get('cross_session_d'))}",f"{value(r.get('fact_coverage_n'))}/{value(r.get('fact_coverage_d'))}"] for r in comparison])+'\n\n'
    report+=table(['条件','supported','plausible extension','unsupported','contradiction','处理错误','提取 fallback'],
        [[r['condition'],*[(r.get('long_labels') or {}).get(k) for k in ('supported','plausible_extension','unsupported','contradiction')],
          r.get('long_errors'),r.get('long_extraction_fallbacks')] for r in comparison])+'\n\n'
    report+='五方法只提取到 0–4 条 claims，稳定事实覆盖全部为 0/4；PatientAct 299 条患者回复却没有可评分 claim。这个结果显示当前材料/提取流程的信息覆盖不足，无法判断哪种方法病例保真度更好。新 adapter 的提取 fallback 从全部逐 turn 缓存核实为 0，不由“处理错误=0”代推；成功解析并不保证提取内容有效或完整。\n\n'
    report+='单独的原文核查：Patient-Ψ 唯一 unsupported 项 T0085C2 将“当时是删了，还是发了？”提取为“患者删除了消息”；源文本是在提议今后的记录方式，并未断言已经删除。这是一次疑问/计划被当作事实的提取问题，不能据此认定 Patient-Ψ 编造病例或比其他方法更差。主表保留原机器分数，核查说明与机器结果分开，不暗中改标签。原 claim 与源 transcript 指针见 `evaluation/judge_v2/longitudinal/patient_psi_r01_5e0b85fc76/claims.jsonl`。\n\n'
    machine={r['group']:r for r in read(root/'historical_reference/longitudinal_machine.json',{}).get('groups',[])}
    if machine:
        report+='原正式机器版同时保留，避免把来源复核修正误当成方法差异：\n\n'
        report+=table(['历史条件','机器版 supported/plausible/unsupported/contradiction','机器版稳定矛盾 n/d','机器版跨场矛盾 n/d','提取 fallback'],
            [[g,'/'.join(value(machine[g].get(k)) for k in ('supported','plausible_extension','unsupported','contradiction')),
              f"{machine[g].get('stable_fact_contradiction_rate_n')}/{machine[g].get('stable_fact_contradiction_rate_d')}",
              f"{machine[g].get('cross_session_contradiction_rate_n')}/{machine[g].get('cross_session_contradiction_rate_d')}",
              machine[g].get('extraction_fallbacks')] for g in ('G1','G4','G7')])+'\n\n'
    report+='## State–Expression Conformity\n\n复用原命题化、consistent/partial/not_observable/contradicted、逐字引文核验和窗口汇总。原话加权分在可观察消息内按 1/0.5/0 计分，NA 排出该条件分母并单报。新输入按 accepted patient message 绑定最终真实 response 请求；不用医生 tracker、评价真值、post-response state 或 mediator 更新。Anna 使用当前情绪/主诉 reminder（排除检索到的旧场信息）；PatientAct 使用当前 reaction 文字。Patient-Ψ/RoleplayDoh 只有固定 T0 画像，MindVoyager 的 mask/openness 控制和可见 T0 CCD 也不是本审计所需的当前心理命题；三者保留真实话语与来源覆盖，动态状态评分为 NA。NA 表示状态源不具备，不表示方法类人性更差，不将固定画像改造为新代理指标。\n\n'
    report+=table(['条件','accepted','心理前态对齐','状态源缺失','可命题化','observable/judged','句内 NA','矛盾','回复加权分','窗口均分'],[[r['condition'],r.get('state_accepted'),r.get('state_aligned'),r.get('state_source_unavailable'),r.get('state_operationalizable'),f"{value(r.get('state_observable'))}/{value(r.get('state_judged'))}",r.get('state_na'),r.get('state_contradicted'),r.get('state_conformity'),r.get('state_window_conformity')] for r in comparison])+'\n\n'
    report+=table(['条件','fully consistent','partially consistent','负对照可比较/候选','胜/平/负'],
        [[r['condition'],r.get('state_full'),r.get('state_partial'),
          f"{value((r.get('state_negative_control') or {}).get('comparable_pairs'))}/{value((r.get('state_negative_control') or {}).get('pairs'))}",
          '/'.join(value((r.get('state_negative_control') or {}).get(k)) for k in ('win','tie','loss'))] for r in comparison])+'\n\n'
    report+='0929 G1 表中使用原正式 60 CBT 会谈的既有判定子集：656 accepted、643 judged、295 observable；原全场正式审计另为 813 accepted、791 judged、358 observable。全场负向对照 30 候选仅 7 对可比较，0 胜/7 平/0 负，不证明阶段特异性。CBT 子集不挪用全场负对照；G4/G7 没有对应状态审计，保持 NA。\n\n'
    report+='图中 State coverage 统一为 observable/accepted：Anna 49/115、PatientAct 11/299、历史 G1 CBT 295/656；表内 observable/judged 保留另一个条件分母，两者不混用。来源缺失的三种方法覆盖为 0，conformity 分数仍为 NA。Anna 负对照 28 个候选只有 6 对可比较，0 胜/6 平/0 负；PatientAct 无可比较负对照。\n\n'
    if selection.get('state_override_output'):
        report+='最终 State 使用独立 state_v3：原 V3 的“裁去第一句起点背景”规则会把 Anna 的单句当前心理前态裁空，adapter 因此提供原文 psychological_focus。历史 V3 没有该字段时仍用原规则；命题化提示词、标签、引文验证和分数公式均保持原样。初版 State 及所有旧判定保留，另外三项直接保留 judge_v2 的完整结果。\n\n'
    native_states=[r for r in comparison if not r['historical'] and r.get('state_conformity') is not None]
    if native_states:
        report+='具备真实心理前态且有可观察判定的方法为 '+ '、'.join(
            f"{r['condition']}：分数 {r['state_conformity']:.3f}，observable/accepted={r['state_observable']}/{r['state_accepted']}（{r['state_observable']/r['state_accepted']:.1%}）"
            for r in native_states)+'。分数只覆盖上述 observable 消息，不能代表其余 NA 话语；三种缺状态源的方法无法评出高低。Anna/PatientAct 的情绪或 reaction 前态与历史 V3 complaint stage 粒度不同，分数差异和零矛盾不能证明阶段特异性或支持整体方法排名。\n\n'
    report+='## 结论与论文使用范围\n\n'
    for key,description,higher in [('ptc_distance','PTC 表达分布接近 ESC',False),('emotion_distance','Emotion 表达分布接近 ESC',False),
        ('core_supported_accuracy','有证据支持的核心信念恢复',True),('root_accuracy','主诉根源四选一恢复',True)]:
        values=[r for r in comparison if not r['historical'] and r.get(key) is not None]
        if values:
            order=sorted(values,key=lambda r:r[key],reverse=higher)
            best=[r['condition'] for r in order if abs(r[key]-order[0][key])<1e-9]
            worst=[r['condition'] for r in order if abs(r[key]-order[-1][key])<1e-9]
            if abs(order[0][key]-order[-1][key])<1e-9:
                report+=f"- {description}：五方法本轮同为 {order[0][key]:.3f}，没有可排序的差异。\n"
            else:
                report+=f"- {description}：本轮较好为 {'、'.join(best)}（{order[0][key]:.3f}），较弱为 {'、'.join(worst)}（{order[-1][key]:.3f}）。这是单次描述，需同时读取上述 coverage/披露分母；并列保持并列。\n"
    report+='\nLongitudinal 的矛盾率必须结合 claims、可比较 prior 与事实 coverage；零矛盾且分母很小或为零，不能排为最佳。State 项只比较具备当前心理前态的原生记录，固定画像/遮罩的 NA 不进入优劣排序。历史 G1/G4/G7 的分差可能来自 Small Town 生活场景、会谈长度、信息可得性和候选安排，不能归因于患者方法本身。\n\n'
    report+='**当前结果不足以支持论文主实验的稳定方法排名或真人真实性结论。** 单病例、每方法 n=1、同一 Qwen Judge 与历史条件差异限制推断；可用于运行预算、机制检查和正式重复实验可行性。\n\n'+repeat_advice+'\n\n'
    report+='图表采用紧凑四套指标面板；不生成 by_repeat、全阶段单图、显著性排名或总类人分数图。新数据只有单 repeat，历史条件不同，以上扩图不能增加独立证据。\n'
    if chart: report+='\n![四套指标与各自覆盖](figures/baseline_humanlike_comparison.png)\n'
    (output/'HUMANLIKENESS_COMPARISON_REPORT.md').write_text(report)
    return {'runs':runs,'comparison':comparison}
