"""Compact canonical figures and five reproducible Chinese reports, offline only."""
from collections import Counter
from pathlib import Path
from statistics import mean
import math
import numpy as np

from humanlike_validation.deepseek_judge import read, save
from humanlike_validation.annomi_kokoro.study import GROUPS, LABELS
from experiment_eval.charts.shared.plotting import plt, configure_simplified_chinese_font, save_figure
from humanlike_validation.patienthub_eval import CBT_STAGES
from .scales import DEP, ANX, SCALES, time_value
from .study import DEFAULT, DOCS, verify


def table(headers, rows):
    return '| '+' | '.join(headers)+' |\n| '+' | '.join(['---']*len(headers))+' |\n'+''.join('| '+' | '.join(map(str,row))+' |\n' for row in rows)


def num(x):return 'NA' if x is None else f'{x:.3f}'


def plots(output,a,coverage,manifest,b):
    family=configure_simplified_chinese_font()
    # Droid fallback is CJK-only on this host; retain Latin glyphs explicitly.
    plt.rcParams['font.family']=['DejaVu Sans',family]
    folder=output/'figures';names=[]
    # Selection is written before any figure is rendered.
    selection={'canonical':['01_G1_变化与测量噪声','02_短量表实际时间轨迹','03_八条件分量表变化','04_六方法阶段覆盖'],
               'conditional':['05_六方法症状表达轨迹（仅真实标注后）'],
               'omitted':{'low_value':'无by_repeat与逐run图集','duplicate':'不重复箱图、柱图及同内容PDF/SVG',
                          'insufficient_design':'无人际ICC/AR/因子或显著性排名图；单病例短面板及baseline n=1',
                          'missing_data':'API前无六方法症状曲线；无human reference和baseline量表不造图'}}
    save(output/'figure_selection.json',selection)
    fig,axes=plt.subplots(2,1,figsize=(12,8),constrained_layout=True)
    for ax,scale,title in zip(axes,(DEP,ANX),('抑郁短量表','焦虑短量表')):
        rows=[r for r in a['intervals'] if r['group']=='G1' and r['scale']==scale]
        x=np.arange(len(rows));delta=[r['delta'] for r in rows]
        ax.fill_between(x,[-r['single_draw_noise95_normal_proxy'] for r in rows],[r['single_draw_noise95_normal_proxy'] for r in rows],color='#cbd5e1',alpha=.5,label='单次回答变化的95%噪声近似范围')
        err=[[r['delta']-r['repeat_mean_welch_ci']['lower'] for r in rows],[r['repeat_mean_welch_ci']['upper']-r['delta'] for r in rows]]
        ax.errorbar(x,delta,yerr=err,fmt='o',capsize=3,color='#1d4ed8',label='节点均值变化及测量Welch 95%区间')
        ax.axhline(0,color='black',lw=.7);ax.set_xticks(x,[f'R{i//4+1}\n{r["before"].split("_")[-1]}→{r["after"].split("_")[-1]}' for i,r in enumerate(rows)],fontsize=8)
        ax.set_ylabel('分数变化');ax.set_title(f'G1 {title}：5 outer runs × 4相邻间隔；非临床显著性')
        ax.legend(fontsize=8,loc='upper right')
    name='01_G1_变化与测量噪声.png';save_figure(fig,folder/name);names.append(name)
    fig,axes=plt.subplots(1,2,figsize=(13,5),constrained_layout=True)
    groups=sorted({r['group'] for r in a['nodes']})
    for ax,scale,title in zip(axes,(DEP,ANX),('抑郁短量表','焦虑短量表')):
        for g in groups:
            pts=sorted([r for r in a['nodes'] if r['group']==g and r['scale']==scale],key=lambda r:r['session'])
            x=[];y=[]
            for session in sorted({r['session'] for r in pts}):
                rs=[r for r in pts if r['session']==session]
                x.append(mean((time_value(r['sim_time'])-time_value('20260614-09:30')).total_seconds()/86400 for r in rs));y.append(mean(r['mean'] for r in rs))
            ax.plot(x,y,'o-',label=g,lw=2.5 if g=='G1' else 1.2)
        ax.set_xlabel('模拟起点以来实际天数（每节点5 run均值）');ax.set_ylabel('短量表原分 0–20');ax.set_ylim(0,20);ax.set_title(title+'：session 2/4/6/8/10');ax.legend(ncol=4,fontsize=8)
    name='02_短量表实际时间轨迹.png';save_figure(fig,folder/name);names.append(name)
    fig,axes=plt.subplots(2,2,figsize=(12,9),constrained_layout=True)
    for ax,scale in zip(axes.flat,SCALES):
        for i,g in enumerate(groups):
            rs=[r['endpoint_change'] for r in a['runs'] if r['group']==g and r['scale']==scale]
            stat=next(r['endpoint_change'] for r in a['groups'] if r['group']==g and r['scale']==scale)
            center=stat['mean'];ci=stat['ci95']
            ax.scatter(np.full(len(rs),i)+np.linspace(-.12,.12,len(rs)),rs,s=16,color='#94a3b8')
            ax.errorbar(i,center,yerr=[[center-ci['lower']],[ci['upper']-center]],fmt='o',color='#1d4ed8',capsize=3)
        ax.axhline(0,color='black',lw=.7);ax.set_xticks(range(len(groups)),groups);ax.set_ylabel('末次 − 首次（各量表原分）')
        ax.set_title(scale+('\nT0→S12' if scale in SCALES[:2] else '\nS2→S10')+'；每组outer n=5')
    fig.suptitle('八条件描述性变化：点为run，区间为outer-run均值95% t区间；不作条件显著性检验')
    name='03_八条件分量表变化.png';save_figure(fig,folder/name);names.append(name)
    stages=CBT_STAGES
    matrix=[]
    for g in GROUPS:
        rs=[r for r in coverage if r['group']==g];n=len({r['run_alias'] for r in rs})
        matrix.append([sum(r['stage']==s for r in rs)/n for s in stages])
    fig,ax=plt.subplots(figsize=(12,4.8),constrained_layout=True);im=ax.imshow(matrix,cmap='Blues',vmin=0,vmax=2)
    for i,row in enumerate(matrix):
        for j,v in enumerate(row):ax.text(j,i,f'{v:g}',ha='center',va='center')
    ax.set_xticks(range(len(stages)),stages,rotation=35,ha='right');ax.set_yticks(range(6),[LABELS[g]+(' (n=5)' if g=='G1' else ' (n=1)') for g in GROUPS])
    ax.set_title('六方法实际CBT阶段覆盖：每outer run的平均场数；非症状分数')
    fig.colorbar(im,ax=ax,label='场数/run');name='04_六方法阶段覆盖.png';save_figure(fig,folder/name);names.append(name)
    # B is intentionally empty before approval. Only real, validated annotations qualify.
    if b and b['annotations'] and (output/'observer_domain_rows.csv').is_file():
        import csv
        from .comparison import SYMPTOMS
        rows=list(csv.DictReader((output/'observer_domain_rows.csv').open(encoding='utf-8-sig')))
        if any(r['intensity'] for r in rows):
            fig,axes=plt.subplots(3,3,figsize=(15,11),constrained_layout=True)
            for ax,domain in zip(axes.flat,SYMPTOMS):
                for g in GROUPS:
                    x=list(range(1,13));y=[]
                    for session in x:
                        valid=[float(r['intensity']) for r in rows if r['group']==g and r['domain']==domain and int(r['ordinal'])==session and r['intensity']!='']
                        y.append(mean(valid) if valid else np.nan)
                    ax.plot(x,y,'o-',label=LABELS[g],ms=3)
                ax.set_ylim(-.1,3.1);ax.set_title(domain);ax.set_xlabel('Session（可观察domain原分0–3）')
            axes.flat[0].legend(fontsize=7);name='05_六方法症状表达轨迹.png';save_figure(fig,folder/name);names.append(name)
    save(output/'figure_manifest.json',{'generated':names,'selection':selection,'new_api_calls':0})
    return names


