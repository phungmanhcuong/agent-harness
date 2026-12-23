"""The live view in the terminal: one short line per step, so a person can follow what the agent does.

It reads the same lines that go into the run record, so it can show a run in progress in the same terminal,
or follow a run from a second terminal (`harness watch RUN_DIR`).
"""

from __future__ import annotations

import json
import os
import shlex
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO

from ..context import CHECK_PREFIX
from ..modes import warnings
from .input import choices, visible

LEVELS = ("quiet", "normal", "verbose")
_COLORS = {"dim": "2", "bold": "1", "green": "32", "red": "31", "yellow": "33", "cyan": "36"}
RESUMED_PREFIX = "The run was interrupted and has now resumed."


NEEDS_THE_PERSON = frozenset({"approval_needed", "question", "paused", "resumed_by_person", "stopped", "lesson_learned", "lessons_switched_off"})


def short(text: str, limit: int = 120) -> str:
    one = " ".join(str(text).split())
    return one if len(one) <= limit else one[: limit - 1] + "…"


def describe(tool: str, args: dict[str, Any]) -> str:
    """A tool call in a few words: what a person needs to know at a glance."""
    a = {k: v for k, v in args.items() if v not in (None, "")}
    if tool == "read":
        where = f" from line {a['offset']}" if a.get("offset") else ""
        return f"read {a.get('path', '?')}{where}"
    if tool == "list":
        return f"list {a.get('path', '.')}" + (f" {a['glob']}" if a.get("glob") else "")
    if tool == "search":
        return f'search "{short(str(a.get("pattern", "")), 60)}"' + (f" in {a['path']}" if a.get("path") else "")
    if tool == "edit":
        return f"edit {a.get('path', '?')}"
    if tool == "write":
        lines = str(a.get("content", "")).count("\n") + 1
        return f"write {a.get('path', '?')} ({lines} lines)"
    if tool == "shell":
        return f"run `{short(str(a.get('command', '')), 100)}`"
    if tool == "web_search":
        return f'web search "{short(str(a.get("query", "")), 80)}"'
    if tool == "web_fetch":
        return f"fetch {short(str(a.get('url', '')), 100)}" + (f' (find "{short(str(a["find"]), 40)}")' if a.get("find") else "")
    if tool == "spawn":
        return f"sub-agent: {short(str(a.get('task', '')), 100)}"
    if tool == "plan":
        return "update the plan"
    return f"{tool} {short(json.dumps(a, ensure_ascii=False), 100)}"


