"""Patient-only DTOs. Evaluation truth and doctor control objects are excluded."""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Mapping, Protocol

from modules.doctor_adapter.context import digest, safe_id


@dataclass(frozen=True)
class PatientCaseView:
    case_id: str
    name: str
    age: int
    gender: str
    relevant_history: str
    core_belief: str
    intermediate_beliefs: tuple[str, ...]
    coping_strategies: tuple[str, ...]
    experiences: tuple[dict, ...]
    style: Mapping[str, str]
    stable_facts: tuple[str, ...]
    unknown: tuple[str, ...]
    sources: Mapping[str, dict]

    def __post_init__(self):
        safe_id(self.case_id)
        if type(self.age) is not int or not 0 < self.age < 130:
            raise ValueError("invalid patient age")
        for key in ("name", "gender", "relevant_history", "core_belief"):
            if not isinstance(getattr(self, key), str) or not getattr(self, key).strip():
                raise ValueError(f"missing patient {key}")
        for key in ("intermediate_beliefs", "coping_strategies", "stable_facts", "unknown"):
            value = tuple(getattr(self, key))
            if any(not isinstance(x, str) for x in value):
                raise TypeError(f"{key} must contain strings")
            object.__setattr__(self, key, value)
        experiences = copy.deepcopy(tuple(self.experiences))
        if not experiences:
            raise ValueError("at least one sourced starting experience is required")
        for item in experiences:
            if set(item) != {"situation", "thought", "emotion", "behavior", "source_refs"}:
                raise ValueError("experience must be a starting-case projection")
            if any(not isinstance(item[k], str) for k in ("situation", "thought", "emotion", "behavior")):
                raise TypeError("experience text must be strings")
        object.__setattr__(self, "experiences", experiences)
        object.__setattr__(self, "style", copy.deepcopy(dict(self.style)))
        object.__setattr__(self, "sources", copy.deepcopy(dict(self.sources)))

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            raise ValueError("PatientCaseView requires exactly its allowed starting-case fields")
        return cls(**copy.deepcopy(value))

    def to_dict(self):
        return asdict(self)

    @property
    def sha256(self):
        return digest(self.to_dict())


@dataclass(frozen=True)
class SpokenMessage:
    message_id: str
    meeting_id: str
    role: str
    content: str

    def __post_init__(self):
        safe_id(self.message_id)
        safe_id(self.meeting_id)
        if self.role not in {"doctor", "patient"} or not isinstance(self.content, str) or not self.content.strip():
            raise ValueError("spoken message requires an explicit role and nonempty text")


@dataclass(frozen=True)
class PatientTurn:
    content: str
    in_reply_to: str
    generation_id: str
    status: str = "ok"
    call_ids: tuple[str, ...] = ()


def public_calendar(value):
    if not isinstance(value, dict) or set(value) != {"meeting_id", "meeting_ordinal", "start_at"}:
        raise ValueError("patient calendar excludes CBT stage, prompts and control state")
    safe_id(value["meeting_id"])
    if type(value["meeting_ordinal"]) is not int or value["meeting_ordinal"] < 1:
        raise ValueError("invalid meeting ordinal")
    if datetime.fromisoformat(value["start_at"]).tzinfo is None:
        raise ValueError("calendar requires timezone")
    return copy.deepcopy(value)


class PatientAdapter(Protocol):
    def initialize(self, common_case: PatientCaseView): ...
    def begin_session(self, session: dict): ...
    def respond(self, doctor_message: SpokenMessage) -> PatientTurn: ...
    def end_session(self, close: dict): ...
    def export_state(self) -> dict: ...
    def load_state(self, state: dict): ...
    def export_trace(self) -> dict: ...
