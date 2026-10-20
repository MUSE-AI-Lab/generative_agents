"""PSI-Bench RoleplayDoh, with explicit profile/history and full three-step trace."""
import copy
import json
from string import Template

from modules.doctor_adapter.context import PROJECT_ROOT
from .base import BasePatientAdapter
from .case_mapping import projection_manifest
from .llm_runtime import strict_json

QUESTION_SCHEMA = {"type": "object", "required": ["result"], "properties": {"result": {
    "type": "object", "required": ["questions", "extra_questions"], "properties": {
        "questions": {"type": "array", "items": {"type": "string"}},
        "extra_questions": {"type": "array", "maxItems": 2, "items": {"type": "string"}},
        "extra_questions_justification": {"type": "array", "items": {"type": "string"}}}}}}
REFINE_SCHEMA = {"type": "object", "required": ["result"], "properties": {"result": {
    "type": "object", "required": ["answers", "response"], "properties": {
        "answers": {"type": "array", "items": {"type": "string", "enum": ["Yes", "No", "N/A"]}},
        "response": {"type": "string"}}}}}


class RoleplayDohAdapter(BasePatientAdapter):
    baseline_id = "roleplaydoh"

    def initialize(self, common_case):
        result = super().initialize(common_case)
        self.profile = json.dumps({k: v for k, v in self.case.to_dict().items() if k not in {"case_id", "sources"}}, ensure_ascii=False)
        assets = PROJECT_ROOT / "data/prompts/patient_adapter"
        self.principles = json.loads((assets / "roleplay_doh_principles_v1.json").read_text(encoding="utf-8"))
        from .compat.roleplay_prompts import principle_question_gen_prompt, principle_critique_prompt
        self.check_template, self.refine_template = principle_question_gen_prompt, principle_critique_prompt
        self.projection = projection_manifest(self.case, self.baseline_id, {"profile": self.case.to_dict(), "principles": self.principles})
        return result

    def _begin_native(self):
        self.native_messages = [{"role": "system", "content": self.profile}]
        self.last_pipeline = {}

    def _respond_native(self, text):
        previous = self.native_messages[1:]
        # Port BaseAgent's draft tail budget; check/refine retain their full native view.
        tail = previous
        if len(previous) > 10 and sum(len(x["content"]) for x in previous) // 4 > 6000:
            tail, count = [], 0
            for item in reversed(previous):
                size = len(item["content"]) // 4
                if count + size > 6000:
                    break
                tail.insert(0, item)
                count += size
        history = self._history(tail)
        draft_prompt = ("你是患者。依据冻结病例和本场对话生成自然的中文回复；未知经历不要编造。\n"
                        f"患者病例：{self.profile}\nConversation so far:\n{history}\nTherapist's latest message: {text}")
        draft = self.runtime.text([{"role": "system", "content": draft_prompt}], purpose="roleplaydoh.draft")
        prompts = self.native_messages + [{"role": "user", "content": text}]
        attempts = []
        reply = draft
        for attempt in (1, 2):
            trace = {"attempt": attempt, "draft": draft}
            try:
                check = Template(self.check_template).safe_substitute(list_principles=json.dumps(self.principles, ensure_ascii=False),
                    history_messages=self._history(prompts[1:]), response=draft)
                questions = self.runtime.json([{"role": "user", "content": check}], purpose="roleplaydoh.check", schema=QUESTION_SCHEMA, allow_json_repair=True)
                trace["questions"] = copy.deepcopy(questions)
                # Reference critiques only its questions; extra_questions remain
                # in the audit, rather than silently extending the algorithm.
                merged = questions["result"]["questions"]
                refine = Template(self.refine_template).safe_substitute(critique_ques=json.dumps(merged, ensure_ascii=False),
                    history_messages=self._history(prompts[1:-1]), patient_profile=self.profile,
                    therapist_message="therapist:" + text, response=draft)
                refine += "\n最终患者response必须使用中文；不要把评审或自检内容说给医生。"
                result = self.runtime.json([{"role": "user", "content": refine}], purpose="roleplaydoh.refine", schema=REFINE_SCHEMA, allow_json_repair=True)
                if not result["result"]["response"].strip():
                    raise ValueError("empty refined speech")
                trace["assessment_and_refine"] = result
                reply = result["result"]["response"]
                attempts.append(trace)
                break
            except Exception as exc:
                trace["error"] = f"{type(exc).__name__}: {exc}"
                attempts.append(trace)
                cause = exc
                while cause.__cause__ is not None:
                    cause = cause.__cause__
                if not isinstance(cause, (ValueError, TypeError)):
                    # Upstream draft fallback is for parse/refinement failures;
                    # quota/auth/network failure must not masquerade as valid speech.
                    self.last_pipeline = {"draft": draft, "attempts": attempts, "accepted": None, "status": "interrupted"}
                    raise
        else:
            self.last_status = "method_fallback"
        self.last_pipeline = {"draft": draft, "attempts": attempts, "accepted": reply, "status": self.last_status}
        self.native_messages.extend([{"role": "user", "content": text}, {"role": "assistant", "content": reply}])
        return reply

    @staticmethod
    def _history(messages):
        return "\n".join(("therapist" if m["role"] == "user" else "patient") + ":" + m["content"] for m in messages)

    def native_state(self):
        return {"profile": self.profile, "principles": self.principles,
                "messages": getattr(self, "native_messages", []), "last_pipeline": getattr(self, "last_pipeline", {})}
