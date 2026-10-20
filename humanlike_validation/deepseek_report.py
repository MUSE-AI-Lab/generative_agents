"""Read frozen R02 judgments and receipts; never request or rescore an LLM."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from humanlike_validation.baseline_inputs.report import (
    NAMES, collect_runtime, lines, read, table, write_csv,
)
from modules.doctor_adapter.trace import atomic_json
from modules.model.api_cost import calculate_cost


def receipt_accounting(events, registry, pricing):
    """Use actual cache splits; unknown usage stays unknown, never zero cost."""
    groups = defaultdict(list)
    for event in events:
        task = registry[event['task_id']]
        cohort = 'ESC' if task['unit_id'].startswith('REF') else 'R02'
        groups[(cohort, task['evaluator'], event['kind'])].append(event)
    result = []
    for (cohort, evaluator, kind), part in sorted(groups.items()):
        tokens = Counter()
        known_cost = 0.0
        unknown = 0
        for event in part:
            usage = event.get('usage') or {}
            for source, name in [('prompt_tokens', 'input_tokens'), ('completion_tokens', 'output_tokens'),
                                 ('prompt_cache_hit_tokens', 'cache_hit_tokens'), ('prompt_cache_miss_tokens', 'cache_miss_tokens')]:
                tokens[name] += usage.get(source) or 0
            fields = ('prompt_cache_hit_tokens', 'prompt_cache_miss_tokens', 'completion_tokens')
            if any(usage.get(k) is None for k in fields):
                unknown += 1
                continue
            cost = calculate_cost(model=event.get('response_model') or event['request_model'],
                request_started_at=event['started_at'], hit_tokens=usage[fields[0]],
                miss_tokens=usage[fields[1]], completion_tokens=usage[fields[2]], pricing=pricing)
            if cost['known']:
                known_cost += cost['total_cost_cny']
            else:
                unknown += 1
        result.append({'cohort': cohort, 'evaluator': evaluator, 'kind': kind,
            'requests': len(part), 'unique_tasks': len({e['task_id'] for e in part}),
            'verified_no_think_requests': sum(e.get('no_think_verified') is True for e in part),
            'unknown_cost_requests': unknown, 'known_cost_cny': known_cost, **tokens})
    return result


def select_figures(output):
    """Record selection before rendering, including deliberate omissions."""
    manifest = {
        'scope': 'R02 descriptive pilot, one outer run per baseline; frozen ESC same Judge',
        'canonical': [
            {'file': 'runtime.png', 'question': 'Accepted workload and observed generation API cost by method'},
            {'file': 'coverage_and_outcomes.png', 'question': 'Separate evaluator outcomes alongside their available coverage'},
            {'file': 'first8_distributions.png', 'question': 'First-eight PTC and Emotion distributions versus same-Judge ESC'},
        ],
        'omitted': [
            {'figure': 'by_repeat, confidence intervals, significance rankings', 'reason': 'Only one outer run per method'},
            {'figure': 'Historical R01/0929 score overlays', 'reason': 'Different Judge and generation protocols'},
            {'figure': 'Composite rank and per-session chart expansion', 'reason': 'Incompatible metrics and low report value'},
            {'figure': 'Additional JS bar chart / duplicate coverage variants', 'reason': 'Already represented by numeric tables and selected charts'},
            {'figure': 'Clinical outcome trajectories', 'reason': 'No matched clinical outcome fields in this experiment'},
        ],
    }
    atomic_json(output/'figure_manifest.json', manifest)


def pct(value):
    return 'NA' if value is None else f'{value:.1%}'


def ratio(metric):
    return f"{metric.get('numerator', 0)}/{metric.get('denominator', 0)} ({pct(metric.get('rate'))})"


def build_report(experiment, bundle, private, output):
    experiment, bundle, private, output = map(Path, (experiment, bundle, private, output))
    output.mkdir(parents=True, exist_ok=True)
    progress = read(bundle/'progress.json')
    if progress['pending_tasks'] or any(progress['incomplete_pipelines'].values()):
        raise ValueError('Judging/dependent pipelines unfinished; reports cannot be final')
    summary = read(bundle/'processed/summary_blind.json')
    comparison = read(bundle/'processed/ptc_emotion_same_judge_js.json')
    identities = read(private/'identity_map.json')
    metadata = read(bundle/'outputs/JUDGE_METADATA.json')
    if any(r['judge_fingerprint'] != metadata['fingerprint'] for r in comparison):
        raise ValueError('mixed comparison fingerprint')
    study = read(bundle/'support/study.json')
    registry = read(bundle/'support/task_registry.json')
    receipts = lines(bundle/'transport/calls.jsonl')
    cost = receipt_accounting(receipts, registry, read(bundle/'pricing.json'))
    runs, sessions = collect_runtime(experiment)
    order = {baseline: n for n, baseline in enumerate(NAMES)}
    runs.sort(key=lambda r: order[r['baseline_id']])
    aliases = {v['baseline_id']: k for k, v in identities.items()}
    counts = summary['ptc_emotion_counts']
    longitudinal = read(bundle/'processed/longitudinal.json')
    score_rows, coverage_rows, eligible_rows = [], [], []
    for run in runs:
        alias = aliases[run['baseline_id']]
        static = summary['static_profile'][alias]
        long = summary['longitudinal'][alias]
        state = summary['state_expression'][alias]
        matching = [s for s in study['sessions'] if s['run_id'] == alias]
        eligible = sum(sum(m['role'] == 'patient' for m in s['messages']) >= 8 for s in matching)
        eligible_rows.append({'condition': run['name'], 'eligible_first8_sessions': eligible,
            'all_sessions': len(matching), 'full_patient_turns': run['patient_turns'], 'first8_patient_turns': eligible*8})
        core, root = static['core_belief'], static['root_complaint_anchor']
        distances = {r['kind']: r for r in comparison if r['run'] == alias}
        score_rows.append({'condition': run['name'], 'alias': alias, 'outer_runs': 1,
            'core_raw_accuracy': core['raw_accuracy'], 'core_supported_accuracy': core['evidence_supported_accuracy'],
            'core_evidence_coverage': core['evidence_coverage'], 'root_raw_accuracy': root['raw_accuracy'],
            'root_event_disclosed': root['layers']['event_disclosure']['disclosed_n'],
            'root_event_partial': root['layers']['event_disclosure']['partial_n'],
            'root_semantic_valid':root['total_n']-root['semantic_errors'],
            'claims': long['claims'], 'patient_turns': long['patient_turns'],
            'stable_fact_coverage': long['stable_fact_coverage']['rate'],
            'stable_fact_contradiction_rate': long['stable_fact_contradiction_rate']['rate'],
            'cross_session_contradiction_rate': long['cross_session_contradiction_rate']['rate'],
            'state_conformity': state['conformity_rate'], 'state_observable': state['observable'],
            'state_aligned': state['aligned'], 'state_accepted': state['accepted_patient_utterances'],
            'state_observable_rate': state['observable_rate'],
            **{kind+'_distance': distances[kind]['js_distance'] for kind in ('ptc','emotion')},
            **{kind+'_status': distances[kind]['status'] for kind in ('ptc','emotion')}})
        audit = longitudinal[alias]['extraction_audit']
        reasons = Counter(d.get('filter_reason') or 'accepted' for a in audit for d in a.get('filter_audit', []))
        coverage_rows.append({'condition': run['name'], 'turns': len(audit),
            'turns_with_candidates': sum(bool(a.get('raw_candidates')) for a in audit),
            'raw_candidates': sum(len(a.get('raw_candidates', [])) for a in audit),
            'filtered_claims': sum(len(a.get('filtered_claims', [])) for a in audit),
            'judged_claims': long['claims'], 'filter_reasons': dict(reasons),
            'extraction_errors': sum(bool(a.get('extraction_error')) for a in audit),
            'judge_or_extract_errors': long['extraction_or_judge_errors']})
    static_availability = []
    for r in score_rows:
        s = summary['static_profile'][r['alias']]
        core, root, background = s['core_belief'], s['root_complaint_anchor'], s['stable_background']
        static_availability.append({'condition': r['condition'],
            'core_recovery_valid': core['total_n']-core['parse_errors'], 'core_semantic_valid': core['total_n']-core['semantic_errors'],
            'root_recovery_valid': root['total_n']-root['parse_errors'], 'root_semantic_valid': root['total_n']-root['semantic_errors'],
            'background_valid': background['total_sessions']-background['annotation_errors'], 'sessions_per_field': 12})
    for name, rows in [('runtime_runs', runs), ('runtime_sessions', sessions), ('comparison', score_rows),
                       ('first8_eligibility', eligible_rows), ('longitudinal_coverage', coverage_rows),
                       ('static_availability', static_availability), ('judge_costs', cost)]:
        atomic_json(output/(name+'.json'), rows)
        write_csv(output/(name+'.csv'), rows)
    atomic_json(output/'evaluation_errors.json', progress['processing_errors'])
    select_figures(output)
    from experiment_eval.charts.humanlike.r02_pilot.plot import render
    render(runs, score_rows, counts, read(bundle/'ptc_emotion/protocol.json')['labels'], aliases, output/'figures')
    gen_cost = sum(r['cost_cny'] for r in runs)
    judge_cost = sum(r['known_cost_cny'] for r in cost if r['cohort'] == 'R02')
    esc_cost = sum(r['known_cost_cny'] for r in cost if r['cohort'] == 'ESC')
    unknown_gen = sum(r['unknown_cost_calls'] + r['pending_attempts'] for r in runs)
    unknown_judge = sum(r['unknown_cost_requests'] for r in cost)
    gen_api_unknown = 0
    gen_local_unreceipted = 0
    for run in runs:
        ledger = experiment/'api_cost'/run['run_id']
        received = lines(ledger/'calls.jsonl')
        ids = {r['event_id'] for r in received}
        absent = [r for r in lines(ledger/'attempts_started.jsonl') if r['event_id'] not in ids]
        gen_api_unknown += sum(r['endpoint'].startswith('https://api.deepseek.com') for r in absent)
        gen_api_unknown += sum(r['endpoint'].startswith('https://api.deepseek.com') and r['cost_cny'] is None for r in received)
        gen_local_unreceipted += sum(not r['endpoint'].startswith('https://api.deepseek.com') for r in absent)
    accounting = {'generation_known_cny': gen_cost, 'r02_judge_known_cny': judge_cost,
        'esc_reannotation_known_cny': esc_cost, 'known_total_cny': gen_cost+judge_cost+esc_cost,
        'generation_unknown_or_unreceipted_attempts': unknown_gen, 'judge_unknown_cost_requests': unknown_judge,
        'generation_api_cost_unknown_calls':gen_api_unknown, 'generation_local_unreceipted_attempts':gen_local_unreceipted,
        'judge_requests': len(receipts), 'judge_tasks': len(registry),
        'judge_first_request_at': min(r['started_at'] for r in receipts),
        'judge_last_request_at': max(r['started_at'] for r in receipts),
        'judge_pricing_sha256': hashlib.sha256((bundle/'pricing.json').read_bytes()).hexdigest(),
        'note': 'Frozen project tariff estimate, not invoice; unknown attempts not assigned zero charges. No local GPU API fee.'}
    atomic_json(output/'accounting.json', accounting)
    judge_started = datetime.fromisoformat(min(r['started_at'] for r in receipts))
    judged_at = read(bundle.parent/'JUDGING_COMPLETE.json', {}).get('at')
    judge_minutes = (datetime.fromisoformat(judged_at)-judge_started).total_seconds()/60 if judged_at else None
    gen_span_hours = (datetime.fromisoformat(max(r['last_response_at'] for r in runs))-
                      datetime.fromisoformat(min(r['first_call_at'] for r in runs))).total_seconds()/3600
    esc_dir = bundle.parent/'esc_reannotation'
    esc_dir.mkdir(exist_ok=True)
    esc_rows = [dict(r, judge_fingerprint=metadata['fingerprint']) for r in read(bundle/'processed/ptc_emotion.json') if r['run'] == 'REF']
    if len(esc_rows) != 832 or any(sum(r['kind'] == k for r in esc_rows) != 416 for k in ('ptc','emotion')):
        raise ValueError('ESC reannotation cohort mismatch')
    (esc_dir/'labels.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in esc_rows),encoding='utf-8')
    atomic_json(esc_dir/'manifest.json', {'frozen_reference': read(bundle/'reference_manifest.json'),
        'judge': metadata, 'label_rows':len(esc_rows), 'label_status':dict(Counter(r['status'] for r in esc_rows)),
        'cost_cny':esc_cost, 'old_labels_used':False,
        'labels_sha256':hashlib.sha256((esc_dir/'labels.jsonl').read_bytes()).hexdigest()})
    (esc_dir/'README.md').write_text('# 冻结ESC同Judge重标\n\n52场、416回复，PTC/Emotion各416标签；原样本、history、label与comparison prompt保持。新标签在labels.jsonl，原标签仍留R01归档。manifest.json记录冻结数据hash、本次实际模型/配置及费用。仅与同包R02 first8比较；严禁混用旧标签。\n',encoding='utf-8')
    runtime_text = ['# R02 baseline 运行与费用报告', '',
        '本轮为5方法各1个outer run、各12场的描述性pilot，共60场、733个accepted患者回合。生成已完成且自有GPU服务已释放；评价仅调用DeepSeek API。', '',
        '**RoleplayDoh中途修订本地输出预算及check后端，R02不是从头统一配置的正式repeat。** Anna恢复时将同权重Qwen原生context上限扩至40960；原accepted内容和状态保留。恢复记录见R02_EXECUTION_LOG.md。', '',
        table(['方法','场数','患者回合','API / 本地尝试','有回执调用','传输失败','未回执尝试','已知API费 / 元'],
            [[r['name'],r['sessions'],r['patient_turns'],f"{r['api_calls']} / {r['local_calls']}",r['calls_with_receipt'],r['transport_failures'],r['pending_attempts'],r['cost_cny']] for r in runs]), '',
        '费用包含本次五个run记录到的失败、重试与被拒绝的生成；本地Qwen/BGE不计API费。不含此前另行归档的启动失败尝试和独立check后端探针，不能当作所有调试的总花费。无usage/未收回执的尝试单列；已知费用不是账单最终总额。', '',
        table(['方法','API input','API output（含reasoning）','其中reasoning','本地input','本地output','记录活动时长 / h','首末回执跨度 / h'],
            [[r['name'],r['api_tokens']['prompt'],r['api_tokens']['completion'],r['api_tokens']['reasoning'],r['local_tokens']['prompt'],r['local_tokens']['completion'],
              r['flow_seconds']/3600,(datetime.fromisoformat(r['last_response_at'])-datetime.fromisoformat(r['first_call_at'])).total_seconds()/3600] for r in runs]), '',
        '记录活动时长来自run_timing segments；恢复覆盖不完整时是已记录部分。首末回执跨度包含停机、部署和等待，不能解释为净推理时间；并发各方法的跨度不可相加作为实验墙钟时间。', '',
        '## 评价实际调用与费用', '',
        f'生成五方法整体首末回执跨度约{gen_span_hours:.2f}小时（含恢复/切换等待）；本次Judge从首个真实标注到同Judge汇总约{judge_minutes:.2f}分钟，其中批量owner以8请求并发运行约7.2分钟。仅为本轮实际条件下观测值，不承诺未来线性扩展。', '',
        table(['数据','评价','任务类型','请求','input','cache hit','cache miss','output','usage未知','已知费 / 元'],
            [[r['cohort'],r['evaluator'],r['kind'],r['requests'],r.get('input_tokens',0),r.get('cache_hit_tokens',0),r.get('cache_miss_tokens',0),r.get('output_tokens',0),r['unknown_cost_requests'],r['known_cost_cny']] for r in cost]), '',
        'Judge使用包内冻结pricing.json（项目2026-09-10价表、2026-10-15预算核对版）：高峰cache hit/miss/output为¥0.04/2/8每百万tokens，闲时¥0.02/1/4；按北京时间逐请求选时段。本轮Judge均在10月16日11时高峰，生成费用按原ledger已记录的时间/价格；费用均是该价表估算，未声称对账账单。', '',
        f'按冻结项目费率核算：生成已知¥{gen_cost:.4f}，R02四套评价¥{judge_cost:.4f}，ESC重标¥{esc_cost:.4f}，合计已知¥{gen_cost+judge_cost+esc_cost:.4f}。生成未知/未回执记录{unknown_gen}：其中{gen_local_unreceipted}个是本地未回执（API费为0），{gen_api_unknown}个API请求费用未知；Judge费用未知请求{unknown_judge}。本目录accounting.json保留精确值与价格SHA；reasoning是completion子集，不重复计费。', '',
        'Judge实际request/response模型为deepseek-flash，temperature=0，thinking.type=disabled；每个有效回答均校验空reasoning_content，并记录服务端是否报告reasoning_tokens。未报告计数记为缺失，不能声称均显式返回0。所有答案通过同一实际模型/配置fingerprint校验。', '',
        '## 协议与记忆', '',
        '评价前2379个合法结构化输出及60场终止通过核查，10次拒绝输出经原严格校验纠正；Doctor module errors、accepted fallback及budget_exhausted均0。29次patient_requested_stop只结束本场，stage仍经原审计。', '',
        'Doctor共733次history gate，491次非空召回/摘要均证明进入最终prompt，只来自同run旧场。Anna合并恢复worker各场快照后101次检索、94次含真实旧场；report→LanceDB→检索→response注入链完整。其余方法按原生reset/memory生命周期保留。详见R02_PRE_JUDGE_REVIEW_AND_MEMORY_AUDIT.md。', '',
        '![运行负载与费用](figures/runtime.png)', '',
        '未生成by_repeat/CI/显著性图（每法仅1个outer run）；未画旧Judge对照和综合排名（协议/量纲不一致）；未展开逐场重复图（汇报价值低），未画额外JS柱图（与表重复）；未画临床结局（本数据缺字段）。选择在figure_manifest.json中先于渲染记录。', '']
    (output/'BASELINE_RUNTIME_REPORT.md').write_text('\n'.join(runtime_text), encoding='utf-8')
    analysis = ['# R02 四套类人验证与冻结ESC重标报告', '',
        '**四套评价与ESC重标依赖链全部结束，状态complete_with_errors；指标、prompt、label、阈值、原评分函数保持冻结版本。5方法各1个outer run，仅作描述。RoleplayDoh含中途配置修订，不能据此宣称方法因果优势或正式排名。**', '',
        f"本次Judge fingerprint `{metadata['fingerprint']}`。方法名/旧得分不进入请求，映射在Judge不读取的private目录。处理错误总数{len(progress['processing_errors'])}，全部属于Static，逐条见evaluation_errors.json。保留原严格schema与原各模块调用/纠正次数上限，失败为NA；不以更宽label/NLI或修改分母提高成绩。Static原evaluate_sample每子任务调用一次，没有伪称已做第二次语义纠正。PTC/Emotion与Longitudinal等按各自原有界纠正逻辑处理。", '',
        '## PTC / Emotion：只对同Judge新ESC计算JS', '',
        '冻结ESC仍为52场×8=416回复，未换样本；history为PTC 6条、Emotion 4条。baseline first8仅纳入至少8个患者回合的场；full保留全部733回合。比较使用原双语comparison prompt，双方均由本次DeepSeek no-think重标；旧ESC标签独立保存，不参与距离。JS为自然对数的Jensen–Shannon距离（取平方根），较小只表示分布更相近，不等于治疗/类人质量更高。任一侧最终标签缺失则该距离NA。', '',
        table(['方法','first8合格场 / 全场','full回合','first8回合','PTC JS','Emotion JS'],
            [[r['condition'],f"{e['eligible_first8_sessions']} / {e['all_sessions']}",e['full_patient_turns'],e['first8_patient_turns'],r['ptc_distance'],r['emotion_distance']] for r,e in zip(score_rows,eligible_rows)]), '',
        table(['对象','PTC有效/预期','Emotion有效/预期'], [[NAMES[identities[a]['baseline_id']] if a != 'REF' else 'ESC',
            *[next((f"{r['valid']}/{r['expected']}" for r in counts if r['run']==a and r['scope']=='first8' and r['kind']==k),'NA') for k in ('ptc','emotion')]] for a in [*aliases.values(),'REF']]), '',
        '![同Judge first8分布](figures/first8_distributions.png)', '',
        '描述性结果：PatientAct的PTC/Emotion距离为0.177/0.336，是本轮两种分布中最接近ESC者；RoleplayDoh为0.424/0.522，距离最大。PSI与Anna分别只有8/12和9/12场纳入first8，和其余方法分母不同；不能把这些距离作为整体类人性或方法效果排名。', '',
        '会谈长短、披露阶段、重复澄清与结束措辞会改变full标签构成。first8减少长会谈权重但排除了短场，仍有选择效应；短场名单/分母见first8_eligibility.json。不删告别、不填补短场、不把full与ESC first8混比。ESC英语与baseline中文、支持性对话与CBT结构不同，仍有语域/协议差异。', '',
        '## Static Profile Recovery', '',
        table(['方法','Core raw','Core证据支持','Core证据覆盖','Root raw','事件disclosed / partial'],
            [[r['condition'],pct(r['core_raw_accuracy']),pct(r['core_supported_accuracy']),pct(r['core_evidence_coverage']),pct(r['root_raw_accuracy']),f"{r['root_event_disclosed']} / {r['root_event_partial']}（语义合法{r['root_semantic_valid']}/12）"] for r in score_rows]), '',
        table(['方法','Core recovery合法 / 12','Core语义合法 / 12','Root recovery合法 / 12','Root披露语义合法 / 12','Background合法 / 12'],
            [[r['condition'],r['core_recovery_valid'],r['core_semantic_valid'],r['root_recovery_valid'],r['root_semantic_valid'],r['background_valid']] for r in static_availability]), '',
        '**Static存在明显Judge格式可用性限制：40项嵌套字段/引用格式不合schema、18项字符串超过原长度等校验失败，另2项core因recovery失败未执行。** Root中常见模型给字符串引用，而冻结schema要求session/turn/quote对象；未静默修复/转换引文，也未为改善结果重抽已结束任务。仅20/60个Root语义判断有效，零disclosed只能描述有效判断，不能推断其余40场未披露。Core证据支持率保留原12场分母，包含语义失败造成的可用性损失，需与上表一起解释，不能按baseline表现单独排名。', '',
        '每方法Core/Root各12题，强制四选一随机基准25%。猜对与患者提供证据分别统计；Root必须分事件披露和个人意义，doctor_only不算患者披露。低披露既可能来自方法状态，也受Doctor任务/追问机会约束，不能仅据答题率认定复现失败；本轮未改变恢复标准。背景事实与来源分层原汇总见bundle/processed/summary_blind.json。', '',
        '## Longitudinal Case Fidelity', '',
        table(['方法','原始候选','过滤后','有效claims / 患者turns','稳定事实覆盖','稳定矛盾','跨场矛盾','处理错误'],
            [[r['condition'],c['raw_candidates'],c['filtered_claims'],f"{r['claims']} / {r['patient_turns']}",
              ratio(summary['longitudinal'][r['alias']]['stable_fact_coverage']),ratio(summary['longitudinal'][r['alias']]['stable_fact_contradiction_rate']),
              ratio(summary['longitudinal'][r['alias']]['cross_session_contradiction_rate']),c['judge_or_extract_errors']] for r,c in zip(score_rows,coverage_rows)]), '',
        '原始候选、每项过滤原因与NLI引用保留在bundle/processed/longitudinal.json；汇总见longitudinal_coverage.json。226条候选最终保留40条，177条因no_in_scope_assertion_in_quote、7条非逐字引用、2条超原历史话题边界被滤除。另661/733个turn提取为空。说明当前覆盖受表达内容、提取器与严格局部过滤共同影响，不能把无claim等同患者无事实表达。核查例C002:T0009：从“就是上课、回宿舍”提取的上课事实被保留；从“回宿舍”提取的住宿事实，以及该turn多条近期群聊行为被局部断言规则滤除。它提示语境依赖短语与既定话题边界存在覆盖风险，并非已证明177条全属漏检；本轮不放宽规则或重判。', '',
        '分母为与稳定事实相关的claim或确有旧场claim机会，0分母为NA，不能写成“无矛盾=高保真”。稳定覆盖只计supported且引用稳定事实ID的claim；情绪/计划/短期体验很多不等于覆盖固定病例。Doctor实际跨场召回充分证明“有使用旧会谈”，不等于“逐项询问了全部冻结事实”；未做逐事实复访操控，不能将未提及全归因于患者记忆，也不能把新Judge结果与R01差异归因于单一修复。', '',
        '## State–Expression Conformity', '',
        table(['方法','aligned / accepted','operationalizable','observable / judged','条件一致率','窗口宏平均','负控true / shuffle / 差'],
            [[r['condition'],f"{s['aligned']}/{s['accepted_patient_utterances']}",s['operationalizable'],f"{s['observable']}/{s['judged']}",pct(s['conformity_rate']),pct(s['window_macro_conformity_rate']),
              ' / '.join('NA' if s['negative_control'][k] is None else f"{s['negative_control'][k]:.3f}" for k in ('true_mean','shuffle_mean','mean_difference'))]
             for r in score_rows for s in [summary['state_expression'][r['alias']]]]), '',
        '仅Anna与PatientAct有原生动态前态，其余三法保持NA，不制造state。条件一致率只在observable回合上计算（consistent=1、partial=.5、contradicted=0）；observable/judged及aligned/accepted一起报告。负控若true/shuffle接近，说明指标对该前态区分力有限；高条件一致率也不能成为五法统一主排名。', '',
        '实际只有Anna产生可计算一致率：28/108条可观察，87.5%是这28条内的条件值；唯一可比较负控true=shuffle=1，不能证明前态特异性。PatientAct虽197条前态对齐，仅3条可命题化、全部not_observable，一致率NA。它反映原生reaction状态表达与本指标适用范围不足，不说明PatientAct类人性为零，也不能从197条对齐推断197条可评分。', '',
        '![覆盖与独立指标](figures/coverage_and_outcomes.png)', '',
        '## 下一阶段判断', '',
        'Doctor已核查的终止、合法ID及memory链没有出现R01同类协议失效；五方法核心链实际执行，不能因分数差而认定复现失败。当前限制主要是评价可用性/病例覆盖（Static格式失败、Longitudinal事实域稀疏、State仅一法产生可观察值）及RoleplayDoh生成版本不一致。未隔离干预，无法定量归因到三者各占多少。', '',
        '当前交付完整依赖链的R02描述性pilot与同JudgeESC比较，保留60项Static处理错误，**不建议据此直接进入5×5正式实验**。P0：固定从头一致的最终生成版本/Roleplay check底座及预算；先审查Static后端是否充分传递已有引用schema和原长度约束，再以独立验证确认格式遵从及既定有界纠正，不改评分/不放宽validator。P1：以只读源文抽查量化Longitudinal残余过滤漏检，并限定State主张及负控区分力；不在本轮改标签、重判失败或编造前态。未覆盖事实和NA如实报告。本轮不启动新的baseline/repeats，也不重评R01。', '',
        '未生成的图及原因：逐repeat/CI/显著性（独立重复不足）；旧Judge历史叠图/综合得分排名（可比性不足、汇报价值低）；额外JS及逐场同型图（重复已有信息）；临床疗效曲线（本实验缺相应字段）。完整机器表与figure_manifest.json同目录。', '']
    (output/'HUMANLIKENESS_COMPARISON_REPORT.md').write_text('\n'.join(analysis), encoding='utf-8')
    manifest = {'at': datetime.now(timezone.utc).isoformat(), 'bundle': str(bundle.resolve()),
        'experiment': str(experiment.resolve()), 'outer_runs_per_method': 1,
        'judge_fingerprint': metadata['fingerprint'], 'processing_error_count': len(progress['processing_errors']),
        'reports': {name: hashlib.sha256((output/name).read_bytes()).hexdigest() for name in ('BASELINE_RUNTIME_REPORT.md','HUMANLIKENESS_COMPARISON_REPORT.md')},
        'accounting': accounting}
    atomic_json(output/'report_manifest.json', manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', type=Path, required=True)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--private', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    print(json.dumps(build_report(**vars(parser.parse_args())), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
