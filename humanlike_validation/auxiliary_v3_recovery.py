"""Explicitly authorized error recovery; original v3 answers stay immutable.

Only representation repairs with no choice between conflicting labels are
allowed offline. Every candidate still passes the unchanged v3 validator.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import itertools
import json
import math
from pathlib import Path
import shutil

from humanlike_validation.auxiliary_v3 import protocol
from humanlike_validation.auxiliary_v3.study import ROOT,DEFAULT,read,save,sha,digest,verify,iter_tasks
from humanlike_validation.auxiliary_v3.runner import identity,request

RECOVERY=DEFAULT.with_name(DEFAULT.name+'_recovery01')
RESULTS=ROOT/'docs/02_实验分析与评估/类人验证/auxiliary_v3_recovery01_20261017'
ORIGINAL_REPORT=ROOT/'docs/02_实验分析与评估/类人验证/auxiliary_v3_experiment_results_20261017'


def canonicalize(text,current,facts):
    """Never invent evidence, fill absent decisions or resolve conflicting keys."""
    changes=[]
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:
                if result[key]!=value:raise ValueError('conflicting duplicate JSON key: '+key)
                changes.append({'operation':'remove_identical_duplicate_key','key':key})
            else:result[key]=value
        return result
    value=json.loads(text,object_pairs_hook=pairs,parse_constant=lambda x:(_ for _ in ()).throw(ValueError(x)))
    spec=protocol.schema('common_case',facts)
    def empty_extra(obj,shape,path):
        if not isinstance(obj,dict):return
        for key in list(obj):
            if key not in shape.get('properties',{}) and obj[key] in (None,'',[],{}):
                changes.append({'operation':'remove_empty_extra_field','path':path+'.'+key});del obj[key]
    empty_extra(value,spec,'$')
    if not isinstance(value,dict):raise ValueError('expected object')
    for field in ['supported_fact_ids','partial_fact_ids','contradicted_fact_ids','evidence']:
        if not isinstance(value.get(field),list):continue
        seen=set();unique=[]
        for item in value[field]:
            key=json.dumps(item,sort_keys=True,ensure_ascii=False)
            if key in seen:changes.append({'operation':'remove_identical_array_duplicate','field':field})
            else:seen.add(key);unique.append(item)
        value[field]=unique
    for field in ['evidence','unsupported_extension']:
        if not isinstance(value.get(field),list):continue
        shape=spec['properties'][field]['items']
        for i,item in enumerate(value[field]):
            empty_extra(item,shape,f'$.{field}[{i}]')
            if not isinstance(item,dict) or not isinstance(item.get('quotes'),list):continue
            quotes=item['quotes']
            if not 1<=len(quotes)<=3 or not all(isinstance(q,str) for q in quotes):continue
            for perm in itertools.permutations(quotes):
                try:protocol.align_evidence({'evidence':[dict(item,quotes=list(perm))],'unsupported_extension':[]},current)
                except ValueError:continue
                if list(perm)!=quotes:
                    changes.append({'operation':'order_unchanged_quote_fragments_by_source_position','field':field,'index':i})
                    item['quotes']=list(perm)
                break
    protocol.validate(value,'common_case',current,facts)
    return value,changes


def correction_prompt(task,last_error):
    return task['prompt']+'''\n\n【失败项续跑：输出格式与证据定位纠正】
上一轮输出没有通过程序校验，错误为：'''+last_error+'''
请对上面同一个患者turn重新完整判断。病例事实、supported/partial/contradicted标准不变；不要为了通过格式而添加患者没有表达的事实。
必须从头输出一个完整JSON对象，不是在上一份JSON末尾补字段。顶层恰好六个字段：profile_relevant、supported_fact_ids、partial_fact_ids、contradicted_fact_ids、unsupported_extension、evidence。每个字段只出现一次，不加任何_note、解释或其他字段。
每个evidence条目恰好包含fact_id、relation、quotes、reason、elicitation；每个unsupported_extension条目恰好包含claim、quotes、dimension、reason。fact_id填病例中的中文事实名称。未涉及项用空数组，不要遗漏字段。
每个quotes数组只取下面【唯一可引用原文】中的1–3个短片段，按出现顺序列出，不要使用历史患者/医生说过的话，也不要自行改写或拼接省略中间的词。如果这轮没有该事实证据，就不要把该事实列为支持、部分支持或矛盾。理由可以解释判断，但不能代替原文证据。
【唯一可引用原文】
'''+task['current']


def prepare(output=RECOVERY):
    output=Path(output)
    if output.exists():raise FileExistsError('fresh recovery directory required')
    verify(DEFAULT);metadata=read(DEFAULT/'judge_metadata.json');config=read(DEFAULT/'config.json');facts=read(DEFAULT/'facts.json')['facts']
    spending=read(DEFAULT/'spending.json')
    if spending['unknown_cost_attempts']:raise ValueError('reconcile unknown base costs before recovery')
    expected=read(DEFAULT/'manifest.json')['requests'];answers={p.stem:read(p) for p in (DEFAULT/'answers').glob('*.json')}
    if len(answers)!=expected:raise ValueError('base is not a completed batch; inspect pending tasks first')
    failures={tid for tid,a in answers.items() if a['status']=='error'}
    original_map=read(DEFAULT/'private/task_map.json')
    if any(original_map[tid]['kind']!='common_case' for tid in failures):raise ValueError('unexpected non-common-case error')
    output.mkdir(parents=True);diagnostics=[];tasks=[];offline={};operations=Counter()
    original_hashes={tid:sha(DEFAULT/'answers'/f'{tid}.json') for tid in answers}
    for task in iter_tasks(DEFAULT):
        if task['id'] not in failures:continue
        path=sorted((DEFAULT/'transport'/task['id']).glob('attempt_*.json'))[-1];event=read(path)
        if identity(event['response'],config)!=metadata['identity'] or event['request']!=request(task,config):raise ValueError('base receipt mismatch')
        text=event['response']['choices'][0]['message']['content'];last_error=event.get('error','output validation failed')
        row={'task_id':task['id'],'last_base_error':last_error,'base_event':str(path),'base_event_sha256':sha(path)}
        try:
            value,changes=canonicalize(text,task['current'],facts)
            offline[task['id']]={'status':'ok','response':value,'recovery_type':'offline_format_only',
                'source_event':str(path),'source_event_sha256':sha(path),'operations':changes}
            row.update(offline_recovered=True,operations=changes)
            operations.update(c['operation'] for c in changes)
        except (ValueError,TypeError,KeyError) as exc:
            row.update(offline_recovered=False,remaining_error=str(exc))
            tasks.append({**task,'prompt':correction_prompt(task,str(exc))})
        diagnostics.append(row)
    # Copy the original immutable inputs, then replace only the failed task queue.
    base_manifest=read(DEFAULT/'manifest.json')
    for relative in base_manifest['immutable']:
        source=DEFAULT/relative;dest=output/relative;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,dest)
    save(output/'offline_recovered.json',offline);save(output/'failure_diagnostics.json',diagnostics)
    save(output/'original_answer_hashes.json',original_hashes)
    original_map=read(DEFAULT/'private/task_map.json')
    save(output/'private/task_map.json',{t['id']:original_map[t['id']] for t in tasks})
    with (output/'tasks.jsonl').open('w',encoding='utf-8') as f:
        for task in tasks:f.write(json.dumps(task,ensure_ascii=False)+'\n')
    save(output/'workload.json',[{'id':t['id'],'bucket':'agent_common_case','kind':'common_case','prompt_chars':len(t['prompt'])} for t in tasks])
    shutil.copyfile(Path(__file__),output/'recovery_code.py')
    plan={'version':'error_recovery01_20261017','authorized_scope':'user explicitly requested diagnose and resume failed items',
        'base_bundle':str(DEFAULT),'base_manifest_sha256':sha(DEFAULT/'manifest.json'),
        'base_judge_fingerprint':metadata['fingerprint'],'base_cost_cny':spending['used_or_reserved_cny'],
        'shared_total_ceiling_cny':40,'repair_local_ceiling_cny':math.floor((40-spending['used_or_reserved_cny'])*100)/100,
        'original_terminal_errors':len(failures),'offline_format_recovered':len(offline),'api_recovery_tasks':len(tasks),
        'offline_operations':dict(operations),'new_api_attempts_per_unrecovered_task_max':2,
        'selection':'all original terminal failures, never scores; latest original response only for offline recovery',
        'invariants':['no original files overwritten','all valid original labels retained','GT/reference/eligibility/metrics/validator unchanged',
            'no conflicting duplicate resolution','no quote invention/paraphrase','no absent decision default filling'],
        'code_sha256':sha(Path(__file__))}
    save(output/'RECOVERY_PLAN.json',plan)
    immutable={str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}
    manifest={**base_manifest,'requests':len(tasks),'task_counts':{'agent_common_case':len(tasks)},'immutable':immutable,
        'recovery_plan_sha256':sha(output/'RECOVERY_PLAN.json')}
    # Original protocol source is still frozen; recovery orchestration has its own hash.
    manifest['code_hashes']={**base_manifest['code_hashes'],str(Path(__file__).relative_to(ROOT)):sha(Path(__file__))}
    save(output/'manifest.json',manifest)
    return plan


def estimate(output=RECOVERY):
    from tokenizers import Tokenizer
    output=Path(output);verify(output);plan=read(output/'RECOVERY_PLAN.json')
    tok_path=Path('/data/zyli/MODEL/Qwen3-8B/tokenizer.json');tok=Tokenizer.from_file(str(tok_path));base_budget=read(DEFAULT/'budget.json')
    rows=[]
    for t in iter_tasks(output):rows.append({'id':t['id'],'input_proxy':len(tok.encode(t['prompt'],add_special_tokens=False).ids)+8,'bytes':len(t['prompt'].encode())})
    ratio=base_budget['calibration']['common_case'];prices=read(output/'pricing.json')['models']['deepseek-flash'];scenarios={}
    for scenario in ['low','recommended','upper']:
        mult={'low':1,'recommended':1.10,'upper':2}[scenario]
        inp=math.ceil(sum(r['input_proxy'] for r in rows)*ratio['p10' if scenario=='low' else 'median']*mult) if scenario!='upper' else 2*sum(r['bytes']+1024 for r in rows)
        out=math.ceil(len(rows)*mult*({'low':250,'recommended':600,'upper':2048}[scenario]))
        rates=prices['off_peak' if scenario=='low' else 'peak'];hit=base_budget['observed_historical_cache_hit_fraction'] if scenario=='low' else 0
        amount=(inp*(hit*rates['prompt_cache_hit']+(1-hit)*rates['prompt_cache_miss'])+out*rates['completion'])/1e6
        scenarios[scenario]={'requests':math.ceil(len(rows)*mult),'input_tokens':inp,'output_tokens':out,'cache_hit_fraction':hit,'cost_cny':amount,'original_plus_recovery_cny':plan['base_cost_cny']+amount}
    budget={'manifest_sha256':sha(output/'manifest.json'),'runtime_input_byte_allowance':1024,'api_calls':0,
        'calibration_source':str(DEFAULT/'budget.json'),'tokenizer_sha256':sha(tok_path),'scenarios':scenarios,
        'original_cost_cny':plan['base_cost_cny'],'shared_total_cap_cny':40,'local_execution_cap_cny':plan['repair_local_ceiling_cny']}
    save(output/'budget.json',budget)
    lines=['# Common-Case失败诊断与续跑预算','',
        '原实验已处理完15027项，无pending；PTC/Valence各6195项全部成功。Common-Case成功1479/2637，终止错误1158；原费用¥13.26691346。', '',
        '根因：只要求JSON对象而没有闭合字段约束，模型添加/重复字段；有些证据来自近期history或改变了原文；原runner的两次尝试发送完全相同prompt，没有具体纠错反馈。严格整轮/整run有效性规则将这些局部失败放大为Common-Case主指标全NA。不是服务中断、不是患者事实矛盾，也不是API余额耗尽。', '',
        f"本轮先仅对最后一次原响应做无歧义表示修复，恢复{plan['offline_format_recovered']}项，不产生费用。其余{plan['api_recovery_tasks']}项形成独立续跑队列，保留原完整prompt并附具体校验错误及字段/当前原文引用约束；每项新增最多2次尝试。原schema、引文校验、GT、reference和分母不放宽。", '',
        '允许的离线修复仅为：相同值重复键、空额外字段、完全相同重复数组成员、把未改写的引文片段按原文位置排列。冲突重复键不选值；缺失判断不补空数组；历史/改写/虚构引用不修补。所有原始文件与旧报告保留，恢复结果另存并标明来源。','',
        '| 场景 | 新API请求（含重试） | input | output | 新费用 | 原费用＋新费用 |','|---|---:|---:|---:|---:|---:|']
    for name,r in scenarios.items():lines.append(f"|{name}|{r['requests']}|{r['input_tokens']}|{r['output_tokens']}|¥{r['cost_cny']:.2f}|¥{r['original_plus_recovery_cny']:.2f}|")
    lines+=['',f"执行仍受原¥40共享上限保护：本次local上限¥{plan['repair_local_ceiling_cny']:.2f}。推荐预算按高峰、零cache、10%余量；低估沿历史cache比例及非高峰；上界按全题两次/输出2048上限/input UTF-8字节+1024。上界若超过剩余授权，runner会在共享上限之前停止，不自动超支。",'',
        '当前报告仅为续跑前离线费用估算，无新增API请求。']
    (output/'RECOVERY_DIAGNOSIS_AND_BUDGET.md').write_text('\n'.join(lines)+'\n')
    RESULTS.mkdir(parents=True,exist_ok=True);shutil.copyfile(output/'RECOVERY_DIAGNOSIS_AND_BUDGET.md',RESULTS/'RECOVERY_DIAGNOSIS_AND_BUDGET.md')
    save(RESULTS/'RECOVERY_PLAN.json',plan);save(RESULTS/'RECOVERY_BUDGET.json',budget)
    return {'offline_recovered':plan['offline_format_recovered'],'api_tasks':len(rows),'scenarios':scenarios,'local_cap_cny':plan['repair_local_ceiling_cny'],'api_calls':0}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['prepare','budget']);p.add_argument('--output',type=Path,default=RECOVERY);args=p.parse_args()
    print(json.dumps(prepare(args.output) if args.action=='prepare' else estimate(args.output),ensure_ascii=False,indent=2))
