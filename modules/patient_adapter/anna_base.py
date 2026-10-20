"""Anna base dynamic chain and native LanceDB memory, scoped to one run."""
from __future__ import annotations

import copy
import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from modules.doctor_adapter.context import digest
from modules.doctor_adapter.trace import atomic_json
from .base import BasePatientAdapter, json_state
from .case_mapping import anna_portrait, projection_manifest


class StrictEmbedding:
    """Real semantic service only. No hash or lexical fallback in live runs."""
    def __init__(self, config):
        self.config, self.client = copy.deepcopy(config), None

    def embed_texts(self, texts):
        if self.client is None:
            from openai import OpenAI
            import os
            self.client = OpenAI(base_url=self.config["base_url"],
                api_key=os.environ.get(self.config.get("api_key_env", ""), "EMPTY"),
                timeout=self.config.get("timeout_seconds", 60), max_retries=0)
        response = self.client.embeddings.create(model=self.config["model"], input=texts)
        vectors = [x.embedding for x in response.data]
        if len(vectors) != len(texts) or any(len(v) != self.config["dimension"] for v in vectors):
            raise ValueError("Anna semantic embedding count/dimension mismatch")
        return vectors

    def embed_query(self, text):
        return self.embed_texts([text])[0]


class FixtureMemory:
    """Native chunking with lexical selection; explicit offline fixture only."""
    kind = "scripted-memory"

    def __init__(self):
        self.chunks = {}

    def index_case(self, **kwargs):
        from .compat.anna_dynamic.memory.chunking import build_memory_chunks
        chunks = build_memory_chunks(**kwargs)
        self.chunks.update({c.id: c for c in chunks})
        return len(chunks)

    def search(self, text, *, seeker_id, top_k):
        from .compat.anna_dynamic.memory.models import MemoryHit
        chunks = [x for x in self.chunks.values() if x.seeker_id == seeker_id]
        chunks.sort(key=lambda x: (x.session_index, sum(c in x.text for c in text)), reverse=True)
        return [MemoryHit(x.id, x.seeker_id, x.case_id, x.session_id, x.source_type, x.memory_type,
                          x.text, 1., x.role, x.turn_start, x.turn_end, x.section, x.metadata) for x in chunks[:top_k]]

    @staticmethod
    def format_hits(hits):
        from .compat.anna_dynamic.memory.store import LanceMemoryStore
        return LanceMemoryStore.format_hits(None, hits)


class AuditedMemory:
    def __init__(self, store, runtime, run_id):
        self.store, self.runtime, self.run_id = store, runtime, run_id
        self.retrievals = []

    def index_case(self, **kwargs):
        if kwargs["seeker_id"] != self.run_id:
            raise ValueError("Anna memory owner mismatch")
        return self.store.index_case(**kwargs)

    def search(self, text, *, seeker_id, top_k):
        if seeker_id != self.run_id:
            raise ValueError("Anna retrieval must be within this run")
        hits = self.store.search(text, seeker_id=seeker_id, top_k=top_k)
        if any(x.seeker_id != self.run_id for x in hits):
            raise ValueError("cross-run Anna memory hit")
        self.retrievals.append({"query": text, "meeting_id": self.runtime.meeting_id,
                                "hits": [asdict(x) for x in hits]})
        return hits

    def format_hits(self, hits):
        return self.store.format_hits(hits)


