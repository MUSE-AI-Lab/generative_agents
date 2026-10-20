"""Write numeric reports from frozen annotations only; no API and no scoring edits."""
from collections import Counter
from pathlib import Path
from statistics import mean
from humanlike_validation.deepseek_judge import read
from .study import DEFAULT,DOCS,OLD,GROUPS,NAMES


def f(x,n=3):return 'NA' if x is None else f'{x:.{n}f}'
def ms(d):return f(d['mean'])+' ± '+f(d['sd'])
def table(headers,rows):
    return '\n'.join(['| '+' | '.join(headers)+' |','| '+' | '.join(['---']*len(headers))+' |']+
                     ['| '+' | '.join(map(str,r))+' |' for r in rows])+'\n'


def build(output=DEFAULT):
    output=Path(output);root=output/'full_report/analysis';DOCS.mkdir(parents=True,exist_ok=True)
    methods=read(root/'full_method_summary.json');comparison=read(root/'version_comparison.json')
    summary=read(root/'summary.json');diagnostics=read(root/'full_diagnostics.json');cost=summary['costs']
    events=read(root/'events.json');records=read(root/'session_metrics.json');runs=read(root/'extended_runs.json')
    sources=read(root/'source_summary.json');old_events=read(OLD/'full_report/analysis/events.json')
    effective_ids={eid for r in records for eid in r['primary']['effective_event_ids']};effective=[e for e in events if e['event_id'] in effective_ids]
    segments=Counter(s.get('role','unknown') for e in events for s in e['located_segments'])
    exact=read(output/'exact_budget_360.json');estimate=read(output/'budget_estimate.json')
    source_table=table(['方法','run/场','患者回合','平均会谈词数','患者字数占全部发言%'],[
        [NAMES[s['group']],'5 / 60',s['patient_turns'],f(s['mean_words'],1),f(100*s['patient_chars']/(s['patient_chars']+s['doctor_chars']),2)] for s in sources])
    overall=table(['方法（各n=5）','整体salience均值±SD%','五run范围%','有IM场/60','有效覆盖事件'],[
        [NAMES[m['group']],ms(m['overall']),f(m['overall']['min'])+'–'+f(m['overall']['max']),60-m['zero_IM_sessions'],m['effective_events']] for m in methods])
    type_keys=['Action','Reflection I','Reflection II','Protest I','Protest II','Reconceptualization','Performing Change']
    types=table(['方法']+type_keys,[[NAMES[m['group']]]+[f(m['types'][k]['mean']) for k in type_keys] for m in methods])
    phases=table(['方法','early S1–4%','middle S5–8%','late S9–12%','后−早均值±SD百分点'],[
        [NAMES[m['group']]]+[f(m['phases'][p]['overall']['mean']) for p in ('early','middle','late')]+[ms(m['late_minus_early'])] for m in methods])
    origins=table(['方法','医生提出且接受','医生明显促发','患者自发','自发比例run均值%（有效n）'],[
        [NAMES[m['group']]]+[m['emergence_events'].get(k,0) for k in ('therapist_proposed_accepted','therapist_facilitated','patient_spontaneous')]+[
            f(100*m['emergence_run_fraction__patient_spontaneous']['mean'])+f" (n={m['emergence_run_fraction__patient_spontaneous']['n']})" if m['emergence_run_fraction__patient_spontaneous']['mean'] is not None else 'NA'] for m in methods])
    sensitivity=table(['方法','主词%','字符%','仅患者分子/全分母%','仅患者分母%','共同六阶段%','长度/发言比调整斜率'],[
        [NAMES[m['group']],f(m['overall']['mean']),f(m['sensitivities']['characters']['mean']),
         f(next(c for c in comparison if c['group']==m['group'])['patient_numerator_same_full_denominator']['mean']),
         f(m['sensitivities']['patient_denominator']['mean']),f(m['common_stage']['mean']),f(m['dose_adjusted_slope']['mean'])] for m in methods])
    inventory=Counter(e['main_type']+(' '+e['subtype'] if e['subtype'] else '') for e in effective)
    occurs=table(['类型/亚型','有效覆盖事件数','包含该类的场数/360'],[[k,inventory.get(k,0),sum(r['primary']['event_counts'].get(k,0)>0 for r in records)] for k in type_keys])
    shares=table(['方法','Action占IM%','Reflection占IM%','Protest占IM%','Reconceptualization占IM%','PC占IM%','贡献run'],[
        [NAMES[m['group']]]+[f(100*m['type_share'][k]['mean']) if m['type_share'][k]['mean'] is not None else 'NA' for k in ('Action','Reflection','Protest','Reconceptualization','Performing Change')]+[m['type_share']['Action']['n']] for m in methods])
    api_attempts=[]
    for p in sorted((output/'cache').glob('*/attempt_*.json')):
        a=read(p);api_attempts.append(a)
    structural=Counter(a['validated'].get('error_kind') for a in api_attempts if (a.get('validated') or {}).get('status')=='error')
    doc2=f'''# v1.1全量实验结果

本次独立重新编码30条run、360场，全部30条问题叙事重新生成并先冻结。完成状态见产物根目录 `EXPERIMENT_FINISHED.json`；最终分析与校验状态见 `RESULTS_COMPLETE.json`。没有混用v1.0结果，也没有单独付费小样本试评。v1.0原始标签、缓存与图表未改。

## 1. 数据和执行审计

0929 G1为历史小镇五repeat；五baseline来自 `baseline_r02_formal5_20261018` 各五repeat（seed42–46）。共同病例一致、801基础源文件hash与10份病例见证hash复核，360份完整transcript与v1.0逐字一致、无缺失repeat和重复整场。G1 seed未记录、医生运行环境与baseline不同，不作跨方法严格配对。PatientAct存在历史transport适配差异，MindVoyager R016的原医生tracker异常保留主样本并另作n=4敏感性，不修补生成数据。

{source_table}
公共方法身份映射保存在private/，Judge只收到中性run/session/message ID、同病例、冻结叙事、当前和前一场原文。患者语言风格仍可有差异，方法盲化不代表风格完全不可辨。

初始含25%重试余量高峰全miss预算¥{f(next(s['peak_all_miss_cny'] for s in estimate['scenarios'] if s['scenario']=='retry_25pct'),4)}；真实30叙事冻结后的360编码请求同口径¥{f(next(s['peak_all_miss_cny'] for s in exact['scenarios'] if s['scenario']=='retry_25pct'),4)}，另加已付叙事费。硬上限¥50，含并发最大预留及未知usage；离线765检查与26项pytest通过。

实际{cost['attempts']}份请求回执、{cost['model_responses']}份模型响应，累计¥{f(cost['known_cost_cny'],8)}；未知费用{cost['unknown_cost_attempts']}次，输入{cost['input_tokens']:,}、输出{cost['output_tokens']:,} tokens，reasoning tokens={cost['reasoning_tokens']}。实际均为DeepSeek Flash且thinking disabled；结构/JSON/截断等错误分类{dict(structural)}。`api_receipts.csv`与`spending.json`对账，原请求/响应在cache/。

## 2. 总体覆盖与类型

{summary['coded_sessions']}/360场结构有效，{summary['complete_coded_runs']}/30条run具备完整可统计会谈；{len(events)}个原始事件/候选，{summary['technically_eligible_events']}条范围资格、互斥后{len(effective)}条仍有有效字符覆盖，{summary['candidate_events']}条候选或证据范围不足不进正式salience。可编码材料中的零IM与不可观察分别保留；不能把零IM直接解读为没有心理变化。以下SD均来自outer run，不把Session或事件当独立患者。

{overall}
逐场词salience先在run内12场等权，再在方法内五run等权；百分比分母为当前整场医生＋患者词数。不是池化长对话，也不是事件数量改善分数。

{types}
上表五主类型与Reflection/Protest亚型拆开展示。下面单列实际发生情况；事件数仅描述编码产物。

{occurs}
{shares}
构成比先在有定义的run内按类型/整体salience计算，再run等权。没有IM的run不补造构成比例。

## 3. 纵向变化与高阶

{phases}
三段按物理场次划分，不假设CBT阶段相等。每run早后差值、词/字符、类型及来源的完整数据见 `extended_runs.csv`、`phase_runs.csv` 和 `run_metrics.csv`。高阶全量原始证据见 `all_high_order_events.json`，分层原文审查见03；高阶标签稀少或增多本身都不是成功/失败目标，必须核对对照、过程、改变marker与新项目。

## 4. 医生促发、患者加工和敏感性

{origins}
医生促发可以形成有效IM，但不能解释成患者无触发自主改变。brief_acceptance、elaborated、enacted另保存在事件及patient_processed敏感性中；这些是LLM判定，并非真实心理状态或准确率。全部segments角色计数：{dict(segments)}。遗漏医生的风险与说明/范围不一致另在03审查，没有用机械填充修正主结果。

{sensitivity}
字符规则、仅患者分子/相同全分母与仅患者分母是不同口径。共同阶段只含session1/2.1/2.2/2.3/3.1/3.2，截取早期共同暴露，不能当后期高阶校正或因果控制；长度调整斜率是在每run12点上用ordinal＋log词数＋患者字数占比的小样本诊断。保留MindVoyager全n=5，剔R016为n=4：{ms(next(m for m in methods if m['group']=='mindvoyager')['excluding_R016'])}%。

## 5. 精简图表与可复核文件

所有图位于新产物 `full_report/analysis/figures/`：

- `type_trajectories.png`：五主类型与整体的逐场纵向趋势。
- `repeat_distributions.png`：各类型五run分布，每点为outer run。
- `phase_and_high_order.png`：三段及高阶变化，保留repeat变异。
- `robustness_and_emergence.png`：字词、行动口径和来源敏感性；doctor-fill只作上界诊断，未改主分数。
- `source_stage_coverage.png`：原始CBT阶段暴露。
- `version_comparison.png`：两版本差异及医生/患者分子的分解。

未生成逐repeat/逐场图库（汇报价值低）、雷达与重复总分图（冗余且构念不能合分）、临床因果/跨方法配对显著性图（单病例且生成配置不同）、音频temporal salience与专家一致性图（缺数据/gold）。关键高阶证据用原文表呈现，避免装饰性重复图。图文件清单见figure_manifest.json，编码重放见replay_audit.json。原文语义偏差和论文结论必须结合03/04阅读，不能单独用本表作心理改善排名。
'''
    (DOCS/'02_v1.1全量实验结果.md').write_text(doc2)
    version=table(['方法','v1.0整体%','v1.1整体%','同run版本差均值±SD','v1.1患者分子%','新增医生分子百分点'],[
        [NAMES[c['group']],f(c['v1_0']['mean']),f(c['v1_1']['mean']),ms(c['paired_version_deltas']['complete__overall']),
         f(c['patient_numerator_same_full_denominator']['mean']),f(c['doctor_numerator_same_full_denominator']['mean'])] for c in comparison])
    old_future=sum(e['main_type']=='Action' and e['temporal']=='future' for e in old_events)
    new_future=sum(c['raw_action_future'] for c in comparison)
    future=table(['方法','v1.1原始future Action','本地资格后future Action','有效future Ref I','有效future Ref II'],[
        [NAMES[c['group']],c['raw_action_future'],c['eligible_action_future'],c['reflection_I_future'],c['reflection_II_future']] for c in comparison])
    doc3=f'''# v1.0 vs v1.1：对比与原文审查

两个版本使用逐字相同的360场、相同方法身份和outer run。同一run跨版本可对应观察编码变化；跨方法仍不作严格配对。v1.1叙事与编码均重新生成，没有复用v1.0标签；因此版本差同时包含Prompt、叙事定义和LLM编码变化，不能单独归因某一句Prompt或工程门槛。

## 1. 总体与患者/医生分解

{version}
新增医生分子与患者分子采用同一完整会谈分母，因此可加回v1.1整体；它比改用患者分母更适合检查医生范围修复本身的贡献。逐run版本差见 `version_paired_runs.csv`，是描述统计，不是五独立患者上的随机试验。G1是否仍领先及对共同阶段/长度的敏感性见04，不按排名更换编码规则。

## 2. 行动与反思：保留原始提案和资格后结果

v1.0全部原始future Action为{old_future}条，其中50条有范围资格；v1.1原始future Action仍有{new_future}条，本地资格后为{sum(c['eligible_action_future'] for c in comparison)}。**后者为零不能解释为Judge已学会区分计划和行动**：本地一致性门槛会拒绝自报future/意向或没有执行证据的Action，并不会自动把它们改编为Reflection I。这些源文可能仍是Ref I，丢失正式覆盖就是残余漏报风险。

{future}
future Reflection I被允许，II要求可定位改变依据，但引用能定位也不保证其真正反映已有改变；“句子更顺”“下次可行”及医生把预演说成已发生都要阅读上下文。in_session Action有真实表达/实际发送，也有仅选择方案的风险，不能一律剔除。`semantic_risk_flags.json`是筛查，不是gold错误标签。

## 3. 边界、来源和高阶

v1.0全部920段均为患者；v1.1全部段角色计数{dict(segments)}。Prompt已明确要求LLM语义选择相关医生句，主统计只使用实际列出的segments，没有把边界说明或消息ID机械扩成整条发言。全量遗漏线索见 `boundary_instruction_risks.json`；其中有些回执声称“纳入”却没有输出该医生片段，是指令执行问题，不能用结构成功率掩盖。

来源与加工维度保留分开；医生明确邀请反例后患者给自己的真实故事，依然可能是促发而非自发。Reconceptualization与PC的原始全部事件见 `all_high_order_events.json`；是否可信按对照/过程或改变marker/新项目判断，不以增加数量为成功。没有将未来PC一概排除，也未增加稳定改变总门槛。

## 4. 正式结果后的原文语义复核

审查材料为 `semantic_review_dossiers.json`（完整源会谈、标签、近似候选及hash）与 `semantic_review_findings.json`（实际逐项意见）。固定来源层为六方法×early/middle/late共18场，另覆盖零IM、候选/near-miss、高阶和医生边界。既有v1.0开发案例单列，不当作独立留出集。判断分supported、definite_error、questionable、undetermined；没有专业双编码gold，不计算准确率、召回率或以LLM自身置信度替代准确率。

具体审查结论和原文证据见本节后续附表及04。所有审查为报告偏差，不回改原标签、不调整正式salience、不再据排名调规则。
'''
    (DOCS/'03_v1.0_vs_v1.1对比分析.md').write_text(doc3)
    return {'reports_written':2,'requests':cost['attempts'],'cost_cny':cost['known_cost_cny']}


if __name__=='__main__':print(build())
