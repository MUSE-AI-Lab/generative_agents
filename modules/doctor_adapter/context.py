"""Explicit public DTOs and config validation, with no patient/town objects."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from modules.cbt_minimal_controller import PROGRESSIVE_D_CONTROLLER_VERSION

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "experiments/config/doctor_adapter/progressive_d_0929_observable.json"
ADAPTER_VERSION = "progressive_d_0929_observable_v2"
SESSION_ORDER = ["session1", "session2.1", "session2.2", "session2.3", "session3.1", "session3.2", "session3.3-A", "session3.3-B", "session4.1", "session4.2", "session4.3", "session4.4"]


@dataclass(frozen=True)
class PublicIntake:
    case_id: str
    name: str
    age: int | None = None
    language: str = "中文"
    help_seeking_topic: str = ""
    public_facts: tuple[str, ...] = ()
    sources: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        safe_id(self.case_id)
        if not isinstance(self.name, str) or not self.name.strip() or "::" in self.name:
            raise ValueError("public patient name must be nonempty and exclude '::'")
        if self.age is not None and (type(self.age) is not int or not 0 < self.age < 130):
            raise ValueError("invalid public age")
        if not isinstance(self.language, str) or not isinstance(self.help_seeking_topic, str):
            raise TypeError("public intake text fields must be strings")
        if not isinstance(self.public_facts, (list, tuple)) or any(not isinstance(x, str) for x in self.public_facts):
            raise TypeError("public_facts must be explicitly approved strings")
        if not isinstance(self.sources, Mapping) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in self.sources.items()):
            raise TypeError("sources must be string-to-string provenance")
        object.__setattr__(self, "public_facts", tuple(self.public_facts))
        object.__setattr__(self, "sources", copy.deepcopy(dict(self.sources)))

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> PublicIntake:
        if not isinstance(value, Mapping):
            raise TypeError("case must be PublicIntake or a public-intake mapping")
        unknown = set(value) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"non-public intake fields: {sorted(unknown)}")
        return cls(**copy.deepcopy(dict(value)))

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class SessionSpec:
    meeting_id: str
    meeting_ordinal: int
    start_at: str
    cbt_session_id: str | None = None

    def __post_init__(self):
        safe_id(self.meeting_id)
        if type(self.meeting_ordinal) is not int or self.meeting_ordinal < 1:
            raise ValueError("meeting_ordinal must be a positive integer")
        moment = datetime.fromisoformat(self.start_at)
        if moment.tzinfo is None:
            raise ValueError("session start_at must include a timezone")


@dataclass(frozen=True)
class PatientMessage:
    text: str
    message_id: str | None = None


@dataclass(frozen=True)
class DoctorTurn:
    message: str | None
    doctor_turn_no: int
    meeting_id: str
    cbt_session_id: str
    await_patient_reply: bool
    session_closed: bool
    close_reason: str | None = None


@dataclass(frozen=True)
class SessionResult:
    meeting_id: str
    meeting_ordinal: int
    cbt_session_before: str
    close_reason: str
    transcript: list[dict]
    summary: str
    completion_audit: dict
    transition_action: str
    next_cbt_session_id: str
    treatment_completed: bool
    artifact_refs: dict = field(default_factory=dict)


@dataclass
class DoctorContext:
    intake: PublicIntake
    session: SessionSpec
    doctor_name: str
    transcript: list[dict] = field(default_factory=list)

    @property
    def pair_key(self):
        return f"{self.doctor_name}::{self.intake.name}"

    @property
    def chats(self):
        return [(m["speaker"], m["text"]) for m in self.transcript]

    @property
    def latest_patient_reply(self):
        return next((m["text"] for m in reversed(self.transcript) if m["role"] == "patient"), "")


def safe_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[\w.-]+", value) or value in {".", ".."}:
        raise ValueError(f"unsafe identifier: {value!r}")
    return value


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def asset_path(config, key):
    path = Path(config["assets"][key])
    return path if path.is_absolute() else PROJECT_ROOT / path


def load_config(source=None):
    if source is None or isinstance(source, (str, Path)):
        config = json.loads(Path(source or DEFAULT_CONFIG).read_text(encoding="utf-8"))
    elif isinstance(source, Mapping):
        config = copy.deepcopy(dict(source))
    else:
        raise TypeError("config must be a mapping or JSON path")
    if config.get("schema_version") != 1:
        raise ValueError("unsupported configuration schema")
    for options in config["llm"].values():
        if options.get("api_key") not in {None, "", "EMPTY"}:
            raise ValueError("real credentials must use api_key_env, never config/outputs")
    for relative, expected in config.get("pinned_source_sha256", {}).items():
        actual = hashlib.sha256((PROJECT_ROOT / relative).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"read-only source changed since adapter calibration: {relative}")
    if config.get("adapter_version") != ADAPTER_VERSION:
        raise ValueError("unsupported adapter version")
    if config.get("source_controller_version") != PROGRESSIVE_D_CONTROLLER_VERSION:
        raise ValueError("Progressive D controller version mismatch")
    if config["session_protocol"]["order"] != SESSION_ORDER:
        raise ValueError("0929 Session order must remain intact")
    if config["controller"].get("control_eval_enabled") is not False:
        raise ValueError("0929 adapter uses Planner progress; control_eval must be false")
    if not config["controller"].get("planner_enabled") or not config["controller"].get("selector_enabled"):
        raise ValueError("0929 Planner and Selector must remain enabled")
    for key in ("max_loops", "min_loops", "max_meetings", "interval_days"):
        if type(config["session_protocol"][key]) is not int or config["session_protocol"][key] < 1:
            raise ValueError(f"invalid protocol {key}")
    if config["session_protocol"]["min_loops"] > config["session_protocol"]["max_loops"]:
        raise ValueError("min_loops exceeds max_loops")
    if not 0 < config["controller"]["completion_threshold_ratio"] <= 1:
        raise ValueError("invalid completion threshold")
    for block, keys in {"context": ("recent_exchange_count", "summary_max_chars"), "history": ("retrieve_top_k", "summary_max_chars", "hit_transcript_max_chars"), "consultation_time": ("chars_per_minute", "target_duration_minutes", "earliest_closing_check_minutes")}.items():
        for key in keys:
            if not isinstance(config[block][key], (int, float)) or config[block][key] <= 0:
                raise ValueError(f"invalid {block}.{key}")
    if config["history"]["backend"] not in {"vector", "lexical"}:
        raise ValueError("history backend must be vector or lexical (smoke only)")
    for key in config["assets"]:
        path = asset_path(config, key)
        if not path.is_file() or not path.read_text(encoding="utf-8").strip():
            raise ValueError(f"missing or empty asset: {key}: {path}")
    prompts = json.loads(asset_path(config, "sessions").read_text(encoding="utf-8"))["CBT"]
    if any(not str(prompts.get(s, "")).strip() for s in SESSION_ORDER):
        raise ValueError("missing Session prompt; no silent stage skip allowed")
    name = config["doctor"]["name"]
    if not isinstance(name, str) or not name.strip() or "::" in name:
        raise ValueError("invalid doctor identity")
    return config


def provenance(config):
    sources = ["modules/intervention_manager.py", "modules/session_prompt_injection_manager.py", "modules/cbt_minimal_controller.py", "modules/prompt/scratch.py", "modules/intervention_consult_record.py", "modules/model/llm_model.py"]
    return {
        "source_revision": config["source_revision"],
        "config_sha256": digest(config),
        "asset_sha256": {k: hashlib.sha256(asset_path(config, k).read_bytes()).hexdigest() for k in config["assets"]},
        "source_sha256": {k: hashlib.sha256((PROJECT_ROOT / k).read_bytes()).hexdigest() for k in sources},
        "adapter_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(__file__).parent.glob("*.py")},
    }
