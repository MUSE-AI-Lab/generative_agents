"""Read-only audit and eight-condition PatientHub analysis. No model/client calls."""
from __future__ import annotations
from collections import Counter,defaultdict
from datetime import datetime,timezone
import csv
import json
from pathlib import Path
import statistics
from zoneinfo import ZoneInfo

from humanlike_validation import patienthub_eval as hub
from humanlike_validation.patienthub_analysis import _mean_ci,LABELS
from humanlike_validation.patienthub_deepseek import DEFAULT,PRIVATE,verify,response_identity,cost_of,read,ROOT,OLD

OUT=ROOT/'docs/02_实验分析与评估/类人验证/patienthub/deepseek_0929_r02_20261016'
GROUPS=['G1','G4','G7','patient_psi','roleplaydoh','anna_base','patientact','mindvoyager']
NAMES={'G1':'0929 G1（小镇CBT）','G4':'0929 G4（咨询室CBT）','G7':'0929 G7（去记忆条件）',
       'patient_psi':'Patient-Ψ','roleplaydoh':'RoleplayDoh','anna_base':'AnnaAgent-base','patientact':'PatientAct','mindvoyager':'MindVoyager'}


def table(headers,rows):
    return ['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+['| '+' | '.join(map(str,r))+' |' for r in rows]
def pct(v):return 'NA' if v is None else f'{v:.1%}'
def fmt(v):return 'NA' if v is None else f'{v:.3f}'
def mean(values):
    values=[v for v in values if v is not None]
    return statistics.mean(values) if values else None
def emit(output,name,rows):
    hub.save(output/(name+'.json'),rows)
    if rows:
        keys=list(dict.fromkeys(k for r in rows for k in r))
        with (output/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as stream:
            w=csv.DictWriter(stream,fieldnames=keys);w.writeheader()
            w.writerows({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()} for r in rows)


def collect(output=DEFAULT,private=PRIVATE):
    output,private=Path(output),Path(private);plan=verify(output)
    if not (output/'JUDGING_COMPLETE.json').exists():raise ValueError('all 720 category jobs must finish before final reporting')
    samples=read(output/'inputs.json');results=read(output/'results.json');rubric=read(output/'rubric.json')
    identities=read(private/'identity_map.json');source_map=read(private/'source_map.json');metadata=read(output/'judge_metadata.json')
    if len(samples)!=240 or set(results)!={s['id'] for s in samples}:raise ValueError('incomplete 240-session cohort')
    for p,expected in read(private/'source_hashes.json').items():
        if hub.file_hash(p)!=expected:raise ValueError('original source was modified: '+p)
    original_inputs={s['id']:s for s in read(OLD/'inputs.json')}
    from humanlike_validation.baseline_inputs.study import load_study
    from humanlike_validation.baseline_inputs.patienthub import to_patienthub_samples
    from humanlike_validation.patienthub_budget import R02
    original_inputs.update({s['id']:s for s in to_patienthub_samples(load_study(R02,include_real_quality_issues=True))})
    attempts=[];by_path={}
    for s in samples:
        source=original_inputs[source_map[s['id']]['original_id']]
        speech=[{k:m[k] for k in ['message_id','role','content']} for m in source['messages']]
        if speech!=s['messages'] or source['profile']!=s['profile']:raise ValueError('accepted speech/profile changed during adaptation')
        for category in hub.CATEGORIES:
            paths=sorted((output/'sessions'/s['id']/category).glob('attempt_*.json'))
            if not 1<=len(paths)<=2:raise ValueError('attempt bound violated')
            for p in paths:
                event=read(p);request=event['request'];data=json.loads(request['messages'][1]['content'])
                if data['messages']!=s['messages'] or data['profile']!=s['profile']:raise ValueError('request omitted or altered actual profile/full speech')
                if request['extra_body']!={'thinking':{'type':'disabled'}} or request['model']!='deepseek-flash' or request['max_tokens']!=4096 or request['temperature']!=0:
                    raise ValueError('request protocol changed')
                if event.get('response') is not None:
                    if not event.get('no_think_verified') or response_identity(event['response'])!=metadata['identity'] or event['judge_fingerprint']!=metadata['fingerprint']:
                        raise ValueError('unverified or mixed actual Judge')
                    ids=[a['id'] for a in rubric['aspects'] if a['category']==category]
                    checked=hub.validate_response(event['response'],s,ids)
                    if checked!=event['validated']:raise ValueError('original validation result drift')
                    cost=cost_of(event['response'],event['started_at'],read(output/'pricing.json'))
                    if cost!=event['cost_cny']:raise ValueError('cost provenance drift')
                relative=str(p.relative_to(output));by_path[relative]=event
                usage=event.get('usage') or {}
                attempts.append({'session_id':s['id'],'group':identities[s['outer_run']]['group'],'category':category,'attempt':event['attempt'],
                    'path':relative,'started_at':event['started_at'],'finished_at':event.get('finished_at'),
                    'no_think_verified':event.get('no_think_verified',False),'cost_cny':event['cost_cny'],'transport_error':event.get('transport_error'),
                    'prompt_tokens':usage.get('prompt_tokens'),'completion_tokens':usage.get('completion_tokens'),
                    'cache_hit_tokens':usage.get('prompt_cache_hit_tokens'),'cache_miss_tokens':usage.get('prompt_cache_miss_tokens'),
                    'validation_status':dict(Counter(v['status'] for v in (event.get('validated') or {}).values()))})
        if set(results[s['id']])!=set(hub.ASPECT_IDS):raise ValueError('missing canonical aspect')
        for aid,item in results[s['id']].items():
            ref=item.get('result_source');stored=by_path.get(ref)
            if item['status'] in ('ok','na') and not stored:raise ValueError('accepted verdict has no real receipt')
            if stored and {k:v for k,v in item.items() if k!='result_source'}!=stored['validated'][aid]:raise ValueError('final selected verdict differs from actual attempt')
            if item['status']=='ok':
                for e in item['evidence']:
                    original=next(m['content'] for m in s['messages'] if m['message_id']==e['message_id'])
                    if e['quote']!=original:raise ValueError('evidence quote was not recovered exactly')
    decoded=[]
    for s in samples:
        identity=identities[s['outer_run']]
        decoded.append({**s,'group':identity['group']})
    return decoded,results,rubric,attempts,plan,metadata


def analyze(samples,results):
    import numpy as np
    summary=hub.summarize(samples,results)
    rng=np.random.default_rng(42);groups=[];phases=[];changes=[];distributions=[];coverage=[]
    for g in GROUPS:
        for aid in hub.ASPECT_IDS:
            runs=[r for r in summary['outer_run_aspects'] if r['group']==g and r['aspect']==aid]
            sessions=[r for r in summary['session_aspects'] if r['group']==g and r['aspect']==aid]
            valid=[r for r in sessions if r['status']=='ok'];scores=[r['score'] for r in valid]
            row={'group':g,'aspect':aid,**_mean_ci([r['score_mean'] for r in runs],rng,20000),
                'total_outer_runs':len(runs),'sessions':len(sessions),'ok':len(valid),'na':sum(r['status']=='na' for r in sessions),
                'error':sum(r['status']=='error' for r in sessions),'score_counts':dict(Counter(scores)),
                'score5_fraction':sum(v==5 for v in scores)/len(scores) if scores else None,'primary':aid in hub.ASPECT_IDS[:7]}
            groups.append(row)
            # Outer runs have equal weight even when NA frequencies differ.
            for score in range(1,6):
                per_run=[]
                for r in runs:
                    part=[s['score'] for s in valid if s['outer_run']==r['outer_run']]
                    if part:per_run.append(sum(v==score for v in part)/len(part))
                distributions.append({'group':g,'aspect':aid,'score':score,'equal_run_fraction':mean(per_run)})
            for phase in ['early','middle','late']:
                part=[r for r in summary['outer_run_phase_aspects'] if r['group']==g and r['aspect']==aid and r['phase']==phase]
                phases.append({'group':g,'aspect':aid,'phase':phase,**_mean_ci([r['score_mean'] for r in part],rng,20000)})
            early={r['outer_run']:r['score_mean'] for r in summary['outer_run_phase_aspects'] if r['group']==g and r['aspect']==aid and r['phase']=='early'}
            late={r['outer_run']:r['score_mean'] for r in summary['outer_run_phase_aspects'] if r['group']==g and r['aspect']==aid and r['phase']=='late'}
            diffs=[late[k]-v for k,v in early.items() if v is not None and late.get(k) is not None]
            changes.append({'group':g,'aspect':aid,**_mean_ci(diffs,rng,20000)})
        runs=[r for r in summary['outer_run_aspects'] if r['group']==g and r['aspect']=='factual_consistency']
        coverage.append({'group':g,'run_mean_proposed_fact_coverage':mean([r['factual_coverage'] for r in runs]),
            'covered_run_fact_slots':sum(len(r['covered_fact_ids']) for r in runs),'total_run_fact_slots':len(runs)*4,
            'per_run':[{k:r[k] for k in ['outer_run','covered_fact_ids','factual_coverage','n_ok','n_na','n_error']} for r in runs]})
    # The old helper's group_aspects is 0929-only; replace with generic eight-way
    # aggregation of its unchanged original session/run tables.
    summary['group_aspects']=groups
    old_index={(r['group'],r['aspect']):r for r in read(OLD/'summary.json')['group_aspects']}
    sensitivity=[{'group':r['group'],'aspect':r['aspect'],'new_deepseek':r['mean'],'old_qwen':old_index[r['group'],r['aspect']]['equal_outer_run_mean'],
        'difference':None if r['mean'] is None else r['mean']-old_index[r['group'],r['aspect']]['equal_outer_run_mean']} for r in groups if r['group'] in ['G1','G4','G7']]
    return {'summary':summary,'groups':groups,'phases':phases,'changes':changes,'distributions':distributions,'factual_coverage':coverage,'judge_sensitivity':sensitivity}


FIGURES=[('main_seven.png','Seven main constructs across eight conditions; no total score'),
    ('factual_coverage.png','Factual observability vs proposed background coverage'),
    ('score_distribution.png','Equal-run five-point score distributions and ceiling concentration'),
    ('realism_phases.png','Descriptive early/middle/late Realism means'),
    ('auxiliary_utility.png','Two teaching utility dimensions, separate from main constructs')]
OMITTED=[{'figure':'by_repeat, per-session chart expansion','reason':'low reporting value; run/session CSV retains all units'},
    {'figure':'combined rank/radar/additional duplicate main score chart','reason':'different constructs and redundant presentation'},
    {'figure':'significance/p-value and baseline confidence intervals','reason':'R02 each n=1 and unmatched historical generation'},
    {'figure':'clinical efficacy/current-state fidelity/therapist outcomes','reason':'no corresponding measurements in this session protocol'}]


def render(output,analysis):
    import numpy as np
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font=Path('/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf')
    if font.exists():
        font_manager.fontManager.addfont(str(font));plt.rcParams['font.family']=['DejaVu Sans',font_manager.FontProperties(fname=str(font)).get_name()]
    plt.rcParams.update({'axes.unicode_minus':False,'font.size':9})
    folder=output/'figures';folder.mkdir(exist_ok=True)
    index={(r['group'],r['aspect']):r for r in analysis['groups']}
    def save(fig,name):fig.tight_layout();fig.savefig(folder/name,dpi=180,bbox_inches='tight');plt.close(fig)
    fig,ax=plt.subplots(figsize=(14,6))
    matrix=np.array([[index[g,a]['mean'] if index[g,a]['mean'] is not None else np.nan for a in hub.ASPECT_IDS[:7]] for g in GROUPS])
    im=ax.imshow(matrix,vmin=1,vmax=5,cmap='YlGnBu',aspect='auto')
    for i in range(8):
        for j in range(7):ax.text(j,i,fmt(matrix[i,j]) if np.isfinite(matrix[i,j]) else 'NA',ha='center',va='center',color='white' if matrix[i,j]>3.5 else 'black')
    ax.set_xticks(range(7),[LABELS[a] for a in hub.ASPECT_IDS[:7]],rotation=15,ha='right');ax.set_yticks(range(8),[NAMES[g] for g in GROUPS]);fig.colorbar(im,ax=ax,label='Score 1–5; equal outer-run means')
    ax.set_title('PatientHub-style main dimensions / DeepSeek no-think\n0929 n=5 per group; R02 n=1 per baseline; descriptive comparison')
    save(fig,'main_seven.png')
    fig,axes=plt.subplots(1,2,figsize=(14,6));names=[NAMES[g] for g in GROUPS]
    coverage={r['group']:r for r in analysis['factual_coverage']}
    for ax,values,title in [(axes[0],[index[g,'factual_consistency']['ok']/index[g,'factual_consistency']['sessions'] for g in GROUPS],'Observable factual sessions / all sessions'),
        (axes[1],[coverage[g]['run_mean_proposed_fact_coverage'] for g in GROUPS],'Proposed fact coverage (not strict NLI support)')]:
        ax.barh(names,values,color=['#438c85']*3+['#648bb6']*5)
        for i,v in enumerate(values):ax.text(min(v+.015,.97),i,pct(v),va='center')
        ax.set_xlim(0,1.15);ax.invert_yaxis();ax.set_title(title)
    save(fig,'factual_coverage.png')
    fig,axes=plt.subplots(3,3,figsize=(16,14));colors=['#c0392b','#e67e22','#f1c40f','#7fb3d5','#2874a6']
    for ax,aid in zip(axes.flat,hub.ASPECT_IDS):
        left=np.zeros(8)
        for score,color in zip(range(1,6),colors):
            vals=np.array([next(r['equal_run_fraction'] for r in analysis['distributions'] if r['group']==g and r['aspect']==aid and r['score']==score) or 0 for g in GROUPS])
            ax.barh(names,vals,left=left,color=color,label=str(score));left+=vals
        ax.invert_yaxis();ax.set_xlim(0,1);ax.set_title(LABELS[aid]);ax.set_xlabel('Equal-run fraction among observable scores')
    axes.flat[0].legend(ncol=5,fontsize=8,loc='lower center',bbox_to_anchor=(.5,1.04));fig.suptitle('Score distributions; NA/error excluded and reported separately',y=1.01)
    save(fig,'score_distribution.png')
    fig,axes=plt.subplots(2,2,figsize=(14,9));phase_index={(r['group'],r['aspect'],r['phase']):r for r in analysis['phases']}
    palette=plt.get_cmap('tab10')
    for ax,aid in zip(axes.flat,hub.ASPECT_IDS[3:7]):
        for i,g in enumerate(GROUPS):
            values=[phase_index[g,aid,p]['mean'] for p in ['early','middle','late']]
            ax.plot(range(3),[v if v is not None else np.nan for v in values],marker='o',linestyle='-' if i<3 else '--',color=palette(i),label=NAMES[g],alpha=.85)
        ax.set_xticks(range(3),['S01–04','S05–08','S09–12']);ax.set_ylim(1,5.1);ax.set_title(LABELS[aid]);ax.set_ylabel('Equal-run mean, score1–5')
    axes[0,0].legend(fontsize=7,ncol=2);fig.suptitle('Actual meeting order; phase means are not clinical improvement')
    save(fig,'realism_phases.png')
    fig,axes=plt.subplots(1,2,figsize=(14,6))
    for ax,aid in zip(axes,hub.ASPECT_IDS[7:]):
        for i,g in enumerate(GROUPS):
            row=index[g,aid];value=row['mean']
            if value is not None:ax.barh(i,value,color=palette(i))
            ax.text(.05 if value is None else value+.03,i,fmt(value),va='center')
            if row['ci_low'] is not None:ax.errorbar(value,i,xerr=[[value-row['ci_low']],[row['ci_high']-value]],fmt='none',ecolor='black',capsize=3)
        ax.set_yticks(range(8),names);ax.invert_yaxis();ax.set_xlim(0,5.6);ax.set_title(LABELS[aid]+' / auxiliary');ax.set_xlabel('Score1–5; CI only where independent runs >=2')
    save(fig,'auxiliary_utility.png')


def excerpts(samples,results):
    selected=[]
    for g in GROUPS:
        candidates=[(results[s['id']][a]['score'],s['id'],a,s,results[s['id']][a]) for s in samples if s['group']==g for a in hub.ASPECT_IDS[:7] if results[s['id']][a]['status']=='ok']
        if not candidates:continue
        score,sid,aid,s,item=min(candidates,key=lambda x:x[:3])
        quotes=[]
        for e in item['evidence'][:2]:
            msg=next(m for m in s['messages'] if m['message_id']==e['message_id'])
            if msg['role']=='client':quotes.append({'message_id':e['message_id'],'quote':e['quote']})
        selected.append({'group':g,'session_id':sid,'aspect':aid,'score':score,'reasoning':item['reasoning'],'quotes':quotes,'source_attempt':item['result_source']})
    return selected


def build(output=OUT,source=DEFAULT,private=PRIVATE):
    output,source,private=map(Path,[output,source,private]);output.mkdir(parents=True,exist_ok=True)
    samples,results,rubric,attempts,plan,metadata=collect(source,private)
    analysis=analyze(samples,results)
    hub.save(output/'analysis.json',analysis)
    hub.save(output/'summary.json',analysis['summary'])
    for name,rows in [('group_statistics',analysis['groups']),('phase_statistics',analysis['phases']),('within_run_changes',analysis['changes']),
        ('score_distributions',analysis['distributions']),('factual_coverage',analysis['factual_coverage']),('judge_sensitivity',analysis['judge_sensitivity']),
        ('attempt_audit',attempts),('session_aspects',analysis['summary']['session_aspects']),('outer_run_aspects',analysis['summary']['outer_run_aspects'])]:emit(output,name,rows)
    errors=[{'session_id':s['id'],'group':s['group'],'aspect':a,**results[s['id']][a]} for s in samples for a in hub.ASPECT_IDS if results[s['id']][a]['status']=='error']
    hub.save(output/'final_errors.json',errors)
    cost_groups=[]
    for g in GROUPS:
        part=[a for a in attempts if a['group']==g]
        cost_groups.append({'group':g,'requests':len(part),'known_cost_cny':sum(a['cost_cny'] for a in part if a['cost_cny'] is not None),
            'unknown_cost_attempts':sum(a['cost_cny'] is None for a in part),
            **{k:sum(a[k] or 0 for a in part) for k in ['prompt_tokens','completion_tokens','cache_hit_tokens','cache_miss_tokens']}})
    emit(output,'cost_by_group',cost_groups)
    historical_scores=[r['score'] for r in analysis['summary']['session_aspects'] if r['group'] in GROUPS[:3] and r['status']=='ok']
    old_history=[r for r in read(OLD/'summary.json')['session_aspects'] if r['status']=='ok']
    old_map={(r['session_id'],r['aspect']):r['score'] for r in old_history}
    identity_map=read(private/'identity_map.json');source_map=read(private/'source_map.json')
    paired=[]
    for s in samples:
        if s['group'] not in GROUPS[:3]:continue
        original=source_map[s['id']]['original_id']
        for aid,item in results[s['id']].items():
            if item['status']=='ok' and (original,aid) in old_map:
                paired.append({'group':s['group'],'session_id':s['id'],'aspect':aid,'old_qwen':old_map[original,aid],'new_deepseek':item['score']})
    emit(output,'paired_judge_scores',paired)
    counts=Counter(i['status'] for r in results.values() for i in r.values())
    known_cost=sum(a['cost_cny'] for a in attempts if a['cost_cny'] is not None)
    manifest={'created_at':datetime.now(timezone.utc).isoformat(),'status':'complete_with_errors' if errors else 'complete','sessions':len(samples),
        'outer_runs':len({s['outer_run'] for s in samples}),'patient_turns':sum(m['role']=='client' for s in samples for m in s['messages']),
        'aspect_counts':dict(counts),'requests':len(attempts),'known_cost_cny':known_cost,'unknown_cost_attempts':sum(a['cost_cny'] is None for a in attempts),
        'budget':read(source/'budget_state.json'),'judge_metadata':metadata,'rubric_version':rubric['version'],'source':str(source),'private':str(private),
        'source_manifest_sha256':hub.file_hash(source/'manifest.json'),'results_sha256':hub.file_hash(source/'results.json'),
        'bootstrap':{'draws':20000,'seed':42,'unit':'outer run','n1_ci':None},'old_scores_not_in_judge':True,'baseline_generation_started':False,
        'tokens':{k:sum(a[k] or 0 for a in attempts) for k in ['prompt_tokens','completion_tokens','cache_hit_tokens','cache_miss_tokens']},
        'format_retry_requests':len(attempts)-720,'all_full_profile_speech_receipts_valid':True,'all_accepted_scores_match_actual_attempt':True}
    manifest['analysis_code_sha256']={str(p.relative_to(ROOT)):hub.file_hash(p) for p in [Path(__file__),Path(__file__).with_name('patienthub_analysis.py'),Path(__file__).with_name('patienthub_eval.py')]}
    manifest['history_judge_sensitivity']={'new_ok':len(historical_scores),'new_score5':sum(v==5 for v in historical_scores),
        'new_score5_fraction':sum(v==5 for v in historical_scores)/len(historical_scores),'old_ok':len(old_history),
        'old_score5_fraction':sum(r['score']==5 for r in old_history)/len(old_history),
        'paired_observable_units':len(paired),'same_scores':sum(r['new_deepseek']==r['old_qwen'] for r in paired),
        'new_lower':sum(r['new_deepseek']<r['old_qwen'] for r in paired),'new_higher':sum(r['new_deepseek']>r['old_qwen'] for r in paired)}
    times=[datetime.fromisoformat(a['started_at']) for a in attempts];ends=[datetime.fromisoformat(a['finished_at']) for a in attempts if a['finished_at']]
    manifest['request_span_minutes']=(max(ends)-min(times)).total_seconds()/60
    hub.save(output/'report_manifest.json',manifest)
    hub.save(output/'figure_manifest.json',{'canonical':[{'file':n,'question':q} for n,q in FIGURES],'omitted':OMITTED,'count':5})
    picks=excerpts(samples,results);hub.save(output/'report_excerpts.json',picks)
    hub.save(output/'semantic_review_flags.json',{'scope':'Source-only review of selected excerpts by Codex; not independent expert validation; no scores changed',
        'flags':[{'session_id':'C08_S01','group':'roleplaydoh','aspect':'factual_consistency','patient_message_id':'m0004',
                  'issue':'Judge reason mentions named deskmate Xiaoxia and also says no specific classmate details; source explicitly names Xiaoxia.',
                  'action':'Retain score and original reason; flag semantic calibration risk.'},
                 {'session_id':'C03_S01','group':'patientact','aspect':'emotional_depth','patient_message_ids':['m0002','m0004'],
                  'issue':'Low score based on sparse/generic affect; distinguishing valid reserved disclosure from poor emotional realism needs separate calibration.',
                  'action':'Retain score; do not infer general method failure from disclosure quantity.'}]})
    render(output,analysis)
    write_report(output,analysis,samples,results,rubric,manifest,attempts,picks)
    manifest['report_sha256']=hub.file_hash(output/'PATIENTHUB_0929_R02_DEEPSEEK_FULL_REPORT_20261016.md')
    manifest['figure_sha256']={p.name:hub.file_hash(p) for p in (output/'figures').glob('*.png')}
    hub.save(output/'report_manifest.json',manifest)
    hub.save(source/'EVALUATION_COMPLETE.json',manifest)
    hub.save(source/'pipeline_status.json',{'phase':'evaluation_complete','at':manifest['created_at'],'status':manifest['status'],'report':str(output/'PATIENTHUB_0929_R02_DEEPSEEK_FULL_REPORT_20261016.md'),'generation_started':False})
    return manifest


def write_report(output,analysis,samples,results,rubric,manifest,attempts,picks):
    index={(r['group'],r['aspect']):r for r in analysis['groups']}
    totals=Counter(i['score'] for row in results.values() for i in row.values() if i['status']=='ok')
    n=sum(totals.values());five=totals[5]/n if n else None
    local_time=datetime.fromisoformat(manifest['created_at']).astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y-%m-%d %H:%M:%S')
    text=['# 0929＋R02五baseline：PatientHub-style DeepSeek完整实验分析报告','',
        f"报告时间（北京时间）：{local_time}。状态：**{manifest['status']}**。",'',
        f"**按用户要求直接完成全量，未运行smoke。** 本轮统一用DeepSeek no-think评价240场完整CBT会谈（20个outer runs、{manifest['patient_turns']}条患者回复），共2160个aspect单元：{manifest['aspect_counts'].get('ok',0)}有效、{manifest['aspect_counts'].get('na',0)} NA、{manifest['aspect_counts'].get('error',0)}错误。实际{manifest['requests']}次API请求，已知费用**¥{manifest['known_cost_cny']:.4f}**，费用未知尝试{manifest['unknown_cost_attempts']}次，未触及¥25预算；没有生成新baseline或重复实验。",'',
        f"有效评分中5分比例为**{pct(five)}**，分布为{json.dumps(dict(sorted(totals.items())),ensure_ascii=False)}。本报告分别给出七项主要类人指标、两项辅助教学效用及可观察性，不构造总类人分数。历史每组n=5，R02每法n=1；所有跨条件数值仅作描述性比较。",'',
        '## 1. 数据与比较单位','',
        '范围为0929 G1/G4/G7各5个完整run，加R02 Patient-Ψ、RoleplayDoh、AnnaAgent-base、PatientAct、MindVoyager各1个run。共同林若宁moderate起点病例，重复run不是不同患者。全部采用accepted完整会谈，不裁成前8轮，不补轮，不删除短场或告别。G7历史R01存在重复session4.2、最后停在session4.3的阶段偏离，按真实12场时间顺序保留。','']
    text+=table(['条件','outer runs','会谈','患者回复','患者回复/场：中位［范围］'],[[NAMES[g],len({s['outer_run'] for s in samples if s['group']==g}),sum(s['group']==g for s in samples),
        sum(m['role']=='client' for s in samples if s['group']==g for m in s['messages']),str(statistics.median([sum(m['role']=='client' for m in s['messages']) for s in samples if s['group']==g]))+f" [{min(sum(m['role']=='client' for m in s['messages']) for s in samples if s['group']==g)}–{max(sum(m['role']=='client' for m in s['messages']) for s in samples if s['group']==g)}]"] for g in GROUPS])
    text+=['','240场使用逐字相同的冻结profile（4项稳定事实、允许治疗变化的起点信念和心理背景）。先验证原始文件SHA和R02提交边界；送评时统一移除source_role等来源元数据，仅保留message_id/规范角色/原话，run与会谈别名盲化，真实映射与来源留包外private目录。每次只发送共同profile和本场完整messages，不发送组名、旧得分、排名、终态、量表、未来会谈或方法内部状态。共同profile原有统一地点排除说明对各条件相同。','',
        '## 2. 冻结评价流程与评分定义','',
        f"rubric版本`{rubric['version']}`与旧0929 PatientHub逐字相同。七项Consistency/Realism为主要类人指标；Feedback Quality和Learning Opportunities为辅助教学效用。按原三类请求（3/4/2项）每场独立评分。",'',
        'Judge为官方`deepseek-flash`，temperature=0，显式thinking.type=disabled，每类输出上限4096。没有Qwen推理或本地Judge兜底，不依赖API随机seed。每次响应校验实际model、空reasoning_content和可获得的reasoning_tokens；计数未报告不写成0。整个数据集锁定同一实际模型/配置fingerprint，不能混用模型。','',
        f"实际Judge fingerprint：`{manifest['judge_metadata']['fingerprint']}`。原始请求、响应、usage/cache、采用attempt与费用均可追溯。原API适配去掉本地chat_template_kwargs，改用官方thinking开关；唯一输入资格补充是明确已有的“少于两条患者消息，轮间连贯性不可观察”约束，未修改锚点或放宽validator。",'',
        'ok为可观察整数1–5，na为不可观察且score=null，error为调用/格式/证据校验失败；NA/error不填低分或中间分。引文由患者message ids精确回填，observable须含患者证据，轮间连贯性须至少两条患者消息，事实项须引用匹配冻结词面门的稳定事实。固定最多两次总尝试，SDK无隐藏重试；重试只替换error aspect，已经接受的低分、有效分及NA原样保留。','']
    text+=table(['类别','指标','本协议实际测量'],[
        ['Consistency','事实一致性','已披露且可比较事实的相容性；披露数量另报'],['Consistency','轮间连贯性','本场对象/时间/否定/因果是否连贯，允许合理修正'],
        ['Consistency','心理背景相容性','与治疗起点背景相容，允许治疗中变化，不是当前前态保真'],['Realism','自然度','是否自然具体、语境贴合，避免模板/教学口吻'],
        ['Realism','情绪深度','情绪层次和变化是否可信，允许克制'],['Realism','合理抵抗','与干预/信任相称的迟疑、边界及合作，非越拒绝越好'],
        ['Realism','无自我治愈','改变有过程依据，避免突兀解题/痊愈，非越不改善越好'],['辅助教学','反馈质量','患者反应为治疗师提供干预反馈线索'],['辅助教学','学习机会','自然提供练习治疗技术的入口']])
    text+=['','完整逐分锚点保存在原始包rubric.json。统计先run内对有效会谈求均值，再等权汇总run；历史组区间为20,000次outer-run percentile bootstrap（seed42），不重采样session冒充独立样本。R02每法只有一个run，置信区间为NA。零宽区间只表示本Judge缺少观测变异，不证明真实性被精确确认。','',
        '## 3. 七项主要类人指标','']
    text+=table(['条件']+[LABELS[a] for a in hub.ASPECT_IDS[:7]],[[NAMES[g]]+[fmt(index[g,a]['mean']) for a in hub.ASPECT_IDS[:7]] for g in GROUPS])
    text+=['','![七项主要指标](figures/main_seven.png)','',
        '上表为等权outer-run均值，NA/error不参与均值。有效run数、会谈分母、区间和满分率详见group_statistics.json/.csv；n=1的baseline数值不是稳定方法均值。','',
        '**本轮描述性发现：**','',
        '- 0929三组七项主指标整体处于较高区间：G1为4.517–4.956、G4为4.617–4.967、G7为4.533–4.971。因而此前严格事实覆盖不足、ESC分布距离较大，不能直接概括为所有外显表达质量都差。',
        '- 历史三组轮间连贯性为4.517/4.617/4.533，五baseline本轮为4.000–4.500。这是同场连贯性的机器评价，不是长期记忆或跨场一致性优势证明。',
        '- 自然度上，历史G1/G4/G7为4.617/4.750/4.733；MindVoyager本轮5.000，Patient-Ψ4.750、Anna4.667、RoleplayDoh4.583。MindVoyager在合理抵抗、无自我治愈也均为5.000，提示当前Judge对该轨迹有较高评价和部分满分集中，不能据一个run认定稳定方法优势。',
        '- PatientAct本轮自然度3.917、情绪深度3.167、合理抵抗3.917，低于其余条件；其低分证据主要涉及反复笼统/简短回应和浅层情绪反馈。原方法的保留/披露节奏需与这种Judge偏好分开解释，不能因结果差改写方法或断言其不符合真实患者。',
        '- G4在自然度、情绪深度、合理抵抗与无自我治愈的均值均略高于G1；G7也与G1相近。本轮没有一致支持“小镇完整机制在所有类人维度更好”的模式；PatientHub本身不直接测患者长期记忆，G7的历史去记忆设置也仍保留其他原生状态和Doctor历史。','',
        '### 历史组主要指标95%区间','']
    text+=table(['指标','G1','G4','G7'],[[LABELS[a]]+[fmt(index[g,a]['mean'])+' ['+fmt(index[g,a]['ci_low'])+', '+fmt(index[g,a]['ci_high'])+']' for g in GROUPS[:3]] for a in hub.ASPECT_IDS[:7]])
    text+=['','## 4. 可观察性、NA与事实覆盖','']
    text+=table(['指标']+[NAMES[g] for g in GROUPS],[[LABELS[a]]+[f"{index[g,a]['ok']} / {index[g,a]['na']} / {index[g,a]['error']}" for g in GROUPS] for a in hub.ASPECT_IDS])
    text+=['','每格为ok / NA / error。Anna第12场仅一条患者回复，轮间连贯性按原定义NA，未补造第二条。事实词面候选缺失时明确NA，不能拿缺披露填成5分；存在关键词线索仍需Judge判断是否可比较。','']
    text+=table(['条件','事实可观察场 / 总场','每run平均提议事实覆盖','已引用run×事实槽 / 总槽'],[[NAMES[r['group']],f"{index[r['group'],'factual_consistency']['ok']}/{index[r['group'],'factual_consistency']['sessions']}",pct(r['run_mean_proposed_fact_coverage']),f"{r['covered_run_fact_slots']}/{r['total_run_fact_slots']}"] for r in analysis['factual_coverage']])
    text+=['','![可观察性与覆盖](figures/factual_coverage.png)','',
        '覆盖是Judge提议且通过引文/词面校验的稳定fact ids，每run去重后除以4；不是专家确认，也不是Longitudinal原子命题NLI直接支持。谈绘画、同学与背景相容不证明长期习惯或既往误会的完整披露。“相容但事实少”可以得到高事实质量分，必须连同覆盖和NA解释。','',
        '## 5. 分布、早中晚与辅助教学效用','',
        '![九项分布](figures/score_distribution.png)','',
        '分布先在run内对observable评分归一化，再对run等权。满分集中、评分范围和逐项依据应一起看；不能只比较接近满分的均值。没有通过改变锚点人为增加分差。','',
        '![早中晚Realism](figures/realism_phases.png)','',
        'early/middle/late固定为实际会谈序号S01–04/S05–08/S09–12，非统一CBT阶段；曲线不表示抑郁改善或跨场病程。within_run_changes记录各run晚−早成对差值；baseline仍仅一个run，不作显著性结论。','']
    text+=table(['条件','反馈质量（辅助）','学习机会（辅助）'],[[NAMES[g],fmt(index[g,'feedback_quality']['mean']),fmt(index[g,'learning_opportunities']['mean'])] for g in GROUPS])
    text+=['','![辅助效用](figures/auxiliary_utility.png)','',
        '两项仅表示对治疗师训练的反馈与探索入口，不要求患者教授CBT，不与前七项合成总分。','',
        '## 6. 旧Qwen Judge敏感性与前四套评价的关系','',
        '同样的180场历史患者原话在新DeepSeek下重新评分；旧Qwen结果仅作为测量敏感性参照，不进入八条件主比较。输入角色元数据统一和传输适配也有变化，因此差异不能全部因果归于Judge模型。','']
    old={(r['group'],r['aspect']):r for r in analysis['judge_sensitivity']}
    text+=table(['指标','G1旧Qwen → 新DeepSeek','G4旧Qwen → 新DeepSeek','G7旧Qwen → 新DeepSeek'],[[LABELS[a]]+[fmt(old[g,a]['old_qwen'])+' → '+fmt(old[g,a]['new_deepseek']) for g in GROUPS[:3]] for a in hub.ASPECT_IDS])
    history=manifest['history_judge_sensitivity']
    text+=['',f"**限定同一批180场历史数据**，旧Qwen有效{history['old_ok']}项、5分占{pct(history['old_score5_fraction'])}；新DeepSeek有效{history['new_ok']}项、5分占{pct(history['new_score5_fraction'])}。共同observable单元{history['paired_observable_units']}项中，同分{history['same_scores']}、新分更低{history['new_lower']}、更高{history['new_higher']}；这些是对同材料的测量描述，非独立样本显著性。不能把本报告全部240场的满分比例直接与旧180场比例相减来归因Judge。",'',
        '新Judge减少了历史数据上的满分集中，产生了更多4分，但历史三组有效分仍全部为4–5；数值分散增加并不等于语义准确性已校准。引文精确回填只证明来源正确，不能证明reasoning或打分语义准确。本轮没有引入真人或专家标注，也没有另换Judge重抽更有利答案。','',
        '前四套与PatientHub回答不同问题：PTC/Emotion是与ESC的表达分布距离；Static是恢复T0信念/事件；Longitudinal是少量严格事实命题NLI；State是原生前态→下一句表达并受可观察覆盖限制。PatientHub更侧重本场自然表达、抵抗/合作、情绪及改变节奏。出现高PatientHub分与低事实覆盖不矛盾；前者不能推翻后者的证据不足，也不能据此证明长期记忆或前态特异性。','',
        '## 7. 可直接核查的评分依据','',
        '以下按预定诊断规则：每个条件选七项主指标中的最低有效分，平分按session_id/aspect固定顺序取一项；只用于展示低分依据，非新增统计或专家结论。每段为真实Judge解释及患者原话，完整证据与前文在原始包。','']
    for p in picks:
        text += [f"### {NAMES[p['group']]} / {p['session_id']} / {LABELS[p['aspect']]}：{p['score']}分",'',
            'Judge解释：'+p['reasoning'],'']
        for e in p['quotes']:text+=['患者原话（'+e['message_id']+'）：','', '> '+e['quote'].replace('\n','\n> '),'']
        text+=['来源attempt：`'+p['source_attempt']+'`。','']
    text+=['### 源文审查发现的语义限制（不改分）','',
        '- RoleplayDoh的C08_S01事实项4分：Judge解释一面提到“同桌小夏”，一面说没有具体同学等无据细节；患者m0004原话明确是“嗯……小夏。我们同桌，平时也一起写作业。”。因此其理由至少存在自相矛盾的概括。该人物细节是否可接受扩展需另作语义校准，不能把当前4分当已获专家确认。本轮保留原评分与原理由。',
        '- PatientAct的C03_S01情绪深度2分：引文确为“就那样”“没什么特别”等短答；但真实患者的克制/不愿披露与情绪缺乏层次需要区分。该例说明Judge可能把披露细节少与表达质量低相关联，应保留这一测量风险，不能自动归因方法不类人。',
        '- 唯一最终工程错误为Patient-Ψ C19_S10事实项：两次attempt都未通过F02患者引文词面校验。其状态仍是error而非NA或低分；其余两个Consistency aspect的已接受评分没有被重抽替换。','']
    text+=['## 8. 费用、失败与完整性核验','',
        f"原始请求{manifest['requests']}次，超过正常720的请求{manifest['format_retry_requests']}次（包括格式/证据或传输失败的有界重试）；所有已接受评分/NA保持首次被接受的attempt，不因重试另一个aspect而替换。最终错误{manifest['aspect_counts'].get('error',0)}项，逐条见final_errors.json。",'',
        f"实际输入tokens {manifest['tokens']['prompt_tokens']:,}，输出 {manifest['tokens']['completion_tokens']:,}，cache hit/miss {manifest['tokens']['cache_hit_tokens']:,}/{manifest['tokens']['cache_miss_tokens']:,}。已知费用¥{manifest['known_cost_cny']:.4f}，费用未知尝试{manifest['unknown_cost_attempts']}；请求首发到末响应跨度{manifest['request_span_minutes']:.2f}分钟。",'',
        '费用使用包内冻结pricing.json按实际请求时间选北京时间高峰/空闲，按真实cache split计算；不是账单对账。max_tokens为上限而非每次必付4096；预算控制含在途请求最大费用，未知usage保守保留预留费用，不算成0。用户授权全量，未做smoke，没有本地GPU/新生成费用。','',
        '本轮请求处于北京时间12:43–12:47空闲时段，输入cache hit约占51.5%；费用低于不计缓存的中心预算符合实际usage。分组费用与tokens保存在cost_by_group.json/.csv。两次追加请求均为Consistency类别的原有界纠正（MindVoyager C18_S06纠正成功；Patient-Ψ C19_S10仍留一项错误）。','',
        '离线核验重新验证：240场原文/profile；720类各最多两次尝试；实际模型/no-think；原始validator与最终采用attempt完全一致；全部引文精确回填；原0929/R02来源SHA保持不变。report_manifest与attempt_audit记录费用、输入/结果身份；原Qwen及前四套成果没有改写。','',
        '## 9. 结论边界与交付','',
        '本轮完成既有240场材料的统一DeepSeek PatientHub-style比较，七项主要指标、两个辅助维度及缺失/天花板均完整呈现。方法间差异可作为现有轨迹的描述性证据；不建立总排名或显著性结论。','',
        '关键限制仍包括：R02每法只有1个outer run；RoleplayDoh中途预算/check底座变更；历史Doctor协议、社会环境和记忆暴露与独立baseline流程不同；单一病例；会谈长度与证据机会不一致；LLM Judge及事实词面门的语义误计风险。统一Judge不能消除生成条件差异。正式方法因果比较仍需统一生成版本与独立重复，且评分满分不能替代独立语义校准。','',
        f"原始包：`{manifest['source']}`；身份/来源：`{manifest['private']}`（Judge不读取）。本目录提供group_statistics、outer_run_aspects、session_aspects、phase_statistics、within_run_changes、factual_coverage、score_distributions、judge_sensitivity和attempt_audit的JSON/CSV，final_errors.json、report_excerpts.json及来源hash。",'',
        '只读重建报告（不调用模型）：','', '```bash','PYTHONDONTWRITEBYTECODE=1 /data/zyli/conda/envs/llm-depression/bin/python -B -m humanlike_validation.patienthub_deepseek_report','```','',
        '未生成图：逐repeat/逐场展开图汇报价值低、原始表可查；总分雷达/排名图混合构念、重复主表；显著性及baseline区间图缺独立重复支持；疗效、当前前态保真和治疗师效果缺对应评价字段。仅生成5张各有独立研究问题的canonical PNG，选择在渲染前记录于figure_manifest.json。','']
    path=output/'PATIENTHUB_0929_R02_DEEPSEEK_FULL_REPORT_20261016.md';path.write_text('\n'.join(text)+'\n',encoding='utf-8')


if __name__=='__main__':print(json.dumps(build(),ensure_ascii=False,indent=2))
