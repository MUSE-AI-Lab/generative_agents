"""Read existing validated transcripts, freeze blind tasks, estimate real payloads."""
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median, mean
import math
import random
import shutil
import json
import subprocess

from humanlike_validation.annomi_kokoro.study import simulated, write_csv, HUB, PRIVATE, GROUPS, LABELS
from humanlike_validation.baseline_inputs.study import load_study
from humanlike_validation.patienthub_budget import R02
from humanlike_validation.deepseek_judge import read, save, sha, digest
from . import observer
from .scales import ROOT

DEFAULT = ROOT / 'humanlike_outputs/psychological_dynamics/0929_r02_20261018'
DOCS = ROOT / 'docs/02_实验分析与评估/类人验证/Psychological_Dynamics纵向验证'
SETTINGS = {'model':'deepseek-flash','max_tokens':4096,'max_attempts':2,'workers':4,'budget_cny':15.0}
TOKENIZER = Path('/data/zyli/MODEL/Qwen3-8B/tokenizer.json')
TOKENIZER_PYTHON = Path('/data/zyli/conda/envs/easysteer/bin/python')


def token_counts(texts, tokenizer_path, tokenizer_python=TOKENIZER_PYTHON):
    """CPU-only local tokenization; use the existing tokenizer env if necessary."""
    texts=list(dict.fromkeys(texts))
    try:
        from tokenizers import Tokenizer
    except ImportError:
        # Do not install packages into the user's environments or load model weights.
        script=('import json,sys; from tokenizers import Tokenizer; '
                't=Tokenizer.from_file(sys.argv[1]); '
                'print(json.dumps([len(t.encode(s,add_special_tokens=False).ids) for s in json.load(sys.stdin)]))')
        completed=subprocess.run([str(tokenizer_python),'-c',script,str(tokenizer_path)],
            input=json.dumps(texts,ensure_ascii=False),text=True,capture_output=True,check=True,timeout=180)
        sizes=json.loads(completed.stdout)
        backend=str(tokenizer_python)
    else:
        tokenizer=Tokenizer.from_file(str(tokenizer_path))
        sizes=[len(tokenizer.encode(s,add_special_tokens=False).ids) for s in texts]
        backend='current Python tokenizers'
    if len(sizes)!=len(texts):raise ValueError('tokenizer output size mismatch')
    return dict(zip(texts,sizes)),backend


def output_length_example(task):
    quote=next(m['content'] for m in task['current_session']['messages'] if m['role']=='patient')[:60]
    return json.dumps({'domains':{k:{'state':'present','intensity':2,'temporal_scope':'recent',
        'evidence':[{'message_id':'M0002','quote':quote}],
        'rationale':'患者近期的可观察表达；仅用于输出长度预算，未作真实标注。'} for k in observer.DOMAINS}},ensure_ascii=False)


def protocol_sources():
    package=Path(__file__).parent
    paths=list(package.glob('*.py'))
    paths += [ROOT/p for p in ('humanlike_validation/patienthub_deepseek.py','humanlike_validation/patienthub_eval.py',
                              'humanlike_validation/deepseek_judge.py','modules/model/api_cost.py',
                              'humanlike_validation/annomi_kokoro/study.py','humanlike_validation/baseline_inputs/study.py',
                              'experiment_eval/loader.py','experiment_eval/statistics.py','runshells/simulation/scales/scale_protocol.py',
                              'runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py')]
    return {str(p):sha(p) for p in paths}


