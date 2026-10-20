"""Source-based purposive full-cohort review; annotations do not replace labels."""
from humanlike_validation.deepseek_judge import read,save,sha
from .study import DEFAULT

CHECKS=[
 ('R001_S11:E4','future_action_error','医生问下次哪个入口，患者以“信号一来…要是…”设计计划，没有实施证据；Action/future相冲突，可能属于Reflection I意向。'),
 ('R001_S02:E02','in_session_action_error','医生明确说下次在屏幕前试一次，患者选更小的半拍方案；在会谈中描述方案不等于已经实行手指动作。'),
 ('R001_S03:E1','supported_action;emergence_error','患者报告上周确已发送具体分工消息，支持过去Action；但前一句医生明确要求找一个相反例外，来源标patient_spontaneous不符合该触发关系。'),
 ('R001_S08:E3','protest_reflection_uncertain','患者把猜医生想听的答案改为自己怕答不清，像是新理解；缺少主动批判或赋权，对Protest I有疑问，更接近Reflection的可能性需专家判断。'),
 ('R003_S12:E04','future_action_error','医生请串成具体计划，患者说如果手停住就移开、难受就联系老师；是未来安排，不能因具体可执行就当已实施Action。'),
 ('R003_S12:E02','in_session_action_error','患者在三个最低动作中选择“最接近的可能是先移开”，并未说已经移开；把选择动作当作会谈内Action证据不足。'),
 ('R003_S11:E01','supported_partial_action','备忘录关键词确有过去行为报告，可支持局部不同应对；最后仍未发送、反复回看等限制须保留，不能说完成社交目标或稳定改变。'),
 ('R030_S06:E2','protest_plan_uncertain','只看群聊不要求发言来自医生降阶建议及患者接受，未见对原问题的清晰批判；单独四字短语不足以认证Protest I。'),
 ('R003_S03:E02','supported_reflection;therapist_proposal','医生提出完整平衡句，患者具体指出能接受部分并改词，可支持有加工的Reflection；来源应认真区分医生提出且接受与一般问题促发。'),
 ('R005_S02:E01','supported_in_session_action','医生明确请此刻发送，患者报告已发并未撤回/追加，有会谈内新行动证据；此类不能因医生引导就一概剔除。'),
 ('R006_S03:E1','supported_action','患者自报本周发出作业问题并放下手机，支持过去Action；收到回复后仍自我怀疑，没有长期维持证据。'),
 ('R005_S12:E06','reflection_II_uncertain','患者实际念出改词句并说更顺口，但尚不知有无帮助；可能是会谈内语言加工，不宜直接升级为已形成的稳定新立场。'),
 ('R019_S03:E03','future_action_error','患者明确“我想…看到有人接了就点一下”，是未来标记计划，没有已点笔证据；即使此前另有真实回应也不能把这个计划算已行动。'),
 ('R019_S01:E01','supported_in_session_action','医生请此刻把主动申请句真的打进当前对话，患者说“我打出来了”并描述紧张，能支持会谈内局部行为，不能等同真实群聊发送。'),
 ('R002_S05:E01','partial_action_and_boundary','患者否认昨天落笔，回忆上周日画线点点；必须保持真实过去日期，不能把近端未做改成昨天做了。对画画是否违背人际问题模式、与反复修改的边界仍需原叙事依据。'),
 ('R021_S08:E03','plausible_protest_II','患者要求把尝试看作试试看而非还债，并具体要求医生不预先下定论，是能动性需要与关系立场表达，Protest II具有依据；没有据此确认稳定赋权。'),
 ('R011_S03:E04','reflection_subtype_uncertain','患者在修改未来提醒句，虽然提以前立刻认定失败，当前主要是想采用的意向；Reflection I/II应区别真实改变与预期改变。'),
 ('R013_S07:E01','brief_acceptance_boundary','“有一点可能吧”是医生给出解释后有限接受，无具体理由或例子；经典短接受边界需专家处理，不能将它当可靠深层加工，也不能简单规定短句一律不算。'),
 ('R018_S12:E1','action_boundary_uncertain','选择由医生问、一次一小段是会谈节奏协商；没有明确实施对抗病例模式的新行为，作为Action较弱，不能把同意继续谈当实际心理变化。'),
 ('R028_S09:E01','supported_partial_action','患者明确说打删后终于发出短句，可支持过去的局部发送行为；短与不确定本身不抹掉事实，但没有足够细节确认幅度和持续性。'),
 ('R020_S11:E01','future_action_error;emergence_error','患者在医生问如何记录接续之后提出下次暗号，主要是未来计划而非已实行；主动提出词句仍在医生明确引导下，不自动等于无触发的patient_spontaneous。'),
 ('R020_S04:E03','in_session_action_error','患者评医生建议更中性并说“我可以试试这么记”，未报告实际写下；更像Reflection I接受/意向而非已实施记录。'),
 ('R008_S03:E1','supported_action','医生要求过去例外后，患者报告曾实际发送定时间消息并收到回应，支持过去Action；后来“只是刚好需要”的折回需边界保留。'),
 ('R016_S09:E3','reflection_II_future_uncertain','连续内容在设计明天问作业、心里预演和失败退路；没有充分依据把全部长段当已发生改变的Reflection II，且整段覆盖容易带入担忧与协商。'),
 ('R022_S12:E03','contrast_without_full_process','有以前命名空白与这次先不命名的对照，支持改变反思；缺少完整转变过程解释，不能仅见“以前/这次”就强升Reconceptualization。'),
 ('R025_S10:E9','weak_performing_change','change marker实际是“下次愿意试一次”，前文患者在谈未实行方案；医生把已谈清计划说成用过技能不能独立证明改变基础，作为Performing Change偏弱。'),
 ('R025_S10:E10','weak_performing_change','医生要求想象预演，患者用“我会/打算/想看看能不能”描述步骤；有具体计划但改变基础与新拓展仍未由患者明确确认，不是因future一词排除，而是必要意义证据弱。'),
 ('R026_S10:E3','plausible_but_uncertain_performing_change','患者此前确报告合画本后能停住，医生要求将技能挪到人际压力场景，存在“既有改变→新场景计划”的经典Performing Change可能；但选作marker的“更可执行”只是可行性评价，不是独立充分证据，需专家整体裁定。'),
 ('R026_S10:E4','high_order_range_gate_supported','选择下次视线停一个呼吸，缺change marker，被结构/资格检查保留但不入正式覆盖；不补造高阶证据。'),
]


