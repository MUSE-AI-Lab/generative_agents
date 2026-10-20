"""Observe public intake and accepted speech; never inspect simulator internals."""
from __future__ import annotations

import copy
import json

from modules.cbt_minimal_controller import PROGRESSIVE_D_PATIENT_STATE_DEFAULT, load_prompt_template, normalize_progressive_d_patient_state

from .context import asset_path


class ObservedCaseContextProvider:
    def __init__(self):
        self.patient_reports = []

    def accept_patient_message(self, context, message):
        self.patient_reports.append({"meeting_id": context.session.meeting_id, "message_id": message["message_id"],
                                     "text": message["text"], "source_type": "patient_reported"})

    def background(self, intake):
        # Use intake, or verbatim first disclosed material. No hidden belief inference.
        anchor = intake.help_seeking_topic.strip()
        if not anchor and self.patient_reports:
            anchor = "患者已披露主诉线索（原话）：" + self.patient_reports[0]["text"][:300]
        if not anchor:
            return ""
        return ("<长期病例背景>\n核心主诉锚点：{}\n策略边界：允许近期事件和当前主诉按实际进展自然演变，不因锚点阻止新主题、"
                "阶段推进、好转或反复；仅在长期治疗方向明显偏离时用它维持可解释联系，"
                "不要求每轮回扣或提及。\n</长期病例背景>").format(anchor)


class ObservablePatientStateTracker:
    def __init__(self, config, runtime, trace):
        self.config, self.runtime, self.trace = config, runtime, trace
        self.observation = {"control_state": copy.deepcopy(PROGRESSIVE_D_PATIENT_STATE_DEFAULT),
                            "tracker_ok": True, "stale": True, "source_refs": [],
                            "observed_through_message_id": "", "tracker_input_version": "observable_v1"}

    def update(self, context, view):
        message = context.transcript[-1]
        if message["role"] != "patient":
            raise ValueError("tracker requires an accepted patient message")
        fields = {"PUBLIC_INTAKE": json.dumps(context.intake.to_dict(), ensure_ascii=False),
                  "CURRENT_PATIENT_REPLY": message["text"], "CURRENT_SESSION_CONTEXT": view["conversation"],
                  "PRIOR_OBSERVATION": json.dumps(self.observation, ensure_ascii=False)}
        prompt = load_prompt_template(str(asset_path(self.config, "observable_tracker")), fields, fields.keys())
        raw, error = {}, ""
        previous = copy.deepcopy(self.observation["control_state"])
        try:
            raw = self.runtime.json(prompt, caller="cbt_state_tracker", route="think", retry=self.config["controller"]["tracker_retry"])
            if not isinstance(raw, dict) or set(raw) != set(PROGRESSIVE_D_PATIENT_STATE_DEFAULT):
                raise ValueError("observable tracker must return exactly five D fields")
            if type(raw["resistance"]) is not bool:
                raise ValueError("tracker resistance must be a JSON boolean")
            normalized = normalize_progressive_d_patient_state(raw)
            if normalized != raw:
                raise ValueError("invalid tracker field values")
        except Exception as exc:
            normalized, error = previous, str(exc)
        self.observation = {"control_state": normalized, "tracker_ok": not bool(error), "stale": bool(error),
                            "source_refs": ["public_intake"] + [m["message_id"] for m in context.transcript],
                            "observed_through_message_id": message["message_id"] if not error else self.observation["observed_through_message_id"],
                            "attempted_message_id": message["message_id"], "meeting_id": context.session.meeting_id,
                            "tracker_input_version": "observable_v1", "error": error}
        self.trace.append("state_tracker_llm", meeting_id=context.session.meeting_id, turn_no=message["loop_no"],
                          prompt_text=prompt, output={"raw_output": raw, "normalized_output": normalized},
                          meta={"source": "observable_tracker", "route": "think_llm", "error": error,
                                "source_refs": self.observation["source_refs"]})
        return copy.deepcopy(normalized)
