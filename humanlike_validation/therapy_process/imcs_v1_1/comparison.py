"""Descriptive within-transcript version comparison; no recoding or hypothesis tests."""
from collections import Counter
from pathlib import Path
from statistics import mean,stdev
import json
from humanlike_validation.deepseek_judge import read,save,sha
from humanlike_validation.annomi_kokoro.study import write_csv
from .study import DEFAULT,OLD,GROUPS,NAMES,verify
from .metrics import coverage,segmenter


def desc(values):
    v=[x for x in values if x is not None]
    return {'n':len(v),'mean':mean(v) if v else None,'sd':stdev(v) if len(v)>1 else None,
            'range':[min(v),max(v)] if v else None}


def build(output=DEFAULT):
    output=Path(output);verify(output);root=output/'full_report/analysis';old=OLD/'full_report/analysis'
    if read(output/'sessions.json')!=read(OLD/'sessions.json'):raise ValueError('cross-version source mismatch')
    old_runs={r['run_alias']:r for r in read(old/'extended_runs.json')};new_runs=read(root/'extended_runs.json')
    methods=read(root/'full_method_summary.json');old_methods={m['group']:m for m in read(old/'full_method_summary.json')}
    sessions={s['session_id']:s for s in read(output/'sessions.json')};events=read(root/'events.json')
    records=read(root/'session_metrics.json');tok=segmenter();rows=[]
    for r in new_runs:
        old_r=old_runs[r['run_alias']]
        if (r['group'],r['repeat'])!=(old_r['group'],old_r['repeat']):raise ValueError('identity mismatch')
        row={'group':r['group'],'run_alias':r['run_alias'],'repeat':r['repeat']}
        for k in ('complete__overall','complete__Action','complete__Reflection I','complete__Reflection II',
                  'complete__Reconceptualization','complete__Performing Change','common_stage__overall',
                  'ordinal_slope__overall','dose_adjusted_slope__overall','late_minus_early','phase_early','phase_middle','phase_late'):
            row[k+'__old']=old_r[k];row[k+'__new']=r[k];row[k+'__delta']=r[k]-old_r[k]
        rows.append(row)
    write_csv(root/'version_paired_runs.csv',rows);save(root/'version_paired_runs.json',rows)
    summary=[]
    for m in methods:
        g=m['group'];rr=[r for r in rows if r['group']==g];es=[e for e in events if e['group']==g]
        sr=[r for r in records if r['group']==g];old_m=old_methods[g]
        # Same denominator, patient-only numerator isolates doctor inclusion better than patient denominator.
        patient_means=[];doctor_means=[];processed_means=[];patient_trends=[]
        for alias in {r['run_alias'] for r in sr}:
            seq=[r for r in sr if r['run_alias']==alias]
            patient_means.append(mean(r['patient_only']['salience']['overall'] for r in seq))
            doctor_means.append(mean(100*r['primary']['doctor_word_counts']['overall']/r['primary']['total_words'] for r in seq))
            processed_means.append(mean(r['patient_processed']['salience']['overall'] for r in seq))
            patient_trends.append(mean(r['patient_only']['salience']['overall'] for r in seq if r['ordinal']>=9)-
                                  mean(r['patient_only']['salience']['overall'] for r in seq if r['ordinal']<=4))
        summary.append({'group':g,'v1_0':old_m['overall'],'v1_1':m['overall'],
            'paired_version_deltas':{k[:-7]:desc([r[k] for r in rr]) for k in rr[0] if k.endswith('__delta')},
            'patient_numerator_same_full_denominator':desc(patient_means),'doctor_numerator_same_full_denominator':desc(doctor_means),
            'patient_only_late_minus_early':desc(patient_trends),
            'decomposition_mean_delta':{'patient_content_and_boundary_change':mean(patient_means)-old_m['overall']['mean'],
                                        'newly_counted_doctor_content':mean(doctor_means)},
            'without_brief_acceptance':desc(processed_means),
            'raw_action_future':sum(e['main_type']=='Action' and e['temporal']=='future' for e in es),
            'eligible_action_future':sum(e['formal_eligible'] and e['main_type']=='Action' and e['temporal']=='future' for e in es),
            'raw_action_nonactual':sum(e['main_type']=='Action' and e['behavior_status'] not in ('actually_done','actually_enacted_in_session') for e in es),
            'reflection_I_future':sum(e['formal_eligible'] and e['main_type']=='Reflection' and e['subtype']=='I' and e['temporal']=='future' for e in es),
            'reflection_II_future':sum(e['formal_eligible'] and e['main_type']=='Reflection' and e['subtype']=='II' and e['temporal']=='future' for e in es),
            'segments_by_role':dict(Counter(s.get('role','unknown') for e in es for s in e['located_segments'])),
            'doctor_events':sum(any(s.get('role')=='doctor' for s in e['located_segments']) for e in es),
            'effective_source_counts':m['emergence_events']})
    save(root/'version_comparison.json',summary)
    effective={eid for r in records for eid in r['primary']['effective_event_ids']}
    mapping=read(output/'private/source_map.json');opening={}
    for g in GROUPS:
        ss=[s for sid,s in sessions.items() if mapping[sid]['group']==g]
        spontaneous=[e for e in events if e['group']==g and e['event_id'] in effective and e['emergence']=='patient_spontaneous']
        opening[g]={'first_role':dict(Counter(s['messages'][0]['role'] for s in ss)),
            'spontaneous_events':len(spontaneous),
            'spontaneous_start_at_first_message':sum(e['located_segments'][0]['message_id']==sessions[e['session_id']]['messages'][0]['message_id'] for e in spontaneous)}
    save(root/'opening_format_audit.json',{'methods':opening,
        'interpretation':'source diagnostic: different opening protocol, not corrected clinical autonomy score'})
    # Preserve source witnesses and generation configuration checks outside all Judge inputs.
    case=read(output/'private/case_repeat_audit.json')
    extra_hashes={p:sha(p)==h for p,h in case['source_hashes'].items()}
    if not all(extra_hashes.values()):raise ValueError('supplementary common-case witness changed')
    save(root/'source_reverification.json',{'all_360_transcripts_identical_to_v1_0':True,
        'base_source_hashes':len(read(output/'private/source_hashes.json')),
        'extra_case_hashes':len(extra_hashes),'all_extra_case_hashes_match':all(extra_hashes.values()),
        'independent_runs':30,'sessions':360,'strict_cross_method_pairing':False})
    narrative_audit=[]
    for p in sorted((output/'narratives').glob('*.json')):
        a=read(p)['annotation'];narrative_audit.append({'run_alias':p.stem,'patterns':a['patterns'],
            'explicit_evidence_ordinals':sorted({int(ev['session_id'].split('_S')[1]) for pat in a['patterns'] for ev in pat['evidence']}),
            'note':'text preserved for source review; keywords alone do not determine extra-threshold violations'})
    save(root/'narrative_definition_audit.json',narrative_audit)
    plot(root,summary,old_methods,methods)
    return summary


