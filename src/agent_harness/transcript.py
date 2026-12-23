"""The record of a run: one JSON object per line, written as things happen."""

from __future__ import annotations

import json
import math
import os
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .messages import Message

try:
    import fcntl
except ImportError:   # not on Windows: no lock between processes there
    fcntl = None  # type: ignore[assignment]

Listener = Callable[[str, dict[str, Any]], None]


class Transcript:
    """The record of one agent's work. Each line is also handed to the listeners (the live displays), with
    a label: "" for the main agent, "sub-N" for a sub-agent."""

    def __init__(self, path: Path, listeners: list[Listener] | None = None, label: str = "") -> None:
        self.path = path
        self.listeners = listeners if listeners is not None else []
        self.label = label
        path.parent.mkdir(parents=True, exist_ok=True)

    def _add(self, row: dict[str, Any]) -> None:
        row["at"] = round(time.time(), 3)
        # backslashreplace: text from a tool can hold a half character that UTF-8 cannot write; the record must not fail on it.
        with self.path.open("a", encoding="utf-8", errors="backslashreplace") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
        for listen in list(self.listeners):
            try:
                listen(self.label, row)
            except Exception:
                continue

    def start(self, mode: str, task: str, config: dict[str, Any]) -> None:
        self._add({"type": "start", "mode": mode, "task": task, "config": config})

    def message(self, m: Message, usage: dict[str, Any] | None = None) -> None:
        row: dict[str, Any] = {"type": "message", "message": m.to_dict()}
        if usage is not None:
            row["usage"] = usage  # what the run had used when this was written; a resumed run counts on from it
        self._add(row)

    def compaction(self, messages: list[Message], usage: dict[str, Any] | None = None) -> None:
        """After compaction the whole new conversation is written, so a reader never needs older lines."""
        row: dict[str, Any] = {"type": "compaction", "messages": [m.to_dict() for m in messages]}
        if usage is not None:
            row["usage"] = usage
        self._add(row)

    def event(self, name: str, usage: dict[str, Any] | None = None, **data: Any) -> None:
        row: dict[str, Any] = {"type": "event", "name": name, **data}
        if usage is not None:
            row["usage"] = usage
        self._add(row)

    def end(self, status: str, answer: str, usage: dict[str, Any]) -> None:
        self._add({"type": "end", "status": status, "answer": answer, "usage": usage})


@dataclass
class Loaded:
    start: dict[str, Any]
    messages: list[Message]
    end: dict[str, Any] | None
    fetched: set[str] = field(default_factory=set)
    usage: dict[str, Any] = field(default_factory=dict)
    changed: set[str] = field(default_factory=set)
    inbox_offset: int = 0
    questions: int = 0
    lessons_used: list[str] = field(default_factory=list)
    check_failures: list[str] = field(default_factory=list)
    unread_messages: list[str] = field(default_factory=list)   # read from the inbox but never given to the model
    person_messages: list[str] = field(default_factory=list)   # the person's messages, from every row (also before a compaction)
    failure_commit: str | None = None                           # the snapshot at the first failed check
    fix_paths: list[str] = field(default_factory=list)          # files edited after the first failed check        # the highest question number asked so far (q1, q2, ...), so a resumed run goes on from it
    checkpoints: list[str] = field(default_factory=list)
    outside: set[str] = field(default_factory=set)   # of these, the ones that show what changed while no step of the run was working
    working: bool = False   # cut off while a step or the end check could be changing files
    checkpoints_stopped: str = ""   # why snapshots stopped after the first one, if they did: later changes are not known
    undone: bool = False


def _row(raw: bytes) -> dict[str, Any]:
    """One line as a checked row. Raises for anything load() could not use."""
    def no_constant(name: str) -> None:
        raise ValueError(f"{name} is not a number a transcript can hold")

    row = json.loads(raw.decode("utf-8"), parse_constant=no_constant)
    if not isinstance(row, dict):
        raise ValueError("not an object")
    usage = row.get("usage")
    if usage is not None and not (isinstance(usage, dict) and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in usage.values())):
        raise ValueError("usage is not a set of numbers")
    kind = row.get("type")
    if kind == "start" and not isinstance(row.get("config", {}), dict):
        raise ValueError("config is not an object")
    if kind == "message":
        Message.from_dict(row["message"])
    elif kind == "compaction":
        if not isinstance(row["messages"], list) or not row["messages"]:
            raise ValueError("messages is not a list of messages")
        for m in row["messages"]:
            Message.from_dict(m)
    elif kind == "event" and row.get("name") == "fetched" and not (isinstance(row["urls"], list) and all(isinstance(u, str) for u in row["urls"])):
        raise ValueError("urls is not a list of texts")
    return row


@contextmanager
def alone(record: Path) -> Iterator[None]:
    """Work on a run's record as the only process: a ValueError if another one is working on it. The system takes the lock
    back when a process ends, however it ends, so a killed run can go on at once."""
    with record.open("r+b") as f:
        if fcntl is not None:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("this run is still going, in another terminal or program. Follow it with `harness watch RUN_DIR`, or "
                                 "stop it first with `harness say RUN_DIR --stop`") from None
            except OSError:
                pass   # a disk without such locks
        yield


def repair(path: Path) -> None:
    """Make the file end after its last usable line: a line cut while being written, a last line
    that cannot be used and blank lines at the end are removed, so new lines are not glued to them."""
    lines = path.read_bytes().split(b"\n")
    while lines and not lines[-1].strip():
        lines.pop()
    if lines:
        try:
            _row(lines[-1])
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
            lines.pop()
            while lines and not lines[-1].strip():
                lines.pop()
    path.write_bytes(b"\n".join(lines) + (b"\n" if lines else b""))


