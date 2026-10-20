"""Prepare, budget and execute Common-Case evidence-policy repair independently."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import json
import math
from pathlib import Path
import shutil
import threading

from humanlike_validation.auxiliary_v3.study import ROOT,DEFAULT,read,save,sha,verify,iter_tasks
from humanlike_validation.auxiliary_v3_recovery import RECOVERY as FIRST
from humanlike_validation import auxiliary_experiment_report as old_report
from humanlike_validation import common_case_evidence_protocol as evidence

PARENT=FIRST/'merged_view'
OUT=DEFAULT.with_name(DEFAULT.name+'_recovery02')
RESULTS=ROOT/'docs/02_实验分析与评估/类人验证/auxiliary_v3_recovery02_20261017'


def now():return datetime.now(timezone.utc).isoformat()


def prepare(output=OUT):
    output=Path(output)
    if output.exists():raise FileExistsError('fresh recovery02 directory required')
    verify(PARENT);parent_audit,parent_answers,_=old_report.audit(PARENT)
    if parent_audit['unknown_cost_calls']:raise ValueError('unreconciled parent costs')
    facts=read(DEFAULT/'facts.json')['facts'];tm=read(DEFAULT/'private/task_map.json')
    sessions={s['id']:s for s in read(DEFAULT/'sessions.json')}
    provenance=read(PARENT/'RECOVERY_PROVENANCE.json');offline={};queue=[];diagnostics=[]
    for task in iter_tasks(DEFAULT):
        if task['kind']!='common_case':continue
        tid=task['id'];entry={'task_id':tid,'originally_valid':tid in parent_answers}
        raw_text=None
        if tid in parent_answers:
            source=PARENT/'answers'/f'{tid}.json';value=parent_answers[tid]
            entry.update(source_type='parent_validated_answer',source=str(source),source_sha256=sha(source))
        else:
            source=Path(provenance['entries'][tid]['source_event']);event=read(source)
            from humanlike_validation.auxiliary_v3.runner import identity
            if identity(event['response'],read(DEFAULT/'config.json'))!=read(DEFAULT/'judge_metadata.json')['identity']:
                raise ValueError('parent Judge identity mismatch')
            raw_text=event['response']['choices'][0]['message']['content']
            entry.update(source_type='parent_failed_raw_response',source=str(source),source_sha256=sha(source))
        try:
            if raw_text is not None:value=evidence.strict_json(raw_text)
            compatible,warnings=evidence.from_legacy(value,task['current'],facts)
            offline[tid]={**entry,'response':compatible,'warnings':warnings}
            if entry['originally_valid'] and compatible!=parent_answers[tid]:
                raise ValueError('new policy changed an originally valid annotation')
            entry.update(status='offline_valid',warnings=warnings)
        except (ValueError,KeyError,TypeError) as exc:
            if entry['originally_valid']:raise  # Whole-cohort validation must preserve all prior valid decisions.
            info=tm[tid];history=sessions[info['session']]['messages'][max(0,info['message_index']-4):info['message_index']]
            queue.append({**task,'prompt':evidence.prompt(task['current'],history,facts)})
            entry.update(status='needs_rejudging',error=str(exc))
        diagnostics.append(entry)
    output.mkdir(parents=True)
    base_manifest=read(DEFAULT/'manifest.json')
    for relative in base_manifest['immutable']:
        dest=output/relative;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(DEFAULT/relative,dest)
    with (output/'tasks.jsonl').open('w',encoding='utf-8') as f:
        for t in queue:f.write(json.dumps(t,ensure_ascii=False)+'\n')
    save(output/'private/task_map.json',{t['id']:tm[t['id']] for t in queue})
    save(output/'offline_annotations.json',offline);save(output/'policy_diagnostics.json',diagnostics)
    save(output/'parent_answer_hashes.json',{p.stem:sha(p) for p in (PARENT/'answers').glob('*.json')})
    plan={'version':evidence.VERSION,'parent_bundle':str(PARENT),'parent_manifest_sha256':sha(PARENT/'manifest.json'),
        'parent_report_manifest_sha256':sha(old_report.REPORT_ROOT.parent/'auxiliary_v3_recovery01_20261017/REPORT_MANIFEST.json'),
        'previous_known_cost_cny':parent_audit['known_cost_cny'],'shared_cap_cny':40,
        'local_cap_cny':math.floor((40-parent_audit['known_cost_cny'])*100)/100,
        'common_case_total':len(diagnostics),'previous_successes':sum(x['originally_valid'] for x in diagnostics),
        'previous_failures':sum(not x['originally_valid'] for x in diagnostics),
        'offline_recovered':sum(not x['originally_valid'] and x['status']=='offline_valid' for x in diagnostics),
        'api_tasks':len(queue),'new_attempts_max_per_task':2,
        'changes':['all 2637 turns use same tolerance policy','relevant may be true without matching fixed facts',
            'extra metadata and missing optional reason/elicitation are warnings',
            'invalid semantic decisions/history-only evidence still require rejudging',
            'new API asks only sentence addresses; program extracts original patient evidence',
            'GT/reference/metric formulae unchanged; previous valid labels unchanged'],
        'selection':'all remaining policy/semantic errors, never score values'}
    save(output/'RECOVERY02_PLAN.json',plan)
    for source in [Path(__file__),Path(evidence.__file__)]:shutil.copyfile(source,output/'private'/source.name)
    manifest={**base_manifest,'evidence_policy_version':evidence.VERSION,'requests':len(queue),
        'task_counts':{'agent_common_case':len(queue)},
        'code_hashes':{**base_manifest['code_hashes'],str(Path(__file__).relative_to(ROOT)):sha(Path(__file__)),
            str(Path(evidence.__file__).relative_to(ROOT)):sha(Path(evidence.__file__))},
        'immutable':{str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}}
    save(output/'manifest.json',manifest);RESULTS.mkdir(parents=True,exist_ok=True)
    save(RESULTS/'RECOVERY02_PLAN.json',plan)
    return plan


def estimate(output=OUT):
    from tokenizers import Tokenizer
    output=Path(output);verify(output);plan=read(output/'RECOVERY02_PLAN.json')
    tok=Tokenizer.from_file('/data/zyli/MODEL/Qwen3-8B/tokenizer.json');tasks=list(iter_tasks(output))
    historical=read(DEFAULT/'budget.json');cal=historical['calibration']['common_case'];prices=read(output/'pricing.json')['models']['deepseek-flash']
    input_proxy=sum(len(tok.encode(t['prompt'],add_special_tokens=False).ids)+8 for t in tasks)
    scenarios={}
    for name,mult in [('low',1),('recommended',1.15),('upper',2)]:
        inp=math.ceil(input_proxy*cal['p10' if name=='low' else 'median']*mult) if name!='upper' else 2*sum(len(t['prompt'].encode())+1024 for t in tasks)
        out=math.ceil(len(tasks)*mult*{'low':220,'recommended':550,'upper':2048}[name]);hit=historical['observed_historical_cache_hit_fraction'] if name=='low' else 0
        rates=prices['off_peak' if name=='low' else 'peak'];amount=(inp*(hit*rates['prompt_cache_hit']+(1-hit)*rates['prompt_cache_miss'])+out*rates['completion'])/1e6
        scenarios[name]={'requests':math.ceil(len(tasks)*mult),'input_tokens':inp,'output_tokens':out,
            'cache_hit_fraction':hit,'cost_cny':amount,'total_including_previous_cny':plan['previous_known_cost_cny']+amount}
    budget={'manifest_sha256':sha(output/'manifest.json'),'runtime_input_byte_allowance':1024,
        'api_calls_at_estimation':0,'previous_cost_cny':plan['previous_known_cost_cny'],
        'shared_cap_cny':40,'local_execution_cap_cny':plan['local_cap_cny'],'scenarios':scenarios,
        'tokenizer':'Qwen3-8B local, calibrated against prior real DeepSeek usage',
        'cache_assumptions':'low historical cache/off-peak; recommended and upper zero cache/peak'}
    save(output/'budget.json',budget)
    errors=Counter(x['error'] for x in read(output/'policy_diagnostics.json') if x['status']=='needs_rejudging')
    lines=['# Common-Case第二次排查：校验与证据协议修复','',
        f"上一版终态2521/2637成功，116失败；此前已知API合计¥{plan['previous_known_cost_cny']:.6f}。本次先统一重验全部2637轮，保留所有2521条有效标签；新恢复{plan['offline_recovered']}条，余{plan['api_tasks']}条需要重新判断。",'',
        '116条的原错误：58条有引文不在当前患者原文，46条仅因profile_relevant=true但未匹配固定事实，6条字段结构，3条含空泛引文，3条事实列表与evidence结论不一致。46条属于不必要的耦合；缺少elicitation等辅助字段也不应废弃整轮。历史/虚构证据与自相矛盾的事实判断则会影响Fidelity/Coverage，不能直接放行。','',
        '新规则统一适用于全部Common-Case患者turn，不看组别或分数。相关但尚无固定事实匹配可保留true；不会凭空增加supported/covered事实，S+C=0仍为NA。额外元数据、缺少可选reason/elicitation只记告警。原有效标签完全不变。','',
        '需要API的轮次改用当前患者原文的分句编号：Judge仅返回事实名称/关系/原句编号，程序提取原文并保存字符位置。不要求模型重新抄写quote，不做模糊匹配或历史替换。一个事实只判断一次，避免顶层数组与evidence重复填写不一致。上下文仍最多4条消息，GT仍全部13项，DeepSeek no-think、temperature=0、身份盲化不变。','',
        '该版本明确修订的是处理契约，不是GT、reference、指标公式或样本选择；与旧严格版本分目录保存。真正无法判断或无原文依据仍是处理错误，失败不计成患者矛盾，也不把空白当100% Fidelity。','',
        '| 场景 | 新请求（含重试） | input | output | cache hit假设 | 新费用CNY | 含此前费用 |','|---|---:|---:|---:|---:|---:|---:|']
    for n,r in scenarios.items():lines.append(f"|{n}|{r['requests']}|{r['input_tokens']}|{r['output_tokens']}|{r['cache_hit_fraction']:.1%}|{r['cost_cny']:.4f}|{r['total_including_previous_cny']:.4f}|")
    lines+=['',f"执行本地上限¥{plan['local_cap_cny']:.2f}，原批、recovery01与本次合计受原授权¥40上限约束。推荐预算按零cache、高峰、15%重试余量；上界按全部2次、2048输出上限和UTF-8 input字节＋1024。所有实际调用/重试/usage/cache/未知费用均记录。",'',
        '尚需API处理的错误分布：`'+json.dumps(dict(errors),ensure_ascii=False)+'`。',
        '\n本报告在本次新API执行前生成；不会重跑PTC/Valence或human reference。']
    path=output/'DIAGNOSIS_POLICY_AND_BUDGET.md';path.write_text('\n'.join(lines)+'\n')
    shutil.copyfile(path,RESULTS/path.name);save(RESULTS/'RECOVERY02_BUDGET.json',budget)
    return budget


def execute(output=OUT,workers=8):
    from dotenv import load_dotenv
    from humanlike_validation.auxiliary_v3 import runner as transport
    output=Path(output);verify(output);plan=read(output/'RECOVERY02_PLAN.json')
    for tid,expected in read(output/'parent_answer_hashes.json').items():
        if sha(PARENT/'answers'/f'{tid}.json')!=expected:raise ValueError('parent answers changed')
    if sha(PARENT/'manifest.json')!=plan['parent_manifest_sha256']:raise ValueError('parent manifest changed')
    # Original parents have no pending work; reconcile their real ledgers first.
    actual=sum(read(p/'spending.json')['used_or_reserved_cny'] for p in [DEFAULT,FIRST])
    if abs(actual-plan['previous_known_cost_cny'])>1e-7 or any(read(p/'spending.json')['unknown_cost_attempts'] for p in [DEFAULT,FIRST]):
        raise ValueError('parent spending changed; re-audit before API')
    load_dotenv(ROOT/'.env',override=False)
    save(output/'EXECUTION_AUTHORIZATION.json',{'authorized_at':now(),'user_request':'排查过严校验与引用问题并续跑',
        'manifest_sha256':sha(output/'manifest.json'),'shared_cap_cny':40,'local_cap_cny':plan['local_cap_cny'],
        'protocol_adapter':evidence.VERSION,'scope':'remaining semantic/evidence errors only'})
    stop=threading.Event()
    def status(phase='running',error=None):
        counts=Counter(read(p)['status'] for p in (output/'answers').glob('*.json'))
        spend=read(output/'spending.json') if (output/'spending.json').exists() else {}
        row={'phase':phase,'updated_at':now(),'expected_api_tasks':plan['api_tasks'],
            'finished_tasks':sum(counts.values()),'pending_tasks':plan['api_tasks']-sum(counts.values()),
            'answer_status':dict(counts),'offline_recovered':plan['offline_recovered'],
            'spending':spend,'combined_used_or_reserved_cny':actual+spend.get('used_or_reserved_cny',0),'shared_cap_cny':40}
        if error:row['error']=error
        save(output/'pipeline_status.json',row);print(json.dumps(row,ensure_ascii=False),flush=True)
    def monitor():
        while not stop.wait(30):status()
    # Reuse the audited cost/lock/retry/no-think transport. Only validation and
    # evidence addressing are supplied by the explicitly frozen v4 adapter.
    # This is a dedicated process; frozen v3 source files are never edited.
    previous_adapter=transport.protocol;transport.protocol=evidence
    thread=threading.Thread(target=monitor,daemon=True);status();thread.start()
    try:
        result=transport.run(output,kinds=['common_case'],execute=True,budget_cny=plan['local_cap_cny'],workers=workers)
        if len(list((output/'answers').glob('*.json')))!=plan['api_tasks']:raise RuntimeError('pending tasks remain')
        save(output/'JUDGING_COMPLETE.json',{'finished_at':now(),'result':result})
        stop.set();thread.join()
        status('completed_with_errors' if any(read(p)['status']=='error' for p in (output/'answers').glob('*.json')) else 'completed')
    except BaseException as exc:
        status('stopped',type(exc).__name__+': '+str(exc));raise
    finally:
        stop.set();thread.join();transport.protocol=previous_adapter


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['prepare','budget','execute'])
    p.add_argument('--output',type=Path,default=OUT);p.add_argument('--workers',type=int,default=8)
    args=p.parse_args()
    result=execute(args.output,args.workers) if args.action=='execute' else (prepare(args.output) if args.action=='prepare' else estimate(args.output))
    if result:print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
