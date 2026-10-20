"""Read-only source audit and immutable blind tasks. No API imports."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import random
import shutil

from . import protocol

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT/'humanlike_outputs/auxiliary_v3/0929_r02_reference_fifth_20261017'
HUB = ROOT/'humanlike_outputs/patienthub/full/patienthub_0929_r02_deepseek_20261016'
HUB_PRIVATE = ROOT/'humanlike_outputs/patienthub/private/patienthub_0929_r02_deepseek_20261016'
PARQUET = ROOT/'data/external/eeyore_profile/data/train-00000-of-00001.parquet'
FACTS = Path(__file__).with_name('common_case_facts.v2.json')


def read(path): return json.loads(Path(path).read_text(encoding='utf-8'))
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def digest(value): return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
def save(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8'); tmp.replace(path)


def merged(messages):
    result = []
    for i, m in enumerate(messages):
        if m['role'] not in {'doctor', 'patient'}: raise ValueError('unknown role')
        text = m['content'].strip()
        if not text: continue
        if result and result[-1]['role'] == m['role']:
            result[-1]['content'] += '\n'+text
            result[-1]['source_message_ids'].append(m.get('message_id', str(i)))
        else:
            result.append({'role': m['role'], 'content': text, 'source_message_ids': [m.get('message_id', str(i))]})
    return result


def source_sessions():
    """Consume only frozen transcripts, never old labels. Check original sources."""
    manifest = read(HUB/'manifest.json')
    if sha(HUB/'inputs.json') != manifest['immutable']['inputs.json']: raise ValueError('archived inputs changed')
    provenance = read(HUB_PRIVATE/'source_hashes.json')
    for path, expected in provenance.items():
        if sha(path) != expected: raise ValueError('source changed: '+path)
    source_map = read(HUB_PRIVATE/'source_map.json')
    identities = read(HUB_PRIVATE/'identity_map.json')
    for item in source_map.values():
        src = item.get('source', {})
        if src.get('path') and sha(src['path']) != src['sha256']: raise ValueError('transcript changed')
    sessions = []
    for s in read(HUB/'inputs.json'):
        identity = identities[s['outer_run']]
        messages = [{'role': {'therapist':'doctor', 'client':'patient'}[m['role']],
                     'content': m['content'], 'message_id': m['message_id']} for m in s['messages']]
        sessions.append({'id':s['id'], 'run':s['outer_run'], 'ordinal':s['cbt_session'],
            'group':identity['group'], 'repeat':identity['repeat'], 'reference':False,
            'messages': messages})
    if len(sessions) != 240 or len({s['run'] for s in sessions}) != 20: raise ValueError('unexpected cohort')
    if sum(m['role']=='patient' for s in sessions for m in s['messages']) != 2637: raise ValueError('turn count changed')
    return sessions, {'source_manifest_sha256':sha(HUB/'manifest.json'),
        'source_inputs_sha256':sha(HUB/'inputs.json'), 'source_map_sha256':sha(HUB_PRIVATE/'source_map.json'),
        'identity_map_sha256':sha(HUB_PRIVATE/'identity_map.json'), 'original_sources':provenance}


def references(path):
    import pyarrow.parquet as pq
    expected = read(ROOT/'humanlike_outputs/deepseek_judge/frozen_esc_inputs_v1/manifest.json')['source_parquet_sha256']
    if sha(path) != expected: raise ValueError('Eeyore source SHA mismatch')
    rows = pq.read_table(path, columns=['messages','source','id_source']).to_pylist()
    sessions = []
    for index, r in enumerate(rows):
        if r['source'] not in {'ESC','HOPE','AnnoMI'}: continue
        if any(m['role'] not in {'user','assistant'} for m in r['messages']): raise ValueError('reference role ambiguity')
        messages = [{'role':'patient' if m['role']=='assistant' else 'doctor', 'content':m['content']} for m in r['messages']]
        sessions.append({'id':f'E{index:04d}', 'run':'human', 'reference':True, 'ordinal':None,
            'source':r['source'], 'row_index':index, 'id_source':str(r['id_source']),
            'source_cluster':r['source']+':'+str(r['id_source']), 'messages':messages,
            'language':'en', 'segment_position':'unknown', 'therapy_modality':'unverified'})
    if Counter(s['source'] for s in sessions) != {'ESC':923,'HOPE':308,'AnnoMI':167}:
        raise ValueError('official Eeyore pool count changed')
    return sessions


def reference_selection(sessions, fraction=.2, seed=20261017):
    """Source-stratified release-fragment sampling, after >=8 admission.

    SHA ordering makes the sample nested under expansion and independent of
    labels, input order and process RNG. Source clusters stay in the audit;
    release fragments are never described as independent patients.
    """
    import math
    if not 0 < fraction <= 1: raise ValueError('reference fraction must be in (0,1]')
    selected=set(); strata={}
    for source in sorted({s['source'] for s in sessions}):
        pool=[s for s in sessions if s['source']==source and sum(m['role']=='patient' for m in merged(s['messages']))>=8]
        ranked=sorted(pool,key=lambda s:(digest([seed,source,s['source_id'] if 'source_id' in s else s['id']]),s['id']))
        n=max(1,math.floor(len(pool)*fraction+.5)) if pool else 0
        chosen=ranked[:n]; selected.update(s['id'] for s in chosen)
        strata[source]={'eligible_fragments':len(pool),'selected_fragments':n,
            'selected_source_clusters':len({s['source_cluster'] for s in chosen})}
    return selected, {'fraction':fraction,'seed':seed,'unit':'eligible released dialogue fragment',
        'stratification':'source (ESC / HOPE / AnnoMI)',
        'ranking':'sha256(JSON([seed,source,source_row_id])); prefix of each source ranking',
        'rounding':'nearest integer per source, minimum one in nonempty strata',
        'strata':strata,'selected_source_ids':sorted(selected),
        'expansion':'Keep this subset; extend each fixed ranking, never resample using scores.',
        'interpretation':'Exploratory 1/5 reference, not a score for the entire Eeyore pool; repeated source IDs are clusters, not independent patients.'}


def prepare(output=DEFAULT, parquet=PARQUET, reference_fraction=.2, reference_seed=20261017):
    output = Path(output)
    if output.exists(): raise FileExistsError('use a fresh output; never overwrite')
    facts = read(FACTS)
    if sha(ROOT/facts['common_case_path']) != facts['common_case_sha256']: raise ValueError('Common Case changed')
    for f in facts['facts']:
        if sha(ROOT/f['witness']['path']) != f['witness']['sha256']: raise ValueError('GT source witness changed')
    agents, provenance = source_sessions()
    humans = references(parquet)
    selected_reference, sampling = reference_selection(humans, reference_fraction, reference_seed)
    sessions = agents+humans
    order = list(range(len(sessions))); random.Random(20261017).shuffle(order)
    aliases = {index:f'S{i:04d}' for i,index in enumerate(order,1)}
    public, private = [], {}
    coverage = []
    for index, s in enumerate(sessions):
        alias = aliases[index]
        mm = merged(s['messages'])
        n = sum(m['role']=='patient' for m in mm)
        private[alias] = {k:v for k,v in s.items() if k not in {'messages','id'}}
        private[alias]['source_id'] = s['id']
        private[alias]['merged_message_provenance'] = [m['source_message_ids'] for m in mm]
        public.append({'id':alias, 'messages':[{k:m[k] for k in ['role','content']} for m in mm]})
        coverage.append({'id':alias, **{k:v for k,v in private[alias].items() if k!='merged_message_provenance'},
                         'patient_turns':n,'ptc_eligible':n>=8,
                         'selected_for_annotation':not s['reference'] or s['id'] in selected_reference})
    output.mkdir(parents=True)
    save(output/'private/identities.json', private)
    save(output/'private/provenance.json', provenance)
    save(output/'private/coverage.json', coverage)
    save(output/'reference_sampling.json', sampling)
    save(output/'sessions.json', public)
    shutil.copyfile(FACTS, output/'facts.json')
    shutil.copyfile(ROOT/'data/deepseek_pricing.v1.json', output/'pricing.json')
    route = read(ROOT/'data/config.json')['intervention']['forced_llm']
    if route['model'] != 'deepseek-flash' or route['base_url'].rstrip('/') != 'https://api.deepseek.com':
        raise ValueError('review current DeepSeek route before preparing')
    config = {'model':route['model'],'base_url':route['base_url'].rstrip('/'), 'api_key_env':route['api_key_env'],
              'thinking':{'type':'disabled'},'temperature':0,'max_tokens':{'ptc':64,'valence':64,'common_case':2048},
              'attempts':2,'timeout_seconds':180}
    save(output/'config.json', config)
    counts = Counter(); task_map = {}; workload = []
    with (output/'tasks.jsonl').open('w', encoding='utf-8') as handle:
        for s in public:
            meta = next(c for c in coverage if c['id']==s['id'])
            turn = 0
            for i, m in enumerate(s['messages']):
                if m['role'] != 'patient': continue
                turn += 1
                if not meta['selected_for_annotation']: continue
                kinds = (['ptc','valence'] if meta['ptc_eligible'] else []) + ([] if meta['reference'] else ['common_case'])
                for kind in kinds:
                    task_id = 'Q'+digest([protocol.VERSION,s['id'],turn,kind])[:20]
                    text = protocol.prompt(kind,s['messages'],i,facts['facts'])
                    task = {'id':task_id,'kind':kind,'prompt':text,'current':m['content']}
                    handle.write(json.dumps(task,ensure_ascii=False)+'\n')
                    task_map[task_id] = {'session':s['id'],'patient_turn':turn,'message_index':i,'kind':kind}
                    bucket = 'reference_'+meta['source'] if meta['reference'] else 'agent_'+kind
                    counts[bucket] += 1
                    workload.append({'id':task_id,'bucket':bucket,'kind':kind,'prompt_chars':len(text)})
    save(output/'private/task_map.json', task_map)
    save(output/'workload.json', workload)
    code_files = list(Path(__file__).parent.glob('*.py'))
    for file in code_files: shutil.copyfile(file, output/'private'/file.name)
    # The runner refuses source drift; executable snapshot is retained for audit.
    immutable = {str(p.relative_to(output)):sha(p) for p in output.rglob('*') if p.is_file()}
    manifest = {'protocol_version':protocol.VERSION,'generation_calls':0,'judge_calls':0,
        'code_hashes':{str(p.relative_to(ROOT)):sha(p) for p in code_files},
        'immutable':immutable,'task_counts':dict(counts),'requests':sum(counts.values()),
        'reference_parquet_sha256':sha(parquet), 'reference_rows':len(humans),
        'admission':'merged patient turns >=8 on both sides; annotate all turns in eligible sessions',
        'common_case_scope':'all accepted patient turns; first-session and first8 supplements',
        'reference':'fixed source-stratified fraction of eligible Eeyore fragments; HOPE sensitivity uses selected HOPE rows',
        'reference_fraction':reference_fraction,'reference_seed':reference_seed,
        'selected_reference_fragments':len(selected_reference),
        'legacy':'all v2 code, frozen full-reference package, ESC-first8/Emotion9/Static untouched; no old label reuse',
        'statistics':'natural-log JS distance; turn1-8 mean per run;9-16 observed risk sets; full session equal weights; outer-run equal means',
        'human_unit':'released fragments, not independent patients; source:id_source clusters retained; no clinical/CBT assumption'}
    save(output/'manifest.json',manifest)
    return {'requests':manifest['requests'],'counts':dict(counts),'api_calls':0}


def verify(output):
    output=Path(output); manifest=read(output/'manifest.json')
    if manifest['protocol_version']!=protocol.VERSION: raise ValueError('unexpected protocol version')
    for p, expected in manifest['immutable'].items():
        if sha(output/p)!=expected: raise ValueError('immutable artifact changed: '+p)
    for p, expected in manifest['code_hashes'].items():
        if sha(ROOT/p)!=expected: raise ValueError('protocol implementation changed; use a new prepared version: '+p)
    c=read(output/'config.json')
    if c['thinking']!={'type':'disabled'} or c['temperature']!=0 or c['model']!='deepseek-flash':
        raise ValueError('no-think/temperature/model protocol changed')
    return manifest


def iter_tasks(output):
    with (Path(output)/'tasks.jsonl').open(encoding='utf-8') as f:
        for line in f: yield json.loads(line)
