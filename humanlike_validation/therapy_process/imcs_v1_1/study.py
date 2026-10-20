"""Reuse verified speech, independently freeze all v1.1 tasks; no generation imports."""
from collections import Counter
from pathlib import Path
import math
import shutil
from humanlike_validation.deepseek_judge import read, save, sha, digest
from humanlike_validation.therapy_process.imcs.study import (
    ROOT, DEFAULT as OLD, GROUPS, NAMES, verify as verify_v1_0,
)
from . import protocol
from .metrics import segmentation_identity

DEFAULT=ROOT/'humanlike_outputs/therapy_process/imcs_classic_v1_1'
DOCS=ROOT/'docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证/v1.1'


def coding_task(session,previous,narrative):
    return protocol.task('coding',session['session_id'],{
        'problematic_narrative':narrative,'previous_session':previous,'current_session':session})


def prepare(output=DEFAULT):
    output=Path(output)
    if output.exists():raise FileExistsError('independent output exists; use resume, never reprepare')
    verify_v1_0(OLD)
    sessions=read(OLD/'sessions.json');runs=read(OLD/'private/runs.json')
    if len(sessions)!=360 or len(runs)!=30 or Counter(v['group'] for v in runs.values())!=Counter({g:5 for g in GROUPS}):
        raise ValueError('cohort incomplete; no imputation')
    if len({digest(s['messages']) for s in sessions})!=360:raise ValueError('duplicate speech')
    # All original outputs, requests, caches, plots, prompts, code and documents retained.
    archive=output/'v1_0_archive';archive.mkdir(parents=True)
    frozen_files={}
    for source,target in [(OLD,archive/'outputs'),(ROOT/'humanlike_validation/therapy_process/imcs',archive/'code'),
                          (DOCS.parent,archive/'docs')]:
        shutil.copytree(source,target,ignore=shutil.ignore_patterns('__pycache__','v1.1'))
        for p in source.rglob('*'):
            if p.is_file() and '__pycache__' not in p.parts and 'v1.1' not in p.relative_to(source).parts:
                frozen_files[str(p)]=sha(p)
    save(archive/'preservation_manifest.json',{'original_files':frozen_files,'files':len(frozen_files),
        'scope':'complete original v1.0 outputs + current v1.0 source + original documents; no overwrite'})
    for name in ('sessions.json','pricing.json','segmentation.json','source_audit.json'):
        shutil.copyfile(OLD/name,output/name)
    shutil.copytree(OLD/'private',output/'private')
    # Original run aliases remain neutral and allow within-transcript version comparison.
    common=read(OLD/'tasks_narrative.json')[0]['payload']['common_case']
    tasks=[protocol.task('narrative',alias+'_N',{'common_case':common,'sessions':[
        s for s in sessions if s['session_id'].startswith(alias+'_')]}) for alias in sorted(runs)]
    save(output/'tasks_narrative.json',tasks)
    save(output/'pricing_verification.json',{'verified_at':'2026-10-19','source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/',
        'model':'DeepSeek-V4.1-Flash-1017','peak_cny_per_million':{'hit':.04,'miss':2,'output':8},
        'offpeak':'half peak; runtime bill uses request start Beijing time','evidence':'official page read before execution'})
    shutil.copytree(protocol.ASSETS,output/'protocols')
    files=[Path(__file__).with_name(n) for n in ('__init__.py','protocol.py','runner.py','study.py','metrics.py')]
    files += [p for p in protocol.ASSETS.iterdir() if p.is_file()]
    files += [ROOT/p for p in ('humanlike_validation/therapy_process/imcs/metrics.py',
        'humanlike_validation/therapy_process/imcs/protocol.py','humanlike_validation/therapy_process/imcs/study.py',
        'humanlike_validation/patienthub_deepseek.py','humanlike_validation/deepseek_judge.py',
        'humanlike_validation/therapy_process/theme_tracking/protocol.py','modules/model/api_cost.py')]
    for p in files:
        target=output/'code'/p.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
    save(output/'authorization.json',{'scope':'v1.1: 30 new narratives + 360 new coding sessions; no paid pilot; no generation',
        'hard_cap_cny':50,'user_authorized':True,'prior_version_labels_reused':False,
        'stop_rules':['transport or identity error','output truncation','three consecutive terminal structural failures',
                      'at least 3 terminal structural failures among first 10+ completed tasks with failure fraction >=20%',
                      'budget including inflight and unknown usage would exceed cap']})
    save(output/'manifest.json',{'version':protocol.VERSION,'settings':protocol.SETTINGS,'summary':read(output/'source_audit.json'),
        'prior_version':str(OLD),'code_hashes':{str(p):sha(p) for p in files},
        'immutable':{str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}})
    return read(output/'source_audit.json')