PERSON = "Message from the person: "   # how the loop gives the person's messages to the model (loop.PERSON)


def load(path: Path) -> Loaded:
    """The run as it stood at the last line. A last line cut while being written is ignored;
    any other line that cannot be understood is a ValueError naming the line."""
    out = Loaded({}, [], None)
    read_texts: list[str] = []
    given_texts: list[str] = []
    paths_by_call: dict[str, str] = {}
    failed_yet = False
    lines = path.read_bytes().split(b"\n")
    while lines and not lines[-1].strip():
        lines.pop()
    for i, raw in enumerate(lines):
        try:
            row = _row(raw)
            kind = row.get("type")
            if kind == "start":
                out.start = row
            elif kind == "message":
                out.messages.append(Message.from_dict(row["message"]))
            elif kind == "compaction":
                out.messages = [Message.from_dict(m) for m in row["messages"]]
            elif kind == "event" and row.get("name") == "fetched":
                out.fetched.update(str(u) for u in row["urls"])
            elif kind == "end":
                out.end = row
            if kind == "event" and row.get("name") == "checkpoint" and isinstance(row.get("commit"), str):
                out.undone = False   # the run went on after an undo: it can be undone again
                out.checkpoints.append(row["commit"])
                if row.get("own") is False:
                    out.outside.add(row["commit"])
            if ((kind == "event" and (row.get("name") == "approval" or (row.get("name") == "tool_start" and row.get("tool") in ("edit", "write", "shell", "check"))))
                    or (kind == "message" and row["message"].get("role") == "assistant" and not row["message"].get("tool_calls"))):
                out.working = True
            elif ((kind == "event" and row.get("name") == "checkpoint" and row.get("own") is not False)
                  or (kind == "message" and row["message"].get("role") == "user")):   # the model is asked again: the step or the end check is over
                out.working = False
            if kind == "event" and row.get("name") in ("check_failed", "self_check_failed") and out.failure_commit is None:
                out.failure_commit = out.checkpoints[-1] if out.checkpoints else None
                failed_yet = True
            if kind == "event" and row.get("name") == "tool_start" and isinstance(row.get("args"), dict):
                paths_by_call[str(row.get("id"))] = str(row["args"].get("path", ""))
            if (kind == "event" and row.get("name") == "tool_end" and failed_yet and row.get("ok") is True
                    and row.get("tool") in ("edit", "write") and paths_by_call.get(str(row.get("id")))):
                p = os.path.normpath(paths_by_call[str(row.get("id"))])
                if p not in out.fix_paths:
                    out.fix_paths.append(p)
            if kind == "event" and row.get("name") == "checkpoints_off" and out.checkpoints:
                out.checkpoints_stopped = str(row.get("reason", "")) or "unknown reason"
            if kind == "event" and row.get("name") == "undone":
                # The files are as they were before the run. If it goes on, its changes are counted from there.
                out.undone, out.failure_commit, failed_yet = True, None, False
                for known in (out.checkpoints, out.outside, out.changed, out.fix_paths, out.check_failures):
                    known.clear()
            if kind == "event" and row.get("name") == "question" and re.fullmatch(r"q\d{1,9}", str(row.get("id", ""))):
                out.questions = max(out.questions, int(str(row["id"])[1:]))
            if kind == "event" and row.get("name") == "lessons_used" and isinstance(row.get("ids"), list):
                out.lessons_used = [str(i) for i in row["ids"]]
            if kind == "event" and row.get("name") == "check_failed" and isinstance(row.get("problems"), list):
                out.check_failures.append("\n".join(str(p) for p in row["problems"]))
            if kind == "event" and row.get("name") == "self_check_failed":   # a check the agent ran itself
                out.check_failures.append(str(row.get("output", "")))
            if kind == "event" and row.get("name") == "inbox_read" and isinstance(row.get("messages"), list):
                read_texts.extend(str(x) for x in row["messages"])
            if kind == "message" and isinstance(row.get("message"), dict) and row["message"].get("role") == "user":
                given_texts.append(str(row["message"].get("text", "")))
            if kind == "event" and row.get("name") == "inbox_read" and isinstance(row.get("offset"), int):
                out.inbox_offset = row["offset"]
            if kind == "event" and row.get("name") == "changed" and isinstance(row.get("files"), list):
                out.changed.update(str(x) for x in row["files"])
            if kind != "end" and isinstance(row.get("usage"), dict):
                # The whole run's usage so far (a sub-agent writes the main agent's). The counters only grow,
                # so the largest value seen is the latest; what was learned about token counts (factor,
                # overhead) goes up and down, so there the last value counts. An end line holds one agent's
                # own share and is not used.
                for k, v in row["usage"].items():
                    out.usage[k] = v if k in ("factor", "overhead") else max(out.usage.get(k, 0), v)
            if kind in ("message", "compaction"):
                out.end = None  # work after an end line: the run was resumed
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError) as e:
            if i == len(lines) - 1:
                break
            raise ValueError(f"{path}: line {i + 1} is damaged ({type(e).__name__}: {e})") from None
    if not out.start:
        raise ValueError(f"{path}: no start line; not a transcript")
    # Messages read from the inbox but never given to the model (the run was cut in between): a resume gives them.
    given = [t[len(PERSON):] for t in given_texts if t.startswith(PERSON)]
    out.person_messages = list(given)
    for text in read_texts:
        if text in given:
            given.remove(text)
        else:
            out.unread_messages.append(text)
    return out
