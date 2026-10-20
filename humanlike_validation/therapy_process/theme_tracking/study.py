"""Preparation/verification/mock entry points never create an API client."""
from collections import Counter
from pathlib import Path
import json
import shutil

from humanlike_validation.deepseek_judge import read, save, sha
from . import protocol
from .sources import ROOT, DEFAULT, load_sources, shared_stages, linking_task
from .metrics import csv_write


def code_hashes():
    paths=list(Path(__file__).parent.rglob('*.py'))+list(protocol.ASSETS.glob('*'))
    paths += [ROOT/p for p in ('humanlike_validation/deepseek_judge.py','humanlike_validation/patienthub_deepseek.py',
                              'humanlike_validation/patienthub_eval.py','humanlike_validation/psychological_dynamics/study.py',
                              'modules/model/api_cost.py','runshells/humanlike_validation/therapy_process/run_tapct.py')]
    return {str(p):sha(p) for p in paths if p.is_file()}


def prepare(output=DEFAULT):
    from .budget import estimate
    output=Path(output)
    if output.exists():raise FileExistsError('choose a fresh preparation bundle; never overwrite')
    tasks,mapping,coverage,hashes=load_sources()
    pricing=read(ROOT/'data/deepseek_pricing.v1.json')
    if pricing['models']['deepseek-flash']['peak']!={'prompt_cache_hit':.04,'prompt_cache_miss':2.,'completion':8.}:
        raise ValueError('shared budget reservation must be reviewed for changed pricing')
    budget=estimate(tasks,mapping,pricing)
    output.mkdir(parents=True)
    save(output/'tasks_A.json',tasks)
    save(output/'requests_A.json',{t['id']:protocol.request_for(t) for t in tasks})
    save(output/'private/source_map.json',mapping);save(output/'private/source_hashes.json',hashes)
    save(output/'coverage.json',coverage);csv_write(output/'coverage.csv',coverage)
    save(output/'pricing.json',pricing)
    save(output/'pricing_verification.json',{'verified_date_beijing':'2026-10-19',
         'source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/',
         'advertised_version':'DeepSeek-V4.1-Flash-1017','rates_match_snapshot':True,
         'peak':'北京时间周一至周五（法定节假日除外）09–12、14–18；其余闲时',
         'actual_model':'pin first authorized response; no model API probe made',
         'holiday_note':'shared calculator lacks holiday overrides; conservative peak estimate retained'})
    save(output/'budget_estimate.json',budget);csv_write(output/'request_budget.csv',budget['requests'])
    runs=sorted({m['run_alias'] for m in mapping.values()})
    plans=[{'id':r+'_LINK','phase':'B','dependencies':[t['id'] for t in tasks if mapping[t['id']]['run_alias']==r],
            'materialization':'full raw sessions + A validated events including warnings/errors; actual request saved before execution',
            'max_input_bytes':budget['B_payload_byte_ceilings'][r+'_LINK']} for r in runs]
    save(output/'tasks_B_plan.json',plans)
    save(output/'cache_policy.json',{'exact_TAPCT_cache_hits':0,'historical_scores_reused':False,
         'key':'phase + protocol/source task hash + exact request + actual model identity',
         'retry':'2 persisted attempts maximum incl. unknown transport; quote warnings NEVER retry',
         'resume':'raw attempt responses revalidated; no fresh calls for valid cached output',
         'B_dependency':'immutable materialized B payload pins A results; changed A requires new version'})
    shutil.copytree(protocol.ASSETS,output/'protocols')
    summary={'sessions':len(tasks),'outer_runs':len(runs),'patient_turns':sum(r['patient_turns'] for r in coverage),
             'raw_source_hash_checks':len(tasks),'raw_speech_comparisons':len(tasks),
             'group_sessions':dict(Counter(m['group'] for m in mapping.values())),
             'new_simulations':0,'paid_api_calls':0,'private_source_fields_sent_to_judge':False}
    save(output/'source_audit.json',summary)
    save(output/'manifest.json',{'version':protocol.VERSION,'settings':protocol.SETTINGS,
         'shared_stages':shared_stages(mapping),'summary':summary,'code_hashes':code_hashes(),
         'scope':'exploratory TAPCT, no APES/IMCS scores; single common case',
         'immutable':{str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}})
    return {'mode':'prepared_offline','output':str(output),**summary}


def verify(output=DEFAULT):
    output=Path(output);manifest=read(output/'manifest.json')
    for n,h in manifest['immutable'].items():
        if sha(output/n)!=h:raise ValueError('immutable artifact changed: '+n)
    if code_hashes()!=manifest['code_hashes']:raise ValueError('protocol/dependency code changed; review and prepare a fresh version')
    for p,h in read(output/'private/source_hashes.json').items():
        if sha(p)!=h:raise ValueError('source changed: '+p)
    return manifest


def mock(output=DEFAULT):
    """Full cohort wiring only. Empty annotations are fixtures, never semantic estimates."""
    output=Path(output);verify(output)
    tasks=read(output/'tasks_A.json');mapping=read(output/'private/source_map.json')
    a={};b={};raw={}
    for t in tasks:
        annotation={'observations':[{'theme':x['id'],'status':'insufficient_material',
                                    'rationale':'MOCK固定占位，不表示真实对话材料不足。'} for x in t['payload']['themes']], 'events':[]}
        raw[t['id']]={'model':'offline-fixture','choices':[{'finish_reason':'stop','message':{'content':json.dumps(annotation,ensure_ascii=False)}}]}
        a[t['id']]=protocol.validate_raw(raw[t['id']],t)
    for run in sorted({m['run_alias'] for m in mapping.values()}):
        t=linking_task(run,tasks,mapping,a)
        b[t['id']]=protocol.validate_B({'chains':[],'links':[]},t)
    save(output/'mock/responses_A.json',raw);save(output/'mock/results_A.json',a);save(output/'mock/results_B.json',b)
    from .metrics import report
    result=report(output,mock=True)
    save(output/'mock/MOCK_ONLY.json',{'api_calls':0,'real_semantic_accuracy':None,'A_tasks':len(a),'B_tasks':len(b),
         'warning':'empty fixtures exercise loading/schema/linking/aggregation/review only; no real psychological labels or scores'})
    return {'mode':'mock','A_ok':sum(r['status']=='ok' for r in a.values()),'B_ok':sum(r['status']=='ok' for r in b.values()),'api_calls':0,**result}