def verify(output):
    output=Path(output);m=read(output/'manifest.json')
    for p,h in m['immutable'].items():
        if sha(output/p)!=h:raise ValueError('frozen input/archive changed: '+p)
    for p,h in m['code_hashes'].items():
        if sha(p)!=h:raise ValueError('frozen code changed: '+p)
    for p,h in read(output/'private/source_hashes.json').items():
        if sha(p)!=h:raise ValueError('generation source changed: '+p)
    for p,h in read(output/'v1_0_archive/preservation_manifest.json')['original_files'].items():
        if sha(p)!=h:raise ValueError('original v1.0 changed: '+p)
    if segmentation_identity()!=read(output/'segmentation.json'):raise ValueError('segmentation changed')
    return m


def estimate(output=DEFAULT,tasks=None,filename='budget_estimate.json'):
    from humanlike_validation.psychological_dynamics.study import token_counts,TOKENIZER,TOKENIZER_PYTHON
    output=Path(output);verify(output)
    if tasks is None:
        # A length envelope only: no v1.0 narrative/labels are passed to v1.1 Judge.
        envelope={'status':'ok','rationale':'仅预算长度占位。'*10,'patterns':[
            {'pattern_id':f'P{i}','description':'原有意义与应对。'*15,'original_position':'问题立场。'*15,
             'maintaining_behaviors':'维持应对。'*15,'impact':'功能影响。'*10,
             'exception_criterion':'新想法感觉立场或行为均可。'*10,'non_exception_caution':'不附加稳定或执行门槛。'*10,
             'evidence':[{'session_id':'R000_S01','message_id':'M0001','quote':'早期原句长度占位。'*15}]} for i in range(3)],
            'outcome_blind_definition_note':'先冻结不根据结局重定义。'*8}
        tasks=read(output/'tasks_narrative.json');previous={}
        for s in read(output/'sessions.json'):
            alias=s['session_id'].split('_')[0];tasks.append(coding_task(s,previous.get(alias),envelope));previous[alias]=s
    requests=[protocol.request_for(t) for t in tasks]
    counts,backend=token_counts([m['content'] for req in requests for m in req['messages']],TOKENIZER,TOKENIZER_PYTHON)
    rows=[]
    for t,r in zip(tasks,requests):
        rows.append({'id':t['id'],'phase':t['phase'],
            'input_tokens':math.ceil(1.1*(4+sum(4+counts[m['content']] for m in r['messages']))),
            'expected_output_tokens':1800 if t['phase']=='narrative' else 4500,
            'dense_output_tokens':3600 if t['phase']=='narrative' else 8000,
            'max_output_tokens':r['max_tokens']})
    scenarios=[]
    for name,mult,field in [('expected',1,'expected_output_tokens'),('retry_25pct',1.25,'expected_output_tokens'),
                            ('dense_retry_25pct',1.25,'dense_output_tokens'),('two_attempt_max_output',2,'max_output_tokens')]:
        inp=math.ceil(sum(r['input_tokens'] for r in rows)*mult);out=math.ceil(sum(r[field] for r in rows)*mult)
        scenarios.append({'scenario':name,'input_tokens':inp,'output_tokens':out,'peak_all_miss_cny':(inp*2+out*8)/1e6,
                          'offpeak_all_miss_cny':(inp+out*4)/1e6})
    d={'tasks':len(tasks),'tasks_sha256':digest(tasks),'rows':rows,'scenarios':scenarios,'hard_budget_cny':50,
       'retry_reserve_fraction':.25,'api_calls_in_estimate':0,'tokenizer':str(TOKENIZER),'tokenizer_sha256':sha(TOKENIZER),
       'backend':backend,'input_inflation':1.1,'expected_coding_output_tokens':4500,
       'note':'real prompt/schema/full speech; initial narrative envelope; recompute after all 30 new narratives frozen; peak all miss conservative',
       'unknown_usage':'byte input + maximum output reserved and charged conservatively if usage absent; counts against same cap'}
    save(output/filename,d);return {k:v for k,v in d.items() if k!='rows'}
