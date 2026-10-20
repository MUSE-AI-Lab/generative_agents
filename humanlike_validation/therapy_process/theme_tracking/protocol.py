"""Versioned requests, structural validation and deliberately permissive quote location."""
from difflib import SequenceMatcher
from pathlib import Path
import json
import math
import unicodedata

from humanlike_validation.deepseek_judge import read, digest

ASSETS = Path(__file__).with_name('protocols')
VERSION = 'tapct_v1.0.0'
LABELS = ('old_belief', 'alternative_interpretation', 'belief_revision',
          'intention_or_plan', 'attempt_or_execution', 'failure_or_withdrawal')
CHANGE = {'alternative_interpretation', 'belief_revision'}
LINKS = ('old_persists', 'understanding_reexpressed', 'understanding_elaborated',
         'plan_executed', 'action_reexpressed', 'withdrawal_or_relapse')
SETTINGS = {'model': 'deepseek-flash', 'max_tokens_A': 8192, 'max_tokens_B': 16384,
            'max_attempts': 2, 'workers': 4, 'budget_cny': 30.0}


def assets():
    return {p.name: p.read_text(encoding='utf-8') for p in sorted(ASSETS.glob('*'))}


def request_for(task):
    phase = task['phase']
    prompt = (ASSETS / f'stage_{phase}.v1.zh.txt').read_text(encoding='utf-8')
    schema = read(ASSETS / f'stage_{phase}.v1.schema.json')
    payload = {**task['payload'], 'output_schema': schema}
    return {'model': SETTINGS['model'], 'temperature': 0,
            'max_tokens': SETTINGS[f'max_tokens_{phase}'],
            'extra_body': {'thinking': {'type': 'disabled'}},
            'response_format': {'type': 'json_object'},
            'messages': [{'role': 'system', 'content': prompt},
                         {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]}


def task(phase, ident, payload):
    result = {'phase': phase, 'id': ident, 'payload': payload, 'protocol': VERSION}
    result['input_sha256'] = digest(result)
    return result


def check_schema(value, schema, path='$'):
    """Validate the JSON-schema subset used by these frozen schemas; no dependency needed."""
    types = {'object': dict, 'array': list, 'string': str, 'number': (float, int),
             'integer': int, 'boolean': bool, 'null': type(None)}
    allowed = schema.get('type', list(types))
    allowed = [allowed] if isinstance(allowed, str) else allowed
    if not any(isinstance(value, types[t]) and not (t in ('number', 'integer') and isinstance(value, bool)) for t in allowed):
        raise ValueError(f'{path}: invalid type')
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError(f'{path}: invalid enum')
    if isinstance(value, dict):
        props = schema.get('properties', {})
        if set(schema.get('required', [])) - value.keys():
            raise ValueError(f'{path}: missing required fields')
        if schema.get('additionalProperties') is False and value.keys() - props.keys():
            raise ValueError(f'{path}: extra fields')
        for key in value.keys() & props.keys():
            check_schema(value[key], props[key], f'{path}.{key}')
    elif isinstance(value, list):
        if len(value) < schema.get('minItems', 0):
            raise ValueError(f'{path}: too few items')
        if schema.get('uniqueItems') and len({digest(v) for v in value}) != len(value):
            raise ValueError(f'{path}: duplicate items')
        for i, item in enumerate(value):
            check_schema(item, schema.get('items', {}), f'{path}[{i}]')
    elif isinstance(value, str) and len(value.strip()) < schema.get('minLength', 0):
        raise ValueError(f'{path}: empty string')
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value) or not schema.get('minimum', -math.inf) <= value <= schema.get('maximum', math.inf):
            raise ValueError(f'{path}: invalid number')


def normalized(text):
    chars, offsets = [], []
    for i, char in enumerate(text):
        for c in unicodedata.normalize('NFKC', char).lower():
            if not c.isspace() and not unicodedata.category(c).startswith('P'):
                chars.append(c); offsets.append(i)
    return ''.join(chars), offsets


