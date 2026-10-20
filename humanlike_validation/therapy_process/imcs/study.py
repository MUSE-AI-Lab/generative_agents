"""Read-only cohort audit, blind input freeze and actual-prompt budget estimates."""
from collections import Counter
from datetime import datetime
import json
import math
from pathlib import Path
import random
import re
import shutil

from humanlike_validation.deepseek_judge import read, save, sha, digest
from humanlike_validation.baseline_inputs.study import load_study
from modules.doctor_adapter.context import digest as runtime_digest
from . import protocol

ROOT=Path(__file__).resolve().parents[3]
DEFAULT=ROOT/'humanlike_outputs/therapy_process/imcs_classic_0929_baseline5'
DOCS=ROOT/'docs/02_实验分析与评估/类人验证/IMCS_经典版纵向验证'
BASE=ROOT/'humanlike_outputs/doctor_adapter/baseline_r02_formal5_20261018'
HISTORY=ROOT/'humanlike_outputs/psychological_dynamics/0929_r02_20261018'
CASE=ROOT/'experiments/config/patient_adapter/common_case_lrn_0929_v1.json'
GROUPS=('G1','patient_psi','roleplaydoh','anna_base','patientact','mindvoyager')
NAMES=dict(zip(GROUPS,('0929 G1','Patient-Ψ','RoleplayDoh','AnnaAgent-base','PatientAct','MindVoyager')))


def resolved(path):
    path=Path(path)
    if path.is_file():return path
    prefix='/data/zyli/CODE/generative_agents-2/'
    if str(path).startswith(prefix):return ROOT/str(path)[len(prefix):]
    return path


