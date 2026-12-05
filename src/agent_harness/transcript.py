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

    def message(self, m: Message, usage: dict[str, Any] | None = None) -> None:
        row: dict[str, Any] = {"type": "message", "message": m.to_dict()}
        if usage is not None:
            row["usage"] = usage  # what the run had used when this was written; a resumed run counts on from it
        self._add(row)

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
    usage: dict[str, Any] = field(default_factory=dict)


def _lines(path: Path) -> list[bytes]:
    return path.read_bytes().split(b"\n")


def repair(path: Path) -> None:
    """Remove a last line that was cut while being written, so new lines are not glued to it."""
    data = path.read_bytes()
    if not data or data.endswith(b"\n"):
        last = data.rstrip(b"\n").rsplit(b"\n", 1)[-1]
        try:
            json.loads(last.decode("utf-8"))
            return
        except (ValueError, UnicodeDecodeError):
            path.write_bytes(data.rstrip(b"\n")[: -len(last)] if last else data)
            return
    keep = data[: data.rfind(b"\n") + 1]
    tail = data[len(keep):]
    try:
        json.loads(tail.decode("utf-8"))
        path.write_bytes(data + b"\n")   # a whole line that only lacks its line end
    except (ValueError, UnicodeDecodeError):
        path.write_bytes(keep)


def load(path: Path) -> Loaded:
    """The run as it stood at the last line. A last line cut while being written is ignored;
    any other line that cannot be understood is a ValueError naming the line."""
    out = Loaded({}, [], None)
    lines = [x for x in _lines(path)]
    while lines and not lines[-1].strip():
        lines.pop()
    for i, raw in enumerate(lines):
        try:
            row = json.loads(raw.decode("utf-8"))
            if not isinstance(row, dict):
                raise ValueError("not an object")
            kind = row.get("type")
            if kind == "start":
                if not isinstance(row.get("config", {}), dict):
                    raise ValueError("config is not an object")
                out.start = row
            elif kind == "message":
                out.messages.append(Message.from_dict(row["message"]))
                if isinstance(row.get("usage"), dict):
                    out.usage = row["usage"]
            elif kind == "compaction":
                out.messages = [Message.from_dict(m) for m in row["messages"]]
            elif kind == "event" and row.get("name") == "fetched":
                out.fetched.update(str(u) for u in row["urls"])
            elif kind == "end":
                out.end = row
                if isinstance(row.get("usage"), dict):
                    out.usage = row["usage"]
            if kind in ("message", "compaction"):
                out.end = None  # work after an end line: the run was resumed
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError) as e:
            if i == len(lines) - 1:
                break
            raise ValueError(f"{path}: line {i + 1} is damaged ({type(e).__name__}: {e})") from None
    if not out.start:
        raise ValueError(f"{path}: no start line; not a transcript")
    return out
