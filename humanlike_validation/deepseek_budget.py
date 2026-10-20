"""Offline workload/token budget from real ledgers and actual immutable prompts.
No client, model weights or inference are loaded. Qwen tokenizer is a proxy,
calibrated to recorded DeepSeek input usage on the same R01 patient requests.
"""
from __future__ import annotations
import argparse
from collections import defaultdict, Counter
from datetime import datetime
import json
import math
from pathlib import Path
import re
from statistics import median
from humanlike_validation.deepseek_judge import read, save, sha


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered)-1, int((len(ordered)-1)*fraction))] if ordered else 0


def estimate(experiment, bundle, reference, tokenizer_path):
    from tokenizers import Tokenizer
    from humanlike_validation.psi_bench_eval import make_comparison_prompt
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    def tokens(text):
        return len(tokenizer.encode(text, add_special_tokens=False).ids)
    def prompt_tokens(text):
        return tokens(text) + 8  # one user message + assistant start proxy
    rows = []
    for path in experiment.glob('api_cost/*/calls.jsonl'):
        for line in path.read_text().splitlines():
            row = json.loads(line); row['_baseline'] = path.parent.name.split('_r01_')[0]; rows.append(row)
    api = [r for r in rows if r.get('endpoint') == 'https://api.deepseek.com']
    local = [r for r in rows if r.get('cost_status') == 'not_billable_local']
    calibration = []
    for path in experiment.glob('api_cost/*/patient_calls.jsonl'):
        for line in path.read_text().splitlines():
            row = json.loads(line); usage = row.get('usage') or {}
            if row.get('route') == 'api' and usage.get('prompt_tokens'):
                proxy = sum(tokens(m['content'])+4 for m in row['messages'])+4
                calibration.append(usage['prompt_tokens']/proxy)
    ratio = median(calibration)
    ratios = {'low': percentile(calibration,.1), 'recommended': ratio, 'high': percentile(calibration,.9)}
    usage = lambda r,k: ((r.get('usage') or {}).get(k) or 0)
    input_total = sum(usage(r,'prompt_tokens') for r in api)
    output_total = sum(usage(r,'completion_tokens') for r in api)
    reasoning_total = sum(((r.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens') or 0 for r in api)
    # Full principles affect the LOCAL check prompt, not the API refine directly.
    # More check questions can expand refine inputs/output reasoning. Measure the
    # original supplied questions segment per real refine request, then allow
    # at most the restored 112/18 rule ratio; do not scale the whole dialogue.
    # Measure the exact question payload in recorded check parsed_response.
    checks = []
    for path in experiment.glob('api_cost/roleplay*/patient_calls.jsonl'):
        for line in path.read_text().splitlines():
            r = json.loads(line)
            if r['purpose'] == 'roleplaydoh.check' and isinstance(r.get('parsed_response'),dict):
                questions = (r['parsed_response'].get('result') or {}).get('questions', [])
                checks.append(tokens(json.dumps(questions,ensure_ascii=False)))
    extra_refine = sum(checks)*ratio*(112/18-1)
    rp_api = [r for r in api if r.get('purpose') == 'roleplaydoh.refine']
    rp_output = sum(usage(r,'completion_tokens') for r in rp_api)
    generation = {}
    # Quantile workloads sampled by actual baseline x meeting; preserve distinct
    # native auxiliary calls, Doctor generation, API reasoning and retries.
    grouped = defaultdict(lambda: defaultdict(list))
    for r in api:
        context = r.get('context') or {}; meeting = context.get('meeting_id') or 'unknown'
        grouped[r['_baseline']][meeting].append(r)
    study = read(bundle/'support/study.json')
    turns_by_run = Counter(s['run_id'] for s in study['sessions'] for m in s['messages'] if m['role']=='patient')
    source_mapping = read(bundle.parent/'gpt_humanlike_judge_private/20261014_r01/identity_map.json')
    turns_by_baseline = {item['baseline_id']:turns_by_run[alias] for alias,item in source_mapping.items()}
    for scenario in ['low','recommended','high']:
        counts=inp=out=0
        for baseline, meetings in grouped.items():
            blocks = list(meetings.values())
            if scenario == 'low':
                counts += 12*percentile([len(b) for b in blocks],.25)
                inp += 12*percentile([sum(usage(r,'prompt_tokens') for r in b) for b in blocks],.25)
                out += 12*percentile([sum(usage(r,'completion_tokens') for r in b) for b in blocks],.25)
            elif scenario == 'recommended':
                counts += sum(map(len,blocks))*1.15
                inp += sum(usage(r,'prompt_tokens') for b in blocks for r in b)*1.15
                out += sum(usage(r,'completion_tokens') for b in blocks for r in b)*1.15
            else:
                # Physical cap 12x60 patient turns per baseline. Use observed
                # per-turn purpose/call mixture plus tail-token inflation.
                multiplier = 720/turns_by_baseline[baseline]*1.25
                counts += sum(map(len,blocks))*multiplier
                inp += sum(usage(r,'prompt_tokens') for b in blocks for r in b)*multiplier
                out += sum(usage(r,'completion_tokens') for b in blocks for r in b)*multiplier
        if scenario == 'low': inp += extra_refine*.25; out += rp_output*.1
        elif scenario == 'recommended': inp += extra_refine*.5; out += rp_output*.5
        else: inp += extra_refine*6; out += rp_output*3
        generation[scenario] = {'requests': math.ceil(counts), 'input_tokens': math.ceil(inp), 'output_tokens': math.ceil(out)}
    # Historical package now includes actual dependent-phase prompts. Read only
    # lengths, never publish/reaggregate its answers as a new R01 evaluation.
    registry = read(bundle/'support/task_registry.json')
    unique = {}
    for task in registry.values():
        unit = re.sub(r':attempt\d+$','',task['unit_id'])
        key = (task['evaluator'],task['phase'],unit,task['kind'])
        if key not in unique or len(task['prompt']) < len(unique[key]['prompt']): unique[key]=task
    prompts = defaultdict(list)
    for t in unique.values(): prompts[t['kind']].append(prompt_tokens(t['prompt']))
    claim_sizes = []
    decoder = json.JSONDecoder()
    for task in unique.values():
        if task['kind'] != 'nli':
            continue
        for index, char in enumerate(task['prompt']):
            if char != '{':
                continue
            try:
                payload, _ = decoder.raw_decode(task['prompt'][index:])
            except ValueError:
                continue
            if isinstance(payload, dict) and 'current_claims' in payload:
                claim_sizes.extend(tokens(json.dumps(c, ensure_ascii=False)) for c in payload['current_claims'] + payload['earlier_patient_claims'])
                break
    claim_budget = math.ceil(percentile(claim_sizes,.95)*1.6)
    historical = defaultdict(list); historical_input = defaultdict(list)
    for name in ['judge_v2','state_v3']:
        for line in (experiment/'evaluation'/name/'judge_calls.jsonl').read_text().splitlines():
            r=json.loads(line)
            if name=='judge_v2' and r['purpose']=='state':continue
            if usage(r,'completion_tokens'):
                historical[r['purpose']].append(usage(r,'completion_tokens')); historical_input[r['purpose']].append(usage(r,'prompt_tokens'))
    observed_answer = defaultdict(list)
    for path in (bundle/'outputs').glob('*.jsonl'):
        for line in path.read_text().splitlines():
            r=json.loads(line); t=registry.get(r['task_id'])
            if t and r.get('response') is not None: observed_answer[t['kind']].append(tokens(json.dumps(r['response'],ensure_ascii=False)))
    ptc_n = len(prompts['ptc']); emo_n=len(prompts['emotion']); turn_n=read(bundle/'BUNDLE_MANIFEST.json')['counts']['patient_turns']
    # Static counts are exact. NLI/state depend on future valid extractions;
    # use observed tasks for low, allowance for repaired coverage for central,
    # and all aligned native rows for high. No invented state for other methods.
    aligned=sum(r['alignment_status']=='aligned' for r in read(bundle/'support/study.json')['state_rows'])
    requests = {
        'low': {'ptc_emotion':{'ptc':ptc_n,'emotion':emo_n}, 'static_profile':{k:len(prompts[k]) for k in ['recovery','core','root','background']},
            'longitudinal':{'extract':turn_n,'nli':len(prompts['nli'])}, 'state_expression':{k:len(prompts[k]) for k in ['construct','state_judge','verify','difference']}},
        'recommended': {'ptc_emotion':{'ptc':ptc_n,'emotion':emo_n}, 'static_profile':{k:len(prompts[k]) for k in ['recovery','core','root','background']},
            'longitudinal':{'extract':turn_n,'nli':max(len(prompts['nli']),math.ceil(turn_n*.2))}, 'state_expression':{'construct':len(prompts['construct']),'state_judge':aligned+30,'verify':math.ceil(aligned*.6)+30,'difference':30}},
        'high': {'ptc_emotion':{'ptc':ptc_n,'emotion':emo_n}, 'static_profile':{k:len(prompts[k]) for k in ['recovery','core','root','background']},
            'longitudinal':{'extract':turn_n,'nli':turn_n}, 'state_expression':{'construct':len(prompts['construct']),'state_judge':aligned+30,'verify':aligned+30,'difference':30}}}
    evaluation={};details={}
    for scenario in requests:
        evaluation[scenario]={};details[scenario]={}
        retry={'low':1,'recommended':1.10,'high':1.30}[scenario]
        for evaluator, kinds in requests[scenario].items():
            total={'requests':0,'input_tokens':0,'output_tokens':0};details[scenario][evaluator]={}
            for kind,n in kinds.items():
                actual = prompts[kind]
                # Retain exact prompt-size sums for existing tasks; scale the
                # measured stage-specific mean only for newly possible tasks.
                inp=sum(actual)*n/len(actual)*ratios[scenario]
                if scenario=='high' and kind=='nli':
                    # Maximum earlier prior=48; conservative additional atomic
                    # claim/quote budget at 1.6 x observed P95 per claim.
                    inp=n*(max(actual)+48*claim_budget+6*claim_budget)*ratios[scenario]
                elif scenario=='high':inp*=1.25
                outs = historical.get(kind) or observed_answer.get(kind) or historical.get('longitudinal' if kind in {'extract','nli'} else 'state')
                center=sum(outs)/len(outs)
                out_per={'low':center, 'recommended':max(center,percentile(outs,.75)), 'high':max(center,percentile(outs,.95))}[scenario]
                fallback = historical.get('longitudinal' if kind in {'extract','nli'} else 'state' if kind in {'construct','state_judge','verify','difference'} else kind, [])
                if fallback:
                    out_per = max(out_per, sum(fallback)/len(fallback) if scenario=='low' else percentile(fallback,.75 if scenario=='recommended' else .95))
                if kind=='nli' and scenario=='high':out_per=max(out_per,6*claim_budget)
                detail={'requests':math.ceil(n*retry),'input_tokens':math.ceil(inp*retry),'output_tokens':math.ceil(n*out_per*retry)}
                details[scenario][evaluator][kind]=detail
                for k in total:total[k]+=detail[k]
            evaluation[scenario][evaluator]=total
    esc={}
    sessions=read(reference/'sessions.json')
    for scenario in requests:
        esc[scenario]={}
        for kind in ['ptc','emotion']:
            sizes=[prompt_tokens(make_comparison_prompt(kind,s['messages'],i)) for s in sessions for i,m in enumerate(s['messages']) if m['role']=='patient']
            outs=historical[kind]; per=sum(outs)/len(outs) if scenario=='low' else percentile(outs,.75 if scenario=='recommended' else .95)
            retry={'low':1,'recommended':1.1,'high':1.3}[scenario]
            esc[scenario][kind]={'requests':math.ceil(len(sizes)*retry),'input_tokens':math.ceil(sum(sizes)*ratios[scenario]*retry*(1.25 if scenario=='high' else 1)), 'output_tokens':math.ceil(len(sizes)*per*retry)}
    pricing=read('data/deepseek_pricing.v1.json')['models']['deepseek-flash']
    # Low: offpeak,50% hit; central: peak,0% hit; high: peak,0% hit.
    def price(row,scenario):
        rates=pricing['off_peak' if scenario=='low' else 'peak']; hit=.5 if scenario=='low' else 0
        row['cost_cny']=round((row['input_tokens']*(hit*rates['prompt_cache_hit']+(1-hit)*rates['prompt_cache_miss'])+row['output_tokens']*rates['completion'])/1e6,4)
    for scenario in requests:
        price(generation[scenario],scenario)
        for r in evaluation[scenario].values():price(r,scenario)
        for r in esc[scenario].values():price(r,scenario)
    elapsed = defaultdict(float)
    for row in rows:
        if row.get('response_received_at') and row.get('request_started_at'):
            seconds = max(0,(datetime.fromisoformat(row['response_received_at'])-datetime.fromisoformat(row['request_started_at'])).total_seconds())
            elapsed['local' if row.get('cost_status')=='not_billable_local' else 'api'] += seconds
            if row.get('purpose')=='roleplaydoh.check': elapsed['roleplay_check'] += seconds
    audit={'receipt_worker_hours':{k:round(v/3600,4) for k,v in elapsed.items()},'pricing_source_sha256':sha('data/deepseek_pricing.v1.json'),'pricing_verified_date':'2026-10-15','actual_api_calls':len(api),'input_tokens':input_total,'output_tokens':output_total,'reasoning_tokens_included_in_output':reasoning_total,
        'cache_hit_tokens':sum(usage(r,'prompt_cache_hit_tokens') for r in api),'local_calls':len(local),
        'local_input_tokens':sum(usage(r,'prompt_tokens') for r in local),'local_output_tokens':sum(usage(r,'completion_tokens') for r in local),
        'calibration_samples':len(calibration),'deepseek_over_qwen_input_ratio':{k:round(v,4) for k,v in ratios.items()},
        'generation_roleplay_question_extra_tokens_full_ratio':round(extra_refine),'generation_roleplay_output_tokens':rp_output,
        'measured_existing_prompts':{k:{'requests':len(v),'input_tokens_qwen':sum(v),'p50':percentile(v,.5),'p95':percentile(v,.95)} for k,v in prompts.items()},
        'historical_output_tokens':{k:{'n':len(v),'p50':percentile(v,.5),'p75':percentile(v,.75),'p95':percentile(v,.95),'mean':round(sum(v)/len(v),2)} for k,v in historical.items()},
        'native_aligned_rows':aligned,'nli_claim_input_tokens':{'n':len(claim_sizes),'p95':percentile(claim_sizes,.95),'max':max(claim_sizes),'high_budget_per_claim':claim_budget},'source_ledger_sha256':{str(p):sha(p) for p in experiment.glob('api_cost/*/calls.jsonl')},
        'task_registry_sha256':sha(bundle/'support/task_registry.json'),'tokenizer_sha256':sha(tokenizer_path)}
    cap_evaluation = {}
    for evaluator, row in evaluation['high'].items():
        multiplier = 1 if evaluator == 'static_profile' else (3600/turn_n if evaluator != 'state_expression' else 1440/aligned)
        # PTC multiplier also overcounts first8, deliberately conservative.
        item = {k: math.ceil(v*multiplier) for k,v in row.items() if k != 'cost_cny'}
        price(item,'high'); cap_evaluation[evaluator] = item
    totals={}
    for scenario in requests:
        gen=generation[scenario]['cost_cny'];ev=sum(x['cost_cny'] for x in evaluation[scenario].values());ref=sum(x['cost_cny'] for x in esc[scenario].values())
        if scenario == 'high': ev = sum(x['cost_cny'] for x in cap_evaluation.values())
        totals[scenario]={'r02_generation':gen,'r02_evaluation':round(ev,4),'esc':round(ref,4),'r02_all':round(gen+ev+ref,4),
            'formal_5_repeats_generation':round(5*gen,4),'formal_5_repeats_evaluation':round(5*ev,4),
            'formal_5_repeats_plus_one_esc':round(5*(gen+ev)+ref,4),'pilot_plus_formal_plus_two_esc':round(6*(gen+ev)+2*ref,4)}
    return {'schema_version':1,'generated_offline':True,'no_judge_calls':True,'audit':audit,'generation':generation,'evaluation':evaluation,'evaluation_by_kind':details,'cap_evaluation_high':cap_evaluation,'esc':esc,'totals_cny':totals}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--experiment',type=Path,default=Path('humanlike_outputs/doctor_adapter/baseline_first_round_20261014'))
    p.add_argument('--bundle',type=Path,default=Path('humanlike_outputs/gpt_judge/gpt_humanlike_judge_bundle'))
    p.add_argument('--reference',type=Path,default=Path('humanlike_outputs/deepseek_judge/frozen_esc_inputs_v1'))
    p.add_argument('--tokenizer',type=Path,default=Path('/data/zyli/MODEL/Qwen3-8B/tokenizer.json'))
    p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    result=estimate(args.experiment,args.bundle,args.reference,args.tokenizer);save(args.output,result)
    print(json.dumps(result['totals_cny'],ensure_ascii=False))
if __name__=='__main__':main()
