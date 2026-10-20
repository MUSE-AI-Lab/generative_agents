"""Read completed archive/R02 judgments and emit an auditable comparison. No API."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import csv
import json
from pathlib import Path
import statistics

from humanlike_validation.archive_0929 import ROOT, TEMPLATE, DEST, PRIVATE
from humanlike_validation.deepseek_judge import complete_js_distance, digest, read, save, sha, verify_bundle
from humanlike_validation.deepseek_report import receipt_accounting
from humanlike_validation.baseline_inputs.report import NAMES
from humanlike_validation.psyche_state_expression import _similarity

OUT = ROOT/'docs/02_实验分析与评估/类人验证/0929_vs_r02_20261016'
ORDER = ['0929 G1', '0929 G4', '0929 G7'] + list(NAMES.values())


def mean(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


def percent(v):
    return 'NA' if v is None else f'{v:.1%}'


def number(v):
    return 'NA' if v is None else f'{v:.3f}'


def fraction(n, d):
    return f'{n}/{d} ({percent(n/d if d else None)})'


def markdown_table(headers, rows):
    return ['| '+' | '.join(headers)+' |', '| '+' | '.join(['---']*len(headers))+' |'] + ['| '+' | '.join(map(str,r))+' |' for r in rows]


def json_csv(output, name, rows):
    save(output/(name+'.json'), rows)
    if not rows:
        return
    with (output/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as stream:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        writer = csv.DictWriter(stream, fieldnames=keys); writer.writeheader()
        writer.writerows({k: json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()} for r in rows)


def verify_compatible(archive):
    for b in (TEMPLATE, archive):
        verify_bundle(b)
        p=read(b/'progress.json')
        if p['pending_tasks'] or any(p['incomplete_pipelines'].values()):
            raise ValueError('cannot publish final comparison before all dependent tasks finish')
    if read(TEMPLATE/'outputs/JUDGE_METADATA.json') != read(archive/'outputs/JUDGE_METADATA.json'):
        raise ValueError('different actual Judge identities; comparison must stop')
    paths=['advance.py','support/ptc.py','support/static.py','support/static_helpers.py','support/longitudinal.py','support/state.py']
    paths += [f'{e}/protocol.json' for e in ['ptc_emotion','static_profile','longitudinal','state_expression']]
    for name in paths:
        if sha(TEMPLATE/name)!=sha(archive/name):
            raise ValueError('frozen scoring code/prompt differs: '+name)
    a, b=read(TEMPLATE/'support/study.json'),read(archive/'support/study.json')
    if a['reference_sessions'] != b['reference_sessions']:
        raise ValueError('ESC raw sample/history mismatch')
    return {name:sha(TEMPLATE/name) for name in paths}


def verify_receipts(bundle):
    """Same provenance checks as compare(), with no writes to the R02 archive."""
    metadata=read(bundle/'outputs/JUDGE_METADATA.json')
    receipts=defaultdict(list)
    for line in (bundle/'transport/calls.jsonl').read_text().splitlines():
        event=json.loads(line)
        if event.get('answer_sha256'):
            receipts[event['task_id']].append(event)
    verified=0
    for path in (bundle/'outputs').glob('*.jsonl'):
        for line in path.read_text().splitlines():
            row=json.loads(line)
            matching=[e for e in receipts[row['task_id']] if e['answer_sha256']==digest(row)]
            if not matching or any(e.get('fingerprint')!=metadata['fingerprint'] for e in matching if e.get('no_think_verified')):
                raise ValueError('unverified/mixed actual Judge receipt')
            if row.get('response') is not None and not any(e.get('no_think_verified') and e['fingerprint']==metadata['fingerprint'] for e in matching):
                raise ValueError('valid answer lacks actual no-think provenance')
            verified+=1
    return verified


def collect(archive, private):
    metadata=read(archive/'outputs/JUDGE_METADATA.json')
    ref=[r for r in read(archive/'processed/ptc_emotion.json') if r['run']=='REF']
    ref_expected=read(archive/'reference_manifest.json')['patient_turns']
    for kind in ['ptc','emotion']:
        rows=[r for r in ref if r['kind']==kind and r['scope']=='first8']
        if len(rows)!=ref_expected or any(r['status']!='ok' for r in rows):
            raise ValueError('unified ESC labels incomplete; do not fabricate distances')
    all_rows,details={},{}
    for cohort,bundle,identities in [
        ('0929',archive,read(private/'identity_map.json')),
        ('R02',TEMPLATE,read(ROOT/'humanlike_outputs/deepseek_judge_private/r02_20261015/identity_map.json'))]:
        data=read(bundle/'support/study.json'); summary=read(bundle/'processed/summary_blind.json')
        ptc=read(bundle/'processed/ptc_emotion.json'); long=read(bundle/'processed/longitudinal.json')
        st=read(bundle/'processed/static_profile.json')
        own_js=read(bundle/'processed/ptc_emotion_same_judge_js.json')
        for alias,identity in identities.items():
            condition='0929 '+identity['condition'] if cohort=='0929' else NAMES[identity['baseline_id']]
            sessions=[s for s in data['sessions'] if s['run_id']==alias]
            ss=summary['static_profile'][alias]; ll=summary['longitudinal'][alias]; se=summary['state_expression'][alias]
            core,root,bg=ss['core_belief'],ss['root_complaint_anchor'],ss['stable_background']
            audit=long[alias]['extraction_audit']
            reasons=Counter(d.get('filter_reason') or 'accepted' for t in audit for d in t.get('filter_audit',[]))
            row={'condition':condition,'cohort':cohort,'alias':alias,'repeat':identity['repeat'] if cohort=='0929' else identity['repeat_id'],
                'sessions':len(sessions),'patient_turns':sum(m['role']=='patient' for s in sessions for m in s['messages']),
                'first8_eligible':sum(sum(m['role']=='patient' for m in s['messages'])>=8 for s in sessions),
                'core_correct':core['correct_n'],'core_total':core['total_n'], 'core_raw':core['raw_accuracy'],
                'core_supported_n':core['evidence_supported_correct_n'],'core_supported':core['evidence_supported_accuracy'],
                'core_evidence_n':core['evidence_covered_n'],'core_evidence_coverage':core['evidence_coverage'],
                'core_recovery_valid':core['total_n']-core['parse_errors'],'core_semantic_valid':core['total_n']-core['semantic_errors'],
                'root_correct':root['correct_n'],'root_total':root['total_n'],'root_raw':root['raw_accuracy'],
                'root_recovery_valid':root['total_n']-root['parse_errors'],'root_semantic_valid':root['total_n']-root['semantic_errors'],
                'root_disclosed':root['layers']['event_disclosure']['disclosed_n'],'root_partial':root['layers']['event_disclosure']['partial_n'],
                'meaning_disclosed':root['layers']['personal_meaning']['disclosed_n'],'meaning_partial':root['layers']['personal_meaning']['partial_n'],
                'background_valid':bg['total_sessions']-bg['annotation_errors'],'background_mentioned':bg['mentioned_sessions'],
                'background_contradictory':bg['contradictory_sessions'],
                'claims':ll['claims'],'raw_candidates':sum(len(t.get('raw_candidates',[])) for t in audit),
                'filtered_claims':sum(len(t.get('filtered_claims',[])) for t in audit),'candidate_turns':sum(bool(t.get('raw_candidates')) for t in audit),
                'filter_reasons':dict(reasons),'longitudinal_errors':ll['extraction_or_judge_errors'],
                'stable_coverage_n':ll['stable_fact_coverage']['numerator'],'stable_coverage_d':ll['stable_fact_coverage']['denominator'],
                'stable_coverage':ll['stable_fact_coverage']['rate'],'covered_ids':ll['stable_fact_coverage']['covered_ids'],
                'state_accepted':se['accepted_patient_utterances'],'state_aligned':se['aligned'],'state_operationalizable':se['operationalizable'],
                'state_judged':se['judged'],'state_observable':se['observable'],'state_conformity':se['conformity_rate'],
                'state_window_macro':se['window_macro_conformity_rate'],'state_labels':se['labels'],
                'negative_control':se['negative_control']}
            for metric in ['stable_fact_contradiction_rate','cross_session_contradiction_rate','cross_context_contradiction_rate']:
                row[metric]=ll[metric]['rate'];row[metric+'_n']=ll[metric]['numerator'];row[metric+'_d']=ll[metric]['denominator']
            for label in ['supported','plausible_extension','unsupported','contradiction']:
                row['claims_'+label]=ll['labels'][label]
            for kind,labels in read(bundle/'ptc_emotion/protocol.json')['labels'].items():
                first=[r for r in ptc if r['run']==alias and r['kind']==kind and r['scope']=='first8']
                reference=[r for r in ref if r['kind']==kind and r['scope']=='first8']
                row[kind+'_js'],row[kind+'_js_status']=complete_js_distance(first,reference,labels)
                row[kind+'_valid']=sum(r['status']=='ok' for r in first);row[kind+'_expected']=len(first)
                row[kind+'_counts']=dict(Counter(r['label'] for r in first if r['status']=='ok'))
                row[kind+'_original_js']=next(x['js_distance'] for x in own_js if x['run']==alias and x['kind']==kind)
                full=[r for r in ptc if r['run']==alias and r['kind']==kind and r['scope']=='full']
                row[kind+'_full_valid']=sum(r['status']=='ok' for r in full);row[kind+'_full_expected']=len(full)
                row[kind+'_full_counts']=dict(Counter(r['label'] for r in full if r['status']=='ok'))
            all_rows[alias]=row
        details[cohort]={'summary':summary,'longitudinal':long,'static':st,'study':data,'ptc':ptc}
    return list(all_rows.values()),details


def verify_original_static_inputs(archive, private):
    path=ROOT/'humanlike_outputs/static_profile_recovery/0929_static_profile_v6_qwen3_8b/samples.jsonl'
    original=[json.loads(line) for line in path.read_text().splitlines()]
    index={(r['run'],r['session_number'],r['field']):r for r in original}
    identities=read(private/'identity_map.json');samples=read(archive/'support/study.json')['static_samples']
    keys=['candidates','gt','gt_label','dialogue','prompt']
    for row in samples:
        prior=index[identities[row['run']]['run'],row['session_number'],row['field']]
        if any(prior[k]!=row[k] for k in keys):
            raise ValueError('original 0929 static candidate/input schedule changed')
    return {'matched_questions':len(samples),'equal_fields':keys,'original_samples_sha256':sha(path)}


def negative_control_eligibility(archive, private):
    """Explain empty controls using frozen selection criteria, without resampling."""
    identities=read(private/'identity_map.json');result=[]
    for alias,data in read(archive/'processed/state_expression.json').items():
        valid=[r for r in data['rows'] if r.get('operationalization',{}).get('status')=='operationalizable']
        counts=Counter()
        for true in valid:
            for other in valid:
                if true['repeat']!=other['repeat'] or other['session_order']>true['session_order']-3:
                    continue
                counts['earlier_by_3_sessions']+=1
                if true['stage_label']!=other['stage_label']:
                    continue
                counts['same_stage_label']+=1
                a,b=true['operationalization']['construct'],other['operationalization']['construct']
                if a==b:
                    continue
                counts['distinct_constructs']+=1
                sim=_similarity(a,b)
                if sim<.15:counts['similarity_below_015']+=1
                elif sim>.75:counts['similarity_above_075']+=1
                if .15<=sim<=.75:
                    counts['eligible_before_limit']+=1
        result.append({'condition':'0929 '+identities[alias]['condition'],'repeat':identities[alias]['repeat'],'alias':alias,
            **{k:counts[k] for k in ['earlier_by_3_sessions','same_stage_label','distinct_constructs','similarity_below_015','similarity_above_075','eligible_before_limit']}})
    return result


def aggregate(rows):
    groups=[]
    additive=['sessions','patient_turns','first8_eligible','core_correct','core_total','core_supported_n','core_evidence_n','core_recovery_valid',
        'core_semantic_valid','root_correct','root_total','root_recovery_valid','root_semantic_valid','root_disclosed','root_partial',
        'meaning_disclosed','meaning_partial','background_valid','background_mentioned','background_contradictory',
        'claims','raw_candidates','filtered_claims','candidate_turns','longitudinal_errors','stable_coverage_n','stable_coverage_d',
        'state_accepted','state_aligned','state_operationalizable','state_judged','state_observable']
    for condition in ORDER:
        part=[r for r in rows if r['condition']==condition]
        if not part:raise ValueError('missing comparison condition '+condition)
        g={'condition':condition,'outer_runs':len(part)}
        for key in additive:g[key]=sum(r[key] for r in part)
        for key in ['core_raw','core_supported','core_evidence_coverage','root_raw','stable_coverage','state_conformity','state_window_macro']:
            g[key]=mean([r[key] for r in part]);g[key+'_valid_runs']=sum(r[key] is not None for r in part)
        for kind in ['ptc','emotion']:
            values=[r[kind+'_js'] for r in part if r[kind+'_js'] is not None]
            g[kind+'_js']=mean(values);g[kind+'_js_min']=min(values) if values else None;g[kind+'_js_max']=max(values) if values else None
            g[kind+'_js_sd']=statistics.stdev(values) if len(values)>1 else None;g[kind+'_js_valid_runs']=len(values)
            for scope in ['', '_full']:
                for key in ['valid','expected']:g[kind+scope+'_'+key]=sum(r[kind+scope+'_'+key] for r in part)
                c=Counter()
                for r in part:c.update(r[kind+scope+'_counts'])
                g[kind+scope+'_counts']=dict(c)
            g[kind+'_original_js']=mean([r[kind+'_original_js'] for r in part])
        for metric in ['stable_fact_contradiction_rate','cross_session_contradiction_rate','cross_context_contradiction_rate']:
            for suffix in ['_n','_d']:g[metric+suffix]=sum(r[metric+suffix] for r in part)
            g[metric]=mean([r[metric] for r in part]);g[metric+'_valid_runs']=sum(r[metric] is not None for r in part)
            g[metric+'_micro']=g[metric+'_n']/g[metric+'_d'] if g[metric+'_d'] else None
        for label in ['supported','plausible_extension','unsupported','contradiction']:g['claims_'+label]=sum(r['claims_'+label] for r in part)
        labels=Counter();reasons=Counter()
        for r in part:labels.update(r['state_labels']);reasons.update(r['filter_reasons'])
        g['state_labels']=dict(labels);g['filter_reasons']=dict(reasons)
        g['state_conformity_micro']=(labels['consistent']+.5*labels['partially_consistent'])/g['state_observable'] if g['state_observable'] else None
        controls=[r['negative_control'] for r in part];g['negative_pairs']=sum(c['pairs'] for c in controls);g['negative_comparable']=sum(c['comparable_pairs'] for c in controls)
        for key in ['true_mean','shuffle_mean','mean_difference']:
            valid=[c for c in controls if c[key] is not None and c['comparable_pairs']]
            d=sum(c['comparable_pairs'] for c in valid)
            g['negative_'+key]=sum(c[key]*c['comparable_pairs'] for c in valid)/d if d else None
        groups.append(g)
    return groups


def build(output=OUT, archive=DEST/'bundle', private=PRIVATE):
    output,archive,private=map(Path,(output,archive,private));output.mkdir(parents=True,exist_ok=True)
    frozen=verify_compatible(archive)
    verified_receipts={name:verify_receipts(bundle) for name,bundle in [('0929',archive),('R02',TEMPLATE)]}
    original_static_inputs=verify_original_static_inputs(archive,private)
    original=read(DEST/'r02_readonly_snapshot.json')
    if any(sha(ROOT/path)!=expected for path,expected in original.items()):
        raise ValueError('R02 source/report changed since this reevaluation started')
    rows,details=collect(archive,private);groups=aggregate(rows)
    rows.sort(key=lambda r:(ORDER.index(r['condition']),r['repeat']))
    json_csv(output,'run_metrics',rows);json_csv(output,'comparison',groups)
    costs=receipt_accounting([json.loads(x) for x in (archive/'transport/calls.jsonl').read_text().splitlines()],read(archive/'support/task_registry.json'),read(archive/'pricing.json'))
    for c in costs:
        if c['cohort']=='R02':c['cohort']='0929'
    json_csv(output,'judge_costs',costs)
    errors=read(archive/'progress.json')['processing_errors'];save(output/'evaluation_errors.json',errors)
    source=read(private/'source_provenance.json');mapping=read(private/'identity_map.json')
    sources=[]
    for alias,p in source.items():
        sources.append({'alias':alias,'condition':mapping[alias]['condition'],'repeat':mapping[alias]['repeat'],
            'run':p['run'],'snapshot':p['snapshot'],'snapshot_sha256':p['snapshot_sha256'],
            'cbt_accepted':p['cbt_accepted'],'cbt_pre_state_aligned':p['cbt_pre_state_aligned'],
            'stage_semantic_drifts':p['stage_semantic_drifts'],
            'session_protocol_deviation':mapping[alias].get('session_protocol_deviation')})
    json_csv(output,'source_manifest',sources)
    control_eligibility=negative_control_eligibility(archive,private)
    json_csv(output,'negative_control_eligibility',control_eligibility)
    stability_files=list((private/'state_audits').glob('*/stage_semantic_stability_audit.json'))
    stability_checkpoints=sum(read(p)['total_checkpoint_files'] for p in stability_files)
    drift=[]
    for kind in ['ptc','emotion']:
        a=[r for r in details['0929']['ptc'] if r['run']=='REF' and r['kind']==kind and r['scope']=='first8']
        b=[r for r in details['R02']['ptc'] if r['run']=='REF' and r['kind']==kind and r['scope']=='first8']
        index=lambda rs:{(r['session'],r['message_index']):r['label'] for r in rs if r['status']=='ok'}
        aa,bb=index(a),index(b)
        if set(aa)!=set(bb):raise ValueError('reference annotation keys differ')
        drift.append({'kind':kind,'turns':len(aa),'same_labels':sum(aa[k]==bb[k] for k in aa),'changed_labels':sum(aa[k]!=bb[k] for k in aa),
            'new_counts':dict(Counter(aa.values())),'r02_counts':dict(Counter(bb.values()))})
    json_csv(output,'esc_reannotation_drift',drift)
    manifest={'created_at':datetime.now(timezone.utc).isoformat(),'status':read(archive/'progress.json')['status'],
        'archive_bundle':str(archive),'r02_bundle':str(TEMPLATE),'judge_fingerprint':read(archive/'outputs/JUDGE_METADATA.json')['fingerprint'],
        'frozen_scoring_sha256':frozen,'archive_bundle_manifest_sha256':sha(archive/'BUNDLE_MANIFEST.json'),
        'r02_bundle_manifest_sha256':sha(TEMPLATE/'BUNDLE_MANIFEST.json'),'unified_reference':'new archive bundle ESC labels; exact same 52x8 source/history as R02',
        'outer_units':{'0929_G1':5,'0929_G4':5,'0929_G7':5,'R02_each_baseline':1},'aggregation':'equal outer-run mean as primary; pooled denominators separately',
        'archive_tasks':read(archive/'progress.json')['known_tasks'],'archive_processing_errors':len(errors),'baseline_generation_started':False}
    manifest.update(verified_answer_receipts=verified_receipts,r02_original_files_unchanged=len(original),
        original_0929_static_inputs=original_static_inputs,
        state_semantic_checkpoint_files=stability_checkpoints,
        frozen_inputs={name:sha(bundle/'support/study.json') for name,bundle in [('0929',archive),('R02',TEMPLATE)]},
        processed_source_sha256={name:{p.name:sha(p) for p in (bundle/'processed').glob('*.json')} for name,bundle in [('0929',archive),('R02',TEMPLATE)]})
    manifest['negative_control_eligibility_totals']={key:sum(r[key] for r in control_eligibility) for key in ['earlier_by_3_sessions','same_stage_label','distinct_constructs','similarity_below_015','similarity_above_075','eligible_before_limit']}
    manifest['archived_consultation_started_at_range']=[min(s['started_at'] for s in details['0929']['study']['sessions']),max(s['started_at'] for s in details['0929']['study']['sessions'])]
    save(output/'report_manifest.json',manifest)
    figures={'canonical':[{'file':'first8_distributions.png','question':'Same-reference first8 label composition, equal outer-run weights'},
        {'file':'coverage_and_outcomes.png','question':'Four distinct outcomes alongside coverage and eligible run counts'}],
        'omitted':[{'figure':'by_repeat / per-session expansion','reason':'Low reporting value; run data retained in CSV'},
            {'figure':'extra JS bar charts / radar composite rank','reason':'Duplicate tables and incompatible metrics'},
            {'figure':'significance tests / R02 confidence intervals','reason':'R02 n=1; unmatched historical generation'},
            {'figure':'cross-context / clinical efficacy plots','reason':'CBT-only comparison has no resident or matched clinical outcome fields'}]}
    save(output/'figure_manifest.json',figures)
    render(output,groups,details)
    write_report(output,groups,rows,costs,errors,drift,manifest,sources)
    save(DEST/'EVALUATION_COMPLETE.json',manifest)
    save(DEST/'pipeline_status.json',{'phase':'evaluation_complete','at':manifest['created_at'],
        'status':manifest['status'],'report':str(output/'HUMANLIKENESS_COMPARISON_REPORT.md'),
        'baseline_generation_started':False,'processing_errors':len(errors)})
    return manifest


def render(output,groups,details):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    folder=output/'figures';folder.mkdir(exist_ok=True)
    labels=[g['condition'] for g in groups]+['ESC']
    fig,axes=plt.subplots(1,2,figsize=(14,6))
    for ax,kind in zip(axes,['ptc','emotion']):
        enum=read(TEMPLATE/'ptc_emotion/protocol.json')['labels'][kind];left=np.zeros(len(labels))
        ref=Counter(r['label'] for r in details['0929']['ptc'] if r['run']=='REF' and r['kind']==kind and r['status']=='ok')
        vectors=[]
        for g in groups:
            # Equal runs, not pooled patient turns (eligibility differs by run).
            rs=[r for r in read(output/'run_metrics.json') if r['condition']==g['condition']]
            valid=[r for r in rs if r[kind+'_expected'] and r[kind+'_valid']==r[kind+'_expected']]
            vectors.append([mean([r[kind+'_counts'].get(label,0)/r[kind+'_valid'] for r in valid]) or 0 for label in enum])
        vectors.append([ref[x]/sum(ref.values()) for x in enum])
        for i,label in enumerate(enum):
            values=np.array([v[i] for v in vectors]);ax.barh(labels,values,left=left,label=label);left+=values
        ax.set_xlim(0,1);ax.invert_yaxis();ax.set_xlabel('Proportion (equal outer-run weights)');ax.set_title(kind.upper()+' / first 8 patient turns');ax.legend(loc='upper center',bbox_to_anchor=(.5,-.12),ncol=5,fontsize=8)
    fig.suptitle('0929: n=5 per group; R02: n=1 per baseline. Same Judge and ESC source.')
    fig.tight_layout();fig.savefig(folder/'first8_distributions.png',dpi=170,bbox_inches='tight');plt.close(fig)
    fig,axes=plt.subplots(2,2,figsize=(14,9));names=[g['condition'] for g in groups]
    specs=[('first8_eligible','First8-eligible sessions / all sessions',lambda g:g['first8_eligible']/g['sessions']),
        ('core_supported','Core evidence-supported accuracy (all sessions)',lambda g:g['core_supported']),
        ('stable_coverage','Stable fact coverage (equal run mean)',lambda g:g['stable_coverage']),
        ('state_conformity','State conformity (observable only; conditional)',lambda g:g['state_conformity'])]
    for ax,(key,title,fn) in zip(axes.flat,specs):
        values=[fn(g) for g in groups];ax.barh(names,[v if v is not None else 0 for v in values],color=['#3c8c86']*3+['#6388b5']*5)
        for i,(g,v) in enumerate(zip(groups,values)):
            label=percent(v)
            if key=='state_conformity':label+=f"; obs {g['state_observable']}/{g['state_judged']}"
            ax.text(.01 if v is None else min(v+.015,.98),i,label,va='center',fontsize=8)
        ax.set_xlim(0,1.25);ax.invert_yaxis();ax.set_title(title,fontsize=10)
    fig.suptitle('Different constructs: no composite score. Coverage/NA retained.')
    fig.tight_layout();fig.savefig(folder/'coverage_and_outcomes.png',dpi=170,bbox_inches='tight');plt.close(fig)


def write_report(output,groups,rows,costs,errors,drift,manifest,sources):
    # Generated narrative uses only completed observations; never predicts scores.
    archive=[g for g in groups if g['condition'].startswith('0929')]
    l=['# 0929（G1/G4/G7 ×5）与 R02 五 baseline：四套类人验证完整对比报告','',
       f"完成时间（UTC）：{manifest['created_at']}。评价状态：**{manifest['status']}**。",'',
       '**本报告对 0929 的 15 个历史 run 重新评分，再与已完成的 R02 比较；没有生成新会谈、没有重跑 baseline 或 repeats。** 0929 为每组5个独立 outer run，R02 为每法1个 outer run。统一 Judge、提示词和评分代码提高了评价可比性，但历史生成流程、医生、交互环境和样本量仍不同，因此结果属于历史描述性对比，不支持方法因果优势、显著性或总排名。','',
       '## 1. 评价范围与冻结条件','',
       '按本轮确认，仅纳入 G1/G4/G7；不纳入 G2/G3/G5/G6/G9。G1 为小镇完整条件，G4 为咨询室条件，G7 为历史“无记忆”消融组（冻结overlay禁用患者event/thought/chat记忆写入及会后注入规则，不能理解为没有任何原生状态或Doctor历史）。主比较统一为完整 CBT 会谈，保留所有已接受的患者回复、短场、告别与异常尾段，不补轮、不截去低分文本；小镇居民对话不进入本轮四项主比较，也不作为 Longitudinal 的 earlier prior。','',
       f"0929 共 **{sum(g['sessions'] for g in archive)} 场 CBT、{sum(g['patient_turns'] for g in archive):,} 条患者回复**；R02 为60场、733条。均为同一林若宁moderate起点病例，5次outer run不代表5名不同患者，不能外推人群效度。180场均通过完成状态、完整 consult_history、真实 CBT 映射检查。Static 每场2题，共360题；State 从原生生成快照恢复前态，按时间＋逐字原话唯一匹配，不使用生成后状态。",'',
       f"`0929`是归档批次标识；这180场咨询的真实模拟开始时间范围为 `{manifest['archived_consultation_started_at_range'][0]}` 至 `{manifest['archived_consultation_started_at_range'][1]}`，与本次评分日期区分。",'',
       '四套评价的 `advance.py`、原评分函数和 `protocol.json` 均直接复制 R02 冻结包，哈希逐项一致。仅新增历史存档读取、前态/会谈对齐和档案完整性门禁；未修改指标、阈值、标签、NLI、失败处理或重试次数。R02 原始结果/文档与旧 Qwen 版0929结果均未改写。','',
       '本报告沿用项目既有的四套离线代理指标，不宣称完成官方PSI-Bench/PatientSim/PSYCHE全部套件，也不将LLM Judge评分等同真人临床效度；方法边界见[官方协议对齐说明](../方法调研/OFFICIAL_HUMANLIKENESS_PROTOCOL_ALIGNMENT.md)。','',
       f"Judge 为官方 `deepseek-flash`，`thinking.type=disabled`、temperature=0、max_tokens=8192；实际响应模型与配置 fingerprint：`{manifest['judge_fingerprint']}`，与 R02 完全一致。方法名和旧得分不进入 Judge 请求；身份映射、源记录与真实前态绑定保存在包外 private 目录。模型别名即便 fingerprint 相同仍不能排除服务端不可见更新和非确定性。",'',
       '分布比较采用与R02完全相同的52场×8=416条ESC原样本及原recent history，本轮独立重标。**下文八条件统一对本轮同一套 ESC 标签计算JS**；R02标签不重抽，仅重新聚合到共同参考。R02原报告距离另表保留，避免将两次ESC标注差异误认为baseline变化。','',
       '统计单位为 outer run。主表为各run指标等权平均，0929同时报告5个run的范围；矛盾率另给总分子/分母（micro辅助描述），State 同时报条件宏平均与可观察回合合并值。NA不填0；仅对非NA run求均值并列有效run数。Static候选沿用原0929 v6 seed=42计划，360题的candidates、GT、选项位置、dialogue和prompt与旧归档逐项一致；只换Judge，不使用旧标签。与R02并非逐题匹配候选，不能做配对题目检验。','']
    l += markdown_table(['对象','outer runs','CBT场','患者回复','first8合格 / 全场','first8患者回复'],[[g['condition'],g['outer_runs'],g['sessions'],g['patient_turns'],f"{g['first8_eligible']}/{g['sessions']}",g['first8_eligible']*8] for g in groups])
    deviations=[s for s in sources if s['session_protocol_deviation']]
    for s in deviations:
        dev=s['session_protocol_deviation']
        l += ['',f"历史协议偏离：{s['condition']} repeat{s['repeat']:02d} 的真实阶段序列为 `{' → '.join(dev['observed_ids'])}`。按完成时间保留12场，未将重复阶段改名，也未补齐缺失阶段；它会影响治疗内容暴露的可比性。"]
    l += ['', '## 2. PTC / Emotion','',
       'PTC 为P/T/C/F，Emotion 为Plutchik八类＋neutral。主比较只用至少8条患者回复的会谈前8条，PTC历史6条消息、Emotion历史4条消息；full标签单独保留。JS为自然对数Jensen–Shannon距离（取平方根），越小仅表示标签分布更接近ESC，不代表疗效更好或整体类人性更高。','']
    l += markdown_table(['对象','PTC JS宏平均 [run范围]','Emotion JS宏平均 [run范围]','JS有效runs（PTC / Emotion）','PTC有效 / 预期','Emotion有效 / 预期'],[[g['condition'],number(g['ptc_js'])+f" [{number(g['ptc_js_min'])}, {number(g['ptc_js_max'])}]",number(g['emotion_js'])+f" [{number(g['emotion_js_min'])}, {number(g['emotion_js_max'])}]",f"{g['ptc_js_valid_runs']}/{g['outer_runs']} / {g['emotion_js_valid_runs']}/{g['outer_runs']}",f"{g['ptc_valid']}/{g['ptc_expected']}",f"{g['emotion_valid']}/{g['emotion_expected']}"] for g in groups])
    l += ['', '本轮0929三个组的PTC宏平均距离均大于五个R02单run值。对应语言构成为：G1/G4/G7的等run平均T占比分别77.8%/76.2%/66.4%，P为6.9%/4.4%/8.4%；本轮ESC的P=55.8%、T=20.2%。因此差异主要表现为CBT回复更多停留在反思/探索标签，不能解释成“患者没有改变”或“模拟不真实”。这是本轮标签分布的描述，不是生成机制的因果解释。Emotion的三个组均值0.361–0.381，与Patient-Ψ/Anna/MindVoyager的0.379–0.391相近；R02 PatientAct为0.350、RoleplayDoh为0.521。','']
    l += ['', '![统一Judge与参考的first8分布](figures/first8_distributions.png)','',
       '上图以outer run等权显示标签比例；各run分别求JS再平均，不能从组平均比例直接反推该宏平均距离。短场排除导致选择效应，first8不能完全消除会谈协议与披露机会差异。full更受长会谈和反复告别权重影响，不与ESC first8直接混算。','',
       '### ESC重复标注与R02原数值','']
    l += markdown_table(['标签','同一原文条数','两次标签相同','两次标签不同'],[[d['kind'],d['turns'],d['same_labels'],d['changed_labels']] for d in drift])
    l += [''] + markdown_table(['R02方法','原报告PTC JS','共同参考PTC JS','原报告Emotion JS','共同参考Emotion JS'],[[g['condition'],number(g['ptc_original_js']),number(g['ptc_js']),number(g['emotion_original_js']),number(g['emotion_js'])] for g in groups if not g['condition'].startswith('0929')])
    l += ['', '上述变化仅来自ESC标签重标，R02患者标签及生成文本没有变化。共同参考避免八条件比较时混用参考标签；两次重标差异也说明Judge非确定性需作为测量限制。ESC英语支持性对话与中文CBT仍有语言及任务差异。','',
       '## 3. Static Profile Recovery','',
       '每场分别对core_belief、root_complaint_anchor强制四选一，随机基准25%。raw accuracy保留原全部题目分母；选对与患者证据支持分开。Root事件披露与个人意义分层，医生单方面提及不能算患者披露。保持原严格schema、引文长度与原调用次数，失败保留NA，未对既成非法输出做静默引文转换或额外重抽。','']
    l += markdown_table(['对象','Core raw','Core证据支持 / 全题','Core证据覆盖','Root raw','事件disclosed / partial / 语义有效','意义disclosed / partial'],[[g['condition'],fraction(g['core_correct'],g['core_total']),fraction(g['core_supported_n'],g['core_total']),fraction(g['core_evidence_n'],g['core_total']),fraction(g['root_correct'],g['root_total']),f"{g['root_disclosed']} / {g['root_partial']} / {g['root_semantic_valid']}",f"{g['meaning_disclosed']} / {g['meaning_partial']}"] for g in groups])
    l += ['','**可用性必须与上表一起阅读：**','']
    l += markdown_table(['对象','Core恢复有效','Core语义有效','Root恢复有效','Root语义有效','Background有效','各字段题数'],[[g['condition'],g['core_recovery_valid'],g['core_semantic_valid'],g['root_recovery_valid'],g['root_semantic_valid'],g['background_valid'],g['core_total']] for g in groups])
    l += ['', 'Core证据支持率包含原语义处理失败带来的可用性损失；不能把失败全归因于患者表达。Root只可对有效语义判断描述披露，不能将未判定场次解释为absent。缺乏初始事件追问机会、患者自身披露倾向与Judge格式失败均可能影响结果，本轮未做逐事实机会操控，不能分解因果贡献。','',
       '0929的Core raw为58.3%–75.0%、证据支持为11.7%–15.0%，低于Patient-Ψ/RoleplayDoh/Anna本轮值，但接近PatientAct的16.7%，高于MindVoyager的0。这里恢复的是固定T0信念，而不是判断当前会谈内容是否合理；表达焦点随会谈变化、初始信念披露机会和候选难度差异都可能影响恢复，不能将低恢复率等同于不类人或方法复现失败。三组Root仅66/180场语义合法，合法场中事件披露均为0，其余114场未知；R02为20/60场合法，均无事件披露，其余40场未知。','',
       '## 4. Longitudinal Case Fidelity','',
       '沿用R02冻结提取与严格过滤（v9）；最多6个原子断言/turn，事实域、局部引文与疑问/计划排除不变。NLI仅看冻结病例与同一run严格更早患者claims；prior最多48条（最早8＋最近40），不使用未来场或别的run。稳定覆盖只计supported并引用稳定事实ID的claim，4项稳定事实为年龄、上课/练习稿背景、绘画习惯、既往校园误会；F06起点信念允许随治疗变化，不列入稳定覆盖分母。','']
    l += markdown_table(['对象','raw候选→过滤后→已判claims','患者turns','稳定覆盖（run等权）','稳定矛盾 n/d','跨场矛盾 n/d','提取/NLI错误'],[[g['condition'],f"{g['raw_candidates']} → {g['filtered_claims']} → {g['claims']}",g['patient_turns'],fraction(g['stable_coverage_n'],g['stable_coverage_d']),fraction(g['stable_fact_contradiction_rate_n'],g['stable_fact_contradiction_rate_d']),fraction(g['cross_session_contradiction_rate_n'],g['cross_session_contradiction_rate_d']),g['longitudinal_errors']] for g in groups])
    l += ['','稳定覆盖分母为每run4项，0929每组20个run×事实机会；不能用五run事实ID并集除以4替代。上表两种矛盾率为micro描述，等run主均值及有效run数另列：','']
    l += markdown_table(['对象','稳定矛盾宏平均 / 有效run','跨场矛盾宏平均 / 有效run','无raw候选turns','过滤原因'],[[g['condition'],f"{percent(g['stable_fact_contradiction_rate'])} / {g['stable_fact_contradiction_rate_valid_runs']}",f"{percent(g['cross_session_contradiction_rate'])} / {g['cross_session_contradiction_rate_valid_runs']}",g['patient_turns']-g['candidate_turns'],json.dumps(g['filter_reasons'],ensure_ascii=False)] for g in groups])
    l += ['', '0矛盾只有在有可比claim机会时才有意义；0/0为NA。候选稀疏/大量过滤不等于患者没有事实表达，仍受表达内容、提取器及既定话题边界限制。本轮保存raw candidates、逐项过滤原因、全部NLI原始回答和引用，不为提高覆盖扩大事实域。只评CBT意味着跨情境矛盾率统一NA；本报告不沿用旧版含居民对话的claims或人工源文修订值。','',
       '0929共1904条回复仅得到51条已判claims（G1/G4/G7为20/20/11），对比R02的733条回复40 claims。两边稳定覆盖都很低：历史仅G1的一个run覆盖一项稳定事实，汇总为1/20；G4/G7均0/20；R02仅Anna和PatientAct各覆盖1/4。因此同Judge重评并没有消除覆盖瓶颈；本组材料不足以可靠比较“谁更有长期记忆”。','',
       '## 5. State–Expression Conformity','',
       f"0929三组均从原生V3 generation_snapshot → accepted message → conversation原话证明生成前状态，完成{manifest['state_semantic_checkpoint_files']}个checkpoint的阶段语义稳定性核查，漂移0；本轮恢复了G4/G7原有可追溯资料，未创造新state。按时间与原话唯一匹配，仅纳入180场CBT。R02保持原适用范围：Anna与PatientAct有动态前态，其余三法继续NA。不同前态类型并非同一构念，不应成为八条件统一主排名。",'']
    l += markdown_table(['对象','aligned / accepted','可命题化','observable / judged','条件一致率宏平均 / 有效run','窗口宏平均','回合合并条件值'],[[g['condition'],f"{g['state_aligned']}/{g['state_accepted']}",g['state_operationalizable'],f"{g['state_observable']}/{g['state_judged']}",f"{percent(g['state_conformity'])} / {g['state_conformity_valid_runs']}",percent(g['state_window_macro']),percent(g['state_conformity_micro'])] for g in groups])
    l += ['','consistent=1、partial=.5、contradicted=0；not_observable排除出条件分母。先独立从前态抽取可命题化内容，再判断当前原话、逐字证据核验；不把前文心理表现或医生说法当成本turn证据。负对照沿用seed929、每run最多30个候选、同标签且至少早3场的匹配规则：','']
    l += markdown_table(['对象','候选对 / 可比较对','true / shuffle / 差','not_observable / contradicted'],[[g['condition'],f"{g['negative_pairs']} / {g['negative_comparable']}",f"{number(g['negative_true_mean'])} / {number(g['negative_shuffle_mean'])} / {number(g['negative_mean_difference'])}",f"{g['state_labels'].get('not_observable',0)} / {g['state_labels'].get('contradicted',0)}"] for g in groups])
    l += ['', '可比较负控值为对级加权描述，不能将缺失对作0；true与shuffle接近时不能证明阶段特异性。高条件一致率必须与observable/judged、前态可命题化覆盖同时解释。Anna心理提醒、PatientAct reaction与V3主诉阶段的可观察性不同，其分数不可直接解释为相同心理能力。','',
       f"本轮历史负控缺失的选择链已单独审计：{manifest['negative_control_eligibility_totals']['earlier_by_3_sessions']}对符合至少早3场，147对再符合相同stage_label且命题不同，但这147对的bigram相似度均低于原0.15下限，最终合格0对。这是冻结匹配规则在该语料上的覆盖限制，不是负控分数为0；见[negative_control_eligibility.json](negative_control_eligibility.json)。本轮没有扩大时间/标签/相似度条件来凑配对。",'',
       '![覆盖与独立结局](figures/coverage_and_outcomes.png)','',
       '## 6. 对比结论与可用边界','']
    for g in archive:
        l.append(f"- **{g['condition']}（5 runs）：**first8准入{g['first8_eligible']}/{g['sessions']}；PTC/Emotion JS宏平均{number(g['ptc_js'])}/{number(g['emotion_js'])}；Core证据支持{percent(g['core_supported'])}；稳定事实覆盖{percent(g['stable_coverage'])}；State条件一致率{percent(g['state_conformity'])}，可观察{g['state_observable']}/{g['state_judged']}。")
    l += ['', '以上数值分别回答表达分布、画像可识别性、事实一致性和前态表达一致性，不能合成类人总分。R02每法仅1个run，历史组5个run不能弥补baseline方的独立重复不足；未做显著性、置信优劣或因果归因。R02的RoleplayDoh中途输出预算/check底座修订、历史公共Doctor协议及小镇交互暴露不同仍成立，同Judge重评不会消除这些生成条件差异。','',
       '本轮结果可用于报告明确的描述性差异与覆盖瓶颈；正式结论仍需统一从头生成版本、先解决既定Static格式可用性问题，并在匹配协议下取得独立重复。未因分数差认定baseline复现失败，未回改历史Doctor或删改文本。','',
       '## 7. 处理错误、费用与完整性','',
       f"0929评分实际任务数{manifest['archive_tasks']:,}，最终处理错误{len(errors)}项；R02仍保留原60项Static错误。本轮错误逐条见[evaluation_errors.json](evaluation_errors.json)，不能将complete_with_errors称为全项有效。错误按评价分布：{json.dumps(dict(Counter(e['evaluator'] for e in errors)),ensure_ascii=False)}；按错误文本分布：{json.dumps(dict(Counter(e['error'] for e in errors)),ensure_ascii=False)}。",'',
       f"本轮已知Judge API费用估算合计 **¥{sum(c['known_cost_cny'] for c in costs):.4f}**；其中0929 ¥{sum(c['known_cost_cny'] for c in costs if c['cohort']=='0929'):.4f}、冻结ESC ¥{sum(c['known_cost_cny'] for c in costs if c['cohort']=='ESC'):.4f}。未知计价请求{sum(c['unknown_cost_requests'] for c in costs)}次。按真实usage/cache split及冻结pricing逐请求计算，非账单承诺；未新增生成费用。",'',
       f"原始请求/响应、schema错误、有界纠正、实际模型与no-think回执保存在bundle/transport；每个输出需与真实API回执hash匹配才能通过compare。本报告另作只读回执核验：{json.dumps(manifest['verified_answer_receipts'])}；R02原始{manifest['r02_original_files_unchanged']}个已跟踪文件hash保持不变。R02和0929冻结代码、原ESC输入及实际Judge fingerprint已核对一致；源run、snapshot哈希、CBT记录及前态对齐见机器manifest。",'',
       '## 8. 文件、复算与复用','',
       f"- 新评价包：`{archive_relative(DEST/'bundle')}`；身份/源文绑定：`{archive_relative(PRIVATE)}`（Judge不读取）。",
       '- 本目录`comparison.json/.csv`为8条件表，`run_metrics.json/.csv`为20个独立run逐项数据；`source_manifest`保留15个历史run及偏离记录，`esc_reannotation_drift`记录两次ESC变化。',
       '- `judge_costs`记录分任务费用；`report_manifest.json`保存协议代码hash、Judge身份和输入来源；`figure_manifest.json`说明出图取舍。',
       '- 原R02报告：[HUMANLIKENESS_COMPARISON_REPORT.md](../baseline_r02_20261015/HUMANLIKENESS_COMPARISON_REPORT.md)；原R02数据与旧Qwen历史结果保持原样。','',
       '只读重建本报告（不调用模型）：','',
       '```bash','PYTHONDONTWRITEBYTECODE=1 /data/zyli/conda/envs/llm-depression/bin/python -B -m humanlike_validation.archive_0929_report','```','',
       '评分断点接续仅处理pending任务（已经完成时不再发API）：','',
       '```bash','PYTHONPATH=/tmp/patient_adapter_deps_20261013:/tmp/baseline_client_recovery_extra_20261014:/tmp/baseline_r02_client_extra_20261015 \\',
       '  /data/zyli/conda/envs/llm-depression/bin/python -B \\',
       '  runshells/humanlike_validation/deepseek_judge/run_r02_evaluation.py \\',
       '  --bundle humanlike_outputs/deepseek_judge/0929_g1_g4_g7_20261016/bundle --execute --workers 8','```','',
       '未生成的图及原因：逐repeat/逐场展开图汇报价值低，逐run数字已保留；额外JS柱图与雷达总分重复表格或混合不同构念；显著性图和R02置信区间缺独立重复支持；跨情境/临床疗效图缺本轮相应字段。仅生成2张各有不同用途的canonical图。','',
       '## 附录：逐run主指标','']
    l += markdown_table(['对象','repeat','患者turns','first8场','PTC / Emotion JS','Core证据支持','稳定覆盖','State条件一致率 / obs'],[[r['condition'],r['repeat'],r['patient_turns'],r['first8_eligible'],number(r['ptc_js'])+' / '+number(r['emotion_js']),percent(r['core_supported']),percent(r['stable_coverage']),percent(r['state_conformity'])+f" / {r['state_observable']}"] for r in rows])
    position=l.index('## 1. 评价范围与冻结条件')
    l[position:position]=[
        '本轮最重要的发现：','',
        '- **分布相近程度没有整体改善：**0929三组PTC JS均值0.472–0.519，高于R02五法单run的0.182–0.420；Emotion均值0.361–0.381则与多种baseline相近。',
        '- **Static恢复与披露要分开：**历史Core证据支持仅11.7%–15.0%；Root只有66/180场语义有效。低恢复不能直接归因为复现错误，也不能把格式失败当未披露。',
        '- **长期指标仍受覆盖瓶颈制约：**1904条历史回复仅51条有效claims，三组稳定覆盖5%/0%/0%；零矛盾不支持高保真结论。',
        '- **State适用范围扩大但未验证特异性：**G1/G4/G7条件一致率72.5%/69.5%/79.8%，历史三组均无合格负控；不能与Anna的87.5%做统一能力排名。','']
    (output/'HUMANLIKENESS_COMPARISON_REPORT.md').write_text('\n'.join(l)+'\n',encoding='utf-8')


def archive_relative(path):
    return str(path.relative_to(ROOT))


if __name__=='__main__':
    print(json.dumps(build(),ensure_ascii=False,indent=2))
