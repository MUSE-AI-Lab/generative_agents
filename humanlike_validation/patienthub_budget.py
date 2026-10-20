"""Offline feasibility/token audit for PatientHub on 0929 + R02. No API calls."""
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
import statistics

from humanlike_validation import patienthub_eval as hub
from humanlike_validation.baseline_inputs.study import load_study
from humanlike_validation.baseline_inputs.patienthub import to_patienthub_samples

ROOT=Path(__file__).resolve().parents[1]
OLD=ROOT/'humanlike_outputs/patienthub/full/patienthub_0929_full_qwen3_v120_20261012_final'
R02=ROOT/'humanlike_outputs/doctor_adapter/baseline_r02_20261015'
OUT=ROOT/'docs/02_实验分析与评估/类人验证/patienthub'


def read(path):return json.loads(Path(path).read_text())


def quantile(values,q):
    return sorted(values)[int((len(values)-1)*q)]


def audit(output=OUT):
    from tokenizers import Tokenizer
    tokenizer_path=Path('/data/zyli/MODEL/Qwen3-8B/tokenizer.json')
    tokenizer=Tokenizer.from_file(str(tokenizer_path))
    def text_tokens(text):return len(tokenizer.encode(text,add_special_tokens=False).ids)
    def message_tokens(messages):return sum(text_tokens(m['content'])+4 for m in messages)+4
    archive=read(OLD/'inputs.json')
    assert len(archive)==180
    # Verify archived full speeches still match the actual files, not old scores.
    for sample in archive:
        assert hub.file_hash(sample['source']['path'])==sample['source']['sha256']
    study=load_study(R02,include_real_quality_issues=True)
    baselines=to_patienthub_samples(study)
    inputs=archive+baselines
    assert len(baselines)==60 and len({s['outer_run'] for s in inputs})==20
    assert all(s['profile']==archive[0]['profile'] for s in inputs)
    rubric=hub.load_rubric(hub.RUBRIC)
    assert rubric==read(OLD/'rubric.json')
    settings={'model':'deepseek-flash','temperature':0,'seed':42,'max_tokens':4096}
    # Same-domain calibration from real no-think full-dialogue Static prompts.
    calibration=[]
    for name in ['r02_20261015','0929_g1_g4_g7_20261016']:
        bundle=ROOT/'humanlike_outputs/deepseek_judge'/name/'bundle'
        registry=read(bundle/'support/task_registry.json')
        events=[json.loads(line) for line in (bundle/'transport/calls.jsonl').read_text().splitlines()]
        selected={e['task_id']:e for e in events if e.get('no_think_verified') and registry[e['task_id']]['kind']=='recovery' and (e.get('usage') or {}).get('prompt_tokens')}
        for task_id,event in sorted(selected.items()):
            proxy=message_tokens([{'role':'user','content':registry[task_id]['prompt']}])
            calibration.append({'task_id':task_id,'source':name,'qwen_proxy':proxy,'deepseek_actual':event['usage']['prompt_tokens'],
                'ratio':event['usage']['prompt_tokens']/proxy})
    ratios=[r['ratio'] for r in calibration]
    factors={'p10':quantile(ratios,.1),'median':statistics.median(ratios),'p90':quantile(ratios,.9)}
    # Actual historical generation lengths; only a budgeting prior, not scores.
    historical=defaultdict(list)
    attempts=list((OLD/'workers').glob('*/sessions/*/*/attempt_*.json'))
    if not attempts:attempts=list((OLD/'sessions').glob('*/*/attempt_*.json'))
    seen=set()
    for path in attempts:
        data=read(path)
        key=(data.get('started_at'),data.get('category'),json.dumps(data.get('response'),sort_keys=True))
        if key in seen:continue
        seen.add(key)
        usage=(data.get('response') or {}).get('usage') or {}
        if usage.get('completion_tokens') is not None:
            historical[data['category']].append(usage['completion_tokens'])
    assert all(historical[k] for k in hub.CATEGORIES)
    requests=[];coverage=[]
    for sample in inputs:
        cohort='0929' if sample in archive else 'R02'
        # Membership checks by IDs are local only; IDs/groups never in prompts.
        patient=[m for m in sample['messages'] if m['role']=='client']
        eligible={f['id']: [m['message_id'] for m in patient if any(t in m['content'] for t in f.get('match_terms',[]))] for f in sample['profile']['stable_facts']}
        coverage.append({'session_id':sample['id'],'cohort':cohort,'group':sample['group'],'outer_run':sample['outer_run'],
            'session_number':sample['cbt_session'],'patient_turns':len(patient),'messages':len(sample['messages']),
            'factual_lexically_eligible':any(eligible.values()),'factual_candidate_ids':[k for k,v in eligible.items() if v],
            'cross_turn_minimum_eligible':len(patient)>=2})
        for category in hub.CATEGORIES:
            request=hub.make_request(sample,rubric,category,settings)
            proxy=message_tokens(request['messages'])
            requests.append({'session_id':sample['id'],'cohort':cohort,'group':sample['group'],'category':category,
                'qwen_input_proxy':proxy,'estimated_deepseek_input':math.ceil(proxy*factors['median'])})
    groups=[]
    for group in ['G1','G4','G7','patient_psi','roleplaydoh','anna_base','patientact','mindvoyager']:
        rows=[r for r in coverage if r['group']==group];parts=[r for r in requests if r['group']==group]
        counts=[r['patient_turns'] for r in rows]
        groups.append({'group':group,'outer_runs':len({r['outer_run'] for r in rows}),'sessions':len(rows),'patient_turns':sum(counts),
            'patient_turns_min':min(counts),'patient_turns_median':statistics.median(counts),'patient_turns_max':max(counts),
            'factual_lexically_eligible':sum(r['factual_lexically_eligible'] for r in rows),
            'cross_turn_minimum_eligible':sum(r['cross_turn_minimum_eligible'] for r in rows),
            'requests':len(parts),'qwen_input_proxy':sum(r['qwen_input_proxy'] for r in parts),
            'estimated_deepseek_input':sum(r['estimated_deepseek_input'] for r in parts)})
    scenarios=[]
    # No cache benefit assumed in any principal estimate.
    for scenario,factor,out_quantile,retries in [('low',factors['p10'],None,1.0),('central',factors['median'],.75,1.10),('high',max(1.10,factors['p90'])*1.10,.95,1.30)]:
        for scope in ['0929','R02','all']:
            part=[r for r in requests if scope=='all' or r['cohort']==scope]
            inp=math.ceil(sum(r['qwen_input_proxy'] for r in part)*factor*retries)
            # Qwen output lengths can differ from DeepSeek. High allows2x p95.
            out=math.ceil(sum((statistics.mean(historical[r['category']]) if out_quantile is None else quantile(historical[r['category']],out_quantile)) for r in part)*retries*(2 if scenario=='high' else 1))
            scenarios.append({'scenario':scenario,'scope':scope,'estimated_requests':math.ceil(len(part)*retries-1e-9),'input_tokens':inp,'output_tokens':out,
                'peak_cny':(2*inp+8*out)/1e6,'offpeak_cny':(inp+4*out)/1e6,'cache_hit_assumed':0,'retry_multiplier':retries})
    cap_input=math.ceil(sum(r['qwen_input_proxy'] for r in requests)*max(1.10,factors['p90'])*1.10*2.10)
    cap_output=len(requests)*2*4096
    bounds={'two_attempts_per_category':True,'requests_max':len(requests)*2,'input_tokens_conservative_estimate':cap_input,
        'output_token_cap':cap_output,'peak_cny_conservative':(2*cap_input+8*cap_output)/1e6,
        'offpeak_cny_conservative':(cap_input+4*cap_output)/1e6,
        'note':'Output cap is exact for 4096 tokens/attempt and one retry; input uses conservative tokenizer/error-text allowance, not an exact invoice cap.'}
    smoke_ids={s['id'] for s in archive if (s['group'],s['repeat'],s['cbt_session']) in {('G1',1,1),('G4',1,6),('G7',1,12)}}
    for group,ordinal in [('patient_psi',1),('roleplaydoh',6),('patientact',12),('mindvoyager',6)]:
        smoke_ids.add(next(s['id'] for s in baselines if s['group']==group and s['cbt_session']==ordinal))
    anna=min([s for s in baselines if s['group']=='anna_base'],key=lambda s:(sum(m['role']=='client' for m in s['messages']),s['cbt_session']))
    smoke_ids.add(anna['id']);smoke_ids.add(max(requests,key=lambda r:r['qwen_input_proxy'])['session_id'])
    smoke=[r for r in requests if r['session_id'] in smoke_ids]
    smoke_cost=(2*sum(r['estimated_deepseek_input'] for r in smoke)+8*sum(quantile(historical[r['category']],.75) for r in smoke))/1e6*1.10
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    result={'status':'offline_feasibility_only','judge_calls':0,'new_scores':0,'scope':'0929 G1/G4/G7 x5 + five R02 baselines x1',
        'groups':groups,'sessions':len(inputs),'outer_runs':20,'patient_turns':sum(r['patient_turns'] for r in coverage),'aspects':len(inputs)*9,'normal_requests':len(requests),
        'shared_profile_exact_equal':True,'old_rubric_exact_equal':True,'rubric_version':rubric['version'],
        'calibration':{'samples':len(calibration),'ratios':factors,'ratio_min':min(ratios),'ratio_max':max(ratios),'tokenizer_path':str(tokenizer_path),'tokenizer_sha256':hub.file_hash(tokenizer_path)},
        'historical_output_tokens':{k:{'n':len(v),'mean':statistics.mean(v),'p75':quantile(v,.75),'p95':quantile(v,.95),'max':max(v)} for k,v in historical.items()},
        'prompt_tokens_proxy':{'sum':sum(r['qwen_input_proxy'] for r in requests),'median':statistics.median(r['qwen_input_proxy'] for r in requests),'max':max(r['qwen_input_proxy'] for r in requests)},
        'scenarios':scenarios,'guarded_bound':bounds,'smoke':{'session_ids':sorted(smoke_ids),'sessions':len(smoke_ids),'normal_requests':len(smoke),'peak_cny_central':smoke_cost},
        'pricing':{'verified_date':'2026-10-16','source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/','model':'deepseek-flash','peak_input_miss_per_million':2,'peak_output_per_million':8,'offpeak_input_miss_per_million':1,'offpeak_output_per_million':4},
        'sources':{'old_inputs_sha256':hub.file_hash(OLD/'inputs.json'),'experiment_manifest_sha256':hub.file_hash(R02/'experiment_manifest.json'),'rubric_sha256':hub.file_hash(hub.RUBRIC),'budget_code_sha256':hub.file_hash(__file__)}}
    hub.save(output/'PATIENTHUB_DEEPSEEK_BUDGET_20261016.json',result)
    hub.save(output/'PATIENTHUB_INPUT_AUDIT_20261016.json',coverage)
    with (output/'PATIENTHUB_REQUEST_BUDGET_20261016.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(requests[0]));w.writeheader();w.writerows(requests)
    return result


if __name__=='__main__':
    print(json.dumps(audit(),ensure_ascii=False,indent=2))
