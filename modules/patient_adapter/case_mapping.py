"""Frozen T0 projections, never a Full graph/runtime loader for simulators."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from modules.doctor_adapter.context import PROJECT_ROOT, PublicIntake, digest
from .contracts import PatientCaseView

DEFAULT_CASE = PROJECT_ROOT / "experiments/config/patient_adapter/common_case_lrn_0929_v1.json"


def pointer(value, path):
    for key in path.strip("/").split("/"):
        key = key.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def load_case(path=None, *, verify_sources=True):
    bundle = json.loads(Path(path or DEFAULT_CASE).read_text(encoding="utf-8"))
    if bundle.get("schema_version") != 1 or set(bundle) != {"schema_version", "patient", "public_intake", "evaluation", "source_witnesses"}:
        raise ValueError("invalid common case bundle")
    patient = PatientCaseView.from_dict(bundle["patient"])
    intake = PublicIntake.from_dict(bundle["public_intake"])
    if patient.case_id != intake.case_id or patient.name != intake.name or patient.age != intake.age:
        raise ValueError("patient/public starting-case identity mismatch")
    evaluation = bundle["evaluation"]
    if evaluation["core_belief"] != patient.core_belief or evaluation["root_complaint_anchor"] != patient.relevant_history:
        raise ValueError("evaluation truth differs from common starting patient case")
    if verify_sources:
        for witness in bundle["source_witnesses"]:
            source = PROJECT_ROOT / witness["path"]
            if hashlib.sha256(source.read_bytes()).hexdigest() != witness["sha256"]:
                raise ValueError(f"starting source drift: {witness['path']}")
            value = pointer(json.loads(source.read_text(encoding="utf-8")), witness["pointer"])
            if value != witness["value"]:
                raise ValueError("starting-case source pointer changed")
        for fact in evaluation["longitudinal_catalog"]["facts"]:
            filename = "agent.json" if fact["source"] == "agent_config" else "depression_config_moderate.json"
            matches = [w for w in bundle["source_witnesses"] if w["path"].endswith("/"+filename) and w["pointer"] == fact["pointer"]]
            if len(matches) != 1 or matches[0]["value"] != fact["source_quote"]:
                raise ValueError("evaluation catalog requires a verified starting-case witness")
        frozen_catalog = json.loads((PROJECT_ROOT / "humanlike_validation/lin_ruoning_longitudinal_facts.json").read_text())
        frozen_static = json.loads((PROJECT_ROOT / "humanlike_validation/static_profile_v6_lrn_facts.json").read_text())
        if evaluation["longitudinal_catalog"] != frozen_catalog or evaluation["static_fact_table"] != frozen_static:
            raise ValueError("review/version evaluation catalogs before changing the frozen case")
        if evaluation["patienthub_profile"]["stable_facts"] != [f for f in frozen_catalog["facts"] if f["kind"] == "stable"]:
            raise ValueError("PatientHub reference differs from the frozen catalog")
    return patient, intake, copy.deepcopy(bundle["evaluation"]), bundle


def psi_profile(case):
    exp = case.experiences[0]
    return {"name": case.name, "history": case.relevant_history + "\n" + "\n".join(case.stable_facts)
            + "\n起点表达风格：" + "；".join(case.style.values()),
            "core_belief": case.core_belief, "intermediate_belief": "；".join(case.intermediate_beliefs) or "未提供",
            "intermediate_belief_depression": "未另行提供；不要编造", "coping_strategies": "；".join(case.coping_strategies),
            "situation": exp["situation"], "auto_thoughts": exp["thought"], "emotion": exp["emotion"], "behavior": exp["behavior"]}


def anna_portrait(case, run_id):
    return {"age": case.age, "gender": case.gender, "occupation": "病例起点仍上课，具体学籍和职业未提供",
            "martial_status": "未知，病例未提供", "symptoms": case.experiences[0]["emotion"] + "；" + case.experiences[0]["behavior"],
            "_case_id": case.case_id, "_seeker_id": run_id, "_initial_statement": case.experiences[0]["situation"]}


def mind_voyager_case(case):
    return {"name": case.name, "source": "common_case_starting_projection",
            "internal_cognitive_diagram": {"relevant_history": case.relevant_history + "\n" + "\n".join(case.stable_facts),
                "core_beliefs": [case.core_belief], "intermediate_beliefs": list(case.intermediate_beliefs),
                "coping_strategies": "；".join(case.coping_strategies)},
            "external_experiences": [{"situation": x["situation"],
                "reaction": "；".join((x["thought"], x["emotion"], x["behavior"]))} for x in case.experiences]}


def patient_act_case(case):
    exp = case.experiences[0]
    profile = {
        "demographics": {"name": case.name, "gender": "female" if case.gender == "女" else "male",
            "age_group": "Adult", "occupation": "起点仍上课；具体学籍和职业未提供", "marital_status": "unknown",
            "cultural_background": "病例未提供"},
        "problem_formulation": {"presenting_problem": {"situation": exp["situation"], "impact": [exp["behavior"]]},
            "precipitating_factors": [case.relevant_history], "predisposing_factors": {"psychological": [], "social": []},
            "perpetuating_factors": {"internal": list(case.intermediate_beliefs), "external": [exp["situation"]]},
            "protective_factors": {"internal": [], "external": []}},
        "psychological_formulation": {"intermediate_beliefs": list(case.intermediate_beliefs),
            "automatic_thoughts": [exp["thought"]], "triggers": [exp["situation"]],
            "coping_patterns": list(case.coping_strategies), "emotional_range": exp["emotion"],
            "interpersonal_patterns": []},
    }
    memory = []
    for path, content, level, tags in [
        ("profile.psychological_formulation.triggers.0", exp["situation"], 2.5, ["协作", "消息", "回复"]),
        ("profile.psychological_formulation.automatic_thoughts.0", exp["thought"], 3., ["主动", "回应", "担心"]),
        ("profile.psychological_formulation.coping_patterns.0", case.coping_strategies[0], 2.5, ["退缩", "删改", "消息"]),
        ("case.core_belief", case.core_belief, 3.5, ["喜欢", "值得", "无人回应"]),
        ("case.relevant_history", case.relevant_history, 3., ["校园", "误会", "同伴"]),
    ]:
        memory.append({"field_path": path, "content": content, "disclosure_level": level,
                       "activation_tags": tags, "generates_discomfort": level > 2.5})
    for index, content in enumerate(case.stable_facts):
        known_tags = (["年龄", "多大", "岁"], ["上课", "学校", "练习稿"], ["绘画", "速写", "爱好"])
        tags = known_tags[index] if index < len(known_tags) else ["人物背景", "经历", "起点"]
        memory.append({"field_path": f"case.stable_facts.{index}", "content": content, "disclosure_level": 2.5,
                       "activation_tags": list(tags), "generates_discomfort": False})
    data = {"profile": profile, "seed": {"gender": profile["demographics"]["gender"], "age_group": "Adult",
        "ethnicity": "unknown", "occupation_type": "未提供", "core_belief_theme": "I am unlovable", "attachment_style": "unknown"},
        "memory": {"items": memory}, "case": {"core_belief": case.core_belief, "relevant_history": case.relevant_history,
                                               "stable_facts": list(case.stable_facts)}}
    for item in memory:
        actual = data
        for key in item["field_path"].split("."):
            actual = actual[int(key)] if isinstance(actual, list) else actual[key]
        if item["content"] != actual:
            raise ValueError("PatientAct memory source does not match case field")
    return data


def projection_manifest(case, baseline_id, value):
    return {"schema_version": 1, "baseline_id": baseline_id, "case_sha256": case.sha256,
            "projection_sha256": digest(value), "projection": copy.deepcopy(value),
            "sources": copy.deepcopy(dict(case.sources)), "unknown": list(case.unknown),
            "inferred_controls": {"patientact": "disclosure levels/tags and belief theme are adapted controls, attachment unknown",
                                  "mindvoyager": "hard is an experiment control, not case GT"}.get(baseline_id, "")}
