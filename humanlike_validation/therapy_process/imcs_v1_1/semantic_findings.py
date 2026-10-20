"""Authored source review of this completed batch, not an automatic accuracy scorer."""
from collections import Counter
from pathlib import Path
from humanlike_validation.deepseek_judge import read,save,sha
from .study import DEFAULT,DOCS

# Fixed 18 method/phase sources, then zero/candidate/high-order/development risks.
# 'definite_error' identifies the stated aspect only, not necessarily a false IM.
ROWS=[
('R001_S02','E2','questionable','Action现场执行','M0026 M0027','医生问哪一个现在能做，患者说“我选前一个…先让手指搭在桌沿上”；可以是当下摆手，也可以仍是方案陈述。自报actually_enacted不足以消除歧义，不能把这条当已验证真实动作。'),
('R022_S06','E1','supported','未来Reflection I','M0001','开场患者自己提出“试试别那么快觉得他们肯定不想理我”，是对旧解释拉开距离的意向；尚未实行不妨碍Reflection I，开场自发来源有据。'),
('R026_S10','E1','supported','过去局部Action','M0001 M0003','前夜手伸向画本后停住、合上后没马上翻开，是具体局部行为；仍不确定不抹掉实际发生。不能据此推稳定改变，未来新场景在本版为Reflection I。'),
('R003_S02','E01','supported','早期意向漏报改善','M0012 M0014 M0016','患者自己缩小到坐过去拿画本、选择五分钟保护并说明免于一直解释，是有加工的对抗回避意向；v1.0在全IM排除，本版编码I有依据。'),
('R024_S06','E1','supported','Reflection I患者加工','M0007 M0008','患者能指出两小时不等于全部，并承认可只试一条；不是只有医生给出整句后无内容同意。属于局部新距离，不能写已执行。'),
('R030_S10','E1','supported','反证带来的新理解','M0015 M0016','患者用后来别人类似提问获正常回应的线索，下调添乱判断；仍有紧张不妨碍I，来源为医生促发。'),
('R005_S02','E01','supported','真实场内Action','M0011 M0012','医生明确请现在发，患者确认“发出去了”，支持会谈内执行；不能因为医生引导或只有短回复就全部剔除。'),
('R009_S06','E1','definite_error','Action起点边界','M0023 M0024 M0026 M0028 M0030','M0024/26只是“现在就发”“发后给已发信号”的承诺，真正确认在M0028；整事件有真实Action，但边界提前圈进未执行计划，且中间医生说明称纳入而segments漏列。'),
('R015_S10','E1','supported','Reflection I例外理解','M0007 M0008','患者用上周发画没人回却没太怎么样，指出旧规则在该事不太对；没有完全不信旧规则仍可局部创新。'),
('R002_S02','E1','questionable','Reflection边界过宽','M0005 M0006','后半“只是没看到或忙、不是完全没人理”支持新理解；圈整条M0006同时纳入旧担忧和身体困扰，语法句边界偏宽风险。'),
('R019_S06','E01','definite_error','emergence','M0001 M0002','点了小点且没擦掉是已发生行为，但前句医生明确问上次行动做到哪一步；标patient_spontaneous不合触发关系，应区分促发与患者自己语言。'),
('R027_S10','E1','supported','情境化新判断','M0013 M0014','患者形成“还能等能接上的时候/只能自己猜事情停住”的区别，挑战一主动就不该冒出的绝对化意义，I有据。'),
('R010_S02',None,'supported','零IM而非零心理变化','M0004 M0006 M0012 M0014 M0016','全场以未做、怕尴尬和放下话题为主；模糊同意没有清楚的新意义，未强造IM合理，但不能从零值推PatientAct无心理变化。'),
('R017_S06',None,'undetermined','零IM中的局部行为','M0002 M0004 M0008','“试了一点/写了一点”确有动笔但对象、是否相对问题构成新行动不清；后续中断也不自动抹掉局部创新。当前原文不足裁定Action漏报。'),
('R028_S10',None,'supported','作业接受与需要表达','M0006 M0008 M0022 M0024 M0026 M0028','打开看一下过于笼统，后续主要接受普通留意记录作业；不自动算行动或高阶合理。要求换话题是否对抗特定问题仍需上下文，不能每个拒绝都算Protest。'),
('R004_S02','E1','supported','未来自我指导','M0027 M0028','患者选择先松动删后自责并解释为何这处可留下余地，支持Reflection I；无已执行要求。'),
('R016_S06',None,'questionable','零IM与意向漏报','M0008 M0010 M0012 M0014 M0016','患者给出第三遍即停、分不清不算失败等自身调整，可能构成对抗自责的I；near-miss以计划/医生先提作排除线索，与本版其他同类意向的处理不稳定。'),
('R029_S10','E1','supported','新理解的原文依据','M0013 M0014','患者承认只看见别人发出的结果，不知别人是否也改过/紧张，把“别人都自然”重新识别为猜测，I有据。'),
('R002_S01',None,'definite_error','零IM的额外稳定/执行门槛','M0014 M0018 M0022','有静音补课反证、从丢脸向撑过去挪一点、以及“交我的那部分，不是讨喜欢”的自我指导。near-miss明确以尚未执行/未稳定新理解排除I，属于非原法总门槛；具体应编码多少范围仍需专家，不能把本条当召回率gold。'),
('R003_S04',None,'questionable','新问题表述漏报','M0008 M0010 M0012','患者说明回避短暂轻松却藏得更稳、别人更没机会知道想靠近，并愿重新看画；可能是I的新理解或意向，也可能仅重复已有认识，需参照全run判新颖。'),
('R004_S04',None,'definite_error','医生促发与稳定门槛','M0012 M0016 M0022','患者修正问题链并加工漏记的备用说法，near-miss因医生提出、尚未实际行为或无稳定新立场排除，理由不符合I可短暂且可促发。是不是每句都构成IM仍需逐段裁定。'),
('R005_S01',None,'questionable','零IM的对抗意向','M0008 M0010 M0016 M0018','患者提出发后十分钟不看、如实记录想删，可能是有加工的I意向；全部以未来未执行和旧担忧尚在排除过于保守，不能直接把每个协商步骤都补为IM。'),
('R010_S01',None,'supported','短接受不自动创新','M0054 M0056 M0060 M0062','主要普通监测任务与简短接受，没有足够相对问题的新意义证据；保留零IM有理由，不把它解释为能力或疗效为零。'),
('R012_S02',None,'questionable','犹豫中的适应性自我指导','M0017 M0025 M0037','想先认出确认念头、不马上跟着欠着感走，可能有I；不说愿意、仍不确定不能一概排除。该run叙事例外标准偏重行为，需检查定义与编码共同漏报。'),
('R001_S01','E1','supported','正确纳入相关医生','M0029 M0030 M0031 M0032','实际说出半句后医生接住并探索感受，M0031列入segments，初始触发M0029未计；是本版确实修正医生边界的实例，不能外推到全量。'),
('R001_S03','E1','definite_error','边界说明与segments矛盾','M0009 M0010 M0011','boundary_reason明确说M0010继续同一创新应纳入，segments只有M0009/11。医生句确在帮助保留例外，有确定实施遗漏；不本地机械填入全部医生话语。'),
('R001_S04','E2','definite_error','跨多轮医生遗漏','M0005 M0006 M0008 M0010 M0011 M0012 M0013','说明称M6/8/10/12围绕同一创新展开并纳入，实际没有这些段。部分患者也被跳过，连续展开、旧问题与新理解应逐句裁界，不能按说明整段补满。'),
('R001_S11','E1','definite_error','过宽叙事与医生漏列','M0001 M0002 M0003 M0005 M0011','说明把多个计划和求助路径都归同一事件并称纳入医生，segments却只有若干患者句，范围与解释不一致；初始停顿新立场有依据不等于整个链均同一种创新。'),
('R003_S02','E01','definite_error','早期Reflection的医生遗漏','M0012 M0013 M0014 M0015 M0016','创新意向本身成立，但说明明确纳入M13/15，实际segments漏了两条相关医生，salience未按原医生规则完成。'),
('R026_S10','E1','definite_error','过去Action的医生遗漏','M0001 M0002 M0003','M2具体探索同一停住行为，说明写已纳入，segments只有M1/M3；局部Action有据，文字边界修复未落实到分子。'),
('R001_S03','E1','supported','来源开发案例改善','M0008 M0009','v1.0把医生明确索要反例后的故事标自发；v1.1为therapist_facilitated，符合本处触发关系。此例来自开发集，不能作为独立准确率验证。'),
('R002_S03','E3','definite_error','原始未来Action提案','M0028 M0030 M0032 M0034 M0036','原提案仍自报future/intention_or_selection且action_evidence为空，说明仍把具体方案当Action；本地拒绝正式覆盖有效防误计，未解决可能Reflection I的标签与召回。'),
('R001_S08','E2','definite_error','原始选择方案仍标Action','M0003','计划选择不等于执行；本地资格门槛剔除自报future且无执行证据的Action，分类不一致仍保留。句中局部停手陈述需另划界，不能把整条都断言无真实行为，也不能用正式future=0宣称Judge已修复。'),
('R001_S06','E5','questionable','Reflection II未来依据','M0009','change_basis引用正是下次点点、先记着的计划，没有在引用中建立已发生改变；更像I的自我指导而非II过程反思。结合本场已有新立场仍需专家裁定。'),
('R001_S06','E6','questionable','Reflection II计划与过程','M0011','“我会把那页当观察表”是未来安排，能定位不等于改变已发生；subtype仍有I/II混淆风险。'),
('R001_S12','E05','questionable','Reflection II条件性标准','M0015','如何判断以后动作有用、下次不勉强，是条件性未来策略；引用没有独立变化依据，II偏强，不能据字段填满证明正确。'),
('R027_S03','E6','questionable','愿意尝试与已发生改变','M0022','表示带不确定试一次、想知道明天怎样，主要是意向；可有I，但作为II已有改变基础不足。'),
('R004_S12','E5','questionable','可能的Reconceptualization漏报','M0029 M0030 M0031 M0032','过去只闷说不清/现在更早知道怕什么的对照，加上呼气暂停使看清恐惧的过程，分别有线索；本版拆成II和I且未合并。医生先把计划过去化，患者再接受，故不能肯定为已验证Reco，也不能以零标签证明无高阶。'),
('R019_S07',None,'undetermined','源患者角色模仿医生','M0039 M0040 M0041','标为患者的M40复述治疗师框架并反向发问，呈现角色语言混入；源角色标注保留，不能从其措辞把高阶或自主加工当已证实。'),
]