class TerminalView:
    """Call it with (label, row) for each record line. `level` is quiet, normal or verbose."""

    def __init__(self, out: TextIO, color: bool | None = None, level: str = "normal", show_end: bool = True) -> None:
        if level not in LEVELS:
            raise ValueError(f"level must be one of {', '.join(LEVELS)}")
        self.out = out
        self.level = level
        self._lock = threading.RLock()   # the loop, the input thread and sub-agents all print
        self.show_end = show_end   # off when the caller prints its own summary at the end
        self.hint = ""             # shown once, under the task line (how to talk to the agent)
        self.sink: Callable[[str, str], None] | None = None   # if set, lines go here (the web page) instead of `out`
        if color is None:
            isatty = getattr(out, "isatty", None)
            color = bool(isatty and isatty()) and not os.environ.get("NO_COLOR")
        self.color = color
        self._check: str | None = None      # the check command of a code run ("" for none), and the files it changed: for the last lines
        self._changed: set[str] = set()

    def note(self, text: str) -> None:
        """A line from the harness itself, not from the run record (hints, the pause message). Shown also with
        --quiet: it answers what the person typed."""
        with self._lock:
            self._say("", text, "dim")

    def _paint(self, text: str, style: str) -> str:
        return f"\x1b[{_COLORS[style]}m{text}\x1b[0m" if self.color else text

    def _say(self, label: str, text: str, style: str = "") -> None:
        prefix = f"  [{visible(label)}] " if label else ""
        # Model text, commands and tool output can hold control characters that move the cursor or hide text:
        # they are written out, so what the person sees is what is there.
        for i, line in enumerate(visible(text).split("\n")):
            line = prefix + line if i == 0 else " " * len(prefix) + line
            if self.sink is not None:
                self.sink(line, style)
                continue
            self.out.write((self._paint(line, style) if style else line) + "\n")
        if self.sink is None:
            self.out.flush()

    def __call__(self, label: str, row: dict[str, Any]) -> None:
        # With --quiet only what needs the person shows: an approval, a question, a pause, a stop, or a new lesson (it may wait for approval).
        if self.level == "quiet" and not (row.get("type") == "event" and row.get("name") in NEEDS_THE_PERSON):
            return
        with self._lock:   # all lines of one event together: a note from the input thread never lands inside a diff
            self._show(label, row)

    def _show(self, label: str, row: dict[str, Any]) -> None:
        kind = row.get("type")
        if kind == "start":
            if label:
                self._say(label, f"↳ sub-agent starts: {short(row.get('task', ''), 100)}", "dim")
            else:
                if row.get("mode") == "code":
                    self._check = str((row.get("config") or {}).get("check", ""))
                self._say("", f"🧭 Task: {short(row.get('task', ''), 200)}  ({row.get('mode', '?')} mode)", "bold")
                if self.hint:
                    self._say("", self.hint, "dim")
                    self.hint = ""
        elif kind == "message":
            self._message(label, row.get("message", {}))
        elif kind == "event":
            self._event(label, row)
        elif kind == "compaction":
            pass   # the "compacted" event that follows says it in words
        elif kind == "end":
            self._end(label, row)

    def _message(self, label: str, m: dict[str, Any]) -> None:
        role, text = m.get("role"), str(m.get("text", "")).strip()
        if role == "assistant" and text:
            if m.get("tool_calls"):
                self._say(label, f"💭 {short(text, 300)}")
            elif not label:
                self._say(label, f"📝 Answer given, now checked by the harness: {short(text, 160)}", "bold")
        elif role == "user" and text and not text.startswith(CHECK_PREFIX):
            if text.startswith(RESUMED_PREFIX):
                self._say(label, "⏯  The run continues after an interruption.", "yellow")
            elif not label and self._seen_task:
                self._say(label, f"💬 {short(text, 300)}" if text.startswith("Message from the person:") else f"💬 Message: {short(text, 300)}", "cyan")
            self._seen_task = True
        elif role == "tool" and self.level == "verbose":
            body = text if len(text) <= 2000 else text[:2000] + f"\n[... {len(text) - 2000} more characters]"
            self._say(label, "\n".join("    " + line for line in visible(body).split("\n")), "dim")
        elif role == "summary":
            self._say(label, "🗜  Older steps were replaced by a summary.", "dim")

    _seen_task = False

    def _event(self, label: str, row: dict[str, Any]) -> None:
        name = row.get("name")
        if name in ("tool_start", "tool_end") and row.get("tool") in ("plan", "ask"):
            return   # the plan line and the question line say it better
        if name == "tool_start":
            self._say(label, f"▶ {describe(str(row.get('tool', '')), row.get('args') or {})}")
        elif name == "tool_end":
            mark, style = ("✓", "green") if row.get("ok") else ("✗", "red")
            self._say(label, f"  {mark} {short(str(row.get('summary', '')), 140)} ({row.get('seconds', 0):.1f} s)", style)
        elif name in ("changed", "changes") and not label:
            self._changed |= {str(f.get("path", "")) if isinstance(f, dict) else str(f) for f in row.get("files") or []}
        elif name == "check_failed":
            problems = row.get("problems") or []
            self._say(label, f"✗ The harness's check failed (round {row.get('round', '?')}); the agent is sent back:", "red")
            for p in problems[:5]:
                first, *output = str(p).split("\n")
                self._say(label, f"    - {short(first, 200)}", "red")
                # The end of a command's output says what went wrong. The marker lines around the output are for the model.
                for line in [x for x in output[1:-1] if x.strip()][-6:]:
                    self._say(label, f"      {short(line, 160)}", "red")
        elif name == "compacted":
            how = "old tool results were left out" if row.get("how") == "results_left_out" else "older steps were summarised"
            self._say(label, f"🗜  The conversation was getting long: {how}.", "dim")
        elif name == "model_error":
            self._say(label, f"⚠  The model did not answer (try {row.get('attempt', '?')}): {short(str(row.get('error', '')), 160)}"
                      + (f" Next try in {row['wait']:.0f} s." if row.get("wait") else ""), "yellow")
        elif name == "resumed":
            pass   # the message that follows says it
        elif name == "approval_needed":
            kind = row.get("kind")
            head = {"edit": "⏸  The agent wants to make this edit:", "write": "⏸  The agent wants to write this file:",
                    "command": "⏸  The agent wants to run this command:"}.get(str(kind), "⏸  The agent wants to act:")
            self._say(label, head, "yellow")
            for line in visible(str(row.get("shown", ""))).split("\n"):
                style = "green" if line.startswith("+") and not line.startswith("+++") else "red" if line.startswith("-") and not line.startswith("---") else ""
                self._say(label, "    " + line, style)
            self._say(label, choices(str(kind)), "yellow")
        elif name == "approval":
            answer, reason = row.get("answer"), row.get("reason") or ""
            said = {"yes": "yes", "all": "yes, and to all edits in this run", "same": "yes, and to this same command from now on"}
            self._say(label, f"   → {said[answer]}" if answer in said else f"   → no{': ' + reason if reason else ''}", "dim")
        elif name == "plan":
            marks = {"done": "✓", "doing": "▶", "todo": "○"}
            items = " · ".join(f"{marks.get(str(i.get('status')), '○')} {short(str(i.get('text', '')), 60)}" for i in row.get("items") or [])
            self._say(label, f"📋 Plan: {items}", "cyan")
        elif name == "question":
            self._say(label, f"❓ The agent asks: {short(str(row.get('question', '')), 400)}", "yellow")
            self._say(label, "   (Type your answer and press Enter.)", "yellow")
        elif name == "answered":
            self._say(label, f"   → {short(str(row.get('answer', '')), 200)}", "dim")
        elif name == "lessons_used" and not label:
            items = " · ".join(f"{i} ({short(str(t), 70)})" for i, t in zip(row.get("ids") or [], row.get("texts") or [], strict=False))
            self._say(label, f"📚 Using lessons from earlier runs: {items}", "cyan")
        elif name == "lesson_learned":
            where = f" --dir {shlex.quote(str(row['dir']))}" if row.get("dir") else ""
            need = f" It needs your approval before it is used: harness lessons approve {row.get('id')}{where}" if row.get("trust") == "outside" else ""
            self._say(label, f"📚 Learned lesson {row.get('id')}: {short(str(row.get('text', '')), 200)}{need}", "cyan")
        elif name == "lesson_skipped":
            self._say(label, f"📚 No lesson written: {row.get('reason', '')}", "dim")
        elif name == "lesson_refused":
            self._say(label, f"📚 A proposed lesson was not kept: {row.get('reason', '')}", "dim")
        elif name == "lesson_failed" and row.get("kind") != "check_then_fixed":   # a correction that was lost, or a store that is damaged
            self._say(label, f"📚 No lesson written: {row.get('reason', '')}", "yellow")
        elif name == "lesson_confirmed":
            self._say(label, f"📚 Known already, so not written again: lesson {row.get('id')}", "dim")
        elif name == "lessons_unavailable":
            self._say(label, f"📚 Lessons are off for this run: {row.get('reason', '')}", "yellow")
        elif name == "lessons_switched_off":
            self._say(label, f"📚 Runs with a lesson kept failing, so it and what was learned from it are not used any more: {', '.join(row.get('ids') or [])}. "
                      f"To use one again: harness lessons approve ID --dir {shlex.quote(str(row.get('dir')))}", "yellow")
        elif name == "paused":
            self._say(label, "⏸  Paused. Press Enter to continue, type a message and press Enter, or type /stop.", "yellow")
        elif name == "resumed_by_person":
            self._say(label, "▶ Continuing.", "dim")
        elif name == "stopped" and not label:
            self._say("", "⏹  Stopped by the person. It can be continued with `harness resume` on this run.", "yellow")

    def _end(self, label: str, row: dict[str, Any]) -> None:
        status = row.get("status", "?")
        if label:
            self._say(label, f"↳ sub-agent finished: {status}", "dim")
            return
        if not self.show_end:
            return
        u = row.get("usage") or {}
        cost = f", about ${u['cost_usd']:.2f}" if u.get("cost_usd") else ""
        figures = f"{u.get('seconds', 0):.0f} s, {u.get('model_calls', 0)} model calls, {u.get('tool_calls', 0)} tool calls{cost}"
        if status == "done":
            self._say("", f"✅ Done ({figures})", "green")
        else:
            self._say("", f"⛔ Not done: {status} ({figures})", "red")
        if self._check is not None:
            for warning in warnings(self._check, sorted(self._changed)):
                self._say("", f"  {warning}", "yellow")


