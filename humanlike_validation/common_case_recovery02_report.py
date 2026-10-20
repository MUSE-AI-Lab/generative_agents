"""Audit and publish the new evidence policy without overwriting prior reports."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import shutil
import time

from humanlike_validation.auxiliary_v3.study import ROOT,DEFAULT,read,save,sha,verify,iter_tasks,digest
from humanlike_validation.auxiliary_v3.analysis import summarize,csv_write
from humanlike_validation.auxiliary_v3.runner import request,identity,cost
from humanlike_validation import auxiliary_experiment_report as report
from humanlike_validation import common_case_evidence_protocol as policy
from humanlike_validation.common_case_recovery02 import OUT,RESULTS,PARENT,now


def check_parents(output):
    plan=read(output/'RECOVERY02_PLAN.json');verify(PARENT);verify(output)
    if sha(PARENT/'manifest.json')!=plan['parent_manifest_sha256']:raise ValueError('parent manifest changed')
    for tid,expected in read(output/'parent_answer_hashes.json').items():
        if sha(PARENT/'answers'/f'{tid}.json')!=expected:raise ValueError('parent annotation changed')


def materialize(output=OUT):
    output=Path(output);check_parents(output)
    if not (output/'JUDGING_COMPLETE.json').exists():raise ValueError('API queue still pending')
    view=output/'merged_view'
    if (view/'manifest.json').exists():verify(view);return view
    manifest=read(DEFAULT/'manifest.json');facts=read(output/'facts.json')['facts'];offline=read(output/'offline_annotations.json')
    config=read(output/'config.json');metadata=read(PARENT/'judge_metadata.json')
    view.mkdir(parents=True,exist_ok=True)
    for name in manifest['immutable']:
        dest=view/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(DEFAULT/name,dest)
    entries={};counts=Counter()
    for task in iter_tasks(DEFAULT):
        tid=task['id'];old=read(PARENT/'answers'/f'{tid}.json')
        if task['kind']!='common_case' or (tid in offline and offline[tid]['originally_valid']):
            answer=old;source=PARENT/'transport'/tid/f"attempt_{old['attempt']}.json"
            dest=view/'transport'/tid/source.name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
            counts['unchanged_previous_success']+=1
        else:
            warning=[];mode='offline_policy_recovery' if tid in offline else 'sentence_address_rejudging'
            if tid in offline:
                entry=offline[tid];source=Path(entry['source']);source_event=read(source)
                value=policy.strict_json(source_event['response']['choices'][0]['message']['content'])
                value,warning=policy.from_legacy(value,task['current'],facts);attempt=5
                if value!=entry['response']:raise ValueError('offline decision changed')
            else:
                terminal=read(output/'answers'/f'{tid}.json');paths=sorted((output/'transport'/tid).glob('attempt_*.json'))
                source=output/'transport'/tid/f"attempt_{terminal['attempt']}.json" if terminal['status']=='ok' else paths[-1]
                source_event=read(source);attempt=4+source_event['attempt'];value=None
                if terminal['status']=='ok':
                    value,warning=policy.decode(source_event['validated'],task['current'],facts)
            if value is None:
                answer={'task_id':tid,'status':'error','response':None,'error':'unresolved semantic/transport error; see new original receipt'}
                entries[tid]={'status':'error','mode':mode,'source':str(source),'source_sha256':sha(source)}
                counts['remaining_error']+=1
            else:
                if identity(source_event['response'],config)!=metadata['identity'] or not source_event.get('no_think_verified'):
                    raise ValueError('Judge provenance mismatch')
                derived={**source_event,'attempt':attempt,'validated':value,'is_derived_validation_record':True,
                    'validation_adapter':policy.VERSION,'source':str(source),'source_sha256':sha(source),
                    'is_api_call':False,'cost_cny':None,'already_billed_in_parent_or_recovery_ledger':True,
                    'policy_warnings':warning}
                save(view/'transport'/tid/f'attempt_{attempt}.json',derived)
                answer={'task_id':tid,'status':'ok','response':value,'attempt':attempt,'recovery_type':mode}
                entries[tid]={'status':'ok','mode':mode,'source':str(source),'source_sha256':sha(source),
                    'warnings':warning,'response_sha256':digest(value)}
                counts[mode]+=1
        save(view/'answers'/f'{tid}.json',answer)
    save(view/'EVIDENCE_POLICY_PROVENANCE.json',{'version':policy.VERSION,'parent':str(PARENT),'new_api_bundle':str(output),
        'plan':read(output/'RECOVERY02_PLAN.json'),'entries':entries,'counts':dict(counts),
        'policy_applied_to_all_turns':True,'GT_reference_metric_formulae_changed':False,
        'old_valid_decisions_unchanged':True,'format_policy_changed':True,'new_prompt_changed':True})
    for name in ['judge_metadata.json','EXECUTION_AUTHORIZATION.json']:shutil.copyfile(PARENT/name,view/name)
    save(view/'JUDGING_COMPLETE.json',read(output/'JUDGING_COMPLETE.json'))
    merged={**manifest,'evidence_policy_version':policy.VERSION,
        'code_hashes':read(output/'manifest.json')['code_hashes'],
        'immutable':{**manifest['immutable'],'EVIDENCE_POLICY_PROVENANCE.json':sha(view/'EVIDENCE_POLICY_PROVENANCE.json')}}
    save(view/'manifest.json',merged);verify(view);return view


def audit(output=OUT,view=None):
    output=Path(output);view=Path(view or output/'merged_view');check_parents(output);verify(view)
    parent,answers,calls=report.audit(PARENT);facts=read(output/'facts.json')['facts'];config=read(output/'config.json')
    pricing=read(output/'pricing.json');metadata=read(PARENT/'judge_metadata.json');plan=read(output/'RECOVERY02_PLAN.json')
    if abs(parent['known_cost_cny']-plan['previous_known_cost_cny'])>1e-8:raise ValueError('parent cost changed')
    tasks={t['id']:t for t in iter_tasks(DEFAULT)};api_tasks={t['id']:t for t in iter_tasks(output)}
    offline=read(output/'offline_annotations.json');provenance=read(view/'EVIDENCE_POLICY_PROVENANCE.json')
    counts=Counter();warnings=Counter()
    for tid,entry in offline.items():
        if sha(Path(entry['source']))!=entry['source_sha256']:raise ValueError('offline source changed')
        source=read(entry['source']);value=source['response'] if entry['source_type']=='parent_validated_answer' else policy.strict_json(source['response']['choices'][0]['message']['content'])
        result,ww=policy.from_legacy(value,tasks[tid]['current'],facts)
        if result!=entry['response']:raise ValueError('policy normalization is not reproducible')
        if entry['originally_valid'] and result!=answers[tid]:raise ValueError('old valid label changed')
        answers[tid]=result;warnings.update(ww)
    usage=Counter(parent['usage']);models=Counter(parent['actual_models']);errors=Counter(parent['error_types']);amount=parent['known_cost_cny'];unknown=parent['unknown_cost_calls']
    for path in sorted((output/'transport').rglob('attempt_*.json')):
        event=read(path);tid=event['task_id'];raw=event.get('response') or {};u=event.get('usage') or {}
        if event['request']!=request(api_tasks[tid],config):raise ValueError('request not in frozen v4 queue')
        cc=cost(raw,event['started_at'],pricing) if raw else None
        if cc!=event.get('cost_cny'):raise ValueError('new cost mismatch')
        if raw and identity(raw,config)!=metadata['identity']:raise ValueError('actual Judge changed')
        if cc is None:unknown+=1
        else:amount+=cc
        for k in ['prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens']:usage[k]+=u.get(k) or 0
        reason=(u.get('completion_tokens_details') or {}).get('reasoning_tokens')
        if reason is not None:usage['reasoning_count_available_calls']+=1;usage['reasoning_tokens_reported']+=reason
        models[raw.get('model','unavailable')]+=1
        if event.get('error'):errors[event['error']]+=1
        latency=(datetime.fromisoformat(event['finished_at'])-datetime.fromisoformat(event['started_at'])).total_seconds() if event.get('finished_at') else None
        calls.append({'task_id':tid,'kind':'common_case','scope':'agent_common_case','attempt':4+event['attempt'],
            'response_model':raw.get('model'),'input_tokens':u.get('prompt_tokens'),'output_tokens':u.get('completion_tokens'),
            'cache_hit_tokens':u.get('prompt_cache_hit_tokens'),'cache_miss_tokens':u.get('prompt_cache_miss_tokens'),
            'cost_cny':cc,'error':event.get('error'),'protocol_error':event.get('protocol_error'),
            'no_think_verified':event.get('no_think_verified',False),'source':str(path.relative_to(output)),
            'latency_seconds':latency,'source_bundle':str(output)})
    terminal=[]
    for tid,t in api_tasks.items():
        answer=read(output/'answers'/f'{tid}.json')
        if answer['status']=='ok':
            event=read(output/'transport'/tid/f"attempt_{answer['attempt']}.json")
            if not event.get('no_think_verified') or event.get('judge_fingerprint')!=metadata['fingerprint']:raise ValueError('no-think fingerprint mismatch')
            if event['response']['choices'][0]['finish_reason']!='stop':raise ValueError('truncated successful response')
            raw_value=policy.strict_json(event['response']['choices'][0]['message']['content'])
            if raw_value!=event['validated'] or raw_value!=answer['response']:raise ValueError('raw/validated mismatch')
            result,ww=policy.decode(raw_value,t['current'],facts);answers[tid]=result;warnings.update(ww)
            if event['evidence_alignment']!=policy.align_evidence(raw_value,t['current']):raise ValueError('sentence addressing mismatch')
        else:terminal.append({'task_id':tid,'kind':'common_case','error':answer.get('error')})
    for tid,task in tasks.items():
        final=read(view/'answers'/f'{tid}.json');success=tid in answers;counts[(task['kind'],'ok' if success else 'error')]+=1
        if (final['status']=='ok')!=success or (success and final['response']!=answers[tid]):raise ValueError('merged answer mismatch')
        if tid not in provenance['entries'] and sha(view/'answers'/f'{tid}.json')!=sha(PARENT/'answers'/f'{tid}.json'):
            raise ValueError('old successful answer changed')
    for tid,e in provenance['entries'].items():
        if sha(Path(e['source']))!=e['source_sha256']:raise ValueError('receipt source changed')
        if e['status']=='ok' and digest(answers[tid])!=e['response_sha256']:raise ValueError('provenance label mismatch')
    audit_result={'answer_counts':{k:{s:counts[k,s] for s in ['ok','error']} for k in ['ptc','valence','common_case']},
        'requests':len(calls),'known_cost_cny':amount,'unknown_cost_calls':unknown,'usage':dict(usage),
        'actual_models':dict(models),'judge_metadata':metadata,'terminal_errors':terminal,'error_types_including_prior_attempts':dict(errors),
        'policy_warnings':dict(warnings),'previous_cost_cny':parent['known_cost_cny'],
        'new_known_cost_cny':amount-parent['known_cost_cny'],'new_api_requests':len(calls)-parent['requests'],
        'previous_valid_decisions_unchanged':True,'policy_applied_to_all_common_case_turns':True}
    return audit_result,answers,calls


def publish(output=OUT,destination=RESULTS):
    output=Path(output);destination=Path(destination);destination.mkdir(parents=True,exist_ok=True)
    view=materialize(output);state=summarize(view);result=read(view/'analysis/results.json');audit_result,answers,calls=audit(output,view)
    for p in (view/'analysis').iterdir():
        if p.is_file():shutil.copyfile(p,destination/p.name)
    for name in ['EVIDENCE_POLICY_PROVENANCE.json','facts.json','reference_sampling.json','manifest.json','config.json','pricing.json']:
        shutil.copyfile(view/name,destination/name)
    for name in ['RECOVERY02_PLAN.json','budget.json','DIAGNOSIS_POLICY_AND_BUDGET.md','EXECUTION_AUTHORIZATION.json','policy_diagnostics.json']:
        shutil.copyfile(output/name,destination/name)
    protocol_dir=destination/'protocol';protocol_dir.mkdir(exist_ok=True)
    for name in ['common_case_evidence_protocol.py','common_case_recovery02.py']:shutil.copyfile(output/'private'/name,protocol_dir/name)
    shutil.copyfile(Path(__file__),protocol_dir/Path(__file__).name)
    save(destination/'execution_audit.json',audit_result);csv_write(destination/'api_usage_cost.csv',calls)
    csv_write(destination/'processing_errors.csv',audit_result['terminal_errors'])
    tm=read(DEFAULT/'private/task_map.json');coverage=read(DEFAULT/'private/coverage.json');ss={s['id']:s for s in coverage}
    with (destination/'turn_annotations.jsonl').open('w',encoding='utf-8') as f:
        for t in iter_tasks(DEFAULT):
            info=tm[t['id']];value=answers.get(t['id'])
            f.write(json.dumps({'task_id':t['id'],**info,'group_or_source':ss[info['session']].get('group',ss[info['session']].get('source')),
                'current_patient_turn':t['current'],'status':'ok' if value is not None else 'error','annotation':value},ensure_ascii=False)+'\n')
    runs,groups=report.observed_diagnostics(view,answers)
    csv_write(destination/'observed_only_run_diagnostics.csv',runs);csv_write(destination/'observed_only_group_diagnostics.csv',groups)
    figure_plan=report.plan_figures(destination);report.render_figures(destination,result,coverage,read(view/'facts.json')['facts'])
    table=report.table;pct=report.pct;fmt=report.fmt;plan=read(output/'RECOVERY02_PLAN.json');g={r['group']:r for r in result['common_case_group']}
    lines=['# 辅助类人验证：Common-Case证据协议修复后实验报告','',
        f"状态：**{result['status']}**；全批15027项，pending={state['pending']}，剩余失败{state['failed']}。Common-Case成功{audit_result['answer_counts']['common_case']['ok']}/2637；PTC/Valence各6195项成功。",'',
        f"三阶段真实API共{audit_result['requests']}次，累计已知¥{audit_result['known_cost_cny']:.6f}，未知费用{audit_result['unknown_cost_calls']}次；本次新增{audit_result['new_api_requests']}次、¥{audit_result['new_known_cost_cny']:.6f}，执行总上限¥40。",'',
        '## 1. 原失败原因与本次修复','',
        '上一版有效2521/2637，剩余116项：58项有不在当前原文的引文、46项仅因相关但未匹配事实、6项结构、3项含空泛引文、3项事实/evidence结论冲突。把相关性强制等同于固定事实匹配、把缺少辅助字段当整轮失败是不必要的限制；把历史/虚构引文当直接支持则会改变结果，仍须重新判断。',
        f"本次新规则统一重验全部2637轮，原2521条有效判断完全保留；{plan['offline_recovered']}条无需API即可恢复，余{plan['api_tasks']}条用句子编号重新Judge。原始严格版本、第一次恢复版本均保留；本版的处理契约变更明确记录，不伪装成原协议原始通过率。",'',
        '无害差异记告警：额外辅助字段、缺少reason/elicitation、片段个数/先后顺序；不捏造缺失判断。profile_relevant可为true且事实数组为空，它只影响相关turn比例，不增加supported或Coverage；S+C=0仍NA、Coverage=0。缺失elicitation记录unavailable，不推断spontaneous。真正缺少本轮证据、未知事实、互相冲突结论仍需重判，不直接记矛盾。','',
        '## 2. 方法、样本、流程与输入输出','',
        '使用既有0929 G1/G4/G7各5个outer run及R02五baseline各1个，共240场、2637患者turn。不重新生成对话，不修改PatientHub/患者/Doctor，旧Static Profile Recovery与旧ESC-first8均保留。','',
        'PTC与直接Valence全部复用本批已经完成的新标签，不复用旧九类Emotion。两侧≥8患者turn，Eeyore ESC/HOPE/AnnoMI分层固定1/5：266片段、3796患者turn（HOPE58片段用于敏感性）。逐位置计算自然对数JS distance=sqrt(JS divergence)，先平均位置1–8，再outer run等权；9–16只用实际存在的位置，双方n_t详见turn1_16.csv；full-dialogue每会谈先做分布，再会谈等权。未按结果重抽样或扩池。','',
        'Common-Case每次仅当前患者turn、最多4条近期对话及同样13项GT（7主、3背景、3补充）。所有方法收到相同事实，Judge看不到方法名/run/source。语境可帮助理解指代，但不能把历史/医生/GT当作本轮支持证据。新增请求使用同一DeepSeek官方deepseek-flash、thinking disabled、temperature=0，不混入其他Judge。','',
        '新输入将当前原文按中文终止标点/换行确定性分句并编号，保留完整原文与字符偏移。Judge输出profile_relevant、fact_judgments（事实名称、supported/partial/contradicted、sentence_ids）和unsupported_extensions（新背景、维度、sentence_ids）。每事实只判断一次；程序提取对应原句，导出原要求六字段和患者原文evidence。reason/elicitation可选。句子编号只负责定位，不自动证明事实蕴含正确。','',
        '先冻结规则与待评队列，再按实际prompt、待评turn数、历史实际usage/cache和冻结价格估算；随后只对不可恢复项调用API，最多2次；保存原始request/response、identity、usage/cache、时序、错误、重试与费用。最后按会谈/run聚合并审计，所有旧文件不覆盖。完整prompt在新包tasks.jsonl，逐次wire请求在transport目录。','',
        '固定GT如下，全部进入新prompt；主项、背景、补充分开报告：','']
    lines+=table(['层级','事实','固定命题'],[[f['tier'],f['id'],f['statement']] for f in read(view/'facts.json')['facts']])
    lines+=['','## 3. Common-Case指标与结果','',
        'Fidelity=S/(S+C)，S+C=0为NA；Coverage=明确支持过的不同主事实/固定7事实；partial不折半。缺席不算矛盾，合理治疗改善不与起点冲突。Contradiction、Unsupported Extension、相关turn比例分别报告，不合成总分。先outer run内计算，再run等权；baseline只有一个run，不能当方法级重复或显著性证据。真正仍失败的turn继续导致该run严格主比例NA，观察部分另给诊断。','']
    rows=[]
    for group in report.ORDER:
        x=g[group];rr=[r for r in result['common_case_run'] if r['group']==group and r['window']=='all_sessions' and r['dimension']=='main']
        rows.append([report.NAMES[group],f"{x['complete_runs']}/{x['outer_runs']}",pct(x['profile_fidelity_run_equal_mean']),
            pct(x['case_coverage_run_equal_mean']),sum(r['contradicted_fact_turns'] for r in rr),pct(x['contradiction_rate_comparable_run_equal_mean']),
            pct(x['unsupported_extension_turn_rate_run_equal_mean']),pct(x['profile_relevant_turn_rate_run_equal_mean'])])
    lines+=table(['条件','完整runs','Fidelity','Coverage','矛盾fact-turn数','矛盾/可比','扩展turn比例','相关turn比例'],rows)
    lines+=['','unsupported claim数、各分母、partial、背景/core/root及首次会谈/first8窗口详见common_case_run.csv；会谈级见common_case_session.csv。主Coverage在同一病例多场会谈中很容易饱和，不等价于每条回复都忠实或充分；应同时观察会谈级Coverage和相关turn比例。高Fidelity也可能源于较少contradicted判定，不能单独证明自然或类人。','',
        '## 4. PTC / Valence结果（标签与上一版完全一致）','']
    psi={(r['reference'],r['group'],r['kind']):r for r in result['psi_group']}
    for reference in ['Eeyore','HOPE']:
        lines+=['',f'### {reference}','']
        lines+=table(['条件','PTC 1–8 JS','Valence 1–8 JS','PTC full JS','Valence full JS'],
            [[report.NAMES[k]]+[fmt(psi[reference,k,kind][metric]) for metric in ['mean_js_distance_ln','full_mean_js_distance_ln'] for kind in ['ptc','valence']] for k in report.ORDER])
    lines+=['','JS只表示相对该参考的分布接近；语言、治疗场景和发布片段构成不同，不能解读成临床疗效或PSI-Bench官方完整复现。HOPE只有58个片段，sensitivity不替换主参考。','',
        '## 5. 质量、费用、产物与边界','',
        f"实际模型：`{json.dumps(audit_result['actual_models'],ensure_ascii=False)}`。所有旧有效标签经父链原始回执审计，本次句子地址与原始患者文本逐项核对。累计input={audit_result['usage'].get('prompt_tokens',0)}、output={audit_result['usage'].get('completion_tokens',0)}，cache hit={audit_result['usage'].get('prompt_cache_hit_tokens',0)}、miss={audit_result['usage'].get('prompt_cache_miss_tokens',0)}；逐请求api_usage_cost.csv包含所有三批实际调用，离线修复/派生记录不重复计费。",'',
        'JSON和原句地址通过只证明处理可用，不能保证Judge蕴含判断准确。尤其省略号≠克制、输入框≠协作、犹豫≠回避联系；本轮不按这些词后处理改分。单病例、同一Judge和方法表达差异限制推广；尚无独立双人语义一致性检验。新规则按用户要求统一修订且保留旧版，可比较处理恢复情况，但不把前后差异当成方法能力改变。','',
        '- `results.json`及CSV：主指标、每位置n_t/full分布、会谈/run、维度/窗口及NA。',
        '- `turn_annotations.jsonl`：每个预期turn的原文和六字段标签/证据或明确错误。',
        '- `EVIDENCE_POLICY_PROVENANCE.json`、`policy_diagnostics.json`：父链来源、统一规则、每项修复与告警。',
        '- `execution_audit.json`、`api_usage_cost.csv`：真实调用、usage/cache、费用、模型和残留错误。',
        '- `DIAGNOSIS_POLICY_AND_BUDGET.md`：新API前估算与原因；`protocol/`：冻结本轮实现。',
        f"- 完整新请求/响应：`{str(output.relative_to(ROOT))}/`；原始批次与recovery01均保留。",'',
        '只读重建报告：`python -m humanlike_validation.common_case_recovery02_report`。','',
        '## 6. 图表选择','',
        '生成原先四张canonical图：PTC/Valence主距离、位置轨迹、Common-Case主指标与事实覆盖。未生成by_repeat/逐run大批图（汇报价值低、重复）；不画方法CI/显著性（baseline仅一个run）；不画新患者/临床结局图（无新增生成或临床字段）。完整省略清单见FIGURE_PLAN.json。','']
    name='AUXILIARY_HUMANLIKENESS_EXPERIMENT_REPORT_20261017.md';(destination/name).write_text('\n'.join(lines)+'\n')
    (destination/'README.md').write_text('# 证据协议修复后实验结果\n\n[实验分析报告]('+name+')；[失败诊断与新预算](DIAGNOSIS_POLICY_AND_BUDGET.md)。原严格版本与recovery01保留。\n')
    save(destination/'EXPERIMENT_STATUS.json',{'phase':'completed_with_errors' if state['failed'] else 'completed',
        'pending':state['pending'],'failed':state['failed'],'known_cost_cny':audit_result['known_cost_cny'],'report':name})
    save(destination/'REPORT_MANIFEST.json',{'source_bundle':str(view),'source_manifest_sha256':sha(view/'manifest.json'),
        'evidence_policy_version':policy.VERSION,'GT_reference_metric_formulae_changed':False,'validation_policy_changed':True,
        'known_cost_cny':audit_result['known_cost_cny'],'unknown_cost_calls':audit_result['unknown_cost_calls'],
        'files_sha256':{str(p.relative_to(destination)):sha(p) for p in destination.rglob('*') if p.is_file() and p.name not in ['REPORT_MANIFEST.json','EXPERIMENT_STATUS.json']}})
    save(output/'EVALUATION_COMPLETE.json',{'finished_at':now(),'report_dir':str(destination),
        'report_manifest_sha256':sha(destination/'REPORT_MANIFEST.json'),**state,'known_cost_cny':audit_result['known_cost_cny']})
    return {'report':str(destination/name),**state,'known_cost_cny':audit_result['known_cost_cny']}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,default=OUT)
    p.add_argument('--destination',type=Path,default=RESULTS);p.add_argument('--wait',action='store_true');args=p.parse_args()
    if args.wait:
        save(args.destination/'EXPERIMENT_STATUS.json',{'phase':'waiting_for_judge'})
        while not (args.output/'JUDGING_COMPLETE.json').exists():
            status=args.output/'pipeline_status.json'
            if status.exists() and read(status).get('phase')=='stopped':raise RuntimeError('Judge stopped; no final report')
            time.sleep(10)
    try:
        save(args.destination/'EXPERIMENT_STATUS.json',{'phase':'building_report'})
        print(json.dumps(publish(args.output,args.destination),ensure_ascii=False,indent=2),flush=True)
    except BaseException as exc:
        save(args.destination/'EXPERIMENT_STATUS.json',{'phase':'report_failed','error':type(exc).__name__+': '+str(exc)})
        raise


if __name__=='__main__':main()
