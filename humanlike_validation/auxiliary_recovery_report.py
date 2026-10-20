"""Materialize and audit an explicit recovery overlay without rewriting the base."""
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from statistics import median
import argparse
import json
import shutil

from humanlike_validation.auxiliary_v3.study import ROOT,DEFAULT,read,save,sha,verify,iter_tasks,digest
from humanlike_validation.auxiliary_v3 import protocol
from humanlike_validation.auxiliary_v3.runner import identity,request,cost
from humanlike_validation.auxiliary_v3_recovery import RECOVERY,RESULTS,ORIGINAL_REPORT,canonicalize


def current_time():return datetime.now(timezone.utc).isoformat()


def materialize(recovery=RECOVERY):
    recovery=Path(recovery);verify(DEFAULT);verify(recovery)
    if not (recovery/'JUDGING_COMPLETE.json').exists():raise ValueError('recovery judging is not complete')
    plan=read(recovery/'RECOVERY_PLAN.json');facts=read(DEFAULT/'facts.json')['facts'];config=read(DEFAULT/'config.json')
    offline=read(recovery/'offline_recovered.json');original_hashes=read(recovery/'original_answer_hashes.json')
    for tid,expected in original_hashes.items():
        if sha(DEFAULT/'answers'/f'{tid}.json')!=expected:raise ValueError('base answer changed')
    out=recovery/'merged_view'
    if (out/'manifest.json').exists():
        verify(out);return out
    out.mkdir(parents=True,exist_ok=True)
    base_manifest=read(DEFAULT/'manifest.json')
    for relative in base_manifest['immutable']:
        dest=out/relative;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(DEFAULT/relative,dest)
    entries={};counts=Counter()
    for task in iter_tasks(DEFAULT):
        tid=task['id'];base=read(DEFAULT/'answers'/f'{tid}.json');answer=base
        if base['status']=='ok':
            original=DEFAULT/'transport'/tid/f"attempt_{base['attempt']}.json"
            target=out/'transport'/tid/original.name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(original,target)
            counts['unchanged_base_success']+=1
        else:
            if tid in offline:
                original=Path(offline[tid]['source_event']);stage='offline_format_only';view_attempt=0
            else:
                attempts=sorted((recovery/'transport'/tid).glob('attempt_*.json'))
                if not attempts:raise ValueError('missing recovery attempts')
                stage_answer=read(recovery/'answers'/f'{tid}.json')
                original=recovery/'transport'/tid/f"attempt_{stage_answer['attempt']}.json" if stage_answer['status']=='ok' else attempts[-1]
                stage='api_recovery';view_attempt=2+read(original)['attempt']
            event=read(original)
            try:
                value,changes=canonicalize(event['response']['choices'][0]['message']['content'],task['current'],facts)
                if identity(event['response'],config)!=read(DEFAULT/'judge_metadata.json')['identity']:
                    raise ValueError('recovery Judge identity differs from original')
                derived={**event,'attempt':view_attempt,'validated':value,'evidence_alignment':protocol.align_evidence(value,task['current']),
                    'is_derived_validation_record':True,'source_event':str(original),'source_event_sha256':sha(original),
                    'validation_adapter':'lossless format canonicalization + unchanged v3 validator','format_operations':changes}
                if stage=='offline_format_only':
                    derived.update(is_api_call=False,cost_cny=None,already_billed_in_base=True)
                save(out/'transport'/tid/f'attempt_{view_attempt}.json',derived)
                answer={'task_id':tid,'status':'ok','response':value,'attempt':view_attempt,
                    'recovery_type':stage,'source_event':str(original),'original_status':'error'}
                entries[tid]={'status':'ok','type':stage,'source_event':str(original),'source_event_sha256':sha(original),
                    'operations':changes,'response_sha256':digest(value)}
                counts[stage]+=1
            except (ValueError,TypeError,KeyError) as exc:
                answer={'task_id':tid,'status':'error','response':None,'original_status':'error',
                    'error':'recovery exhausted with unchanged v3 validator: '+str(exc)}
                entries[tid]={'status':'error','type':stage,'source_event':str(original),
                    'source_event_sha256':sha(original),'error':str(exc)}
                counts['remaining_terminal_error']+=1
            counts['original_error']+=1
        save(out/'answers'/f'{tid}.json',answer)
    for name in ['judge_metadata.json','pricing.json','config.json','EXECUTION_AUTHORIZATION.json']:
        shutil.copyfile(DEFAULT/name,out/name)
    provenance={'version':'recovery01_20261017','base_bundle':str(DEFAULT),'recovery_bundle':str(recovery),
        'base_manifest_sha256':sha(DEFAULT/'manifest.json'),'recovery_manifest_sha256':sha(recovery/'manifest.json'),
        'base_report':str(ORIGINAL_REPORT),'base_cost_cny':plan['base_cost_cny'],
        'counts':dict(counts),'entries':entries,'original_answers_unchanged':True,
        'scope':'format-only deterministic recovery and user-authorized rejudging of unresolved failed items only; valid labels unchanged',
        'validator_and_metrics_unchanged':True,'GT_reference_sampling_unchanged':True,
        'api_prompt_change':'original prompt body retained; original failure-specific output/evidence correction appended',
        'attempt_bound':'base up to 2; user-authorized recovery round adds up to 2 for only unresolved failures',
        'shared_total_cost_cap_cny':40,'recovery_report_code_sha256':sha(Path(__file__))}
    save(out/'RECOVERY_PROVENANCE.json',provenance)
    save(out/'JUDGING_COMPLETE.json',{'finished_at':current_time(),'original_completion':read(DEFAULT/'JUDGING_COMPLETE.json'),
        'recovery_completion':read(recovery/'JUDGING_COMPLETE.json'),'recovery_counts':dict(counts)})
    manifest={**base_manifest,'lineage_type':'base + explicit error-recovery overlay',
        'recovery_provenance_sha256':sha(out/'RECOVERY_PROVENANCE.json'),
        'immutable':{**base_manifest['immutable'],'RECOVERY_PROVENANCE.json':sha(out/'RECOVERY_PROVENANCE.json')}}
    save(out/'manifest.json',manifest)
    budget=read(DEFAULT/'budget.json');budget['manifest_sha256']=sha(out/'manifest.json')
    budget['recovery_budget_source']=str(recovery/'budget.json');save(out/'budget.json',budget)
    verify(out);return out


