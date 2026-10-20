"""Prepare blind formal inputs, preserving prior scoring code and references."""
from collections import Counter
from datetime import datetime,timezone
import json
from pathlib import Path
import random
import shutil

from humanlike_validation import patienthub_deepseek as ph
from humanlike_validation import patienthub_eval as hub
from humanlike_validation.auxiliary_v3 import study as aux,protocol
from humanlike_validation.baseline_inputs.study import load_study
from humanlike_validation.baseline_inputs.patienthub import to_patienthub_samples
from modules.doctor_adapter.context import digest as runtime_digest

ROOT=ph.ROOT
EXPERIMENT=ROOT/'humanlike_outputs/doctor_adapter/baseline_r02_formal5_20261018'
DEFAULT=ROOT/'humanlike_outputs/formal_baseline/formal5_20261019'
OLD_HUB=ph.DEFAULT
OLD_AUX=aux.DEFAULT
GROUPS=['G1','G4','G7','patient_psi','roleplaydoh','anna_base','patientact','mindvoyager']
NAMES={'G1':'0929 G1','G4':'0929 G4','G7':'0929 G7','patient_psi':'Patient-Ψ',
       'roleplaydoh':'RoleplayDoh','anna_base':'AnnaAgent-base','patientact':'PatientAct','mindvoyager':'MindVoyager'}
read=aux.read;save=aux.save;sha=aux.sha;digest=aux.digest


