"""Zero-API final replay and preservation audit; completion only after all reports exist."""
from collections import Counter
from pathlib import Path
from humanlike_validation.deepseek_judge import read,save,sha,digest
from humanlike_validation.patienthub_deepseek import cost_of
from . import protocol
from .study import DEFAULT,DOCS,OLD,ROOT,verify
from .runner import response_identity,now


def finish(output=DEFAULT):
    output=Path(output);verify(output)
    terminal=read(output/'EXPERIMENT_FINISHED.json')
    if terminal['status']!='completed' or terminal['coding_ok']!=360:raise ValueError('evaluation incomplete')
    tasks=read(output/'tasks_narrative.json')+[read(p) for p in sorted((output/'coding_tasks').glob('*.json'))]
    if len(tasks)!=390:raise ValueError('missing independent v1.1 tasks')
    replay=0;receipt_cost=0;attempts=0
    for t in tasks:
        if t['protocol']!=protocol.VERSION:raise ValueError('mixed protocol')
        result=read(output/'cache'/t['id']/'result.json');adopted=None
        for p in sorted((output/'cache'/t['id']).glob('attempt_*.json')):
            attempts+=1;a=read(p);req=a['request']
            if a['input_sha256']!=t['input_sha256'] or req['extra_body']!={'thinking':{'type':'disabled'}}:
                raise ValueError('identity/thinking mismatch')
            if a.get('response'):
                if response_identity(a['response'])!=read(output/'judge_identity.json'):raise ValueError('model drift')
                actual=cost_of(a['response'],a['started_at'],read(output/'pricing.json'))
                if actual!=a['cost_cny']:raise ValueError('cost replay mismatch')
                receipt_cost+=actual or 0
                checked=protocol.validate_raw(a['response'],t)
                if checked['status']=='ok' and adopted is None:adopted=checked
        if adopted!={k:v for k,v in result.items() if k!='input_sha256'}:raise ValueError('cache replay mismatch')
        if t['phase']=='narrative':
            frozen=read(output/'narratives'/t['id'].replace('_N','.json'))
            if frozen['result_sha256']!=digest(adopted):raise ValueError('narrative differs from receipt')
        replay+=1
    spending=read(output/'spending.json')
    if spending['inflight'] or spending['settled_cny']>50 or abs(receipt_cost-spending['known_cost_cny'])>1e-8:
        raise ValueError('budget ledger invalid')
    preserved=read(output/'v1_0_archive/preservation_manifest.json')['original_files']
    for name,h in preserved.items():
        p=Path(name)
        if p.is_relative_to(OLD):copy=output/'v1_0_archive/outputs'/p.relative_to(OLD)
        elif p.is_relative_to(ROOT/'humanlike_validation/therapy_process/imcs'):
            copy=output/'v1_0_archive/code'/p.relative_to(ROOT/'humanlike_validation/therapy_process/imcs')
        else:copy=output/'v1_0_archive/docs'/p.relative_to(DOCS.parent)
        if sha(copy)!=h:raise ValueError('archive copy mismatch')
    for name in ('01_v1.1修改与代码审查.md','02_v1.1全量实验结果.md',
                 '03_v1.0_vs_v1.1对比分析.md','04_论文可用性与后续建议.md'):
        if not (DOCS/name).is_file():raise ValueError('missing report '+name)
    root=output/'full_report/analysis';review=read(root/'semantic_review_findings.json')
    reviewed={i['session_id'] for i in review['items']}
    fixed={s['session_id'] for s in read(output/'semantic_review_plan.json')['fixed_source_sessions']}
    if not fixed<=reviewed:raise ValueError('fixed source-review strata incomplete')
    snapshot=output/'analysis_code_snapshot'
    import shutil
    for p in Path(__file__).parent.glob('*.py'):
        snapshot.mkdir(exist_ok=True);shutil.copyfile(p,snapshot/p.name)
    d={'status':'completed','protocol':protocol.VERSION,'at':now(),'narratives':30,'coding_ok':360,
       'outer_runs':30,'runs_per_method':5,'raw_requests':attempts,'replayed_tasks':replay,
       'generation_calls':0,'cost_cny':receipt_cost,'spending':spending,
       'original_v1_0_files_unchanged':len(preserved),'archive_copies_verified':len(preserved),
       'semantic_review_items':len(review['items']),'fixed_review_sessions':len(fixed),
       'professional_gold_available':False,'official_automatic_replication_validated':False,
       'figures':read(root/'figure_manifest.json')['generated'],
       'report_sha256':{p.name:sha(p) for p in DOCS.glob('*.md')},
       'analysis_code_sha256':{p.name:sha(p) for p in snapshot.glob('*.py')}}
    save(output/'RESULTS_COMPLETE.json',d);return d


if __name__=='__main__':print(finish())