def locate(quote, text):
    """Offsets always refer to ORIGINAL Python Unicode codepoints, end exclusive."""
    at = text.find(quote)
    if at >= 0:
        return {'status': 'exact', 'start': at, 'end': at + len(quote), 'similarity': 1.0,
                'evidence_warning': None, 'occurrences': text.count(quote)}
    q, _ = normalized(quote); raw, offsets = normalized(text)
    at = raw.find(q) if q else -1
    if at >= 0:
        return {'status': 'normalized', 'start': offsets[at], 'end': offsets[at+len(q)-1]+1,
                'similarity': 1.0, 'evidence_warning': 'normalized_quote', 'occurrences': raw.count(q)}
    # Match a LOCAL window, not the whole long patient turn. Never silently replace quote.
    best = (0.0, None, None)
    if len(q) >= 6:
        matcher = SequenceMatcher(None, q, raw, autojunk=False)
        candidates = {max(0, block.b-block.a) for block in matcher.get_matching_blocks() if block.size >= 2}
        for start in candidates:
            for length in {len(q)-2, len(q), len(q)+2}:
                end = min(len(raw), start+length)
                ratio = SequenceMatcher(None, q, raw[start:end], autojunk=False).ratio()
                if ratio > best[0]:
                    best = (ratio, start, end)
    score, start, end = best
    if score >= .78 and start is not None and end > start:
        return {'status': 'approximate', 'start': offsets[start], 'end': offsets[end-1]+1,
                'similarity': round(score, 4), 'evidence_warning': 'approximate_quote_review', 'occurrences': None}
    return {'status': 'unlocated', 'start': None, 'end': None, 'similarity': round(score, 4),
            'evidence_warning': 'quote_not_located_review', 'occurrences': 0}


def validate_A(data, current_task):
    check_schema(data, read(ASSETS / 'stage_A.v1.schema.json'))
    themes = {t['id'] for t in current_task['payload']['themes']}
    obs = data['observations']
    if len(obs) != len(themes) or {o['theme'] for o in obs} != themes:
        raise ValueError('one observation per frozen theme required')
    messages = {m['message_id']: m for m in current_task['payload']['current_session']['messages']}
    ids = set(); events = []
    for event in data['events']:
        if event['local_id'] in ids:
            raise ValueError('duplicate local event ID')
        ids.add(event['local_id'])
        if event['theme'] not in themes:
            raise ValueError('unknown theme')
        m = messages.get(event['message_id'])
        # Bad/misattributed message IDs are evidence warnings, not whole-session failures.
        match = locate(event['quote'], m['content']) if m and m['role'] == 'patient' else {
            'status': 'invalid_patient_message', 'start': None, 'end': None, 'similarity': 0,
            'evidence_warning': 'message_not_current_patient_review', 'occurrences': 0}
        events.append({**event, 'event_id': current_task['id']+':'+event['local_id'],
                       'session_id': current_task['id'], 'match': match,
                       'original_message': m['content'] if m else None,
                       'original_role': m['role'] if m else None,
                       'message_sha256': digest(m) if m else None})
    # Canonical duplicate IDs retained for review; metrics count unique propositions per session.
    seen = {}
    for e in events:
        key = (e['theme'], e['message_id'], normalized(e['quote'])[0], tuple(sorted(e['labels'])), e['temporal'], e['polarity'])
        e['duplicate_of'] = seen.get(key)
        seen.setdefault(key, e['event_id'])
    return {'status': 'ok', 'observations': obs, 'events': events,
            'evidence_warnings': sum(bool(e['match']['evidence_warning']) for e in events)}


def positive(event):
    return (event.get('original_role', 'patient') == 'patient' and
            event['polarity'] == 'affirmed' and event['temporal'] in ('current', 'past'))


def elaborated(event):
    return event['guidance'] in ('patient_spontaneous', 'therapist_prompted_elaborated')