def plot(root,summary,old_methods,methods):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    fig,axes=plt.subplots(1,3,figsize=(15,4.5));ys=np.arange(6)
    for i,m in enumerate(summary):
        g=m['group'];old=m['v1_0']['mean'];new=m['v1_1']['mean'];patient=m['patient_numerator_same_full_denominator']['mean']
        axes[0].plot([old,new],[i,i],color='gray');axes[0].scatter(old,i,color='C0');axes[0].scatter(new,i,color='C1')
        axes[1].barh(i,patient,color='C2');axes[1].barh(i,new-patient,left=patient,color='C3')
        new_m=next(x for x in methods if x['group']==g)
        axes[2].plot([old_methods[g]['late_minus_early']['mean'],new_m['late_minus_early']['mean']],[i,i],color='gray')
        axes[2].scatter(old_methods[g]['late_minus_early']['mean'],i,color='C0');axes[2].scatter(new_m['late_minus_early']['mean'],i,color='C1')
    for ax in axes:
        ax.set_yticks(ys,[NAMES[m['group']] for m in summary],fontsize=8);ax.invert_yaxis()
    axes[0].set(title='Overall: v1.0 (blue) / v1.1 (orange)',xlabel='Run-equal salience (%)')
    axes[1].set(title='v1.1: patient (green) / doctor (red)',xlabel='Same full-session denominator (%)')
    axes[2].set(title='Late minus early: two versions',xlabel='Percentage points')
    axes[2].axvline(0,color='black',lw=.7)
    fig.suptitle('Same transcripts, revised coding; independent methods, five outer runs each',fontsize=11)
    fig.tight_layout();fig.savefig(root/'figures/version_comparison.png',dpi=180);plt.close(fig)
    manifest=read(root/'figure_manifest.json');manifest['generated']=sorted(p.name for p in (root/'figures').glob('*.png'))
    save(root/'figure_manifest.json',manifest)


if __name__=='__main__':print(json.dumps(build(),ensure_ascii=False,indent=2))
