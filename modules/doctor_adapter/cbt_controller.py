"""Progressive D orchestration port, source: InterventionManager @46946aa.

Origins: 1993-2089 (risk), 2469-2754 (progress/finalization),
2756-2979 (Planner/Selector), 3530-3592 (guidance), 4272-4605 (Judge).
Adaptations: explicit context/runtime/trace, observable background; only the
0929 control_eval-disabled path. Deterministic helpers remain read-only imports.
"""
from __future__ import annotations

import copy
import json

from modules.cbt_minimal_controller import (
    PROGRESSIVE_D_CONTROLLER_VERSION, PROGRESSIVE_D_PATIENT_STATE_DEFAULT, SESSION_TASK_PLANNER_CLOSE,
    compact_progressive_d_patient_state_text, compact_progressive_d_subgoal_progress_text,
    compact_route_text, compact_session_task_plan_text, copy_soft_step_back_default,
    eligible_soft_step_back_targets, initialize_subgoal_progress_state, load_prompt_template,
    load_stage_subgoal_map, load_strategy_map, load_term_glossary, merge_progressive_d_planner_updates,
    normalize_progressive_d_control_eval, normalize_progressive_d_judge_output,
    normalize_response_strategy_selector_output, normalize_session_task_planner_output,
    progressive_d_completion_audit, route_strategies, safe_judge_fallback, safe_strategy_selector_fallback,
)

from .context import asset_path
from .structured import object_schema, validate
from .termination import apply_termination


