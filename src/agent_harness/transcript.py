"""The record of a run: one JSON object per line, written as things happen."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .messages import Message


class Transcript:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def _add(self, row: dict[str, Any]) -> None:
        row["at"] = round(time.time(), 3)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()

    def start(self, mode: str, task: str, config: dict[str, Any]) -> None:
        self._add({"type": "start", "mode": mode, "task": task, "config": config})

    def message(self, m: Message) -> None:
        self._add({"type": "message", "message": m.to_dict()})

    def compaction(self, messages: list[Message]) -> None:
        """After compaction the whole new conversation is written, so a reader never needs older lines."""
        self._add({"type": "compaction", "messages": [m.to_dict() for m in messages]})

    def event(self, name: str, **data: Any) -> None:
        self._add({"type": "event", "name": name, **data})

    def end(self, status: str, answer: str, usage: dict[str, Any]) -> None:
        self._add({"type": "end", "status": status, "answer": answer, "usage": usage})


@dataclass
class Loaded:
    start: dict[str, Any]
    messages: list[Message]
    end: dict[str, Any] | None
    fetched: set[str] = field(default_factory=set)


def load(path: Path) -> Loaded:
    """The run as it stood at the last line. A last line cut while being written is ignored."""
    out = Loaded({}, [], None)
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            if i == len(lines) - 1:
                break
            raise ValueError(f"{path}: line {i + 1} is not JSON") from None
        kind = row.get("type")
        if kind == "start":
            out.start = row
        elif kind == "message":
            out.messages.append(Message.from_dict(row["message"]))
        elif kind == "compaction":
            out.messages = [Message.from_dict(m) for m in row["messages"]]
        elif kind == "event" and row.get("name") == "fetched":
            out.fetched.update(row.get("urls", []))
        elif kind == "end":
            out.end = row
        if kind != "end" and kind in ("message", "compaction"):
            out.end = None  # work after an end line: the run was resumed
    if not out.start:
        raise ValueError(f"{path}: no start line; not a transcript")
    return out