def prepare(output=DEFAULT,experiment=EXPERIMENT):
    output,experiment=Path(output),Path(experiment)
    if output.exists():raise FileExistsError('never overwrite an existing formal evaluation')
    complete=read(experiment/'GENERATION_COMPLETE_AND_RELEASED.json')
    if complete['status']!='completed' or complete['cleanup_verified'] is not True:raise ValueError('generation/cleanup incomplete')
    ph.verify(OLD_HUB);aux.verify(OLD_AUX)
    study=load_study(experiment,include_real_quality_issues=True)
    counts=Counter(x['baseline_id'] for x in study.runs.values())
    if len(study.runs)!=25 or len(study.sessions)!=300 or set(counts.values())!={5}:raise ValueError('expected five baselines, five repeats, twelve meetings')
    for rid,meta in study.runs.items():
        folder=experiment/study.manifest['runs'][rid]['run_dir']
        cfg=read(folder/'resolved_patient_config.json')
        if runtime_digest(cfg)!=meta['identity']['patient_config_sha256'] or runtime_digest(cfg['llm']['routes'])!=meta['identity']['patient_routes_sha256']:
            raise ValueError('stored patient config/route identity does not match: '+rid)
    original=to_patienthub_samples(study)
    historical=read(OLD_HUB/'inputs.json')
    if any(s['profile']!=historical[0]['profile'] for s in original):raise ValueError('PatientHub historical/formal profiles differ')
    rubric=hub.load_rubric(hub.RUBRIC)
    if rubric!=read(OLD_HUB/'rubric.json'):raise ValueError('PatientHub rubric changed')
    output.mkdir(parents=True)
    public=output/'patienthub';private=output/'private/patienthub'
    public.mkdir();private.mkdir(parents=True)
    runs=sorted(study.runs);random.Random(20261019).shuffle(runs)
    aliases={rid:f'R{i:03d}' for i,rid in enumerate(runs,1)}
    identities={aliases[rid]:{'group':meta['baseline_id'],'run':rid,'repeat':meta['repeat_id']} for rid,meta in study.runs.items()}
    samples=[];source_map={}
    for s in original:
        alias=aliases[s['outer_run']];sid=f'{alias}_S{s["cbt_session"]:02d}'
        clean={k:s[k] for k in ['repeat','cbt_session','cbt_stage','phase','started_at','profile']}
        clean.update(id=sid,group=alias,outer_run=alias,meeting_id=sid,record_id=sid,
                     messages=[{k:m[k] for k in ['message_id','role','content']} for m in s['messages']])
        clean['input_sha256']=hub.digest(clean);samples.append(clean)
        source_map[sid]={'original_id':s['id'],'source':s['source'],'run':s['outer_run']}
    samples.sort(key=lambda s:s['id'])
    save(public/'inputs.json',samples);save(public/'rubric.json',rubric)
    save(private/'identity_map.json',identities);save(private/'source_map.json',source_map)
    save(public/'pricing.json',read(OLD_HUB/'pricing.json'))
    (public/'code').mkdir()
    for name in ['patienthub_eval.py','patienthub_deepseek.py']:
        shutil.copyfile(Path(ph.__file__).with_name(name),public/'code'/name)
    plan={'schema_version':1,'scope':'formal five baselines x five repeats; historical scores reused without new calls',
        'prepared_at':ph.now(),'sessions':300,'outer_runs':25,'aspects':2700,'normal_category_requests':900,
        'patient_turns':sum(m['role']=='client' for s in samples for m in s['messages']),
        'settings':ph.SETTINGS,'no_think':{'type':'disabled'},'max_attempts_per_category':2,'workers':4,'budget_cny':25,
        'immutable':{str(p.relative_to(public)):sha(p) for p in public.rglob('*') if p.is_file()}}
    save(public/'manifest.json',plan)
    new=output/'ptc_valence';new.mkdir()
    coverage=[];sessions=[];task_map={};workload=[]
    for n,s in enumerate(study.sessions,1):
        sid=f'N{n:04d}';mm=aux.merged(s['messages']);nturn=sum(m['role']=='patient' for m in mm)
        coverage.append({'id':sid,'source_id':s['meeting_id'],'group':s['baseline_id'],'run':s['run_id'],
            'repeat':s['repeat_id'],'meeting_ordinal':s['meeting_ordinal'],'reference':False,'source':'formal5',
            'patient_turns':nturn,'ptc_eligible':nturn>=8,'selected_for_annotation':True,
            'source_path':s['source_path'],'source_sha256':s['source_sha256']})
        sessions.append({'id':sid,'messages':[{k:m[k] for k in ['role','content']} for m in mm]})
    save(new/'sessions.json',sessions);save(new/'private/coverage.json',coverage)
    for name in ['facts.json','config.json','pricing.json','reference_sampling.json']:
        shutil.copyfile(OLD_AUX/name,new/name)
    facts=read(new/'facts.json')['facts']
    with (new/'tasks.jsonl').open('w',encoding='utf-8') as stream:
        for s,c in zip(sessions,coverage):
            if not c['ptc_eligible']:continue
            turn=0
            for i,m in enumerate(s['messages']):
                if m['role']!='patient':continue
                turn+=1
                for kind in ['ptc','valence']:
                    tid='Q'+digest(['formal5_20261019',protocol.VERSION,s['id'],turn,kind])[:20]
                    prompt=protocol.prompt(kind,s['messages'],i,facts)
                    stream.write(json.dumps({'id':tid,'kind':kind,'prompt':prompt,'current':m['content']},ensure_ascii=False)+'\n')
                    task_map[tid]={'session':s['id'],'patient_turn':turn,'message_index':i,'kind':kind}
                    workload.append({'id':tid,'kind':kind,'bucket':'agent_'+kind,'prompt_chars':len(prompt)})
    save(new/'private/task_map.json',task_map);save(new/'workload.json',workload)
    files=list(Path(aux.__file__).parent.glob('*.py'))
    for file in files:shutil.copyfile(file,new/'private'/file.name)
    save(new/'manifest.json',{'protocol_version':protocol.VERSION,'requests':len(task_map),
        'task_counts':dict(Counter(t['kind'] for t in workload)),
        'generation_calls':0,'judge_calls':0,'statistics':'original >=8 admission, full-turn annotation, per-session then per-run weighting; natural-log JS',
        'reuse_reference_bundle':str(OLD_AUX),'immutable':{str(p.relative_to(new)):sha(p) for p in new.rglob('*') if p.is_file()},
        'code_hashes':{str(p.relative_to(ROOT)):sha(p) for p in files}})
    save(new/'budget.json',{'manifest_sha256':sha(new/'manifest.json'),'runtime_input_byte_allowance':1024,
                           'note':'actual-prompt calibrated estimate is at ../budget_estimate.json; runtime uses byte-level reservation'})
    sources=[experiment/'experiment_manifest.json',experiment/'GENERATION_COMPLETE_AND_RELEASED.json',
        *[Path(s['source_path']) for s in study.sessions],OLD_HUB/'manifest.json',OLD_HUB/'results.json',
        OLD_HUB/'judge_metadata.json',OLD_AUX/'manifest.json',OLD_AUX/'judge_metadata.json',
        OLD_AUX/'private/coverage.json',OLD_AUX/'private/task_map.json',OLD_AUX/'reference_sampling.json']
    save(output/'private/source_hashes.json',{str(p):sha(p) for p in sources})
    save(output/'manifest.json',{'prepared_at':ph.now(),'experiment':str(experiment),'patienthub':plan,
        'ptc_valence_tasks':len(task_map),'raw_patient_turns':sum(c['patient_turns'] for c in coverage),
        'eligible_sessions':sum(c['ptc_eligible'] for c in coverage),'eligible_patient_turns':sum(c['patient_turns'] for c in coverage if c['ptc_eligible']),
        'historical_patienthub':str(OLD_HUB),'historical_ptc_valence':str(OLD_AUX),
        'clinical_interpretation':'same frozen case, different generation environments; descriptive comparison, no composite human-likeness score',
        'generation_revision':'PatientAct mid-run JSON-prefix v4; preserve all accepted prefixes; Roleplay verified default check policy',
        'source_adapter_revision':'method-specific route identities checked within baseline repeats; common Doctor/core/case identities still checked across all methods'})
    save(output/'pipeline_status.json',{'phase':'prepared','generation_started':False,'at':ph.now()})
    return read(output/'manifest.json')


