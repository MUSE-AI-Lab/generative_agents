"""Offline actual-prompt tokenization, calibrated to no-think billing ledgers."""
from collections import defaultdict
from pathlib import Path
from statistics import mean, median
import math

from .study import ROOT, HUB, read, save, sha, verify, iter_tasks

TOKENIZER=Path('/data/zyli/MODEL/Qwen3-8B/tokenizer.json')


def q(values,p): return sorted(values)[int((len(values)-1)*p)]


def estimate(output,tokenizer_path=TOKENIZER):
    from tokenizers import Tokenizer
    output=Path(output);verify(output)
    tok=Tokenizer.from_file(str(tokenizer_path))
    def tokens(text): return len(tok.encode(text,add_special_tokens=False).ids)
    def message_tokens(mm): return sum(tokens(m['content'])+4 for m in mm)+4
    history={};ratios=defaultdict(list);outputs=defaultdict(list);calibration_sources={}
    for name in ['r02_20261015','0929_g1_g4_g7_20261016']:
        folder=ROOT/'humanlike_outputs/deepseek_judge'/name/'bundle'
        registry=read(folder/'support/task_registry.json');ledger=folder/'transport/calls.jsonl'
        counts=defaultdict(int);totals=defaultdict(int);verified_count=0
        with ledger.open() as f:
            for line in f:
                e=__import__('json').loads(line);u=e.get('usage') or {}
                if not e.get('no_think_verified') or not u.get('prompt_tokens'): continue
                verified_count+=1
                for k in ['prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens']:
                    totals[k]+=u.get(k) or 0
                kind=registry[e['task_id']]['kind']
                if kind=='ptc':
                    outputs['ptc'].append(u['completion_tokens'])
                    if counts[kind]<256:
                        proxy=message_tokens([{'content':registry[e['task_id']]['prompt']}])
                        ratios['ptc'].append(u['prompt_tokens']/proxy);counts[kind]+=1
        history[name]={'requests_with_usage':verified_count,**totals}
        calibration_sources[str(ledger)]=sha(ledger)
        calibration_sources[str(folder/'support/task_registry.json')]=sha(folder/'support/task_registry.json')
    totals=defaultdict(int);n=0
    for path in sorted((HUB/'sessions').rglob('attempt_*.json')):
        e=read(path);u=e.get('usage') or {}
        if not e.get('no_think_verified') or not u.get('prompt_tokens'): continue
        n+=1
        for k in ['prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens']:
            totals[k]+=u.get(k) or 0
        if e['category']=='consistency':
            ratios['common_case'].append(u['prompt_tokens']/message_tokens(e['request']['messages']))
            outputs['common_case'].append(u['completion_tokens'])
    history['PatientHub']={'requests_with_usage':n,**totals}
    calibration_sources[str(HUB/'manifest.json')]=sha(HUB/'manifest.json')
    if not ratios['ptc'] or not ratios['common_case']: raise ValueError('no real no-think usage calibration')
    factors={k:{'n':len(v),'p10':q(v,.1),'median':median(v),'p90':q(v,.9),'p99':q(v,.99),'min':min(v),'max':max(v)} for k,v in ratios.items()}
    task_sizes=[];buckets=defaultdict(list);input_bytes=defaultdict(int)
    for t in iter_tasks(output):
        domain='common_case' if t['kind']=='common_case' else 'ptc'
        proxy=tokens(t['prompt'])+8
        task_sizes.append({'id':t['id'],'kind':t['kind'],'proxy_tokens':proxy,'utf8_bytes':len(t['prompt'].encode()),'domain':domain})
    workload={r['id']:r['bucket'] for r in read(output/'workload.json')}
    for t in task_sizes:
        bucket=workload[t['id']];buckets[bucket].append(t);input_bytes[bucket]+=t['utf8_bytes']
    prices=read(output/'pricing.json')['models']['deepseek-flash'];config=read(output/'config.json')
    observed_hit=sum(v['prompt_cache_hit_tokens'] for v in history.values())/sum(v['prompt_tokens'] for v in history.values())
    # New common-case output is not an old recovery score. Use explicit allowances
    # with same-domain historical evidence-output p75 as an additional floor.
    out_recommended={'ptc':max(12,q(outputs['ptc'],.75)), 'valence':max(12,q(outputs['ptc'],.75)),
        'common_case':min(config['max_tokens']['common_case'],max(600,q(outputs['common_case'],.75)))}
    scenarios={}
    for scenario in ['low','recommended','upper']:
        parts={}
        hit=min(.75,observed_hit) if scenario=='low' else 0
        rates=prices['off_peak' if scenario=='low' else 'peak']
        retries={'low':1,'recommended':1.10,'upper':2}[scenario]
        for bucket,rows in buckets.items():
            count=math.ceil(len(rows)*retries)
            if scenario=='upper':
                # Byte-level conservative engineering envelope, not tokenizer exactness.
                inp=2*sum(r['utf8_bytes']+1024 for r in rows)
                out=2*sum(config['max_tokens'][r['kind']] for r in rows)
            else:
                inp=math.ceil(sum(r['proxy_tokens']*factors[r['domain']]['p10' if scenario=='low' else 'median'] for r in rows)*retries)
                out=math.ceil(sum((max(8,mean(outputs['ptc'])) if r['kind']!='common_case' else 250) if scenario=='low' else out_recommended[r['kind']] for r in rows)*retries)
            hit_tokens=math.floor(inp*hit);miss_tokens=inp-hit_tokens
            c=(hit_tokens*rates['prompt_cache_hit']+miss_tokens*rates['prompt_cache_miss']+out*rates['completion'])/1e6
            parts[bucket]={'requests':count,'input_tokens':inp,'output_tokens':out,'cache_hit_tokens':hit_tokens,'cache_miss_tokens':miss_tokens,'cost_cny':round(c,4)}
        total={k:sum(v[k] for v in parts.values()) for k in ['requests','input_tokens','output_tokens','cache_hit_tokens','cache_miss_tokens','cost_cny']}
        scenarios[scenario]={'retry_multiplier':retries,'cache_hit_fraction':hit,'price_window':'off_peak' if scenario=='low' else 'peak','parts':parts,'total':total}
    coverage=read(output/'private/coverage.json');groups=[]
    for group in ['G1','G4','G7','patient_psi','roleplaydoh','anna_base','patientact','mindvoyager','ESC','HOPE','AnnoMI']:
        rows=[r for r in coverage if r.get('group',r.get('source'))==group]
        eligible=[r for r in rows if r['ptc_eligible'] and r['selected_for_annotation']]
        groups.append({'group':group,'sessions':len(rows),'eligible_sessions':len(eligible),
            'all_patient_turns':sum(r['patient_turns'] for r in rows),'eligible_patient_turns':sum(r['patient_turns'] for r in eligible),
            'n_t_1_16':[sum(r['patient_turns']>=t for r in eligible) for t in range(1,17)],
            'source_clusters':len({r['source_cluster'] for r in rows}) if rows and rows[0]['reference'] else None})
    result={'reference_sampling':read(output/'reference_sampling.json'),'status':'offline_cost_estimate_only','api_calls':0,'manifest_sha256':sha(output/'manifest.json'),
        'runtime_input_byte_allowance':1024,'scope':'0929 G1/G4/G7 x5 + five R02 baseline x1; existing accepted transcripts',
        'groups':groups,'scenarios':scenarios,'pricing_sha256':sha(output/'pricing.json'),
        'pricing_source':'data/deepseek_pricing.v1.json (frozen; no live-price substitution)',
        'calibration':factors,'historical_usage':history,'observed_historical_cache_hit_fraction':observed_hit,
        'output_allowance_recommended':out_recommended,
        'historical_output_tokens':{k:{'n':len(v),'mean':mean(v),'p75':q(v,.75),'p95':q(v,.95),'max':max(v)} for k,v in outputs.items()},
        'prompt_sizes':{'requests':len(task_sizes),'proxy_tokens':sum(r['proxy_tokens'] for r in task_sizes),
            'min':min(r['proxy_tokens'] for r in task_sizes),'median':median(r['proxy_tokens'] for r in task_sizes),'max':max(r['proxy_tokens'] for r in task_sizes)},
        'tokenizer_sha256':sha(tokenizer_path),'tokenizer_path':str(tokenizer_path),'calibration_sources':calibration_sources,
        'limitations':['Proxy tokenizer calibrated to actual DeepSeek usage; not an exact invoice prediction.',
            'Valence is new direct task; PTC output length used only as budget prior.',
            'Common-case new evidence schema uses 250 low / max(600, historical p75) recommended output tokens; no new scores were generated.',
            'Upper assumes two attempts for EVERY request, zero cache, peak prices, full max_tokens and UTF-8 bytes+1024 input allowance; engineering envelope, not expected spend.',
            'HOPE is a subset of Eeyore and reused, not additional billed requests. Full-dialogue uses the same all-turn labels.']}
    save(output/'budget.json',result)
    # Persist exact prompt measurements for review and runtime reservation audit.
    from .analysis import csv_write
    csv_write(output/'budget_task_sizes.csv',task_sizes)
    fmt=lambda n:f'{n:,}'
    lines=['# 辅助类人验证：分层1/5 Reference与可读Common-Case（2026-10-17）','',
        '**本轮仅离线准备与测试：正式Judge请求0次，新增评分0项；待用户确认费用后再运行。**','',
        '用户本轮要求优先于旧规划：Eeyore官方三源按来源分层抽取约1/5的合格发布片段作为探索参考；HOPE敏感性仅用抽中的HOPE片段；两侧均以合并后患者turn≥8准入，标注完整会谈。Common-Case每轮独立评价全部accepted患者turn。旧ESC-first8、Emotion9与Static原样保留。','',
        '## 实际工作量','',
        '抽样在≥8患者turn准入之后进行；单位是发布会谈片段，按ESC/HOPE/AnnoMI分层，固定seed=20261017及SHA排名，每层四舍五入取1/5。完整池、未抽中行、source:id_source均保留。此轮不声称代表全池，也不根据JS或方法排名选择扩量/换样本。','', '| 条件/来源 | 会谈 | 送标注的≥8会谈 | 全池患者turn | 送PTC/Valence的患者turn |','|---|---:|---:|---:|---:|']
    lines.extend(f"|{r['group']}|{r['sessions']}|{r['eligible_sessions']}|{r['all_patient_turns']}|{r['eligible_patient_turns']}|" for r in groups)
    lines+=['','PTC/Valence各一次请求/turn；Common-Case一次请求/turn。HOPE、1–8、9–16与full-dialogue复用一次标注，无重复计费。不重生成对话，不改患者/Doctor/PatientHub。','',
        '## 分项预算（人民币）','', '| 范围 | 低估 | 推荐预算 | 上界 |','|---|---:|---:|---:|']
    scope_keys={'PTC / Valence（Agent）':['agent_ptc','agent_valence'],'Common-Case（Agent）':['agent_common_case'],
        'Eeyore reference（ESC+HOPE+AnnoMI）':['reference_ESC','reference_HOPE','reference_AnnoMI'],
        '其中HOPE（已含上行，不另加）':['reference_HOPE']}
    for label,keys in scope_keys.items():
        vv=[sum(scenarios[s]['parts'][k]['cost_cny'] for k in keys) for s in scenarios]
        lines.append(f'|{label}|'+ '|'.join(f'¥{v:.2f}' for v in vv)+'|')
    lines.append('|总费用（HOPE仅计一次）|'+'|'.join(f"¥{scenarios[s]['total']['cost_cny']:.2f}" for s in scenarios)+'|')
    lines+=['','| 场景 | 请求数（含重试） | input tokens | output tokens | cache hit / miss tokens |','|---|---:|---:|---:|---:|']
    for s,sc in scenarios.items():
        t=sc['total'];lines.append(f"|{s}|{fmt(t['requests'])}|{fmt(t['input_tokens'])}|{fmt(t['output_tokens'])}|{fmt(t['cache_hit_tokens'])} / {fmt(t['cache_miss_tokens'])}|")
    lines+=['',f"实际生成的 {len(task_sizes):,} 个prompt全部离线分词：Qwen代理input共 {sum(r['proxy_tokens'] for r in task_sizes):,}，单请求中位 {median(r['proxy_tokens'] for r in task_sizes):.0f}，最大 {max(r['proxy_tokens'] for r in task_sizes):,}。每条长度见 budget_task_sizes.csv。",'',
        '## 计费和校准假设','',
        '冻结价格：deepseek-flash每百万tokens，高峰 cache hit ¥0.04 / miss ¥2 / output ¥8；非高峰 ¥0.02 / ¥1 / ¥4。沿用项目冻结表，不以当前网页价格替换。',
        f"历史实测cache hit比例 {observed_hit:.2%}；低估用该比例（最多75%）、非高峰、无重试；推荐预算按零cache收益、高峰、10%重试余量。上界按每题2次、零cache、高峰、输出全上限、input取UTF-8字节数+1024/请求。上界是保守工程包络，非预计支出。",'',
        '| 历史no-think账本 | 记录数 | input | output | cache hit | cache miss |','|---|---:|---:|---:|---:|---:|']
    for name,h in history.items():
        lines.append(f"|{name}|{h['requests_with_usage']}|{fmt(h['prompt_tokens'])}|{fmt(h['completion_tokens'])}|{fmt(h['prompt_cache_hit_tokens'])}|{fmt(h['prompt_cache_miss_tokens'])}|")
    for domain,f in factors.items():
        lines.append(f"\n{domain}代理→DeepSeek校准：n={f['n']}，p10={f['p10']:.3f}，median={f['median']:.3f}，p90={f['p90']:.3f}。")
    lines+=['',f"新版输出预算：PTC {out_recommended['ptc']} / Valence {out_recommended['valence']} / Common-Case {out_recommended['common_case']} tokens/请求（推荐）；Common-Case低估250；硬上限64/64/2048。Valence与新版证据schema尚无实测，不能把预算先验当实测用量。",'',
        '详尽分项请求、input/output、cache与价格在 budget.json；历史账本、tokenizer、输入、GT、代码均保存SHA。无失败删样本或按结果改reference/GT/阈值。','',
        '## 执行与状态','',
        '已准备冻结GT（7主项＋3背景＋3补充）、Eeyore source/id_source/片段簇清单、匿名单turn请求、1–3片段证据与排版归一化定位、断点续跑、双次尝试上限、request/response/usage/cache/费用账本。需要显式 --execute 和 --budget-cny 才可访问API。预算缺失或哈希/模型漂移会拒绝运行。',
        '下列命令仅供费用确认后执行；先export DEEPSEEK_API_KEY。入口默认预览。', '', '```bash',
        'export PYTHONPATH=/tmp/baseline_vllm_overlay_20261014:.',
        'PY=/data/zyli/conda/envs/llm-depression/bin/python',
        'ENTRY=runshells/humanlike_validation/auxiliary_v3/run_auxiliary_pilot.py',
        '# 将 BUDGET 替换为用户确认的本批总费用上限（两个实验共享账本）',
        '"$PY" "$ENTRY" run --kinds ptc valence --execute --budget-cny "$BUDGET"',
        '"$PY" "$ENTRY" run --kinds common_case --execute --budget-cny "$BUDGET"',
        '"$PY" "$ENTRY" report', '```', '',
        '在本机依赖环境下具备本轮1/5 reference运行条件；正式运行仍待费用确认。未发正式API请求，未做付费smoke或人工双语语义验证。单病例、多源片段、重复source ID、语言差异与R02生成协议偏离须保留为解释边界。',
        '结果分别输出Eeyore/HOPE抽样参考、turn1–8逐位置距离与均值、9–16双方n_t、full-session等权分布；Common-Case单独报告Fidelity/Coverage/矛盾/扩展/相关turn比例及各维度，S+C=0为NA。后续合理改善不构成起点冲突。']
    (output/'BUDGET_REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return {'requests':len(task_sizes),'scenarios_cny':{k:v['total']['cost_cny'] for k,v in scenarios.items()},'api_calls':0}