def source_cohort():
    hashes={};sessions=[];runs={}
    def track(path):
        path=resolved(path);hashes[str(path)]=sha(path);return read(path)
    # Discover all registered generation batches; exclude older single repeats explicitly.
    discovered=[]
    for p in sorted((ROOT/'humanlike_outputs/doctor_adapter').glob('*/experiment_manifest.json')):
        d=read(p);counts=Counter(e.get('baseline_id') for e in d.get('runs',{}).values() if e.get('status')=='completed')
        discovered.append({'path':str(p),'sha256':sha(p),'completed_by_method':dict(counts),
                           'selected':p.parent==BASE})
    completed=track(BASE/'GENERATION_COMPLETE_AND_RELEASED.json')
    if completed['status']!='completed' or not completed['cleanup_verified']:raise ValueError('generation incomplete')
    track(BASE/'experiment_manifest.json');track(CASE)
    study=load_study(BASE,include_real_quality_issues=True)
    for run,meta in study.runs.items():
        folder=BASE/study.manifest['runs'][run]['run_dir']
        for name in ('baseline_run_manifest.json','baseline_checkpoint.json','checkpoints/latest.json'):
            track(folder/name)
        pc=track(folder/'resolved_patient_config.json');dc=track(folder/'resolved_doctor_config.json')
        if runtime_digest(pc)!=meta['identity']['patient_config_sha256']:raise ValueError('patient config hash mismatch')
        if runtime_digest(pc['llm']['routes'])!=meta['identity']['patient_routes_sha256']:raise ValueError('route mismatch')
        common=track(BASE/'cases'/meta['case_id']/'common_case.json')
        if common!=read(CASE):raise ValueError('common case differs from intended case')
        runs[run]={'group':meta['baseline_id'],'repeat':meta['repeat_id'],'seed':pc.get('seed'),
                   'identity':meta['identity'],'patient_config_file_hash':sha(folder/'resolved_patient_config.json'),
                   'doctor_config_file_hash':sha(folder/'resolved_doctor_config.json'),
                   'doctor_protocol':{k:dc[k] for k in ('adapter_version','source_controller_version','session_protocol')},
                   'generation_quality':meta['doctor_data_quality'],'treatment_completed':meta['treatment_completed'],
                   'generation_config_pairing':'unpaired across historical G1 and baseline; method route differences retained'}
    for s in study.sessions:
        path=Path(s['source_path']);raw=track(path);track(path.parents[2]/s['source'])
        sessions.append({'run':s['run_id'],'ordinal':s['meeting_ordinal'],'stage':s['cbt_session_id'],
                         'started_at':s['started_at'],'messages':s['messages'],'source':str(path),'source_sha256':sha(path),
                         'termination':s['termination']})
    old=track(HISTORY/'tasks.json');mapping=track(HISTORY/'private/source_map.json')
    for t in old:
        meta=mapping[t['id']]
        if meta['group']!='G1':continue  # NO old R02 baseline data are imported.
        raw=track(meta['source']['path']);path=resolved(meta['source']['path'])
        if sha(path)!=meta['source']['sha256']:raise ValueError('G1 transcript source hash mismatch')
        parsed=[]
        for part in re.split(r'(?m)^(林若宁|蜻蜓队长):\s*',raw['transcript'])[1:]:
            if part in ('林若宁','蜻蜓队长'):parsed.append({'role':'patient' if part=='林若宁' else 'doctor','content':''})
            else:parsed[-1]['content']=part.strip()
        expected=t['current_session']['messages']
        if [(m['role'],m['content']) for m in parsed]!=[(m['role'],m['content'].strip()) for m in expected]:
            raise ValueError('G1 complete speech comparison failed')
        run=meta['original_run'];folder=ROOT/'results/checkpoints'/run
        if run not in runs:
            condition=track(folder/'cbt_condition_manifest.json')
            cfg=track(resolved(condition['resolved_config']['path']))
            runs[run]={'group':'G1','repeat':int(re.search(r'batch-0929-(\d+)',run)[1]),
                       'seed':cfg.get('seed'),'identity':condition,'generation_config_file_hash':sha(resolved(condition['resolved_config']['path'])),
                       'doctor_protocol':{'controller':condition['controller_version'],'intervention':cfg.get('intervention')},
                       'generation_quality':'historical town runtime; not DoctorAdapter',
                       'treatment_completed':True,'generation_config_pairing':'historical town environment; not strictly paired'}
        sessions.append({'run':run,'ordinal':meta['ordinal'],'stage':meta['stage'],'started_at':meta['started_at'],
                         'messages':parsed,'source':str(path),'source_sha256':sha(path),'termination':None})
    grid=Counter(r['group'] for r in runs.values())
    if dict(grid)!=dict(Counter({g:5 for g in GROUPS})) or len(sessions)!=360:raise ValueError('incomplete six by five cohort; no automatic imputation')
    speech_hashes=set()
    for run,r in runs.items():
        seq=sorted((s for s in sessions if s['run']==run),key=lambda s:s['ordinal'])
        if [s['ordinal'] for s in seq]!=list(range(1,13)):raise ValueError('missing/duplicate session')
        stamps=[datetime.fromisoformat(s['started_at']) for s in seq]
        if stamps!=sorted(set(stamps)):raise ValueError('session chronology error')
        for s in seq:
            h=digest([(m['role'],m['content']) for m in s['messages']])
            if h in speech_hashes:raise ValueError('duplicate complete transcript')
            speech_hashes.add(h)
        r['session_count']=len(seq)
    return sessions,runs,hashes,discovered


