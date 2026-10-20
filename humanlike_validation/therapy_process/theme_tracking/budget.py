"""Offline actual-payload input counts + explicit unknown-output/envelope scenarios."""
from collections import defaultdict
import math
from statistics import median

from humanlike_validation.deepseek_judge import read, sha
from humanlike_validation.psychological_dynamics.study import token_counts, TOKENIZER, TOKENIZER_PYTHON, cost_tokens
from .protocol import request_for, validate_A, SETTINGS
from .sources import ARCHIVE, linking_task


def length_example(t, dense=False):
    """SHAPE ONLY, not a mock semantic prediction. Real patient quotes size the envelope."""
    messages = [m for m in t['payload']['current_session']['messages'] if m['role']=='patient']
    events = []
    for i, m in enumerate(messages if dense else messages[::2]):
        for j in range(2 if dense else 1):
            events.append({'local_id':f'E{i:03d}_{j}', 'theme':'T1' if j==0 else 'T2',
                           'message_id':m['message_id'], 'quote':m['content'][:100],
                           'labels':['alternative_interpretation'], 'proposition':'仅用于长度预算的命题占位，不是心理编码结果。'*2,
                           'temporal':'current','polarity':'affirmed', 'guidance':'therapist_prompted_elaborated',
                           'confidence':0.5, 'rationale':'仅构造JSON长度情景；不代表患者具有该标签，不进入真实评价。'*2})
    return {'observations':[{'theme':k,'status':'observed','rationale':'仅用于长度预算，不作观察状态判断。'} for k in ('T1','T2')], 'events':events}


