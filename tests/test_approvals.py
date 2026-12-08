"""Approvals: in code mode, when a person is there, edits, new files and commands wait for a yes."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agent_harness import Agent, Config, FakeModel, call, calls
from agent_harness.inbox import Inbox
from agent_harness.loop import DONE, STOPPED
from agent_harness.tools.shell import sandbox_kind
from agent_harness.ui.input import TerminalInput, visible

FIX = [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="basename", new="dirname"))]
DONE_TEXT = "Changed src/app.py:5"


def answering(agent_box: list[Agent], answers: list[dict[str, Any]], seen: list[dict[str, Any]]) -> Callable[[str, dict[str, Any]], None]:
    """A listener that plays the person: it answers each question with the next answer in the list."""
    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "approval_needed":
            seen.append(row)
            answer = answers.pop(0) if answers else {"answer": "yes"}
            def later() -> None:
                time.sleep(0.05)
                Inbox(agent_box[0].run_dir / "inbox.jsonl").post({"type": "answer", "id": row["id"], **answer})
            threading.Thread(target=later).start()
    return listen


def run(ws: Path, steps: list, answers: list[dict[str, Any]], **cfg: Any) -> tuple[Agent, Any, list[dict[str, Any]]]:
    box: list[Agent] = []
    seen: list[dict[str, Any]] = []
    a = Agent(FakeModel(steps), ws, Config(mode="code", ask=True, **cfg), listeners=[answering(box, answers, seen)])
    box.append(a)
    return a, a.run("Use dirname."), seen


def test_an_edit_waits_for_yes_and_shows_the_diff(ws: Path) -> None:
    _a, r, seen = run(ws, [*FIX, DONE_TEXT], [{"answer": "yes"}])
    assert r.status == DONE and "dirname" in (ws / "src" / "app.py").read_text()
    assert len(seen) == 1 and seen[0]["kind"] == "edit"
    assert "-    return os.path.basename(path)" in seen[0]["shown"] and "+    return os.path.dirname(path)" in seen[0]["shown"]


def test_no_with_a_reason_leaves_the_file_and_tells_the_model(ws: Path) -> None:
    a, _r, _seen = run(ws, [*FIX, DONE_TEXT], [{"answer": "no", "reason": "keep basename, change the caller"}])
    assert "basename" in (ws / "src" / "app.py").read_text()
    result = [m for m in a.messages if m.role == "tool"][-1]
    assert result.is_error and "the person said no" in result.text and "keep basename, change the caller" in result.text


def test_yes_to_all_edits_asks_only_once(ws: Path) -> None:
    steps = [*FIX, calls(call("write", path="NOTES.md", content="x\n")), calls(call("edit", path="src/app.py", old="dirname", new="abspath")), DONE_TEXT]
    _a, _r, seen = run(ws, steps, [{"answer": "all"}])
    assert len(seen) == 1 and "abspath" in (ws / "src" / "app.py").read_text() and (ws / "NOTES.md").exists()


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_yes_to_the_same_command_does_not_cover_other_commands(ws: Path) -> None:
    steps = [calls(call("shell", command="echo one")), calls(call("shell", command="echo one")), calls(call("shell", command="echo two")), "Ran them, see src/app.py:1"]
    _a, _r, seen = run(ws, steps, [{"answer": "same"}, {"answer": "yes"}])
    assert [s["shown"].splitlines()[0] for s in seen] == ["echo one", "echo two"]
    assert "network: off" in seen[0]["shown"]


def test_an_answer_to_another_question_is_ignored(ws: Path) -> None:
    box: list[Agent] = []
    seen: list[dict[str, Any]] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "approval_needed":
            seen.append(row)
            inbox = Inbox(box[0].run_dir / "inbox.jsonl")
            inbox.post({"type": "answer", "id": "t9-9", "answer": "yes"})          # a late answer to some other question
            def later() -> None:
                time.sleep(0.2)
                inbox.post({"type": "answer", "id": row["id"], "answer": "no"})
            threading.Thread(target=later).start()

    a = Agent(FakeModel([*FIX, DONE_TEXT]), ws, Config(mode="code", ask=True), listeners=[listen])
    box.append(a)
    a.run("q")
    assert "basename" in (ws / "src" / "app.py").read_text()


def test_stop_while_a_question_waits_says_no_and_stops(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "approval_needed":
            Inbox(box[0].run_dir / "inbox.jsonl").post({"type": "stop"})

    a = Agent(FakeModel([*FIX, DONE_TEXT]), ws, Config(mode="code", ask=True), listeners=[listen])
    box.append(a)
    assert a.run("q").status == STOPPED and "basename" in (ws / "src" / "app.py").read_text()


def test_nobody_asked_when_ask_is_off_or_outside_code_mode(ws: Path) -> None:
    events: list[str] = []
    Agent(FakeModel([*FIX, DONE_TEXT]), ws, Config(mode="code"), listeners=[lambda lb, row: events.append(str(row.get("name")))]).run("q")
    assert "approval_needed" not in events and "dirname" in (ws / "src" / "app.py").read_text()
    events.clear()
    Agent(FakeModel([calls(call("read", path="src/app.py")), "See src/app.py:5"]), ws, Config(mode="explore", ask=True),
          listeners=[lambda lb, row: events.append(str(row.get("name")))]).run("q")
    assert "approval_needed" not in events


def test_invisible_characters_are_shown_plainly() -> None:
    assert visible("rm -rf /tmp/x\u202e#; echo ok") == "rm -rf /tmp/x⟨U+202E⟩#; echo ok"
    assert visible("a\tb\x1b[31mred\x00") == "a\tb⟨ESC⟩[31mred⟨U+0000⟩"
    assert visible("plain text, é and 日本") == "plain text, é and 日本"


def test_pause_waits_until_resume_and_takes_a_message(ws: Path) -> None:
    box: list[Agent] = []
    events: list[str] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        events.append(str(row.get("name", row["type"])))
        if row.get("name") == "paused":
            inbox = Inbox(box[0].run_dir / "inbox.jsonl")
            def later() -> None:
                time.sleep(0.1)
                inbox.post({"type": "message", "text": "look at README too"})
                inbox.post({"type": "resume"})
            threading.Thread(target=later).start()

    model = FakeModel([calls(call("list")), "See src/app.py:4"])
    a = Agent(model, ws, Config(lessons="off"), listeners=[listen])   # about pausing; the message would also become a lesson
    box.append(a)
    a.pause()
    assert a.run("q").status == DONE and "paused" in events and "resumed_by_person" in events
    assert any(m.text == "Message from the person: look at README too" for m in model.calls[-1][1])


class Recorder:
    def __init__(self, pending: dict[str, Any] | None = None, paused: bool = False) -> None:
        self.pending, self.paused = pending, paused
        self.posted: list[dict[str, Any]] = []
        self.shown: list[str] = []

    def post(self, entry: dict[str, Any]) -> None:
        self.posted.append(entry)


@pytest.mark.parametrize("line, pending, posted", [
    ("y", {"id": "t1-0", "kind": "edit"}, [{"type": "answer", "id": "t1-0", "answer": "yes"}]),
    ("n", {"id": "t1-0", "kind": "edit"}, [{"type": "answer", "id": "t1-0", "answer": "no", "reason": ""}]),
    ("n wrong file", {"id": "t1-0", "kind": "edit"}, [{"type": "answer", "id": "t1-0", "answer": "no", "reason": "wrong file"}]),
    ("a", {"id": "t1-0", "kind": "edit"}, [{"type": "answer", "id": "t1-0", "answer": "all"}]),
    ("s", {"id": "t1-0", "kind": "command"}, [{"type": "answer", "id": "t1-0", "answer": "same"}]),
    ("a", {"id": "t1-0", "kind": "command"}, [{"type": "message", "text": "a"}]),                 # no "all" for commands
    ("also check the tests", {"id": "t1-0", "kind": "edit"}, [{"type": "message", "text": "also check the tests"}]),
    ("use pytest", None, [{"type": "message", "text": "use pytest"}]),
    ("/stop", None, [{"type": "stop"}]),
    ("", None, []),
])
def test_a_typed_line_is_an_answer_only_when_it_is_one(line: str, pending: dict[str, Any] | None, posted: list[dict[str, Any]]) -> None:
    r = Recorder(pending)
    TerminalInput(r.post, lambda: r.pending, lambda: r.paused, lambda text: r.shown.append(text)).handle(line)
    assert r.posted == posted
    if pending and posted and posted[0]["type"] == "message":
        assert r.shown and "y yes" in r.shown[-1]          # the question is shown again


def test_while_paused_enter_continues_and_text_is_a_message() -> None:
    r = Recorder(paused=True)
    handle = TerminalInput(r.post, lambda: None, lambda: True, lambda text: None).handle
    handle("")
    handle("try the other file")   # the loop has not read the first continue yet: only the message is sent
    assert r.posted == [{"type": "resume"}, {"type": "message", "text": "try the other file"}]


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_cancel_stops_a_running_command(ws: Path) -> None:
    from agent_harness.tools import Context
    from agent_harness.tools.shell import run_command
    from agent_harness.workspace import Workspace
    ctx = Context(Workspace.make(ws, (ws,)))
    threading.Timer(0.3, ctx.cancel.set).start()
    started = time.time()
    code, out = run_command(ctx, "sleep 20", 60)
    assert code is None and time.time() - started < 5 and "cancelled" in out
