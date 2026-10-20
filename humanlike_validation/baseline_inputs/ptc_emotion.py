"""Full Chinese annotation and separately eligible first-eight comparison inputs."""
from humanlike_validation.psi_bench_eval import eligible_patient_session


def to_ptc_sessions(study, turns=8):
    full, comparison, eligibility = [], [], []
    for s in study.sessions:
        messages = [{"role": "doctor" if m["role"] == "doctor" else "patient", "content": m["content"]} for m in s["messages"]]
        meta = {"id": s["meeting_id"], "run": s["run_id"], "dataset": s["baseline_id"], "group": s["baseline_id"],
                "repeat": s["repeat_id"], "case_id": s["case_id"], "cbt_session": s["cbt_session_id"],
                "meeting_ordinal": s["meeting_ordinal"], "meeting": s["meeting_id"], "started_at": s["started_at"], "source": s["source_path"]}
        full.append({**meta, "messages": messages})
        clipped = eligible_patient_session(messages, turns)
        eligibility.append({"id": s["meeting_id"], "dataset": s["baseline_id"], "repeat": s["repeat_id"],
            "eligible": clipped is not None, "reason": None if clipped else f"fewer than {turns} patient turns", "full_patient_turns": sum(m["role"]=="patient" for m in messages)})
        if clipped:
            # Mapping retains merge provenance instead of confusing zero/one-based turn IDs.
            mapping, merged = [], []
            for m in s["messages"]:
                if merged and merged[-1] == m["role"]:
                    mapping[-1].append(m["message_id"])
                else:
                    merged.append(m["role"])
                    mapping.append([m["message_id"]])
            comparison.append({**meta, "messages": clipped[0], "message_id_mapping": mapping[:len(clipped[0])],
                               "patient_turn_count": turns, "full_patient_turns": clipped[1]})
    return full, comparison, eligibility