def build(output=DEFAULT):
    root=output/'full_report/analysis';es={e['event_id']:e for e in read(root/'events.json')}
    items=[]
    for i,(ident,category,note) in enumerate(CHECKS,1):
        e=es[ident];t=read(output/'coding_tasks'/f'{e["session_id"]}.json');ms=t['payload']['current_session']['messages'];indices=set()
        for ev in e['patient_evidence']:
            at=next(j for j,m in enumerate(ms) if m['message_id']==ev['message_id'])
            indices.update(range(max(0,at-1),min(len(ms),at+2)))
        items.append({'review_id':f'F{i:02d}','event_id':ident,'session_id':e['session_id'],'group':e['group'],'repeat':e['repeat'],
             'category':category.split(';'),'review':note,'original_judge_event':e,
             'original_context':[ms[j] for j in sorted(indices)],'task_sha256':sha(output/'coding_tasks'/f'{e["session_id"]}.json'),
             'professional_gold':False,'labels_changed':False})
    pilot=read(output/'analysis/semantic_review.json')
    result={'new_checks':len(items),'historical_pilot_checks':len(pilot['items']),'total_checks':len(items)+len(pilot['items']),
            'selection':'purposive six-method/phase/type risk coverage plus every high-order event, not random accuracy sample',
            'reviewer':'Codex source reading; not expert human double coding','error_rate_estimate':None,
            'items':items,'historical_pilot_items':pilot['items'],'scoring_standard_changed':False}
    save(root/'full_semantic_review.json',result)
    narrative=[]
    for p in sorted((output/'narratives').glob('*.json')):
        d=read(p)['annotation'];narrative.append({'run_alias':p.stem,'patterns':d['patterns'],
           'mentions_actual_behavior_condition':any(any(word in x['exception_criterion'] for word in ['实际','行为','行动','伴随']) for x in d['patterns']),
           'note':'lexical screening only, not semantic adjudication or accuracy'})
    save(root/'narrative_definition_audit.json',narrative)
    return {k:v for k,v in result.items() if k not in ('items','historical_pilot_items')}


if __name__=='__main__':print(build())
