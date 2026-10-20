"""Supplementary read-only case witnesses and repeat identities; no patient generation."""
from collections import Counter
from pathlib import Path
from humanlike_validation.deepseek_judge import read,save,sha,digest
from modules.doctor_adapter.context import digest as runtime_digest
from .study import DEFAULT,ROOT,CASE,resolved,verify,GROUPS


def pointer(data,path):
    for part in path.strip('/').split('/'):
        part=part.replace('~1','/').replace('~0','~')
        data=data[int(part)] if isinstance(data,list) else data[part]
    return data


def build(output=DEFAULT):
    output=Path(output);verify(output);case=read(CASE);runs=read(output/'private/runs.json')
    hashes={};witnesses=[];g1=[]
    for w in case['source_witnesses']:
        p=resolved(ROOT/w['path']);actual=sha(p);d=read(p);hashes[str(p)]=actual
        witnesses.append({'path':str(p),'pointer':w['pointer'],'sha256':actual,'hash_matches':actual==w['sha256'],
                          'value_matches':pointer(d,w['pointer'])==w['value']})
    if not all(w['hash_matches'] and w['value_matches'] for w in witnesses):raise ValueError('common case witness mismatch')
    for alias,r in runs.items():
        if r['group']!='G1':continue
        ident=r['identity'];p=resolved(ident['resolved_config']['path']);cfg=read(p)
        if runtime_digest(cfg)!=ident['resolved_config']['sha256'] or cfg!=ident['resolved_config']['config']:raise ValueError('G1 config differs from historical declared identity')
        patient=cfg['agents']['林若宁'];pa=resolved(patient['config_path']);pd=resolved(patient['depression_config_path'])
        hashes[str(pa)]=sha(pa);hashes[str(pd)]=sha(pd)
        checks=[]
        for w in case['source_witnesses']:
            # Case projection was sourced from this shared G1 T0 persona/condition.
            source=pa if Path(w['path']).name=='agent.json' else pd
            checks.append({'pointer':w['pointer'],'matches_common_case':pointer(read(source),w['pointer'])==w['value']})
        g1.append({'run_alias':alias,'repeat':r['repeat'],'config_file_sha256':sha(p),
                   'config_canonical_sha256':runtime_digest(cfg),'declared_canonical_sha256':ident['resolved_config']['sha256'],
                   'agent_sha256':sha(pa),'depression_sha256':sha(pd),'all_projected_case_fields_match':all(x['matches_common_case'] for x in checks),
                   'field_checks':checks,'seed':'not recorded in resolved generation config; repeat is batch identity, not a declared RNG seed'})
    if not all(r['all_projected_case_fields_match'] for r in g1):raise ValueError('G1 T0 case differs')
    repeats=[]
    for group in GROUPS:
        rr=[(a,r) for a,r in runs.items() if r['group']==group]
        repeats.append({'group':group,'repeats':sorted(r['repeat'] for a,r in rr),'unique_runs':len({r['original_run'] for a,r in rr}),
                        'route_hashes':sorted({r['identity'].get('patient_routes_sha256') for a,r in rr if r['identity'].get('patient_routes_sha256')}),
                        'seeds':sorted({r['seed'] for a,r in rr if r['seed'] is not None}),
                        'doctor_config_hashes':sorted({r['doctor_config_file_hash'] for a,r in rr if r.get('doctor_config_file_hash')})})
    artifact={'common_case_source_witnesses':witnesses,'G1_case_checks':g1,'repeat_identity':repeats,
              'witnesses_valid':len(witnesses),'source_hashes':hashes,'new_calls':0,'source_mutations':0,
              'pairing':'baseline seeds42–46 are within-method repeat identities; G1 batch repeats do not establish matched seeds or equal generation configurations'}
    path=output/'private/case_repeat_audit.json'
    if path.exists() and read(path)!=artifact:raise ValueError('supplementary audit changed')
    save(path,artifact)
    manifest={'artifact':'private/case_repeat_audit.json','artifact_sha256':sha(path),'source_hashes':hashes,
              'parent_input_manifest_sha256':sha(output/'manifest.json'),'purpose':'append-only verification of archived case projection, not new Judge inputs'}
    mp=output/'case_audit_manifest.json'
    if mp.exists() and read(mp)!=manifest:raise ValueError('audit manifest changed')
    save(mp,manifest)
    return {'witnesses_valid':len(witnesses),'G1_runs_verified':len(g1),'additional_source_files':len(hashes),'all_case_fields_match':True,'new_calls':0}


if __name__=='__main__':print(build())