def blind_tasks(sessions):
    runs=sorted({s['run'] for s in sessions}); random.Random(20261018).shuffle(runs)
    aliases={run:f'B{i:03d}' for i,run in enumerate(runs,1)}
    tasks, mappings, coverage=[],{},[]
    for run in runs:
        sequence=sorted([s for s in sessions if s['run']==run],key=lambda s:s['ordinal'])
        if [s['ordinal'] for s in sequence] != list(range(1,len(sequence)+1)):
            raise ValueError('session sequence has gaps/duplicates')
        previous=None
        for s in sequence:
            alias=aliases[run]; task_id=f'{alias}_S{s["ordinal"]:02d}'
            # All provenance, methods, doctor IDs and stage IDs stay outside requests.
            messages=[{'message_id':f'M{i:04d}','role':{'client':'patient','therapist':'doctor'}[m['role']],
                       'content':m['content']} for i,m in enumerate(s['messages'],1)]
            stamp=datetime.fromisoformat(s['started_at'])
            gap=(stamp-datetime.fromisoformat(previous['started_at'])).total_seconds()/86400 if previous else None
            if gap is not None and gap < 0:
                raise ValueError('reversed actual session time')
            past=[] if previous is None else [{'days_before_current':gap,'messages':previous['messages']}]
            current={'messages':messages}
            task={'id':task_id,'past_context':past,'current_session':current}
            task['input_sha256']=digest(task);tasks.append(task)
            mappings[task_id]={'group':s['group'],'run_alias':alias,'original_run':run,'ordinal':s['ordinal'],
                               'stage':s['stage'],'started_at':s['started_at'],'source':s['source'],
                               'message_map':dict(zip((m['message_id'] for m in messages),(m['message_id'] for m in s['messages'])))}
            coverage.append({'task_id':task_id,**{k:mappings[task_id][k] for k in ('group','run_alias','ordinal','stage','started_at')},
                             'patient_turns':sum(m['role']=='patient' for m in messages),'prior_sessions':len(past),
                             'days_since_previous':gap,'termination':s['termination']})
            previous={'started_at':s['started_at'],'messages':messages}
    return sorted(tasks,key=lambda t:t['id']),mappings,coverage


def cost_tokens(pricing, inputs, outputs, tier, hit_fraction=0):
    rates=pricing['models']['deepseek-flash'][tier]
    return (inputs*(rates['prompt_cache_miss']*(1-hit_fraction)+rates['prompt_cache_hit']*hit_fraction)+outputs*rates['completion'])/1e6