class AnnaBaseAdapter(BasePatientAdapter):
    baseline_id = "anna_base"
    history_policy = "native_previous_conversations_report_and_lancedb"
    reset_policy = "rebuild_dynamic_patient_with_own_completed_sessions"

    def initialize(self, common_case):
        result = super().initialize(common_case)
        if self.config.get("complaint_use_sft_model", False) or self.config.get("emotion_use_sft_model", False):
            raise ValueError("this adapter is AnnaAgent-base, not the SFT variant")
        self.portrait = anna_portrait(self.case, self.run_id)
        self.t0_context = "\n".join([f"你是{self.case.name}。", self.case.relevant_history,
            "起点核心信念（允许随治疗改变）："+self.case.core_belief, *self.case.stable_facts,
            "起点表达风格："+"；".join(self.case.style.values())])
        self.portrait["_starting_case_context"] = self.t0_context
        self.projection = projection_manifest(self.case, self.baseline_id, self.portrait)
        self.previous, self.report, self.memory_sessions = [], {"范围":"治疗起点病例材料，没有既往会谈", "起点背景": self.t0_context}, []
        if self.runtime.kind == "scripted":
            store = FixtureMemory()
        else:
            if not self.run_dir:
                raise ValueError("live Anna requires run-owned persistent memory path")
            from .compat.anna_dynamic.memory.store import LanceMemoryStore
            store = LanceMemoryStore(Path(self.run_dir) / "patient_memory/anna/lancedb", "own_sessions",
                                     StrictEmbedding(self.config["embedding"]))
        self.store = AuditedMemory(store, self.runtime, self.run_id)
        cfg = SimpleNamespace(model_name=self.runtime.model_for("anna.response"),
            counselor_model_name=self.runtime.model_for("anna.fill_bdi"),
            active_complaint_model_name=self.runtime.model_for("anna.generate_complaint_chain"),
            active_emotion_model_name=self.runtime.model_for("anna.emotion_inference"),
            complaint_use_sft_model=False, emotion_use_sft_model=False, memory_enabled=True,
            memory_top_k=self.config.get("memory_top_k", 4))
        self.context = SimpleNamespace(config=cfg, runtime=self.runtime, rng=self.rng, store=self.store,
            event=self.case.relevant_history + "\n" + self.case.experiences[0]["situation"],
            registry={"anna_engine_config": cfg, "long_term_memory_store": self.store,
                      "long_term_memory_seeker_id": self.run_id})
        return result

    def _begin_native(self):
        from .compat.anna_dynamic.backbone import bind
        from .compat.anna_dynamic.session import MsPatient
        if not self.memory_sessions:
            self._index("case-baseline", 0, [], self.report)
            self.memory_sessions.append("case-baseline")
        with bind(self.context):
            self.native = MsPatient(copy.deepcopy(self.portrait), copy.deepcopy(self.report), copy.deepcopy(self.previous))
            self.native.system += "\n## 冻结起点材料（不是未来治疗结果）\n" + self.t0_context

    def _respond_native(self, text):
        from .compat.anna_dynamic.backbone import bind
        with bind(self.context):
            return self.native.chat(text)

    def _index(self, session_id, ordinal, conversations, report):
        self.store.index_case(seeker_id=self.run_id, case_id=self.case.case_id, portrait=self.portrait,
            report=report, conversations=conversations, session_id=session_id, session_index=ordinal,
            window_size=self.config.get("memory_window_size", 4), window_stride=self.config.get("memory_window_stride", 2))

    def _end_native(self, close):
        conversations = [{"role": "Counselor" if m["role"] == "doctor" else "Seeker", "content": m["content"]}
                         for m in close["messages"]]
        # Source-bound extractive report: cannot promote generated summaries/plans to events.
        report = {"范围": "本方法真实会谈逐字记录；医生建议不是患者已执行事实。",
                  "会谈编号": close["meeting_id"],
                  "患者逐字表达": [m["content"] for m in close["messages"] if m["role"] == "patient"]}
        self._index(close["meeting_id"], self.session["meeting_ordinal"], conversations, report)
        self.previous.extend(conversations)
        self.report = report
        self.memory_sessions.append(close["meeting_id"])
        if self.run_dir:
            atomic_json(Path(self.run_dir) / "patient_memory/anna" / f"{close['meeting_id']}.json",
                        {"conversation": conversations, "report": report, "source_message_ids": [m["message_id"] for m in close["messages"]]})

    def native_state(self):
        state = {"portrait": self.portrait, "memory_sessions": list(self.memory_sessions),
                 "memory_backend": "scripted-memory" if self.runtime.kind == "scripted" else "lancedb_semantic",
                 "retrievals": copy.deepcopy(self.store.retrievals)}
        if hasattr(self, "native"):
            state.update({k: json_state(getattr(self.native, k)) for k in
                ("configuration", "complaint_chain", "chain_index", "event", "situation", "style", "status",
                 "p_bdi", "p_ghq", "p_sass", "bdi", "ghq", "sass", "conversation", "messages", "last_turn_context")})
        return state

    def boundary_memory(self):
        return {"previous_conversations": copy.deepcopy(self.previous), "report": copy.deepcopy(self.report),
                "memory_sessions": list(self.memory_sessions),
                "fixture_chunks": [asdict(x) for x in self.store.store.chunks.values()] if self.runtime.kind == "scripted" else None}

    def restore_boundary_memory(self, value):
        self.previous, self.report, self.memory_sessions = copy.deepcopy(value["previous_conversations"]), copy.deepcopy(value["report"]), list(value["memory_sessions"])
        if self.runtime.kind == "scripted":
            from .compat.anna_dynamic.memory.models import MemoryChunk
            self.store.store.chunks = {x["id"]: MemoryChunk(**x) for x in value["fixture_chunks"]}
