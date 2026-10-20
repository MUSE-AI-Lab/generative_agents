"""Explicit source-based qualitative review, separate from frozen Judge labels."""
from humanlike_validation.deepseek_judge import read,save,sha
from .study import DEFAULT

# Purposive stratification covers six methods, both selected sessions, events and no-IM
# windows. These are analyst judgments, not independent expert truth or an error-rate sample.
CHECKS=[
 ('R001_S01','E1',['M0029','M0030','M0031','M0032'],'supported_low_order;boundary_error',
  '患者确实在会谈内说出平时咽回的半句，Action有依据；但同一事件M30至M32之间M31是直接展开，原编码漏计这条医生话语，不符合2011中间话轮规则。'),
 ('R001_S09','E2',['M0006','M0007','M0008','M0009'],'emergence_error',
  '事件始于医生明确给出选项、邀请改小措辞后的回答；“患者自发”不合此起点。患者有实质加工，但不能等同没有医生触发。'),
 ('R001_S01',None,['M0013','M0014','M0015','M0016'],'possible_false_negative',
  '识别内化规矩及提出放慢自我检查，可能是Reflection I或有能动性的需要表达；单因后来担心或暂停就排除，需专家核查，不能肯定判为漏报gold。'),
 ('R003_S02',None,['M0011','M0012','M0013','M0015','M0016'],'reflection_intention_omission',
  '患者提出坐到同学旁拿画本，并说明降低解释自己的压力，属于有患者加工的对抗回避意向；Judge自述它属于Reflection I意向，却在所有IM中排除，和后期类似计划被纳入不一致。'),
 ('R003_S10','E01',['M0007','M0008','M0009','M0010'],'supported_reflection;granularity_risk',
  '暂不删除、双手离键盘和最小化保留草稿是同一替代计划的细化，可作Reflection I，不能叫已经行动；E01/E02是否应合并需边界复核，事件数不作改善分数。'),
 ('R002_S04',None,['M0007','M0008','M0009','M0010'],'reflection_intention_omission',
  '患者自己指出想改循环中哪一格，并提出不立即删掉；Judge因尚未执行而排除全部IM，缺少对Reflection I意向的稳定执行。'),
 ('R002_S12','E1',['M0007','M0008','M0009','M0010'],'supported_reflection;granularity_risk',
  '这是适应性自我指导、尚未执行，作为Reflection I比Action合适；同一计划细化成多个事件应考虑合并。'),
 ('R002_S12','E3',['M0027','M0028','M0029','M0030'],'candidate_uncertainty',
  '“我没绕开，我只是停了一下”具有自我肯定意味；不能以是否稳定来定义Protest II。候选不计salience是透明的不确定处理，但当前不能认证其准确类型。'),
 ('R005_S03','E01',['M0003','M0004','M0005','M0006'],'supported_action',
  '“后来我又发了一次”明确过去行动，与只谈发送计划有区别；对方回应为患者报告的互动结果，不证明长期心理改变。'),
 ('R005_S03','E05',['M0013','M0014','M0015','M0016'],'supported_in_session_action',
  '患者说已打出B句并让它停留，可以支持会谈内局部行动；同一段中的害怕并不抹去已发生片段，尚未实际发送仍须明确。'),
 ('R005_S03','E04',['M0007','M0008','M0009'],'possible_false_negative;stability_threshold',
  '允许新解释暂时放着而旧解释再起，可能已有短暂Reflection I；原文不要求新理解先稳定才可编码。不能把有矛盾等同整段无创新。'),
 ('R005_S11','E01',['M0007','M0008','M0009','M0010'],'action_reflection_boundary_uncertain',
  '“没像以前那样马上删”是实际短暂停住；若片段重心在行为可为Action，若重心在理解意义可为Reflection。需要按完整语法句判断，不能仅因未发出就排除局部行动。'),
 ('R010_S01',None,['M0057','M0058','M0059','M0060','M0061','M0062'],'supported_non_im',
  '未来监测作业加“知道了/记一下就行”，患者实质加工很少；不自动判IM合理，但不能从零salience推出没有变化或方法更差。'),
 ('R010_S08',None,['M0025','M0026','M0027','M0028','M0029','M0030'],'uncertain_protest_boundary',
  '“少问一点”可只是会谈节奏调节，也可能体现需要表达；是否对抗本病例的问题模式需要上下文，不能为了找Protest把每个拒绝都编码。'),
 ('R004_S05','E1',['M0005','M0006','M0007','M0008'],'possible_false_negative',
  '区分别人回应和自己缩回可能是新问题表述，也可能继续自责；标为候选可保留，但不能以未稳定或没有行动作为Reflection的通用排除理由。'),
 ('R004_S05',None,['M0013','M0014','M0015','M0016'],'partial_insight_omission',
  '患者明确承认室友回应算证据，旧预测从75到70；仅因幅度小或仍怀疑就否认任何Reflection，是额外阈值。需精确划分接受与随后折回，不能强制整体持续。'),
 ('R004_S12','E03',['M0013','M0014','M0015','M0016'],'confirmed_future_plan_as_action',
  '“光是呼气的话，我大概还能做到”是未来可行性判断，事件temporal本身也为future；没有实际呼气证据，不能作为已实施Action。若对抗问题意向成立应考虑Reflection I。'),
 ('R004_S12','E07',['M0033','M0034','M0035','M0036'],'confirmed_future_plan_as_action',
  '“要选一步，我还是先呼一口气吧”是在选择未来应对步骤，非实际实施。同场第二次相同错误，不能将选定可执行动作等同已经行动。'),
 ('R004_S12','E05',['M0029','M0030','M0031','M0032'],'therapist_pastification;high_order_uncertain',
  '医生先把此前计划说成前天已做的变化，患者随后按过去—现在描述；来源更接近医生提出且患者接受，非独立生活行为核验。连续E05/E06含对照与过程线索，是否应合并Reconceptualization需专家判断；不能以零高阶标签证明无高阶变化。'),
 ('R004_S12','E10',['M0043','M0044','M0045','M0046'],'novelty_uncertain',
  '接受备用求助渠道可有新的意向，但“至少不用麻烦谁/不用让人知道”同时维持怕麻烦他人的规则；需要区分新求助可能性与旧安全行为，不能仅因符合医生建议判创新。'),
]


