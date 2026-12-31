"""Ghi trace JSONL (cho máy đọc) và in tóm tắt từng sự kiện (cho người đọc)."""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path


class Trace:
    def __init__(self, folder: Path, echo: bool = True):
        self.trace_id = uuid.uuid4().hex[:12]
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{self.trace_id}.jsonl"
        self.echo = echo

    def write(self, event: str, message: str, **data) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        record = {"trace_id": self.trace_id, "time": now, "event": event, **data}
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
        if self.echo:
            print(message, flush=True)