def validate_B(data, current_task):
    check_schema(data, read(ASSETS / 'stage_B.v1.schema.json'))
    sessions = current_task['payload']['sessions']
    events = {e['event_id']: e for s in sessions for e in s['extraction'].get('events', []) if not e['duplicate_of']}
    order = {s['session_id']: i for i, s in enumerate(sessions)}
    dates = {s['session_id']: s['date'].split('T')[0] for s in sessions}
    owners = {}; chains = []
    for c in data['chains']:
        if c['chain_id'] in {x['chain_id'] for x in chains}:
            raise ValueError('duplicate chain ID')
        for ident in c['event_ids']:
            if ident not in events or ident in owners or events[ident]['theme'] != c['theme']:
                raise ValueError('invalid chain partition/theme')
            owners[ident] = c['chain_id']
        chains.append(c)
    if set(owners) != set(events):
        raise ValueError('chains must partition all nonduplicate events, including singletons')
    links = []; seen = set()
    for link in data['links']:
        a, b = events.get(link['source']), events.get(link['target'])
        if a is None or b is None or owners[a['event_id']] != owners[b['event_id']]:
            raise ValueError('link endpoints must belong to same chain')
        if order[a['session_id']] >= order[b['session_id']] or dates[a['session_id']] >= dates[b['session_id']]:
            raise ValueError('links must advance actual session/date')
        key = (link['source'], link['target'], link['type'])
        if key in seen:
            raise ValueError('duplicate link')
        seen.add(key)
        # Preserve semantic annotations; incompatible polarity/time/source is flagged and excluded
        # from affirmative metrics, rather than repaired or silently deleting original labels.
        kind = link['type']; good = positive(a) and positive(b)
        if kind == 'old_persists':
            good &= 'old_belief' in a['labels'] and 'old_belief' in b['labels']
        elif kind.startswith('understanding_'):
            good &= bool(CHANGE & set(a['labels'])) and bool(CHANGE & set(b['labels'])) and elaborated(a) and elaborated(b)
        elif kind == 'plan_executed':
            good = (a.get('original_role') == 'patient' and a['polarity'] == 'affirmed' and a['temporal'] in ('current', 'future')
                    and 'intention_or_plan' in a['labels'] and positive(b) and 'attempt_or_execution' in b['labels'])
        elif kind == 'action_reexpressed':
            good &= 'attempt_or_execution' in a['labels'] and 'attempt_or_execution' in b['labels'] and elaborated(a) and elaborated(b)
        elif kind == 'withdrawal_or_relapse':
            if 'intention_or_plan' in a['labels'] and a['temporal'] == 'future':
                good = a.get('original_role')=='patient' and a['polarity']=='affirmed' and positive(b)
            good &= bool((CHANGE | {'intention_or_plan', 'attempt_or_execution'}) & set(a['labels']))
            good &= bool({'old_belief', 'failure_or_withdrawal'} & set(b['labels']))
        links.append({**link, 'eligible': bool(good), 'link_warning': None if good else 'time_polarity_label_or_guidance_conflict',
                      'source_event': a, 'target_event': b})
    return {'status': 'ok', 'chains': chains, 'links': links}


def validate_raw(raw, current_task):
    try:
        choice = raw['choices'][0]
        if choice.get('finish_reason') != 'stop':
            raise ValueError('incomplete output')
        # JSON fences are a syntactic wrapper, not a semantic error.
        content = choice['message']['content'].strip()
        if content.startswith('```') and content.endswith('```'):
            content = '\n'.join(content.splitlines()[1:-1])
        data = json.loads(content)
        checked = (validate_A if current_task['phase'] == 'A' else validate_B)(data, current_task)
        return {**checked, 'raw_annotation': data}
    except (ValueError, TypeError, KeyError, IndexError) as exc:
        return {'status': 'error', 'error_kind': 'structure', 'error': str(exc), 'events': []}