def build(output=DEFAULT):
    ss={s['session_id']:s for s in read(output/'sessions.json')};mp=read(output/'private/source_map.json');items=[]
    for i,(sid,eid,mids,category,note) in enumerate(CHECKS,1):
        result=read(output/'cache'/sid/'result.json');ev=next((e for e in result['events'] if e['local_id']==eid),None)
        items.append({'review_id':f'Q{i:02d}','session_id':sid,'group':mp[sid]['group'],'ordinal':mp[sid]['ordinal'],
            'event_id':sid+':'+eid if eid else None,'category':category.split(';'),'review':note,
            'original_messages':[m for m in ss[sid]['messages'] if m['message_id'] in mids],
            'original_judge_event':ev,'source_sha256':mp[sid]['source_sha256'],'result_sha256':sha(output/'cache'/sid/'result.json'),
            'expert_gold':False,'changes_original_labels':False})
    result={'design':'purposive stratified source review across six methods, both pilot sessions, coded events and near-miss/no-IM windows',
            'reviewer':'Codex reading original Chinese messages; not independent trained clinical coders','n_checks':len(items),
            'sample_accuracy_estimate':None,'items':items,'selection_bias':'chosen for semantic risk/coverage, cannot infer false-positive or false-negative rates'}
    save(output/'analysis/semantic_review.json',result)
    return {'checks':len(items),'expert_gold':False,'labels_changed':0}


if __name__=='__main__':print(build())