def estimate(output=DEFAULT):
    """Calibrate actual new prompts against same-protocol billed past requests."""
    from tokenizers import Tokenizer
    from statistics import mean,median
    output=Path(output);tok=Tokenizer.from_file('/data/zyli/MODEL/Qwen3-8B/tokenizer.json')
    def size(messages):return sum(len(tok.encode(m['content'],add_special_tokens=False).ids)+4 for m in messages)+4
    old_map=read(OLD_AUX/'private/task_map.json');ratios={'ptc':[],'valence':[],'patienthub':[]};outputs={k:[] for k in ratios}
    for path in sorted((OLD_AUX/'transport').glob('*/attempt_1.json')):
        e=read(path);kind=e.get('kind');u=e.get('usage') or {}
        if kind not in ['ptc','valence'] or len(ratios[kind])>=128 or not e.get('no_think_verified') or not u.get('prompt_tokens'):continue
        ratios[kind].append(u['prompt_tokens']/size(e['request']['messages']));outputs[kind].append(u['completion_tokens'])
        if all(len(ratios[k])>=128 for k in ['ptc','valence']):break
    for p in sorted((OLD_HUB/'sessions').glob('*/*/attempt_001.json'))[:128]:
        e=read(p);u=e.get('usage') or {}
        if not e.get('no_think_verified') or not u.get('prompt_tokens'):continue
        ratios['patienthub'].append(u['prompt_tokens']/size(e['request']['messages']));outputs['patienthub'].append(u['completion_tokens'])
    if not all(ratios.values()):raise ValueError('missing real token calibration')
    sizes={k:[] for k in ratios};bytes_by_kind={k:0 for k in ratios}
    for sample in read(output/'patienthub/inputs.json'):
        for cat in hub.CATEGORIES:
            req=ph.request_for(sample,read(output/'patienthub/rubric.json'),cat)
            sizes['patienthub'].append(size(req['messages']));bytes_by_kind['patienthub']+=sum(len(m['content'].encode()) for m in req['messages'])
    for task in aux.iter_tasks(output/'ptc_valence'):
        sizes[task['kind']].append(size([{'content':task['prompt']}]));bytes_by_kind[task['kind']]+=len(task['prompt'].encode())
    prices=read(output/'ptc_valence/pricing.json')['models']['deepseek-flash'];est={}
    for kind,values in sizes.items():
        inp=sum(values)*median(ratios[kind]);out=len(values)*mean(outputs[kind]);rates=prices['peak']
        recommended=(inp*rates['prompt_cache_miss']+out*rates['completion'])*1.15/1e6
        upper=(2*(bytes_by_kind[kind]+1024*len(values))*rates['prompt_cache_miss']+2*len(values)*(4096 if kind=='patienthub' else 64)*rates['completion'])/1e6
        est[kind]={'normal_requests':len(values),'calibration_n':len(ratios[kind]),'actual_to_proxy_median':median(ratios[kind]),
            'input_tokens_no_retry':round(inp),'output_tokens_no_retry':round(out),'recommended_peak_all_miss_cny':recommended,
            'engineering_two_attempt_upper_cny':upper,'runtime_cap_cny':25 if kind=='patienthub' else 25}
    save(output/'budget_estimate.json',{'method':'actual prompt tokenization calibrated to same-protocol real DeepSeek usage; recommended includes15% attempts, peak input all cache miss; cache hits reduce actual charge',
        'evaluators':est,'recommended_total_cny':sum(x['recommended_peak_all_miss_cny'] for x in est.values()),
        'runtime_total_cap_cny':50,'historical_reference_new_calls':0})
    return read(output/'budget_estimate.json')