def follow(run_dir: Path, view: Callable[[str, dict[str, Any]], None], poll: float = 0.2, timeout: float | None = None,
           stop: Callable[[], bool] | None = None) -> None:
    """Show a run's record as it is written, from the start, until the main agent's record has an end line.
    New sub-agent records are picked up as they appear."""
    run_dir = Path(run_dir)
    offsets: dict[Path, int] = {}
    rest: dict[Path, bytes] = {}
    started = time.monotonic()
    finished = False   # the main record's last line so far is an end line (a resumed run goes on after one)
    while True:
        files = [run_dir / "transcript.jsonl", *sorted(run_dir.glob("sub-*.jsonl"))]
        for f in files:
            if not f.exists():
                continue
            with f.open("rb") as h:
                h.seek(offsets.get(f, 0))
                data = h.read()
            offsets[f] = offsets.get(f, 0) + len(data)
            data = rest.pop(f, b"") + data
            lines = data.split(b"\n")
            if lines and lines[-1]:
                rest[f] = lines.pop()   # a line still being written: wait for the rest of it
            label = "" if f.name == "transcript.jsonl" else f.stem
            for raw in lines:
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if isinstance(row, dict):
                    view(label, row)
                    if not label:
                        finished = row.get("type") == "end"
        if finished and not rest.get(run_dir / "transcript.jsonl"):   # not while its next line is half written
            return
        if timeout is not None and time.monotonic() - started > timeout:
            return
        if stop is not None and stop():
            return
        time.sleep(poll)