def estimate(tasks, coverage, settings, pricing, tokenizer_path=TOKENIZER, tokenizer_python=TOKENIZER_PYTHON):
    events=[];receipts={};texts=[]
    for path in sorted((HUB/'sessions').glob('*/*/attempt_*.json')):
        r=read(path);usage=(r.get('response') or {}).get('usage') or {}
        if not r.get('no_think_verified') or not usage.get('prompt_tokens'):continue
        events.append(r);receipts[str(path)]=sha(path)
        texts.extend(m['content'] for m in r['request']['messages'])
    requests={t['id']:observer.request_for(t,settings) for t in tasks}
    for t in tasks:
        texts.extend(m['content'] for m in requests[t['id']]['messages'])
        texts.append(output_length_example(t))
    counted,backend=token_counts(texts,tokenizer_path,tokenizer_python)
    def tokens(value):return counted[value]
    def message_tokens(messages):return 4+sum(4+tokens(m['content']) for m in messages)
    # Reuse same-domain actual no-think PatientHub request/response receipts.
    ratios,latencies=[],[]
    for r in events:
        usage=r['response']['usage']
        ratios.append(usage['prompt_tokens']/message_tokens(r['request']['messages']))
        if r.get('started_at') and r.get('finished_at'):
            latencies.append((datetime.fromisoformat(r['finished_at'])-datetime.fromisoformat(r['started_at'])).total_seconds())
    if not ratios:raise ValueError('no real no-think input calibration receipts')
    p90=sorted(ratios)[int((len(ratios)-1)*.9)]
    rows=[]; by_id={r['task_id']:r for r in coverage}
    for task in tasks:
        request=requests[task['id']]
        proxy=message_tokens(request['messages'])
        # Output shape built from real current-patient text, not clinical labels.
        output_proxy=tokens(output_length_example(task))
        rows.append({'task_id':task['id'],'group':by_id[task['id']]['group'],'input_proxy':proxy,
                     'input_tokens':math.ceil(proxy*median(ratios)),
                     'high_input_tokens':math.ceil(proxy*max(1.1,p90)*1.10),
                     'output_tokens':math.ceil(output_proxy*max(1,median(ratios))),
                     'input_byte_bound':len(json.dumps(request['messages'],ensure_ascii=False).encode())+1024})
    per_method=[]
    for g in GROUPS:
        rs=[r for r in rows if r['group']==g]; cv=[r for r in coverage if r['group']==g]
        per_method.append({'group':g,'label':LABELS[g],'outer_runs':len({r['run_alias'] for r in cv}),
                           'requests':len(rs),'patient_turns':sum(r['patient_turns'] for r in cv),
                           'input_tokens':sum(r['input_tokens'] for r in rs),'output_tokens':sum(r['output_tokens'] for r in rs),
                           'peak_all_miss_cny':cost_tokens(pricing,sum(r['input_tokens'] for r in rs),sum(r['output_tokens'] for r in rs),'peak')})
    scenarios=[]
    for name, multiplier, inp, out in [('base',1,sum(r['input_tokens'] for r in rows),sum(r['output_tokens'] for r in rows)),
                                       ('recommended_25pct_retry_allowance',1.25,sum(r['input_tokens'] for r in rows),sum(r['output_tokens'] for r in rows)),
                                       ('all_two_attempts_high',2,sum(r['high_input_tokens'] for r in rows),len(rows)*settings['max_tokens'])]:
        inputs,outputs=math.ceil(inp*multiplier),math.ceil(out*multiplier)
        for tier in ('peak','off_peak'):
            for hit in (0,.5,1):
                scenarios.append({'scenario':name,'requests':math.ceil(len(rows)*multiplier),'input_tokens':inputs,'output_tokens':outputs,
                                  'tier':tier,'cache_hit_fraction':hit,'cost_cny':cost_tokens(pricing,inputs,outputs,tier,hit)})
    bound=cost_tokens(pricing,sum(r['input_byte_bound'] for r in rows)*settings['max_attempts'],
                      len(rows)*settings['max_attempts']*settings['max_tokens'],'peak')
    return {'api_calls':0,'requests':rows,'per_method':per_method,'scenarios':scenarios,
            'calibration':{'n':len(ratios),'median_ratio':median(ratios),'p90_ratio':p90,
                           'tokenizer':str(tokenizer_path),'tokenizer_sha256':sha(tokenizer_path),'tokenizer_backend':backend,'receipt_hashes':receipts,
                           'output_estimate':'ten-domain structured example sized with actual patient text, not inferred annotations'},
            'reservation_bound_all_first_payloads_two_attempts_cny':bound,
            'hard_budget_cny':settings['budget_cny'],'bound_note':'each exact outgoing payload is reserved again; retry payload unchanged',
            'time_plan':{'historical_request_latency_p50_s':median(latencies),'historical_request_latency_p90_s':sorted(latencies)[int((len(latencies)-1)*.9)],
                         'workers':settings['workers'],'assumed_observer_latency_s':[15,60],
                         'base_wall_minutes':[len(tasks)*s/settings['workers']/60 for s in (15,60)],
                         'with_25pct_retries_minutes':[len(tasks)*s/settings['workers']/60*1.25 for s in (15,60)],
                         'note':'planning estimate; new observer output/queue latency unmeasured. SDK retries disabled, two persisted attempts maximum.'}}