class DoctorCBTController:
    def __init__(self, config, runtime, trace, progression, state):
        self.config, self.runtime, self.trace = config, runtime, trace
        self.progression, self.state = progression, state
        self.stage_map = load_stage_subgoal_map(str(asset_path(config, "subgoals")))
        self.strategy_map = load_strategy_map(str(asset_path(config, "strategies")))
        self.glossary = load_term_glossary(str(asset_path(config, "glossary")), self.strategy_map)
        for stage in config["session_protocol"]["order"]:
            if stage not in self.stage_map or stage not in self.strategy_map:
                raise ValueError(f"missing configured subgoal/strategy stage: {stage}")

    def tracker(self, pair_key):
        return self.state.setdefault("progressive_d_tracker_state", {}).setdefault(pair_key, {
            "latest_patient_state": copy.deepcopy(PROGRESSIVE_D_PATIENT_STATE_DEFAULT),
            "tracker_meeting_id": "", "high_risk_seen": False,
        })

    def start_meeting(self, context):
        tracker = self.tracker(context.pair_key)
        if tracker["tracker_meeting_id"] != context.session.meeting_id:
            tracker.update(tracker_meeting_id=context.session.meeting_id, high_risk_seen=False)
        self.progress(context.pair_key, context.session.cbt_session_id)

    def risk_state(self, pair_key):
        return self.state.setdefault("risk_check_state_by_pair", {}).setdefault(pair_key, {
            "last_risk_level": "none", "episode": 0, "check_pending": False,
            "checked": False, "awaiting_patient_response": False,
        })

    def update_observation(self, context, patient_state):
        tracker = self.tracker(context.pair_key)
        tracker["latest_patient_state"] = copy.deepcopy(patient_state)
        if patient_state["risk_level"] == "high":
            tracker["high_risk_seen"] = True
        item = self.risk_state(context.pair_key)
        current, previous = patient_state["risk_level"], item["last_risk_level"]
        if current == "none":
            item.update(last_risk_level="none", check_pending=False, checked=False, awaiting_patient_response=False)
        elif current == "high":
            if previous != "high":
                item["episode"] += 1
            item.update(last_risk_level="high", check_pending=True, checked=False, awaiting_patient_response=False)
        else:
            if previous == "none":
                item["episode"] += 1
                item.update(check_pending=True, checked=False)
            if item["awaiting_patient_response"]:
                item.update(awaiting_patient_response=False, check_pending=False, checked=True)
            item["last_risk_level"] = "possible"

    def progress(self, pair_key, current_session):
        stage_item = self.stage_map[current_session]
        pairs = self.state.setdefault("subgoal_progress_by_pair", {})
        current = initialize_subgoal_progress_state(
            current_session, stage_item, pairs.get(pair_key), preserve_active=True,
            include_side_step=True, include_stage_adapter=True, include_evidence_turn_id=False,
            include_batch_control=True, controller_version=self.config["source_controller_version"],
        )
        soft = current["soft_step_back"]
        if soft["active"]:
            eligible = eligible_soft_step_back_targets(
                self.stage_map, self.config["session_protocol"]["order"], current_session,
                stage_item["macro_stage"], soft["return_to_subgoal_id"],
                self.config["controller"].get("soft_step_back_predecessors", {}),
            )
            if soft["target_subgoal_id"] not in eligible:
                current["soft_step_back"] = copy_soft_step_back_default()
        pairs[pair_key] = current
        return current, stage_item

    def _record(self, context, role, prompt, raw, normalized, turn_no, **meta):
        self.trace.append(role, meeting_id=context.session.meeting_id, turn_no=turn_no,
                          prompt_text=prompt, output={"raw_output": raw, "normalized_output": normalized}, meta=meta)

    def _structured(self, context, prompt, schema, caller, route, retries, turn_no, check=None):
        current = prompt + "\n当前严格输出契约（只输出 JSON 实例，ID 必须逐字来自 enum）：\n" + json.dumps(schema, ensure_ascii=False)
        for attempt in range(1, retries + 1):
            raw, error = None, ""
            try:
                raw = self.runtime.json(current, caller=caller, route=route, retry=1, schema=schema)
                validate(raw, schema)
                if check:
                    check(raw)
            except Exception as exc:
                error = str(exc)
            self.trace.append("structured_output_attempt", meeting_id=context.session.meeting_id,
                turn_no=turn_no, prompt_text=current, output=raw,
                meta={"caller": caller, "attempt": attempt, "validation_error": error})
            if not error:
                return raw
            current = prompt + "\n上次输出不合规范：" + error + "\n严格只输出 JSON 实例，不增加字段、不缩写 ID：\n" + json.dumps(schema, ensure_ascii=False)
        raise ValueError(f"{caller}: structured correction exhausted ({retries} attempts): {error}")

    def plan(self, context, session_prompt, view, turn_no):
        progress, stage_item = self.progress(context.pair_key, context.session.cbt_session_id)
        ids = [x["id"] for x in stage_item["subgoals"]]
        next_id = SESSION_TASK_PLANNER_CLOSE if all(progress["subgoals"][key]["status"] == "complete" for key in ids) else progress["active_subgoal_id"]
        fallback = {"subgoal_updates": [], "next_subgoal_id": next_id if next_id in ids or next_id == SESSION_TASK_PLANNER_CLOSE else ids[0]}
        raw, normalized, error, prompt = {}, copy.deepcopy(fallback), "", ""
        try:
            fields = {"CURRENT_SESSION_PROMPT": session_prompt,
                      "SUBGOAL_PROGRESS": compact_progressive_d_subgoal_progress_text(stage_item, progress, self.glossary["macro_stages"]),
                      "LATEST_PATIENT_REPLY": context.latest_patient_reply,
                      "DIALOGUE_HISTORY": view["conversation"] or "[对话尚未开始]",
                      "ELAPSED_MINUTES": str(view["elapsed_minutes"]), "TURN_NO": str(turn_no)}
            prompt = load_prompt_template(str(asset_path(self.config, "planner")), fields, fields.keys())
            schema = object_schema({"subgoal_updates": {"type": "array", "items": object_schema({
                "subgoal_id": {"type": "string", "enum": ids},
                "status": {"type": "string", "enum": ["partial", "completed"]}})},
                "next_subgoal_id": {"type": "string", "enum": ids + [SESSION_TASK_PLANNER_CLOSE]}})
            def check(value):
                normalize_session_task_planner_output(value, ids)
                if not context.latest_patient_reply and value["subgoal_updates"]:
                    raise ValueError("opener cannot count public intake as new patient progress")
            raw = self._structured(context, prompt, schema, "cbt_session_task_planner", "think",
                                   self.config["controller"]["planner_retry"], turn_no, check)
            normalized = normalize_session_task_planner_output(raw, ids)
            # The opener has no new patient evidence, regardless of a bad Planner response.
            if not context.latest_patient_reply and normalized["subgoal_updates"]:
                raise ValueError("opener cannot count public intake as new patient progress")
            normalized["subgoal_updates"] = merge_progressive_d_planner_updates(progress, stage_item, normalized["subgoal_updates"], context.session.meeting_id)
        except Exception as exc:
            normalized, error = fallback, str(exc)
        self._record(context, "session_task_planner_llm", prompt, raw, normalized, turn_no,
                     route="think_llm", caller="cbt_session_task_planner", error=error)
        return normalized, compact_session_task_plan_text(normalized, stage_item)

    def select(self, context, route, state_text, view, plan, goal, turn_no):
        fallback = safe_strategy_selector_fallback(route["allowed_primary_strategies"], route["allowed_micro_skills"])
        prompt, raw, normalized, error = "", {}, copy.deepcopy(fallback), ""
        try:
            fields = {"LATEST_PATIENT_REPLY": context.latest_patient_reply, "PATIENT_STATE": state_text,
                      "DIALOGUE_HISTORY": view["conversation"], "NEXT_SUBGOAL_ID": plan["next_subgoal_id"] or "[当前流程未提供]",
                      "TURN_GOAL": goal, "CANDIDATE_STRATEGIES": compact_route_text(route, self.glossary)}
            prompt = load_prompt_template(str(asset_path(self.config, "selector")), fields, fields.keys())
            schema = object_schema({"primary_strategy": {"type": "string", "enum": route["allowed_primary_strategies"]},
                                    "micro_skill": {"type": "string", "enum": route["allowed_micro_skills"]}})
            raw = self._structured(context, prompt, schema, "cbt_response_strategy_selector", "think",
                                   self.config["controller"]["selector_retry"], turn_no)
            normalized = normalize_response_strategy_selector_output(raw, route)
            if normalized == fallback and raw != fallback:
                error = "selector_output_invalid_or_outside_candidates"
        except Exception as exc:
            error = str(exc)
        self.trace.append("response_strategy_selector_llm", meeting_id=context.session.meeting_id, turn_no=turn_no,
                          prompt_text=prompt, output={"raw_output": raw, "normalized_output": normalized, "router": route},
                          meta={"route": "think_llm", "caller": "cbt_response_strategy_selector", "error": error})
        return normalized

    def decide(self, context, session_prompt, view, background, turn_no):
        tracker = self.tracker(context.pair_key)
        patient_state = copy.deepcopy(tracker["latest_patient_state"])
        routed = copy.deepcopy(patient_state)
        risk = self.risk_state(context.pair_key)
        monitored = False
        if tracker["high_risk_seen"]:
            routed["risk_level"] = "high"
        elif patient_state["risk_level"] == "possible" and risk["checked"] and not risk["check_pending"]:
            monitored, routed["risk_level"] = True, "none"
        progress, _ = self.progress(context.pair_key, context.session.cbt_session_id)
        route_session = context.session.cbt_session_id
        side = progress["side_step"]["active"]
        if progress["soft_step_back"]["active"] and not side:
            target = progress["soft_step_back"]["target_subgoal_id"]
            route_session = next((stage for stage, item in self.stage_map.items() if any(x["id"] == target for x in item["subgoals"])), route_session)
        try:
            route = route_strategies(route_session, routed, self.strategy_map, side_step_active=side)
            if monitored:
                route.update(applied_rule="risk_possible_monitored", explanation="本次可能风险已经完成一次安全核对，继续当前 CBT 主线并保持监测。")
            if route_session != context.session.cbt_session_id:
                route.update(applied_rule="soft_step_back_target", explanation=f"soft step-back temporarily reuses configured predecessor strategies from {route_session}")
        except Exception as exc:
            route = {"allowed_primary_strategies": ["support_stabilize"], "allowed_micro_skills": ["validation", "focused_question"],
                     "applied_rule": "config_error_fallback", "explanation": str(exc)}
        plan, plan_text = self.plan(context, session_prompt, view, turn_no)
        # plan() may rebuild the stored progress dict; fetch its updated instance.
        progress, _ = self.progress(context.pair_key, context.session.cbt_session_id)
        threshold = self.config["controller"]["completion_threshold_ratio"]
        audit = progressive_d_completion_audit(progress, high_risk_seen=False, threshold_ratio=threshold)
        reached = audit["completion_reason"] == "score_threshold"
        enabled = reached or view["elapsed_minutes"] >= self.config["consultation_time"]["earliest_closing_check_minutes"]
        state_text = compact_progressive_d_patient_state_text(patient_state)
        fields = {"CURRENT_SESSION_PROMPT": session_prompt, "SESSION_TASK_PLAN": plan_text,
                  "LATEST_PATIENT_REPLY": context.latest_patient_reply, "DIALOGUE_HISTORY": view["conversation"],
                  "PATIENT_STATE": state_text, "LONG_TERM_CASE_BACKGROUND": background or "<长期病例背景>\n暂不可用\n</长期病例背景>",
                  "ELAPSED_MINUTES": str(view["elapsed_minutes"]), "TURN_NO": str(turn_no),
                  "TARGET_DURATION_MINUTES": str(self.config["consultation_time"]["target_duration_minutes"]),
                  "MAX_TURNS": str(self.config["session_protocol"]["max_loops"]),
                  "TERMINATION_RULES": asset_path(self.config, "termination").read_text(encoding="utf-8").strip() if enabled else ""}
        prompt, raw, error = "", {}, ""
        try:
            prompt = load_prompt_template(str(asset_path(self.config, "judge")), fields, fields.keys())
            # Standalone revision: always collect the raw termination signal.
            # Progress still gates normal completion, never a patient-requested stop.
            contract_start, contract_end = prompt.index("<输出要求>"), prompt.index("</输出要求>") + len("</输出要求>")
            prompt = prompt[:contract_start] + (
                '<输出要求>只输出 {"turn_goal":"非空本轮目标","terminate":false}，两个字段必填。'
                'terminate 表示本句后结束本场的信号；正常完成仍受进度/时间门控。'
                '患者明确要求停止会谈时优先尊重。模糊结束意愿最多澄清一次。'
                '结束目标只作简短告别，不提问、不要求回复。</输出要求>') + prompt[contract_end:]
            schema = object_schema({"turn_goal": {"type": "string", "pattern": r"\S"}, "terminate": {"type": "boolean"}})
            raw = self._structured(context, prompt, schema, "cbt_minimal_dialog_judge", "forced",
                                   self.config["controller"]["judge_retry"], turn_no)
            normalized = normalize_progressive_d_judge_output(raw, termination_check_enabled=enabled)
        except Exception as exc:
            error, normalized = str(exc), safe_judge_fallback()
        normalization_fallback = normalized == safe_judge_fallback() and raw != normalized
        normalized, termination = apply_termination(context, raw, normalized, enabled, self.state)
        if normalized["terminate"] and not termination["reason"] and turn_no < self.config["session_protocol"]["min_loops"]:
            normalized["terminate"] = False
        if raw.get("terminate") is True and not normalized["terminate"] and termination["signal"] != "ambiguous":
            # Do not speak an ending while still requesting another patient turn.
            normalized["turn_goal"] = "承接患者最新材料，继续尚未完成的当前小目标或低负荷整合；不告别，不要求重复已经明确的内容。"
        self._record(context, "judge_llm", prompt, raw, normalized, turn_no, route="forced_llm", error=error,
                     termination_check_enabled=enabled, subgoal_progress_threshold_reached=reached,
                     completion_threshold_ratio=threshold, normalization_fallback=normalization_fallback,
                     termination_policy=termination)
        selected = self.select(context, route, state_text, view, plan, normalized["turn_goal"], turn_no)
        output = {**normalized, **selected, "valid": True, "_patient_observation_state": state_text,
                  "_root_complaint_strategy_context": background}
        if termination["reason"]:
            output["_termination_reason"] = termination["reason"]
        if selected["primary_strategy"] == "safety_check":
            risk.update(awaiting_patient_response=True, check_pending=False)
        return output

    def guidance(self, decision):
        def full_term(key, section):
            item = self.glossary[section].get(key, {})
            if isinstance(item, dict):
                label = str(item.get("label", "") or "").strip()
                instruction = str(item.get("instruction", "") or "").strip()
                return f"{label}。执行要点：{instruction}" if label and instruction else label or key
            return key
        observation = decision["_patient_observation_state"] or "暂不可用"
        background = decision["_root_complaint_strategy_context"] or "<长期病例背景>\n暂不可用\n</长期病例背景>"
        if decision["terminate"]:
            return ("本句后结束当前会谈。只用一句简短、尊重的告别；不提出问题、不邀请回答，"
                    "不继续执行治疗策略、不把尚未完成的 CBT 目标说成已完成。\n本轮目标：" + decision["turn_goal"])
        return ("回应顺序：先用一句话简短复述患者刚表达的内容或情绪并表示理解，再执行本轮策略；复述必须具体，避免空泛套话。\n"
                f"主要策略：{full_term(decision['primary_strategy'], 'primary_strategies')}\n"
                f"微技能：{full_term(decision['micro_skill'], 'micro_skills')}\n本轮目标：{decision['turn_goal']}\n"
                f"<患者状态摘要>\n{background}\n\n患者当前观察状态：\n{observation}\n</患者状态摘要>\n"
                "回应边界：围绕一个明确材料缺口推进；不要重复泛问感受、身体感觉或已经核对过的安全问题。")

    def finish_meeting(self, context, *, aborted=False):
        processed = self.state.setdefault("processed_meetings", {})
        if context.session.meeting_id in processed:
            return copy.deepcopy(processed[context.session.meeting_id])
        tracker = self.tracker(context.pair_key)
        current = self.progression.resolve_current_session(context.doctor_name, context.intake.name)
        stage = context.session.cbt_session_id
        reason = ""
        if tracker["tracker_meeting_id"] != context.session.meeting_id:
            reason = "meeting_state_stale"
        elif self.config["source_controller_version"] != PROGRESSIVE_D_CONTROLLER_VERSION:
            reason = "controller_version_mismatch"
        elif current["current_session"] != stage or self.config["session_protocol"]["order"][current["current_index"]] != stage:
            reason = "legacy_state_invalid"
        elif aborted:
            reason = "externally_aborted"
        if reason:
            stage_item = self.stage_map[stage]
            progress = initialize_subgoal_progress_state(stage, stage_item,
                       self.state.get("subgoal_progress_by_pair", {}).get(context.pair_key),
                       include_side_step=True, include_stage_adapter=True, include_evidence_turn_id=False,
                       include_batch_control=True, controller_version=self.config["source_controller_version"])
        else:
            progress, stage_item = self.progress(context.pair_key, stage)
        ids = [x["id"] for x in stage_item["subgoals"]]
        payload = normalize_progressive_d_control_eval({
            "subgoals": [{"subgoal_id": key, "progress": progress["subgoals"][key]["status"], "blocking_factor": progress["subgoals"][key]["blocking_factor"]} for key in ids],
            "recommended_action": "stay", "target_subgoal_id": "", "reason": "control_eval_disabled_use_planner_progress",
        }, ids, ())
        candidate = copy.deepcopy(progress)
        if context.session.meeting_id in candidate["meeting_ids_in_current_prompt"]:
            reason = "duplicate_meeting"
        if not reason:
            candidate["meeting_ids_in_current_prompt"].append(context.session.meeting_id)
            candidate["meetings_in_current_prompt"] = len(candidate["meeting_ids_in_current_prompt"])
            self.state["subgoal_progress_by_pair"][context.pair_key] = candidate
        audit = progressive_d_completion_audit(candidate, high_risk_seen=tracker["high_risk_seen"], threshold_ratio=self.config["controller"]["completion_threshold_ratio"])
        completed = bool(audit["session_prompt_complete"] and not reason)
        adapter = {**audit, "recommended_action": "stay", "effective_action": "hold" if reason else "advance_stage" if completed else "stay",
                   "session_end": completed, "reason": reason or audit["completion_reason"], "session_prompt_complete": completed}
        record = {"meeting_id": context.session.meeting_id, "legacy_session": stage, "macro_stage": stage_item["macro_stage"],
                  "subgoals": payload["subgoals"], "recommended_action": "stay", "target_subgoal_id": "",
                  "reason": payload["reason"], "valid": not bool(reason), "error": reason,
                  "evaluation_source": "planner_progress_state", "llm_called": False,
                  "transition_adapter": adapter, "cbt_controller_version": PROGRESSIVE_D_CONTROLLER_VERSION}
        transition = self.progression.on_chat_finished(context.doctor_name, context.intake.name, context.chats,
                    context.session.meeting_id, context.session.start_at, session_eval_end=completed)
        result = {"control_record": record, "completion_audit": adapter, "transition": transition}
        processed[context.session.meeting_id] = copy.deepcopy(result)
        self.progress(context.pair_key, transition["current_session"])
        self.trace.append("session_completion_audit", meeting_id=context.session.meeting_id, output=result)
        return result