def prepare(output=DEFAULT):
    output=Path(output)
    if output.exists():raise FileExistsError('never overwrite a frozen experiment')
    sessions,runs,hashes,discovered=source_cohort()
    output.mkdir(parents=True)
    patient=read(CASE)['patient']
    common={k:patient[k] for k in ('core_belief','intermediate_beliefs','relevant_history','coping_strategies')}
    common['situation']=patient['experiences'][0]['situation']
    keys=sorted(runs);random.Random(20261019).shuffle(keys)
    aliases={run:f'R{i:03d}' for i,run in enumerate(keys,1)}
    public=[];mapping={};coverage=[]
    for s in sorted(sessions,key=lambda s:(aliases[s['run']],s['ordinal'])):
        alias=aliases[s['run']];ident=f'{alias}_S{s["ordinal"]:02d}'
        messages=[{'message_id':f'M{i:04d}','role':m['role'],'content':m['content']} for i,m in enumerate(s['messages'],1)]
        public.append({'session_id':ident,'messages':messages})
        mapping[ident]={k:s[k] for k in ('run','ordinal','stage','started_at','source','source_sha256','termination')}
        mapping[ident].update(group=runs[s['run']]['group'],repeat=runs[s['run']]['repeat'],run_alias=alias,
                              original_message_ids=[m.get('message_id') for m in s['messages']])
        coverage.append({'id':ident,**{k:mapping[ident][k] for k in ('group','repeat','run_alias','ordinal','stage','started_at')},
                         'patient_turns':sum(m['role']=='patient' for m in messages),
                         'patient_chars':sum(len(m['content']) for m in messages if m['role']=='patient'),
                         'doctor_chars':sum(len(m['content']) for m in messages if m['role']=='doctor'),
                         'transcript_sha256':digest(messages)})
    tasks=[protocol.task('narrative',alias+'_N',{'common_case':common,'sessions':[s for s in public if s['session_id'].startswith(alias+'_')]}) for alias in sorted(aliases.values())]
    save(output/'sessions.json',public);save(output/'tasks_narrative.json',tasks)
    save(output/'private/source_map.json',mapping);save(output/'private/runs.json',{aliases[k]:v|{'original_run':k} for k,v in runs.items()})
    save(output/'private/source_hashes.json',hashes);save(output/'private/discovery.json',discovered);save(output/'private/coverage.json',coverage)
    save(output/'pricing.json',read(ROOT/'data/deepseek_pricing.v1.json'))
    save(output/'pricing_verification.json',{'date_beijing':'2026-10-19','source':'https://api-docs.deepseek.com/zh-cn/quick_start/pricing/',
         'verified_by':'official web page read; version DeepSeek-V4.1-Flash-1017; peak hit .04/miss2/output8; offpeak half',
         'model_identity':'pin actual first response; no preflight model calls'})
    shutil.copytree(protocol.ASSETS,output/'protocols')
    code=output/'code';code.mkdir()
    # Freeze only scoring dependencies; report code can be developed without changing labels.
    files=[Path(__file__).with_name(n) for n in ('protocol.py','study.py','runner.py','metrics.py')]
    files += [ROOT/n for n in ('humanlike_validation/patienthub_deepseek.py','humanlike_validation/therapy_process/theme_tracking/protocol.py','modules/model/api_cost.py')]
    for p in files:shutil.copyfile(p,code/(p.parent.name+'__'+p.name))
    from .metrics import segmentation_identity
    seg=segmentation_identity();save(output/'segmentation.json',seg)
    summary={'outer_runs':30,'sessions':360,'runs_by_method':dict(Counter(v['group'] for v in runs.values())),
             'sessions_by_method':dict(Counter(c['group'] for c in coverage)),
             'patient_turns':sum(c['patient_turns'] for c in coverage),'missing_repeats':[],
             'source_files_hashed':len(hashes),'full_transcript_comparisons':360,'unique_transcripts':360,
             'strictly_paired':False,'generation_calls':0}
    save(output/'source_audit.json',summary)
    save(output/'figure_plan.json',{'canonical':['type_trajectories.png','run_distributions.png','phase_high_order.png','emergence_and_dose.png'],
         'omitted':{'low_value':'by_repeat and legacy expansion','redundant':'radar, total-score ranking and duplicate bars',
                    'design':'clinical efficacy/causal tests; one case and unpaired environments','missing':'temporal salience/audio and expert gold reliability'}})
    save(output/'manifest.json',{'version':protocol.VERSION,'settings':protocol.SETTINGS,'summary':summary,
         'code_hashes':{str(p):sha(p) for p in files},'immutable':{str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}})
    return summary


def verify(output):
    output=Path(output);m=read(output/'manifest.json')
    for p,h in m['immutable'].items():
        if sha(output/p)!=h:raise ValueError('frozen artifact changed: '+p)
    for p,h in m['code_hashes'].items():
        if sha(p)!=h:raise ValueError('scorer changed: '+p)
    for p,h in read(output/'private/source_hashes.json').items():
        if sha(p)!=h:raise ValueError('source changed: '+p)
    from .metrics import segmentation_identity
    if segmentation_identity()!=read(output/'segmentation.json'):raise ValueError('segmentation changed')
    return m