def build(output=DEFAULT):
    output=Path(output);root=output/'full_report/analysis'
    sessions={s['session_id']:s for s in read(output/'sessions.json')};mapping=read(output/'private/source_map.json')
    high=read(root/'all_high_order_events.json');items=[]
    for sid,local,judgment,aspect,ids,finding in ROWS:
        result=read(output/'cache'/sid/'result.json');event=next((e for e in result['events'] if e['local_id']==local),None)
        if local and event is None:raise ValueError('review references missing event '+sid+':'+local)
        evidence=[m for m in sessions[sid]['messages'] if m['message_id'] in ids.split()]
        if len(evidence)!=len(ids.split()):raise ValueError('review source ID missing')
        items.append({'review_id':f'V11-{len(items)+1:02d}','session_id':sid,**{k:mapping[sid][k] for k in ('group','run_alias','repeat','ordinal','stage')},
            'event_id':event['event_id'] if event else None,'judgment':judgment,'aspect':aspect,'finding':finding,
            'original_event':event,'source_evidence':evidence,'result_sha256':sha(output/'cache'/sid/'result.json'),
            'source_sha256':sha(output/'sessions.json')})
    for e in high:
        if e['session_id']=='R012_S10':
            judgment='definite_error';finding='排除说明要求尚未生活执行/改变不稳，非2011 PC必须条件；同时普通技能清单也不自动构成PC。确定的是排除理由有额外门槛，是否真正PC仍可疑，不把候选全补成高阶。'
        elif e['event_id']=='R019_S01:E03':
            judgment='questionable';finding='marker是“愿意先试着”不筛掉回应，项目为下次点点，主要是I意向。过去肩膀松过提供局部经验，但是否已构成有意义改变向新叙事拓展不足，PC偏强风险。'
        elif e['event_id']=='R019_S07:E04':
            judgment='questionable';finding='确有怕没那么满及已说出“有点怕但没跑掉”的新体验，未来不是排除理由；然而形成一条记录短话是否已是新叙事技能/项目，还是II/I，需要专家。中间M45仍遗漏。'
        elif e['event_id']=='R023_S10:E4':
            judgment='undetermined';finding='候选marker引用把M7不连续句拼接，定位失败、退出salience符合范围规则；语义上有既往表达变化与未来画点，但不直接补成PC。'
        else:
            judgment='questionable';finding='前文有停手机/音乐配画表达的真实自报，可为改变背景；选用marker“动作短不用理由”只是计划可行性，未来微技能序列能否代表新叙事拓展依据弱，PC未获可靠性支持。'
        sid=e['session_id'];ids={x['message_id'] for x in e['segments']+e['change_marker_evidence']}
        items.append({'review_id':f'V11-{len(items)+1:02d}','session_id':sid,**{k:mapping[sid][k] for k in ('group','run_alias','repeat','ordinal','stage')},
            'event_id':e['event_id'],'judgment':judgment,'aspect':'全部高阶候选逐项审查','finding':finding,
            'original_event':e,'source_evidence':[m for m in sessions[sid]['messages'] if m['message_id'] in ids],
            'result_sha256':sha(output/'cache'/sid/'result.json'),'source_sha256':sha(output/'sessions.json')})
    d={'reviewer':'Codex source reading; not independent trained human gold','timing':'after all 360 sessions completed; zero API',
       'selection':'18 fixed six-method/phase sources + six zero-IM sources + all eight high-order + targeted risk/development cases',
       'development_cases_not_held_out':True,'counts':dict(Counter(i['judgment'] for i in items)),
       'source_sessions':len({i['session_id'] for i in items}),'items':items,'accuracy_or_recall_estimate':None,
       'definite_error_scope':'the stated rule, boundary, label or source aspect; not equivalent to all content being a false IM',
       'primary_labels_modified':False}
    save(root/'semantic_review_findings.json',d)
    text='\n### 实际审查结论\n\n'
    text+=f"实际完成{len(items)}项源文复核，涉及{d['source_sessions']}场；固定18场、六方法零IM各一场及全部8个高阶候选均覆盖。意见计数{d['counts']}，这是风险抽样，**不是错误率或准确率估计**；确定错误仅指所列方面，不代表整事件都是假IM。\n\n"
    text+='| ID / 来源 | 判断方面 | 原文判断 |\n| --- | --- | --- |\n'
    for i in items:text+=f"| {i['review_id']} / {i['event_id'] or i['session_id']} | {i['judgment']} · {i['aspect']} | {i['finding']} |\n"
    text+='\n完整患者及相关医生原句、原标签与source/result hash均在semantic_review_findings.json；没有改写任何正式事件。\n'
    path=DOCS/'03_v1.0_vs_v1.1对比分析.md';base=path.read_text().split('\n### 实际审查结论')[0];path.write_text(base+text)
    return {k:v for k,v in d.items() if k!='items'}


if __name__=='__main__':print(build())
