"""Consent to stop concerns this meeting, never completion of its CBT stage."""
import re


def stop_signal(context):
    text = context.latest_patient_reply.strip()
    if not text:
        return "none"
    # Do not turn quoted future plans or an explicit wish to continue into exits.
    if re.search(r"不(?:想|要|用).{0,3}(?:结束|停止|暂停)|(?:还|再|继续)想(?:继续)?聊|还不想走", text):
        return "none"
    sentences = re.split(r"[。！？!?\n]", text)
    ambiguous = False
    for sentence in sentences:
        if re.search(r"如果|要是|下次|以后|到时候|比如|例如", sentence):
            continue
        if re.search(r"(?:这个|当前|这部分).{0,4}(?:话题|练习|问题)|(?:暂停|停下).{0,4}(?:练习|话题)", sentence) and not re.search(r"会谈|咨询|今天.{0,4}到这", sentence):
            continue
        if re.search(r"担心.{0,12}(?:结束|停止)|(?:你|医生)(?:说|问).{0,6}(?:今天|结束|停止)", sentence):
            continue
        if re.fullmatch(r"[嗯恩，…\s]*(?:我(?:想|要)|能|可以|可不可以|能不能)?先?(?:暂停|停止|停一下|停下)(?:一下)?(?:吗|吧|了)?[，…\s]*", sentence):
            return "explicit"
        if re.search(r"(?:今天|这次|本次|现在).{0,8}(?:先到这|就到这|到这里|结束|停下|暂停)|"
                     r"(?:我|咱们|我们).{0,4}(?:想|要|希望).{0,3}(?:结束|停止|暂停)(?:咨询|会谈|聊天)|"
                     r"不想(?:再|继续)(?:说|聊)|不想继续了|(?:说|聊)(?:不动|不下去)了|没有(?:精力|力气).{0,3}(?:继续|再聊)|"
                     r"先下(?:线|了)|我(?:要|想)走了|我(?:想|要)先?(?:停止|暂停|结束)(?:了|吧)?\s*$|再见", sentence):
            return "explicit"
        if re.search(r"先这样|先说到这|先停(?:下|一下)|想(?:停止|暂停)", sentence):
            ambiguous = True
    return "ambiguous" if ambiguous else "none"


def apply_termination(context, raw, normalized, enabled, state):
    policy = state.setdefault("meeting_termination", {}).setdefault(context.session.meeting_id,
        {"suppressed_count": 0, "clarification_used": False, "clarification_pending": False})
    signal = stop_signal(context)
    text = context.latest_patient_reply.strip()
    previous_doctor = next((m["text"] for m in reversed(context.transcript) if m["role"] == "doctor"), "")
    if signal == "none" and re.fullmatch(r"[嗯恩哦唔好是的对，。…\s]*(?:好的|好吧|下次见|那下次吧|谢谢)?[，。…\s]*", text) and text:
        if policy["clarification_pending"] or re.search(r"再见|今天.{0,4}到这|结束会谈|这次.{0,4}结束", previous_doctor):
            signal = "explicit"
    result = dict(normalized)
    reason = ""
    # Five *previously suppressed* signals: the next raw true is honored.
    if signal == "explicit" or signal == "ambiguous" and policy["clarification_used"]:
        reason = "patient_requested_stop"
    elif raw.get("terminate") is True and not enabled and policy["suppressed_count"] >= 5:
        reason = "termination_gate_limit"
    elif signal == "ambiguous":
        policy.update(clarification_used=True, clarification_pending=True)
        result.update(terminate=False, turn_goal="只澄清一次：患者是想结束今天的会谈，还是只把当前话题先放下；尊重其选择，不推进治疗任务。")
    else:
        policy["clarification_pending"] = False
    if reason:
        policy["clarification_pending"] = False
        result.update(terminate=True, turn_goal="尊重患者节奏，简短结束本次会谈；不提问题，不要求患者回复，不把会谈结束当作 CBT 任务完成。")
    elif raw.get("terminate") is True and not enabled:
        policy["suppressed_count"] += 1
    evidence = next((m["message_id"] for m in reversed(context.transcript) if m["role"] == "patient"), None)
    return result, {"signal": signal, "reason": reason, "evidence_message_id": evidence,
                    "suppressed_count": policy["suppressed_count"],
                    "clarification_used": policy["clarification_used"]}