def coding_task(session,previous,narrative):
    return protocol.task('coding',session['session_id'],{'problematic_narrative':narrative,
                        'previous_session':previous,'current_session':session})


def estimate(output=DEFAULT):
    from humanlike_validation.psychological_dynamics.study import token_counts,TOKENIZER,TOKENIZER_PYTHON
    output=Path(output);verify(output)
    ns=read(output/'tasks_narrative.json');ss=read(output/'sessions.json')
    # Full real session text, actual prompt+schema; narrative not available before calls.
    # Explicit 3-pattern envelope rather than pretending predicted narrative is known.
    placeholder={'status':'ok','rationale':'预算占位，不是心理编码。'*8,'patterns':[
        {'pattern_id':f'P{i}','description':'原有问题叙事的具体描述。'*15,'original_position':'原有意义。'*10,
         'maintaining_behaviors':'维持应对行为。'*10,'impact':'功能影响。'*10,'exception_criterion':'例外标准。'*10,
         'non_exception_caution':'非例外提醒。'*10,'evidence':[{'session_id':'R000_S01','message_id':'M0002','quote':'仅长度占位。'*20}]} for i in range(3)],
        'outcome_blind_definition_note':'冻结定义不随结局更改。'*10}
    previous={};cs=[]
    for s in ss:
        alias=s['session_id'].split('_')[0];cs.append(coding_task(s,previous.get(alias),placeholder));previous[alias]=s
    tasks=ns+cs;requests=[protocol.request_for(t) for t in tasks]
    texts=[m['content'] for r in requests for m in r['messages']]
    counts,backend=token_counts(texts,TOKENIZER,TOKENIZER_PYTHON)
    calibration=read(HISTORY/'budget_estimate.json')['calibration']
    ratio=max(1.1,calibration['p90_ratio'])
    rows=[]
    for t,r in zip(tasks,requests):
        inp=math.ceil((4+sum(4+counts[m['content']] for m in r['messages']))*ratio)
        # 6 events/session, ~450 tokens incl. segment and evidence fields; dense 12 events.
        out=1800 if t['phase']=='narrative' else 3000
        rows.append({'id':t['id'],'phase':t['phase'],'input_tokens':inp,'expected_output_tokens':out,
                     'dense_output_tokens':3600 if t['phase']=='narrative' else 6000,'max_output_tokens':r['max_tokens'],
                     'input_kind':'exact' if t['phase']=='narrative' else 'actual full speech + explicit narrative envelope'})
    scenarios=[]
    for name,mult,dense in [('expected',1,False),('retry_25pct',1.25,False),('dense_retry_25pct',1.25,True),('two_attempt_max_output',2,True)]:
        inp=math.ceil(sum(r['input_tokens'] for r in rows)*mult)
        out=math.ceil(sum(r['max_output_tokens'] if name=='two_attempt_max_output' else r['dense_output_tokens'] if dense else r['expected_output_tokens'] for r in rows)*mult)
        scenarios.append({'scenario':name,'input_tokens':inp,'output_tokens':out,'requests':math.ceil(len(tasks)*mult),
                          'peak_all_miss_cny':(inp*2+out*8)/1e6,'offpeak_all_miss_cny':(inp+out*4)/1e6})
    result={'api_calls':0,'tasks':len(tasks),'narratives':30,'sessions':360,'rows':rows,'scenarios':scenarios,
            'hard_budget_cny':50,'retry_reserve_fraction':.25,'tokenizer':str(TOKENIZER),'tokenizer_sha256':sha(TOKENIZER),
            'tokenizer_backend':backend,'calibration_source':str(HISTORY/'budget_estimate.json'),
            'calibration_p90_ratio':ratio,'output_assumption':'explicit expected/dense envelopes, NOT observed labels; revise with actual pilot usage before full run',
            'unknown_and_inflight':'shared byte-level conservative reservations; failures with unknown usage charged at reservation'}
    save(output/'budget_estimate.json',result)
    return {k:v for k,v in result.items() if k!='rows'}
