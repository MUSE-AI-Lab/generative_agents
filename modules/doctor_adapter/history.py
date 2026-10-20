"""Run-owned consultation store and gate/retrieval/summary port (46946aa).

The vector backend uses the existing LlamaIndex class lazily. Lexical retrieval
is an explicitly labelled offline test backend, not a replacement in main runs.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from modules.intervention_consult_record import build_consult_history_record, to_conversation_text, validate_consult_history_record

from .context import safe_id
from .prompt_builder import render_asset
from .trace import atomic_json


class DoctorHistoryStore:
    def __init__(self, root, run_id, *, backend="vector", embedding_config=None):
        self.root = Path(root) if root else None
        self.run_id = safe_id(run_id)
        if backend not in {"vector", "lexical"}:
            raise ValueError("unknown history backend")
        self.backend, self.embedding_config = backend, copy.deepcopy(embedding_config or {})
        self.index = None
        self.records = {}
        if self.root and (self.root / "manifest.json").exists():
            manifest = json.loads((self.root / "manifest.json").read_text(encoding="utf-8"))
            if manifest["run_id"] != self.run_id or manifest["backend"] != self.backend:
                raise ValueError("history store owner/backend mismatch")
            for meeting_id, record_id in manifest["meeting_to_record"].items():
                safe_id(record_id)
                record = validate_consult_history_record(json.loads((self.root / "records" / f"{record_id}.json").read_text(encoding="utf-8")))
                if record["meeting_id"] != meeting_id:
                    raise ValueError("history manifest/record mismatch")
                self.records[meeting_id] = record

    def list_records(self):
        return copy.deepcopy(list(self.records.values()))

    def append_completed_meeting(self, context, summary):
        mid = context.session.meeting_id
        transcript = to_conversation_text(context.chats)
        if mid in self.records:
            if self.records[mid]["transcript"] != transcript or self.records[mid]["pair_key"] != context.pair_key:
                raise ValueError("meeting ID collision in history store")
            return copy.deepcopy(self.records[mid])
        record_id = f"consult_{mid}"
        record = validate_consult_history_record(build_consult_history_record(record_id, mid, context.session.start_at,
                     context.doctor_name, context.intake.name, context.pair_key, summary, transcript))
        if self.root:
            atomic_json(self.root / "records" / f"{record_id}.json", record)
        self.records[mid] = record
        if self.root:
            atomic_json(self.root / "manifest.json", {"run_id": self.run_id, "backend": self.backend,
                       "meeting_to_record": {key: value["record_id"] for key, value in self.records.items()}})
        # Preserve the original deferred-index behavior; rebuild from records on retrieval.
        return copy.deepcopy(record)

    def _vector_index(self):
        if self.index is None:
            from modules.storage.index import LlamaIndex
            self.index = LlamaIndex(self.embedding_config, path=str(self.root / "index") if self.root else None)
        for record in self.records.values():
            if not self.index.has_node(record["record_id"]):
                self.index.add_node(record["chat_summary"], metadata={"meeting_id": record["meeting_id"],
                       "pair_key": record["pair_key"], "session_started_at": record["session_started_at"]}, id=record["record_id"])
        if self.root:
            self.index.save()
        return self.index

    def retrieve(self, query, top_k=3):
        if not query.strip() or not self.records:
            return []
        records = {r["record_id"]: r for r in self.records.values()}
        top_k = min(top_k, len(records))
        if self.backend == "vector":
            nodes = self._vector_index().retrieve(query, similarity_top_k=top_k, node_ids=list(records))
            return [{"record_id": n.id_, "score": float(n.score or 0), "record": copy.deepcopy(records[n.id_])}
                    for n in nodes if n.id_ in records]
        tokens = set(re.findall(r"[\w]+|[\u4e00-\u9fff]", query)) | set(query)
        scored = sorted(records.values(), key=lambda r: sum(token in r["chat_summary"] for token in tokens), reverse=True)
        return [{"record_id": r["record_id"], "score": float(sum(token in r["chat_summary"] for token in tokens)),
                 "record": copy.deepcopy(r)} for r in scored[:top_k]]


class DoctorHistoryService:
    def __init__(self, config, runtime, trace, store):
        self.config, self.runtime, self.trace, self.store = config, runtime, trace, store

    def before_reply(self, context, view, turn_no):
        if not self.config["history"]["enabled"] or turn_no <= 1 or not context.latest_patient_reply:
            return ""
        policy = self.config["history"]
        fields = {"speaker": context.doctor_name, "other": context.intake.name, "pair_key": context.pair_key,
                  "latest_utterance": context.latest_patient_reply, "conversation": to_conversation_text(context.chats)}
        gate_prompt = render_asset(self.config, "history_gate", fields)
        summary_prompt, raw, gate, hits, summary, error = "", {}, {}, [], "", ""
        try:
            raw = self.runtime.json(gate_prompt, caller="consult_history_gate", route="think", retry=policy["gate_retry"])
            need = raw.get("need_retrieval", False)
            need = need if isinstance(need, bool) else isinstance(need, str) and need.strip().lower() == "true"
            query = str(raw.get("query", "") or "").strip() if need else ""
            if need and not query:
                query = context.latest_patient_reply
            gate = {"need_retrieval": need, "query": query, "reason": str(raw.get("reason", "") or "")}
            if need:
                hits = self.store.retrieve(query, policy["retrieve_top_k"])
                if hits:
                    summary_prompt = render_asset(self.config, "history_summary", {
                        "speaker": context.doctor_name, "other": context.intake.name, "pair_key": context.pair_key,
                        "query": query, "conversation": view["conversation"],
                        "consult_history_hits": self.render_hits(hits, policy["hit_transcript_max_chars"]),
                    })
                    summary = self.runtime.text(summary_prompt, caller="consult_history_summary", route="think", retry=policy["summary_retry"])
                    summary = self.bounded_excerpt(summary, policy["summary_max_chars"])
        except Exception as exc:
            error = str(exc)
        self.trace.append("consult_history", meeting_id=context.session.meeting_id, turn_no=turn_no,
                          prompt_text="[consult_history_gate_prompt]\n" + gate_prompt + ("\n\n[consult_history_summary_prompt]\n" + summary_prompt if summary_prompt else ""),
                          output={"gate_output": gate, "raw_gate_output": raw, "retrieval_hits": hits, "summary_output": summary},
                          meta={"backend": self.store.backend, "error": error, "route": "think_llm"})
        return f"<既往咨询摘要>\n{summary}\n</既往咨询摘要>" if summary else ""

    @staticmethod
    def bounded_excerpt(text, limit):
        text = str(text or "").strip()
        if limit <= 0 or len(text) <= limit:
            return text
        head = max(1, (limit - 1) // 2)
        tail = max(1, limit - head - 1)
        return f"{text[:head]}…{text[-tail:]}"

    def render_hits(self, hits, limit):
        blocks = []
        for i, hit in enumerate(hits, 1):
            r = hit["record"]
            if r["chat_summary"].strip():
                content = "content_source=consultation_summary\nconsultation_summary=\n" + r["chat_summary"].strip()
            else:
                content = "content_source=transcript_fallback\nfallback_transcript_excerpt=\n" + self.bounded_excerpt(r["transcript"], limit)
            blocks.append(f"[命中记录 {i}]\nrecord_id={r['record_id']}\nmeeting_id={r['meeting_id']}\npair_key={r['pair_key']}\n"
                          f"doctor={r['participants']['doctor']}\npatient={r['participants']['patient']}\nsession_started_at={r['session_started_at']}\n"
                          f"score={hit['score']}\n{content}")
        return "\n\n".join(blocks)
