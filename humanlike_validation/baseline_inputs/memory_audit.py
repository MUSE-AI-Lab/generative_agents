"""Read-only proof of R01 recall and final-prompt injection; no model calls."""
import json
from collections import Counter
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def lines(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def merge_retrieval_snapshots(snapshots):
    """Retain cumulative receipts across worker resets, including repeated queries."""
    merged, previous = [], []
    for current in snapshots:
        if current[:len(previous)] == previous:
            merged.extend(current[len(previous):])
        else:
            merged.extend(current)
        previous = current
    return merged


def audit_memory(root, *, by_run=False):
    root = Path(root)
    result = {"doctor": {}, "patient": {}, "violations": [], "formatting_differences": []}
    for directory in sorted(root.glob("runs/*/*/*/*")):
        run = directory.name
        baseline = directory.parts[-4]
        key = run if by_run else baseline
        sessions = [read(p) for p in sorted(directory.glob("sessions/*/standardized_transcript.json"))]
        order = {s["meeting_id"]: s["meeting_ordinal"] for s in sessions}
        trace = lines(directory / "traces/doctor_trace.jsonl")
        doctors = [e for e in trace if e["role"] == "doctor"]
        history = read(directory / "consult_history/manifest.json")
        assert history["run_id"] == run
        records = {mid: read(directory / "consult_history/records" / f"{rid}.json")
                   for mid, rid in history["meeting_to_record"].items()}
        per_session, evidence = [], []
        for session in sessions:
            mid = session["meeting_id"]
            record = records[mid]
            assert record["meeting_id"] == mid and record["record_id"] == history["meeting_to_record"][mid]
            # Every accepted line must actually be in this stored transcript.
            for m in session["messages"]:
                if m["content"] in record["transcript"]:
                    continue
                if m["content"].strip() in record["transcript"]:
                    result["formatting_differences"].append({"run":run,"meeting":mid,
                        "message":m["message_id"],"difference":"outer_whitespace_only"})
                else:
                    result["violations"].append({"run":run,"meeting":mid,
                        "message":m["message_id"],"error":"accepted_line_missing_from_saved_history"})
            events = [e for e in trace if e["role"] == "consult_history" and e["meeting_id"] == mid]
            count = Counter()
            recalled = set()
            for event in events:
                out = event["output"]
                count["gate_calls"] += 1
                count["gate_true"] += bool(out["gate_output"].get("need_retrieval"))
                count["retrieval_nonempty"] += bool(out["retrieval_hits"])
                count["summary_nonempty"] += bool(out["summary_output"])
                hit_ids = []
                for hit in out["retrieval_hits"]:
                    hit_mid = hit["record"]["meeting_id"]
                    hit_ids.append(hit_mid)
                    if hit_mid not in order or order[hit_mid] >= order[mid] or hit["record"] != records.get(hit_mid):
                        result["violations"].append({"run": run, "meeting": mid, "seq": event["seq"], "hit": hit_mid})
                    recalled.add(hit_mid)
                summary = out["summary_output"]
                accepted = [d for d in doctors if d["meeting_id"] == mid and d["turn_no"] == event["turn_no"]]
                injected = bool(summary and any(f"<既往咨询摘要>\n{summary}\n</既往咨询摘要>" in d["prompt_text"] for d in accepted))
                count["injected"] += injected
                count["errors"] += bool(event["meta"].get("error"))
                if summary and not injected and accepted:
                    result["violations"].append({"run": run, "meeting": mid, "seq": event["seq"], "error": "summary_not_in_final_prompt"})
                evidence.append({"meeting": mid, "doctor_turn": event["turn_no"], "history_seq": event["seq"],
                    "gate": out["gate_output"], "hit_sessions": hit_ids, "summary_injected": injected,
                    "doctor_seqs": [d["seq"] for d in accepted], "error": event["meta"].get("error", "")})
            opener = next(d for d in doctors if d["meeting_id"] == mid and d["turn_no"] == 1)
            per_session.append({"meeting": mid, "ordinal": order[mid], "saved": True, **dict(count),
                "hit_sessions": sorted(recalled), "opener_history_injected": "<既往咨询摘要>" in opener["prompt_text"]})
        totals = {key: sum(s.get(key, 0) for s in per_session) for key in
                  ("gate_calls", "gate_true", "retrieval_nonempty", "summary_nonempty", "injected", "errors")}
        result["doctor"][key] = {"run": run, "baseline_id": baseline, "sessions": per_session, "totals": totals, "trace_evidence": evidence}
        starts = [read(p)["native_state"] for p in sorted(directory.glob("sessions/*/patient_state_start.json"))]
        result["patient"][key] = {"run": run, "baseline_id": baseline, "start_messages": [len(s.get("messages", [])) for s in starts],
            "start_trust": [s.get("trust_level") for s in starts], "start_masks": [s.get("visible_internal_keys") for s in starts]}
        if baseline != "anna_base":
            continue
        ends = [read(directory / "sessions" / f"meeting_{s['meeting_ordinal']:03d}" / "patient_state_end.json")["native_state"]
                for s in sessions]
        end = ends[-1]
        retrievals = merge_retrieval_snapshots([s["retrievals"] for s in ends])
        reports = []
        for s in sessions:
            p = directory / "patient_memory/anna" / f"{s['meeting_id']}.json"
            r = read(p)
            assert r["report"]["患者逐字表达"] == [m["content"] for m in s["messages"] if m["role"] == "patient"]
            assert r["source_message_ids"] == [m["message_id"] for m in s["messages"]]
            reports.append(s["meeting_id"])
        calls = {c["call_id"]: c for c in lines(root / "api_cost" / run / "patient_calls.jsonl")}
        patient_evidence = []
        for s in sessions:
            by_id = {m["message_id"]: m for m in s["messages"]}
            for m in s["messages"]:
                if m["role"] != "patient":
                    continue
                generation = m["patient_generation"]
                call = next(calls[c] for c in reversed(generation["call_ids"]) if calls[c]["purpose"] == "anna.response" and calls[c]["status"] == "success")
                query = by_id[generation["in_reply_to"]]["content"]
                matches = [r for r in retrievals if r["meeting_id"] == s["meeting_id"] and r["query"] == query]
                reminder = next((x["content"] for x in call["messages"] if x["content"].startswith("当前的情绪状态是：")), "")
                matched = next((r for r in matches if all(h["text"] in reminder for h in r["hits"])), None)
                if matches and not matched:
                    result["violations"].append({"run": run, "message": m["message_id"], "error": "anna_hits_not_in_response"})
                hit_sessions = []
                if matched:
                    for h in matched["hits"]:
                        hit_sessions.append(h["session_id"])
                        if h["seeker_id"] != run or h["session_id"] != "case-baseline" and (h["session_id"] not in order or order[h["session_id"]] >= s["meeting_ordinal"]):
                            result["violations"].append({"run": run, "message": m["message_id"], "error": "anna_cross_run_or_future_hit"})
                patient_evidence.append({"message": m["message_id"], "call_id": call["call_id"],
                    "meeting": s["meeting_id"], "retrieval": bool(matched), "hit_sessions": hit_sessions,
                    "old_session_recall": any(h != "case-baseline" for h in hit_sessions),
                    "hit_texts_in_response_prompt": bool(matched)})
        result["patient"][key].update(reports=reports, memory_backend=end["memory_backend"],
            retrieval_count=len(retrievals), response_evidence=patient_evidence,
            response_recall=sum(e["retrieval"] for e in patient_evidence),
            response_old_session_recall=sum(e["old_session_recall"] for e in patient_evidence))
    return result