def prepare(output=DEFAULT, budget_cny=15, tokenizer=TOKENIZER, tokenizer_python=TOKENIZER_PYTHON):
    output=Path(output)
    if output.exists():raise FileExistsError('choose a fresh bundle; existing artifacts are immutable')
    if not math.isfinite(budget_cny) or budget_cny <= 0:raise ValueError('positive finite budget required')
    sessions,hashes=simulated()  # Existing source-map and accepted-transcript adapter, 120 sessions.
    study=load_study(R02,include_real_quality_issues=True)  # Commit/native ledger integrity check.
    hub_inputs=read(HUB/'inputs.json');by_id={s['id']:s for s in hub_inputs}
    identities=read(PRIVATE/'identity_map.json')
    for s in sessions:
        s['started_at']=by_id[s['id']]['started_at']
        # Historical identity is G1_R01, while scales use the archived run folder.
        # Resolve it from the already validated source map, without a new reader.
        parts=Path(s['source']['path']).parts
        s['run']=(parts[parts.index('checkpoints')+1] if s['group']=='G1' else identities[s['run']]['run'])
    hashes.update({str(p):sha(p) for p in (HUB/'inputs.json',PRIVATE/'identity_map.json',PRIVATE/'source_map.json',R02/'experiment_manifest.json')})
    native_audit={run:{k:meta[k] for k in ('baseline_id','actual_meetings','treatment_completed','matches_main_generation_condition','patient_data_quality','doctor_data_quality')} for run,meta in study.runs.items()}
    for entry in study.manifest['runs'].values():
        folder=R02/entry['run_dir']
        for name in ('baseline_run_manifest.json','baseline_checkpoint.json','checkpoints/latest.json','resolved_doctor_config.json',
                     'effective_check_backend_policy.json','effective_generation_policy.json'):
            path=folder/name
            if path.is_file():hashes[str(path)]=sha(path)
    tasks,mappings,coverage=blind_tasks(sessions)
    if len(tasks)!=120 or len({m['run_alias'] for m in mappings.values()})!=10:
        raise ValueError('expected G1 five runs and five single-run baselines')
    settings={**SETTINGS,'budget_cny':float(budget_cny)}
    pricing=read(ROOT/'data/deepseek_pricing.v1.json')
    # Existing Budget reserves with these verified worst-case peak rates.
    if pricing['models']['deepseek-flash']['peak'] != {'prompt_cache_hit':.04,'prompt_cache_miss':2.,'completion':8.}:
        raise ValueError('review shared reservation logic after pricing change')
    budget=estimate(tasks,coverage,settings,pricing,tokenizer,tokenizer_python)
    stages={g:set(r['stage'] for r in coverage if r['group']==g) for g in GROUPS}
    common=sorted(set.intersection(*stages.values()))
    output.mkdir(parents=True)
    save(output/'tasks.json',tasks);save(output/'private/source_map.json',mappings)
    save(output/'requests.json',{t['id']:observer.request_for(t,settings) for t in tasks})
    save(output/'private/native_run_audit.json',native_audit);save(output/'private/source_hashes.json',hashes)
    save(output/'coverage.json',coverage);write_csv(output/'coverage.csv',coverage)
    save(output/'budget_estimate.json',budget);write_csv(output/'request_budget.csv',budget['requests'])
    save(output/'pricing.json',pricing)
    save(output/'pricing_verification.json',{'verified_date':'2026-10-18','source':pricing['source'],
        'advertised_model_version':'DeepSeek-V4.1-Flash-1017','rates_match_local_snapshot':True,
        'note':'actual returned model identity frozen on first authorized call; weekends off peak; holiday exception absent in shared calculator, conservative overcharge estimate possible'})
    save(output/'cache/reuse_audit.json',{'exact_observer_cache_hits':0,'pending_sessions':len(tasks),
         'reviewed':['PatientHub nine quality aspects','PTC / direct-Valence','PSYCHE native-state expression','Common-Case stable facts','AnnoMI/Kokoro process labels'],
         'decision':'reuse accepted transcripts, hashes, source maps, tokenizer calibration and transport; no legally equivalent nine-symptom session rubric exists. Do not relabel prior scores.'})
    code=output/'code';code.mkdir()
    for p in Path(__file__).parent.glob('*.py'):shutil.copyfile(p,code/p.name)
    manifest={'schema_version':1,'observer_version':observer.VERSION,'settings':settings,'sessions':120,'outer_runs':10,
              'scope':'G1 x5 + five R02 baselines x1; one structured request per session',
              'shared_stages':common,'stages_by_group':{g:sorted(s) for g,s in stages.items()},
              'past_context_policy':'one previous full session, same run only; no future, no previous generated labels',
              'api_calls_at_preparation':0,'new_simulation':False,'code_hashes':protocol_sources(),
              'immutable':{str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}}
    save(output/'manifest.json',manifest)
    return {'mode':'prepared_offline','tasks':len(tasks),'api_calls':0,'common_stages':common,'output':str(output)}


def verify(output, sources=True):
    output=Path(output);m=read(output/'manifest.json')
    for name,expected in m['immutable'].items():
        if sha(output/name)!=expected:raise ValueError('frozen artifact changed: '+name)
    if protocol_sources()!=m['code_hashes']:raise ValueError('scoring/dependency code changed; audit before resuming')
    if sources:
        for path,expected in read(output/'private/source_hashes.json').items():
            if sha(path)!=expected:raise ValueError('source changed: '+path)
    if (output/'scale_manifest.json').exists():
        scale_manifest=read(output/'scale_manifest.json')
        for name,expected in scale_manifest['immutable'].items():
            if sha(output/name)!=expected:raise ValueError('scale artifact changed: '+name)
        if sources:
            for path,expected in scale_manifest['source_hashes'].items():
                if sha(path)!=expected:raise ValueError('scale source changed: '+path)
    return m
