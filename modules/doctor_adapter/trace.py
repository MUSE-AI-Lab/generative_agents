"""Run-local append-only audit trail; atomic JSON helpers are standalone."""
from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class TraceSink:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.records = []
        if self.path and self.path.exists():
            self.records = [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def append(self, role, *, meeting_id="", turn_no=-1, prompt_text="", output=None, meta=None):
        record = {"seq": len(self.records) + 1, "role": role, "meeting_id": meeting_id,
                  "turn_no": turn_no, "prompt_text": prompt_text, "output": copy.deepcopy(output),
                  "meta": copy.deepcopy(meta or {}), "ts": datetime.now(timezone.utc).isoformat()}
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                stream.flush()
        self.records.append(record)
        return record

    def export(self):
        return copy.deepcopy(self.records)