def estimate(tasks, mapping, pricing):
    import json
    calibration_path = ARCHIVE/'budget_estimate.json'
    c = read(calibration_path)['calibration']
    ratio = max(1, c['median_ratio']); high_ratio = max(1.1, c['p90_ratio'])*1.1
    normal = {t['id']:validate_A(length_example(t), t) for t in tasks}
    dense = {t['id']:validate_A(length_example(t, True), t) for t in tasks}
    b_tasks = [linking_task(r, tasks, mapping, normal) for r in sorted({m['run_alias'] for m in mapping.values()})]
    b_dense = [linking_task(r, tasks, mapping, dense) for r in sorted({m['run_alias'] for m in mapping.values()})]
    texts = []; rows = []; payloads = {}
    for t in tasks + b_tasks + b_dense:
        req = request_for(t); payloads[t['input_sha256']] = req
        texts.extend(m['content'] for m in req['messages'])
    a_outputs = {t['id']:json.dumps(length_example(t),ensure_ascii=False) for t in tasks}
    texts.extend(a_outputs.values())
    b_outputs = {}
    for t in b_tasks:
        es = [e for s in t['payload']['sessions'] for e in s['extraction']['events']]
        example = {'chains':[{'chain_id':f'C{i:04d}','theme':e['theme'],'proposition':e['proposition'],
                            'event_ids':[e['event_id']], 'rationale':'仅用于输出长度规划，不是实际语义聚类。'} for i,e in enumerate(es)],
                   'links':[{'source':es[i-1]['event_id'],'target':e['event_id'],'type':'understanding_reexpressed',
                             'confidence':.5,'rationale':'仅用于估算链接JSON长度，不是跨场变化判断。'} for i,e in enumerate(es) if i]}
        b_outputs[t['id']] = json.dumps(example,ensure_ascii=False)
    texts.extend(b_outputs.values())
    counts, backend = token_counts(texts, TOKENIZER, TOKENIZER_PYTHON)
    def size(req): return 4 + sum(4+counts[m['content']] for m in req['messages'])
    bounds = {}
    for t, dt in zip(b_tasks,b_dense):
        # Explicit preflight byte ceiling: do not silently truncate an oversized actual B task.
        bounds[t['id']] = math.ceil(len(json.dumps(payloads[dt['input_sha256']]['messages'],ensure_ascii=False).encode())*1.2)+1024
    for t in tasks + b_tasks:
        req = payloads[t['input_sha256']]; proxy = size(req)
        if t['phase']=='A':
            group = mapping[t['id']]['group']; high = proxy*high_ratio; out = counts[a_outputs[t['id']]]*ratio
        else:
            group = next(m['group'] for m in mapping.values() if m['run_alias'] == t['id'].split('_')[0])
            dt = next(x for x in b_dense if x['id']==t['id']); high = size(payloads[dt['input_sha256']])*high_ratio
            out = counts[b_outputs[t['id']]]*ratio
        rows.append({'id':t['id'],'phase':t['phase'],'group':group,'input_tokens':math.ceil(proxy*ratio),
                     'dense_input_tokens':math.ceil(high),'output_tokens':min(req['max_tokens'],math.ceil(out)),
                     'output_example_exceeds_limit':math.ceil(out)>req['max_tokens'],
                     'max_output_tokens':req['max_tokens'],
                     'byte_reservation_input':len(json.dumps(req['messages'],ensure_ascii=False).encode())+1024})
    scenarios = []
    for phase in ('A','B','both'):
        rs = [r for r in rows if phase=='both' or r['phase']==phase]
        for name,mult,high in [('planned',1,False),('retry_25pct',1.25,False),('two_attempts_dense_max_output',2,True)]:
            inp = math.ceil(sum(r['dense_input_tokens'] if high else r['input_tokens'] for r in rs)*mult)
            out = math.ceil(sum(r['max_output_tokens'] if high else r['output_tokens'] for r in rs)*mult)
            for tier in ('peak','off_peak'):
                for hit in (0,.5,1):
                    scenarios.append({'phase':phase,'scenario':name,'requests':math.ceil(len(rs)*mult),
                                      'input_tokens':inp,'output_tokens':out,'tier':tier,'cache_hit_fraction':hit,
                                      'cost_cny':round(cost_tokens(pricing,inp,out,tier,hit),6)})
    methods = []
    for group in sorted({r['group'] for r in rows}):
        item={'group':group,'outer_runs':len({v['run_alias'] for v in mapping.values() if v['group']==group})}
        for phase in ('A','B'):
            rs=[r for r in rows if r['group']==group and r['phase']==phase]
            inp=sum(r['input_tokens'] for r in rs);out=sum(r['output_tokens'] for r in rs)
            item[phase]={'requests':len(rs),'input_tokens':inp,'output_tokens':out,
                         'costs_cny':{f'{tier}_hit_{hit}':round(cost_tokens(pricing,inp,out,tier,hit),6)
                                      for tier in ('peak','off_peak') for hit in (0,.5,1)}}
        methods.append(item)
    byte_input = sum(r['byte_reservation_input'] for r in rows if r['phase']=='A')+sum(bounds.values())
    return {'api_calls':0,'requests':rows,'per_method':methods,'scenarios':scenarios,'B_payload_byte_ceilings':bounds,
            'calibration':{'source':str(calibration_path),'sha256':sha(calibration_path),'n':c['n'],
                           'median_ratio':c['median_ratio'],'p90_ratio':c['p90_ratio'],
                           'tokenizer':str(TOKENIZER),'tokenizer_sha256':sha(TOKENIZER),'backend':backend},
            'assumptions':{'A_input':'exact frozen system/schema/common themes/current+previous complete session',
                           'B_input':'full 12 sessions + A envelope: planned 1 event/2 patient turns; dense 2 events/patient turn; actual A unknown',
                           'output':'shape-only JSON sized with actual quotes; capped at A8192/B16384; truncation is structural failure',
                           'B_zero_events':'rule-based skip allowed; 10 is maximum planned linking jobs',
                           'cache':'new protocol exact cache=0; 50%/100% input hit are sensitivity scenarios, not promised discounts'},
            'hard_budget_cny':SETTINGS['budget_cny'],
            'all_attempts_byte_reservation_bound_cny':cost_tokens(pricing,byte_input*2,sum(r['max_output_tokens'] for r in rows)*2,'peak'),
            'time_plan':{'workers':4,'A_seconds_per_request':[20,90],'B_seconds_per_request':[60,240],
                         'base_wall_minutes':[120*20/4/60+10*60/4/60,120*90/4/60+10*240/4/60],
                         'retry_25pct_wall_minutes':[(120*20/4+10*60/4)*1.25/60,(120*90/4+10*240/4)*1.25/60],
                         'note':'planning only; two phase barrier, actual output lengths/queue latency unmeasured'}}
