"""The inbox of a run: how a person reaches an agent that is working.

Every channel writes here: typing in the terminal, `harness say` from another terminal, the web page. One line per
entry, JSON: {"type": "message", "text": ...}, {"type": "stop"}, {"type": "answer", "id": ..., "answer": ...}.
The agent reads new entries before each step, and while it waits for an answer.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

KINDS = frozenset({"message", "stop", "answer", "resume", "pause"})


class Inbox:
    def __init__(self, path: Path, offset: int = 0) -> None:
        self.path = path
        self.offset = offset          # bytes already read
        self._lock = threading.Lock()

    def post(self, entry: dict[str, Any]) -> None:
        """Add an entry. Safe from several threads of one process; each entry is one write of one line."""
        if entry.get("type") not in KINDS:
            raise ValueError(f"unknown inbox entry: {entry.get('type')!r}")
        line = json.dumps({**entry, "at": round(time.time(), 3)}, ensure_ascii=False) + "\n"
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line)
            f.flush()

    def read_new(self) -> list[dict[str, Any]]:
        """Entries added since the last call. A last line still being written is left for the next call; lines that
        are not a JSON object of a known kind are skipped."""
        try:
            with self.path.open("rb") as f:
                f.seek(self.offset)
                data = f.read()
        except FileNotFoundError:
            return []
        end = data.rfind(b"\n")
        if end < 0:
            return []
        self.offset += end + 1
        out = []
        for raw in data[:end].split(b"\n"):
            try:
                entry = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            if isinstance(entry, dict) and entry.get("type") in KINDS:
                out.append(entry)
        return out
