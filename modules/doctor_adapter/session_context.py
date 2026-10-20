"""Current-session view ported from InterventionManager 46946aa:1257-1464.

SessionProgression only overrides the old class's timer boundary. No town timer
is initialized or patched. All inherited progression methods remain unchanged.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta

from modules.intervention_consult_record import conversation_content_chars, render_current_session_prompt_conversation, split_recent_exchanges, to_conversation_text
from modules.session_prompt_injection_manager import SessionPromptInjectionManager

from .context import asset_path
from .prompt_builder import render_asset


class SessionProgression(SessionPromptInjectionManager):
    def __init__(self, config, state):
        self.now = ""
        super().__init__({"intervention": {"session_prompt_injection": {
            "enabled": True, "prompt_file": str(asset_path(config, "sessions")), "namespace": "CBT",
            "advance_marker": "[SESSION_END]", "order": list(config["session_protocol"]["order"]),
            "post_treatment_followup": {"enabled": False},
        }}}, state)

    def _now_str(self):
        return self.now

    def _log_highlight(self, message):
        # Do not print the legacy manager's per-call banners from a library API.
        pass


class SessionContextBuilder:
    def __init__(self, config, runtime, trace):
        self.config, self.runtime, self.trace = config, runtime, trace
        self.cache = {}

    def build(self, context):
        chats = context.chats
        full_chars = conversation_content_chars(chats)
        policy, timing = self.config["context"], self.config["consultation_time"]
        elapsed = max(1, int(full_chars / timing["chars_per_minute"] + .5)) if full_chars else 0
        now = datetime.fromisoformat(context.session.start_at) + timedelta(minutes=elapsed)
        progress = (f"现在时间：{now:%H:%M}\n当前咨询对话已进行约 {elapsed} 分钟（仅按完整当前 Session transcript 字数估算，"
                    "不含额外思考或停顿时间）。")
        older, recent = split_recent_exchanges(chats, policy["recent_exchange_count"])
        cached = self.cache.setdefault(context.session.meeting_id, {"count": 0, "summary": ""})
        if cached["count"] > len(older):
            cached.update(count=0, summary="")
        if len(older) > cached["count"]:
            added = to_conversation_text(older[cached["count"]:])
            summary_input = (f"已有较早对话摘要：\n{cached['summary']}\n\n本次新移入较早区间的对话：\n{added}\n\n"
                             "请把两者合并为一段连贯的普通语义摘要。") if cached["summary"] else added
            prompt = render_asset(self.config, "context_summary", {"conversation": summary_input})
            error = ""
            try:
                summary = self.runtime.text(prompt, caller="current_session_context_summary", route="think", retry=policy["summary_retry"])
                summary = str(summary).strip().removeprefix("```text").removeprefix("```").removesuffix("```").strip()
                if not summary:
                    raise ValueError("empty context summary")
                summary = summary[:policy["summary_max_chars"]]
            except Exception as exc:
                error = str(exc)
                summary = self.bounded_fallback(cached["summary"], added, policy["summary_max_chars"])
            cached.update(count=len(older), summary=summary)
            self.trace.append("current_session_context_summary", meeting_id=context.session.meeting_id,
                              prompt_text=prompt, output=summary, meta={"error": error, "source_message_ids": [m["message_id"] for m in context.transcript[:len(older)]], "route": "think_llm"})
        return {"conversation": render_current_session_prompt_conversation(recent, cached["summary"], progress),
                "current_time": now.strftime("%H:%M"), "elapsed_minutes": elapsed,
                "full_transcript_chars": full_chars, "earlier_summary": cached["summary"], "recent_chats": recent}

    @staticmethod
    def bounded_fallback(previous, added, limit):
        combined = "；".join(x for x in (str(previous).strip(), str(added).strip()) if x)
        if len(combined) <= limit:
            return combined
        head = max(1, (limit - 1) // 2)
        tail = max(1, limit - head - 1)
        return f"{combined[:head]}…{combined[-tail:]}"

    def export_state(self):
        return copy.deepcopy(self.cache)