def audit_recovered(bundle):
    """Read original receipts plus repair receipts; never bill derived records."""
    from humanlike_validation import auxiliary_experiment_report as report
    bundle=Path(bundle);verify(bundle);p=read(bundle/'RECOVERY_PROVENANCE.json')
    base=Path(p['base_bundle']);recovery=Path(p['recovery_bundle']);verify(base);verify(recovery)
    if sha(base/'manifest.json')!=p['base_manifest_sha256'] or sha(recovery/'manifest.json')!=p['recovery_manifest_sha256']:
        raise ValueError('parent immutable manifests changed')
    for tid,expected in read(recovery/'original_answer_hashes.json').items():
        if sha(base/'answers'/f'{tid}.json')!=expected:raise ValueError('parent answer changed')
    base_audit,base_answers,base_calls=report.audit(base)
    for row in base_calls:row['source_bundle']=str(base)
    config=read(base/'config.json');facts=read(base/'facts.json')['facts'];pricing=read(base/'pricing.json')
    meta=read(base/'judge_metadata.json');tasks={t['id']:t for t in iter_tasks(base)}
    repair_tasks={t['id']:t for t in iter_tasks(recovery)};tm=read(base/'private/task_map.json')
    coverage={r['id']:r for r in read(base/'private/coverage.json')};answers=dict(base_answers)
    errors=[];counts=Counter();operation_counts=Counter()
    for tid,entry in p['entries'].items():
        if read(base/'answers'/f'{tid}.json')['status']!='error':raise ValueError('recovery touched an originally successful label')
        source=Path(entry['source_event'])
        if sha(source)!=entry['source_event_sha256']:raise ValueError('source receipt changed')
        event=read(source)
        if entry['status']=='ok':
            if not event.get('no_think_verified') or event.get('judge_fingerprint')!=meta['fingerprint']:
                raise ValueError('recovery no-think provenance mismatch')
            if identity(event['response'],config)!=meta['identity']:raise ValueError('Judge mismatch')
            expected_request=request(tasks[tid] if entry['type']=='offline_format_only' else repair_tasks[tid],config)
            if event['request']!=expected_request:raise ValueError('recovery wire request does not match its frozen queue')
            value,ops=canonicalize(event['response']['choices'][0]['message']['content'],tasks[tid]['current'],facts)
            a=read(bundle/'answers'/f'{tid}.json')
            if value!=a['response'] or digest(value)!=entry['response_sha256'] or ops!=entry['operations']:
                raise ValueError('derived annotation differs from source-only format recovery')
            derived=read(bundle/'transport'/tid/f"attempt_{a['attempt']}.json")
            if derived['validated']!=value or derived['evidence_alignment']!=protocol.align_evidence(value,tasks[tid]['current']):
                raise ValueError('derived evidence mismatch')
            answers[tid]=value;counts[entry['type']]+=1;operation_counts.update(x['operation'] for x in ops)
        else:
            info=tm[tid];ss=coverage[info['session']]
            errors.append({'task_id':tid,'kind':'common_case','group':ss['group'],**info,
                'errors':['original terminal failure retained in parent',entry['error']]})
    counts['remaining_errors']=len(errors)
    all_calls=list(base_calls);new_error_types=Counter();new_models=Counter();new_usage=Counter();new_retries=0;new_cost=0;unknown=0
    for path in sorted((recovery/'transport').rglob('attempt_*.json')):
        e=read(path);raw=e.get('response') or {};u=e.get('usage') or {};new_retries+=1
        tid=e['task_id']
        if e['request']!=request(repair_tasks[tid],config):raise ValueError('unexpected repair request')
        if raw:
            if identity(raw,config)!=meta['identity']:raise ValueError('repair actual Judge differs')
            amount=cost(raw,e['started_at'],pricing)
            if amount!=e.get('cost_cny'):raise ValueError('repair cost mismatch')
        else:amount=None
        if amount is None:unknown+=1
        else:new_cost+=amount
        new_models[raw.get('model','unavailable')]+=1
        for k in ['prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens']:new_usage[k]+=u.get(k) or 0
        reasoning=(u.get('completion_tokens_details') or {}).get('reasoning_tokens')
        if reasoning is not None:new_usage['reasoning_count_available_calls']+=1;new_usage['reasoning_tokens_reported']+=reasoning
        if e.get('error'):new_error_types[e['error']]+=1
        latency=(datetime.fromisoformat(e['finished_at'])-datetime.fromisoformat(e['started_at'])).total_seconds() if e.get('finished_at') else None
        all_calls.append({'task_id':tid,'kind':'common_case','scope':'agent_common_case','attempt':2+e['attempt'],
            'response_model':raw.get('model'),'input_tokens':u.get('prompt_tokens'),'output_tokens':u.get('completion_tokens'),
            'cache_hit_tokens':u.get('prompt_cache_hit_tokens'),'cache_miss_tokens':u.get('prompt_cache_miss_tokens'),
            'cost_cny':amount,'error':e.get('error'),'protocol_error':e.get('protocol_error'),
            'no_think_verified':e.get('no_think_verified',False),'source':str(path.relative_to(recovery)),
            'latency_seconds':latency,'source_bundle':str(recovery)})
    merged_counts={};group_counts={};quote_counts=Counter()
    for tid,info in tm.items():
        ss=coverage[info['session']];status='ok' if tid in answers else 'error';g=ss.get('group','human_'+ss.get('source',''))
        merged_counts.setdefault(info['kind'],Counter())[status]+=1
        group_counts.setdefault(g,Counter())[info['kind']+'_'+status]+=1
        final=read(bundle/'answers'/f'{tid}.json')
        if final['status']!=status or (status=='ok' and final['response']!=answers[tid]):raise ValueError('merged view answer mismatch')
        if tid in base_answers and sha(bundle/'answers'/f'{tid}.json')!=sha(base/'answers'/f'{tid}.json'):
            raise ValueError('original successful answer was modified')
        if status=='ok' and info['kind']=='common_case':
            for item in protocol.align_evidence(answers[tid],tasks[tid]['current']):quote_counts.update(x['match'] for x in item['spans'])
    scopes=[]
    for scope in ['agent_ptc','agent_valence','agent_common_case','reference_ESC','reference_HOPE','reference_AnnoMI']:
        rr=[c for c in all_calls if c['scope']==scope]
        scopes.append({'scope':scope,'requests':len(rr),'input_tokens':sum(c['input_tokens'] or 0 for c in rr),
            'output_tokens':sum(c['output_tokens'] or 0 for c in rr),'cache_hit_tokens':sum(c['cache_hit_tokens'] or 0 for c in rr),
            'cache_miss_tokens':sum(c['cache_miss_tokens'] or 0 for c in rr),'known_cost_cny':sum(c['cost_cny'] or 0 for c in rr),
            'unknown_cost_calls':sum(c['cost_cny'] is None for c in rr)})
    usage=Counter(base_audit['usage']);usage.update(new_usage)
    models=Counter(base_audit['actual_models']);models.update(new_models)
    types=Counter(base_audit['error_types']);types.update(new_error_types)
    retries=Counter(base_audit['retry_counts']);retries['common_case']+=new_retries
    latencies=[c['latency_seconds'] for c in all_calls if c.get('latency_seconds') is not None]
    result={**base_audit,'answer_counts':{k:dict(v) for k,v in merged_counts.items()},'group_counts':{k:dict(v) for k,v in group_counts.items()},
        'requests':len(all_calls),'usage':dict(usage),'actual_models':dict(models),'error_types':dict(types),
        'retry_counts':dict(retries),'known_cost_cny':base_audit['known_cost_cny']+new_cost,
        'unknown_cost_calls':base_audit['unknown_cost_calls']+unknown,'terminal_errors':errors,
        'evidence_fragment_matches':dict(quote_counts),'scopes':scopes,
        'latency_seconds':{'median':median(latencies) if latencies else None,'p95':sorted(latencies)[int((len(latencies)-1)*.95)] if latencies else None},
        'recovery_summary':{'original_terminal_errors':len(p['entries']),'remaining_errors':len(errors),
            'recovery_counts':dict(counts),'format_operations':dict(operation_counts),
            'additional_api_requests':len(all_calls)-len(base_calls),'additional_known_cost_cny':new_cost,
            'original_valid_answers_unchanged':True}}
    return result,answers,all_calls


def publish_recovery(recovery=RECOVERY,output=RESULTS):
    from humanlike_validation import auxiliary_experiment_report as report
    recovery=Path(recovery);output=Path(output);view=materialize(recovery)
    result=report.publish(view,output)
    save(recovery/'EVALUATION_COMPLETE.json',{'finished_at':current_time(),'report_dir':str(output),
        'merged_view':str(view),'report_manifest_sha256':sha(output/'REPORT_MANIFEST.json'),**result})
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recovery',type=Path,default=RECOVERY);p.add_argument('--output',type=Path,default=RESULTS)
    args=p.parse_args();print(json.dumps(publish_recovery(args.recovery,args.output),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
