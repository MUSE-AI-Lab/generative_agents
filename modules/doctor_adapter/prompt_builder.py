"""Read original templates. Callback/clipping ported from Scratch (46946aa)."""
from __future__ import annotations

from datetime import datetime
from string import Template

from .context import asset_path
from .llm_runtime import parse_json


def render_asset(config, key, fields):
    return Template(asset_path(config, key).read_text(encoding="utf-8")).substitute(fields)


def parse_chat_reply(response, doctor_name):
    payload = parse_json(response)
    text = payload.get(doctor_name)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("doctor response must contain nonempty speech under doctor name")
    return text.replace("\n\n", "\n").strip(" \n\"'“”‘’")


def clip_summary(response, limit):
    text = str(response or "").strip()
    if len(text) <= limit:
        return text
    clipped = text[:limit]
    boundary = max(clipped.rfind(mark) for mark in "。！？；\n")
    return clipped[:boundary + 1].rstrip() if boundary >= int(limit * .7) else clipped[:-1].rstrip() + "…"


def build_chat_prompt(config, context, view, guidance, history_block=""):
    doctor = config["doctor"]
    now = datetime.fromisoformat(context.session.start_at)
    base_desc = render_asset(config, "base_desc", {
        "name": doctor["name"], "age": doctor["age"], "innate": doctor["innate"],
        "learned": doctor["learned"], "lifestyle": doctor["lifestyle"],
        "daily_plan": doctor["daily_plan"], "currently": doctor["currently"],
        "date": now.strftime("%Y年%m月%d日"),
    })
    return render_asset(config, "generate_chat", {
        "agent": context.doctor_name, "another": context.intake.name,
        "base_desc_block": f"以下是对 {context.doctor_name} 的简要描述：\n{base_desc}\n\n",
        "depression_chat_block": "", "meeting_prompt_injection": "",
        "doctor_session_prompt_injection": f"\n<医生回复建议>\n{guidance}\n</医生回复建议>" if guidance else "",
        "doctor_consult_record_injection": "", "consult_history_memory": history_block,
        "memory": "", "address": doctor["consultation_setting"],
        "current_time": view["current_time"], "previous_context": "", "current_context": "",
        "conversation": view["conversation"],
    })