def report(output=DEFAULT,docs=DOCS):
    output,docs=Path(output),Path(docs);manifest=verify(output)
    a=read(output/'scale_analysis.json');budget=read(output/'budget_estimate.json');coverage=read(output/'coverage.json')
    from .comparison import analyze
    b=analyze(output)
    for path,expected in a['source_hashes'].items():
        from humanlike_validation.deepseek_judge import sha
        if sha(path)!=expected:raise ValueError('scale source changed: '+path)
    names=plots(output,a,coverage,manifest,b);docs.mkdir(parents=True,exist_ok=True)
    def put(name,text): (docs/name).write_text(text,encoding='utf-8')
    rootrel='../../../../humanlike_outputs/psychological_dynamics/0929_r02_20261018/'
    common_note='本实验是 Psychological Dynamics 的抑郁领域改编（inspired），不是完整复现官方 PsyDyBench。0929 为同一病例的随机运行路径；无匹配真人参照，不能证明真人病程等效。'
    put('README.md',f'''# Psychological Dynamics-inspired 纵向心理状态验证

2026-10-18（北京时间）。代码、离线测试、数据预检、A零API分析和B真实任务dry-run已实现。B当前有 {b['annotations']}/120 场原始标注记录；未批准前不执行付费推理。本轮未运行新仿真、未改患者Agent、CBT或量表机制。

{common_note}

实验A使用0929全8条件×5 outer runs的自评量表，拆开测量噪声、人内轨迹与条件响应；实验B冻结G1五run和五个R02单run的120场已有对话，使用同一方法盲化观察器，每场一次结构化请求。

- [实现与数据审查](01_实现与数据审查.md)
- [0929纵向动力学结果](02_0929纵向动力学结果.md)
- [六方法统一对比设计](03_六方法统一对比设计.md)
- [DeepSeek费用预估与运行计划](04_DeepSeek费用预估与运行计划.md)
- [独立产物目录]({rootrel}manifest.json)：tasks、private source_map、coverage、budget、scale CSV/JSON和figures；既有输入只读。

入口：`runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py`。使用 `/data/zyli/conda/envs/llm-depression/bin/python`。

```bash
# 默认输出已准备，禁止重复prepare覆盖
python runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py verify
python runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py dry-run
python runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py scales
python runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py report
# 新包另选 --output；prepare只离线构建，--budget-cny可配置且冻结
```

只有用户另行明确批准后才可使用 `run --execute`。`run`不带该参数也是dry-run，不导入API客户端、不读取key。断点续跑保留有效和两次耗尽错误；无法确定是否计费的中断按预留上限记账，不自动重复无限请求。

输出图限定四张：G1噪声、短量表实际时间轨迹、八条件各量表变化、六方法阶段coverage。标注后才能生成第五张症状图。未生成by_repeat（汇报价值低）、重复箱/柱图（内容重复）、ICC/AR/显著性排名（设计不满足）、human-reference或baseline量表曲线（字段缺失）。
''')
    stages=manifest['stages_by_group']
    cv_rows=[]
    for g in GROUPS:
        rs=[r for r in coverage if r['group']==g]
        cv_rows.append([LABELS[g],len({r['run_alias'] for r in rs}),len(rs),sum(r['patient_turns'] for r in rs),len(stages[g]),','.join(s for s in CBT_STAGES if s not in stages[g]) or '无'])
    question_rows=[[s,len(v),len(next(iter(v.values()))),'过去一周' if s in (DEP,ANX) else '各自原题回顾窗'] for s,v in a['audit']['question_versions'].items()]
    put('01_实现与数据审查.md',f'''# 实现与数据审查

{common_note}

实现范围为 `humanlike_validation/psychological_dynamics/`（scales、observer、study、runner、comparison、report）和独立CLI、测试。复用 `experiment_eval.loader.load_records` 的完整K、条目和汇总重算校验，`trajectory_metrics`、`delta_ci`、Welch和descriptive统计；绘图复用shared Matplotlib配置。B复用 `annomi_kokoro.study.simulated` 已核验的PatientHub输入/source_map，并用 `baseline_inputs.study.load_study(include_real_quality_issues=True)` 校验R02已提交会谈与原生accepted ledger。

A只选择 `results/experiment_data/reports/repeat-*0929*summary.json` 的40份汇总，不将旧batch summary、followup或测量repeat误作额外run。共 {len(a['nodes'])} 个量表节点（200×2短量表＋80×2长量表）、3600次整表重测。3600个scored和3600个answered原始文件实际存在并留hash；共享loader按reviewed总分/条目重算。原始scored与reviewed汇总有 {len(a['audit']['raw_vs_reviewed_differences'])} 处差异，保留在 `scale_raw_reviewed_discrepancies.csv`；沿用已有reviewed值，不更改旧评分或偷偷用raw替换。所有量表节点和条目保存在独立 `scale_nodes.csv`、`scale_repeats.csv`，原始答题/评分/summary/metadata/manifest逐字节冻结到 `raw/scale_sources.zip`，附路径与hash索引及 `scale_manifest.json`；不覆盖旧源。历史绝对前缀仅作路径解析，不改原manifest。

''' + table(['量表','题干版本','答题条目数','回顾窗'],question_rows)+f'''
短量表逐文件题干一致、5题0–4，总分0–20；分别测频率、强度、活动参与、事务与社交干扰。二者允许探索性同run关系；并未建立临床常模或纵向测量不变性。长量表只在T0/S12，绝不与短量表拼曲线。

PHQ答题文件有第10项功能干扰附加问题，PHQ-9总分严格只计前九题；不把10个回答当10题总分。已核对 {a['audit']['repeat_metadata_files']} 个repeat metadata与 {a['audit']['frozen_bundle_manifests']} 个冻结snapshot manifest，时间、触发节点与已验证快照标志匹配。未恢复或启动任何快照推理。

reviewed 是项目现有评分口径的名称，包括明确数字答复覆盖LLM item score，不表示独立临床人工金标准。本实验仅复用并核对该口径。

''' + table(['方法','outer runs','Session','患者turn','实际阶段数','未覆盖的12阶段'],cv_rows)+f'''
G1五run每条均12场。R02五法各一个R02 run，全部能按同一症状表达协议比较；没有与G1同构的量表轨迹，禁止使用其内部状态替代或给方法排名。全部保留短会谈，不用turn下限删掉AnnaAgent等数据。baseline的多Session不是独立患者。

R02阶段重复使Patient-Ψ缺session4.4，RoleplayDoh及PatientAct缺session4.3/4.4。RoleplayDoh第4场起check后端有修订且保留前缀，是混合backend历史路径；不能把差异归为患者架构净效应。真实 `treatment_completed`、Doctor/Patient quality和termination见 `private/native_run_audit.json`、`coverage.json`。医生协议、停止规则、场景、底座及路由均存在混杂。

0929 G2/G3/G5/G9的session测量可能是虚拟触发节点，不等于CBT暴露；G1/G4场景不同、G6为支持性咨询、G7记忆阻断仍有保留渠道。记录每组实际时间与斜率，不做因果净疗效推断。

盲化只移除元数据身份；自然对话本身可能暴露协议风格，不能保证观察器无法推测。任务仅发送当前doctor/patient消息和同run上一场原文及相隔天数，无方法、内部状态、最终量表、未来对话、profile或已生成观察器结论。包外private保存身份/消息映射；任何证据必须来自当前患者原话。

新结果、任务和缓存均位于独立目录；原0929、R02及所有旧评价未写入。本轮API 0、仿真0。新增测试覆盖测量噪声、时间轴、症状三状态、精确证据、盲化、缺失处理、预算与缓存恢复；测试明细见产物 `offline_test_results.txt` 和 `offline_validation.json`。

扩展回归发现原有 `test_baseline_evaluation_inputs.py` 两项fixture失败：当前五方法配置路由不一致，而旧scripted fixture要求shared route hash完全相同。相关配置/loader在本轮开始前已有修改，本轮没有改动；单独运行旧测试也可复现。真实R02的已提交manifest/accepted transcript读取预检通过。此问题单列保留，不能声称整个项目回归全绿，也不为本实验放松数据完整性检查。
''')
    summary=[]
    for g in sorted({r['group'] for r in a['runs']}):
        cells=[next(r for r in a['groups'] if r['group']==g and r['scale']==s) for s in SCALES]
        summary.append([g]+[num(c['endpoint_change']['mean']) for c in cells]+[f"{cells[2]['n_runs_decreasing']}/5",f"{cells[3]['n_runs_decreasing']}/5",f"{cells[2]['intervals_beyond_repeat_mean_noise']}/20",f"{cells[3]['intervals_beyond_repeat_mean_noise']}/20"])
    g1=[r for r in a['groups'] if r['group']=='G1'];cross=[r for r in a['cross_scale'] if r['group']=='G1']
    noise=[[r['scale'],num(r['pooled_single_measurement_noise_sd']),num(r['mean_run_sd']),num(r['mean_noise_adjusted_run_sd']),r['n_monotone_nonincreasing_runs'],num(r['mean_endpoint_rebound']),f"{r['intervals_beyond_single_draw_noise_proxy']}/{r['intervals']}"] for r in g1 if r['scale'] in (DEP,ANX)]
    per_run=[]
    for r in a['runs']:
        if r['group']=='G1' and r['scale']==DEP:per_run.append([r['outer_repeat'],num(r['endpoint_change']),num(r['slope_per_simulation_day']),num(r['range']),num(r['detrended_rms']),r['direction_reversals'],num(r['endpoint_rebound_from_nadir'])])
    put('02_0929纵向动力学结果.md',f'''# 0929自评量表纵向动力学（零API）

{common_note}

分析单位为40条outer运行路径，8条件各5run；单节点10次PHQ/BDI或5次短量表回答只估计测量波动。下表长量表为T0→S12（约33–35.5模拟天），短量表为S2→S10；负值表示该测量原分下降，不等于真人临床改善。两种时间跨度不能直接比较。

''' + table(['条件（n=5）','ΔPHQ-9','ΔBDI-II','Δ抑郁短量表','Δ焦虑短量表','抑郁下降run','焦虑下降run','抑郁相邻变化超均值噪声','焦虑相邻变化超均值噪声'],summary)+'''
测量噪声按每节点重测sample SD记录；组级单次噪声SD为各节点方差的等权均值开方。相邻节点均值差用共享Welch t区间（假定冻结节点重测间独立）；区间不含0仅标为超出已观测均值噪声，不是治疗显著性检验、不做20次比较的发现率宣称。另用1.96×sqrt(sd_before²+sd_after²)展示单次回答差值噪声近似，不能与均值误差混用。零经验方差不代表确定无误，5次重复估方差仍很不稳。

''' + table(['G1短量表','单次测量噪声SD','5节点run SD均值','粗略扣均值误差后SD','单调下降run数/5','末次离最低点反弹均值','超单次噪声间隔'],noise)+f'''
G1的抑郁短量表均值变化−1.04，焦虑−1.00；PHQ-9−1.76、BDI-II−3.18。抑郁相邻变化只有4/20、焦虑5/20超出重测均值噪声，说明不能逐点把所有小起伏当真实变化。抑郁4/5、焦虑5/5路径不满足单调不增，保留观测反弹但不将其全部认定为潜在状态改变，未强制CBT每次改善。完整逐run动态指标如下（抑郁短量表）：

''' + table(['outer repeat','S10−S2','分/实际天趋势','range','去趋势RMS','方向反转次数','末次反弹'],per_run)+f'''
斜率分别按实际sim_time和Session顺序计算；波动含sample SD、相邻变化RMS、去趋势RMS、最大向上跳变和历史最低点后的最大反弹。`noise_adjusted_sd_exploratory`为sqrt(max(0, observed sample variance − mean(sd_node²/K)))，仅是测量独立假定下的粗诊断，不是潜在临床状态模型。跨run基线中心化轨迹RMS距离见CSV，不把10个run-pair当10名独立患者。

条件响应：G1/G4/G6短量表描述性下降较明显；G7接近平、G9短量表上升；G2/G3/G5仍有波动及部分下降。长量表和短量表的条件顺序并不完全一致，且G4抑郁短量表均值下降大于G1，不能声称G1全面优于所有控制。图中outer-run均值95% t区间仅描述同病例路径间离散性；未计算方法疗效p值。

跨量表：G1五run中，首尾PHQ/BDI方向一致 {sum(r['long_delta_direction_agrees'] for r in cross)}/5，抑郁/焦虑短量表首末方向一致 {sum(r['short_delta_direction_agrees'] for r in cross)}/5。G1短量表run内中心化相关为 {', '.join(num(r['short_within_run_centered_r']) for r in cross)}；去实际时间线性趋势后为 {', '.join(num(r['short_detrended_r']) for r in cross)}。每run只有5节点/4差值，相关不稳且受相同方法和重叠一周回顾窗影响，不能当临床效度通过。每run差分相关及全8组方向一致性见 `scale_cross_consistency.csv`；未池化Session计算p值。

''' + ''.join(f'![{n}]({rootrel}figures/{n})\n\n' for n in names[:3])+'''
未生成：逐run展开图（价值低）、同结果箱/柱图（重复）、AR/人际ICC/显著性排名（单病例短面板不满足）、human reference与baseline量表轨迹（无数据）。现有结果支持有限的生成路径响应与测量收敛，不能据此宣称临床病程真实。
''')
    put('03_六方法统一对比设计.md',f'''# 六方法统一对话观察器设计

{common_note}

两种测量分开命名：**0929 self-reported scale trajectory** 与 **dialogue-observed symptom trajectory**。后者不是PHQ-9真值、不是内部状态排序，也不是新的量表问答。冻结120场，一场一次结构化DeepSeek请求（含10个域），不逐句请求。

观察九类抑郁症状表达：低落、兴趣愉悦、睡眠、精力、食欲、无价值/自责、注意决策、精神运动、死亡自伤；另记功能干扰，后者不混入九域均值。present=有当前/近期证据，intensity 1/2/3为局限/较强或有影响/强烈广泛影响的表达；denied=明确否认，0；insufficient=证据不足，null。未提及不是0。强度是语言表达的操作化编码，不能替换PHQ的两周频率等级。

每项必须有state、intensity、temporal_scope、evidence、rationale。present/denied引用当前患者1–3个精确原文片段（每条≤120字）；只谈历史、假设、时间不清、医生建议或未来计划均不能充当当前症状。上一场原文只用于语义解歧；观察器不收到已生成标签。固定prompt不依据方法成绩调整。schema/逐字引用验证只能保证格式与出处，不能保证临床语义正确；正式标注后需要盲化人工审阅证据与缺失，当前没有独立reference准确率。

核心输出按domain保留present/denied/insufficient/error/pending，报告每Session可观察域和每run有效相邻对数。相邻变化只在相邻Session都有证据的相同域上计算，不跨缺失连接；单域轨迹为主。九域全观察才给严格均值，>=3共同域的均值变化仅探索且列出域名单，禁止用不同可观察域均值制造改善。

波动、反弹、平滑、机械改善均从同域相邻变化诊断：绝对步长、平坦比例、向下步比例、向上反弹、连续方向反转和恒定负步长。恒定/单调标志不是人类有效性判定；没有human阈值，不硬分“正常/异常”。G1五run先各自计算再等权汇总，baseline n=1只描述。函数和测试支持标注缺失/传输错误分开统计。

共同阶段敏感性：所有方法交集为 {', '.join(manifest['shared_stages'])}。重复阶段先在run内按domain汇总，保留实际重复场数；相邻共同阶段变化要求同域在该阶段全部重复场都有证据。主结果按原始1–12 Session，敏感性按共同CBT阶段；阶段推进本身不作症状改善。不截掉baseline真实停留，不把同场多turn作更多患者。

G1收敛性：在S2/4/6/8/10核对真实sim_time后对齐；选择全部五节点均可观察的固定domain集合，至少3域才计算与抑郁短量表的相关/去趋势/差分相关，否则报告证据不足。不调参追求一致，不把自评作为独立临床gold，不据五点相关给显著性结论。

当前B标注记录 {b['annotations']}/120，所有真实observer输出仍待批准后产生。五个baseline均可比较**对话症状表达**；均不能比较同构自评量表、架构净疗效或基于独立患者的统计排名。

![阶段覆盖]({rootrel}figures/04_六方法阶段覆盖.png)

已核查PatientHub、Valence、PTC、Common-Case、PSYCHE和AnnoMI旧指标；构念/时间单位/隐藏信息不符合该观察器定义，精确可复用的observer标签为0。复用原文、source_map、账本、价格、缓存机制与统计基础设施，不为不同构念复用旧分。正式障碍为用户批准、观察器语义校准/人工审查、后端版本稳定；多run baseline与人类锚属于更强研究结论的设计缺口。
''')
    recommended=next(s for s in budget['scenarios'] if s['scenario'].startswith('recommended') and s['tier']=='peak' and s['cache_hit_fraction']==0)
    price_rows=[[r['label'],r['outer_runs'],r['requests'],r['input_tokens'],r['output_tokens'],num(r['peak_all_miss_cny'])] for r in budget['per_method']]
    scen_rows=[[r['scenario'],r['requests'],r['input_tokens'],r['output_tokens'],r['tier'],r['cache_hit_fraction'],num(r['cost_cny'])] for r in budget['scenarios']]
    put('04_DeepSeek费用预估与运行计划.md',f'''# DeepSeek费用预估与运行计划（尚未执行）

本轮新付费API请求0，新增仿真0，实验A费用¥0。B为真实120场冻结任务，不是笼统按平均长度报价；G1五run60次，五baseline各12次。已处理：3600次整表重测、120场transcript完整性/阶段审查和每个实际请求token构建；仍待API：120场×10域，精确observer有效缓存0。

2026-10-18核对[DeepSeek官方价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)：`deepseek-flash`，页面版本DeepSeek-V4.1-Flash-1017；每百万输入hit/miss/输出，高峰¥0.04/2/8，闲时¥0.02/1/4。价格与本地 `data/deepseek_pricing.v1.json` 一致，独立冻结pricing快照；actual returned model首个批准请求后固定，若变化立即停。返回的model字符串稳定也不能保证别名背后权重永不更新，保留这一限制。不在本轮探测API版本。

输入按实际system＋当前会谈＋上一场完整会谈计算，实际120个请求完整保存在 `requests.json`。本地Qwen tokenizer仅CPU分词，不加载权重；主分析环境缺少tokenizers时调用已存在easysteer Python执行批量本地分词，不安装包或启动模型。用 {budget['calibration']['n']} 条真实同域PatientHub no-think回执校准（DeepSeek/Qwen输入中位比 {budget['calibration']['median_ratio']:.4f}、P90 {budget['calibration']['p90_ratio']:.4f}）。tokenizer及每条校准回执保存hash。输出按十域完整JSON、实际患者文字构造证据长度样例分词，属于长度规划，**未进行真实标注**；建议估算留25%重试余量。新观察器无实测output，因此给max_tokens边界。

''' + table(['方法','outer runs','首轮请求','估计input tokens','规划output tokens','高峰全miss ¥'],price_rows)+f'''
推荐保守预算：高峰全miss含25%重试余量 **¥{recommended['cost_cny']:.3f}**。完整场景如下，100%缓存命中只是理论下界；不承诺不同session正文会命中，主报价一律全miss。服务端prompt缓存与本地已完成任务缓存不同：后者精确命中时0请求，前者只影响输入价格。

''' + table(['情景','请求预算','input','output','时段','hit比例','费用¥'],scen_rows)+f'''
最多两次尝试/场（120→240次），SDK隐式重试关闭；格式失败重试相同请求，不添加可变纠错prompt破坏预算/方法一致性。max_tokens=4096包含全部completion；no-think异常或模型身份变化立即停。推荐25%为期望余量，不是保证成功率。

硬预算 **¥{budget['hard_budget_cny']:.2f}** 可prepare时配置，执行可下调、不可自动上调。共享PatientHub `Budget` 每次按UTF-8消息字节数＋1024的保守token上界、全miss高峰及max_output先预留，叠加已结算和inflight；输入相同情况下全两次字节预留边界约 **¥{budget['reservation_bound_all_first_payloads_two_attempts_cny']:.3f}**。达到cap则停而非继续请求，账单未知的断线/进程崩溃按预留上界入账。硬预算只在冻结费率/服务端实际token不超过保守边界的条件下成立；检测到超预留或模型变化立即停并保留证据，不声称约束第三方任意更价。实际费用用共享 `modules.model.api_cost.calculate_cost` 和usage hit/miss/output回执计算，reasoning不重复加费。现有计价器未实现法定节假日例外，可能保守按高峰计算，未改全项目机制。

并发上限4（可下调），任务已含过去原文、没有前一观察器标签依赖，可独立执行。按未测新任务15–60秒/请求规划，首轮约{budget['time_plan']['base_wall_minutes'][0]:.1f}–{budget['time_plan']['base_wall_minutes'][1]:.1f}分钟，含25%重试约{budget['time_plan']['with_25pct_retries_minutes'][0]:.1f}–{budget['time_plan']['with_25pct_retries_minutes'][1]:.1f}分钟，另计排队。历史同域单请求P50 {budget['time_plan']['historical_request_latency_p50_s']:.1f}秒、P90 {budget['time_plan']['historical_request_latency_p90_s']:.1f}秒，仅作参照。无需GPU。

每次调用前落request，返回后先落完整response、usage与时间，再校验schema/引文。按task/request hash、全局实际Judge fingerprint和源文件hash复用；单owner文件锁避免双进程重复花费。中断后先恢复已落原响应，不再请求；失败尝试也计数，耗尽两次保留error。预算孤儿预留保守收费，可能高估而停早；不能因未知账单记0放宽上限。原文/请求/回执含敏感病例表达，只存本实验独立cache，不记录API key。

正式运行仍须用户明确批准。批准后可执行：

```bash
# 以下本轮没有执行；需要用户确认费用与外发范围后才运行
python runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py run --execute --budget-cny 15 --workers 4
python runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py analyze
python runshells/humanlike_validation/psychological_dynamics/run_psychological_dynamics.py report
```

阻碍分层：推理执行阻碍为尚未批准；语义可信度需要盲化人工核验/校准；临床/人类有效性强结论还缺独立真人锚、更多病例及baseline独立重复。当前不能通过多Session或已有LLM自评补足这些缺口。
''')
    return {'documents':5,'figures':names,'new_api_calls':0,'observer_annotations':b['annotations'],
            'recommended_peak_all_miss_cny':recommended['cost_cny']}
