"""Stepping in while the agent works: messages, stop, and the inbox that every channel writes to."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, Message, Reply, call, calls
from agent_harness.cli import main
from agent_harness.inbox import Inbox
from agent_harness.loop import DONE, STOPPED

ANSWER = "parse_config is defined at src/app.py:4"


def test_the_inbox_reads_each_entry_once_and_ignores_a_half_written_line(tmp_path: Path) -> None:
    box = Inbox(tmp_path / "inbox.jsonl")
    box.post({"type": "message", "text": "one"})
    assert [e["text"] for e in box.read_new()] == ["one"]
    assert box.read_new() == []
    with (tmp_path / "inbox.jsonl").open("a") as f:
        f.write('{"type": "message", "te')            # a writer that has not finished its line
    assert box.read_new() == []
    with (tmp_path / "inbox.jsonl").open("a") as f:
        f.write('xt": "two"}\nnot json\n[1]\n')
    assert [e["text"] for e in box.read_new()] == ["two"]   # broken and odd lines are skipped


def test_a_message_in_the_inbox_reaches_the_model_before_its_next_step(ws: Path) -> None:
    box: list[Agent] = []

    def first(_: object) -> Reply:
        Inbox(box[0].run_dir / "inbox.jsonl").post({"type": "message", "text": "Also name the module it imports."})
        return calls(call("list"))

    model = FakeModel([first, ANSWER])
    a = Agent(model, ws, Config())
    box.append(a)
    assert a.run("q").status == DONE
    assert Message("user", "Message from the person: Also name the module it imports.") in model.calls[1][1]


def test_stop_ends_the_run_after_the_current_step_and_it_can_be_resumed(ws: Path) -> None:
    box: list[Agent] = []

    def first(_: object) -> Reply:
        Inbox(box[0].run_dir / "inbox.jsonl").post({"type": "stop"})
        return calls(call("list"), call("read", path="src/app.py"))

    a = Agent(FakeModel([first, ANSWER]), ws, Config())
    box.append(a)
    r = a.run("q")
    assert r.status == STOPPED and r.usage.model_calls == 1
    assert [m.tool_name for m in a.messages if m.role == "tool"] == ["list", "read"]   # the step in progress finished
    again = Agent.resume(FakeModel([ANSWER]), a.run_dir)
    assert again.resume_run().status == DONE


def test_stop_from_python(ws: Path) -> None:
    gate = threading.Event()

    def slow(_: object) -> Reply:
        gate.wait(5)
        return calls(call("list"))

    a = Agent(FakeModel([slow, ANSWER]), ws, Config())
    t = threading.Thread(target=lambda: setattr(a, "_result", a.run("q")))
    t.start()
    a.stop()
    gate.set()
    t.join(5)
    assert a._result.status == STOPPED  # type: ignore[attr-defined]


def test_harness_say_writes_to_the_inbox(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run = Agent(FakeModel([ANSWER]), ws, Config())
    run.run("q")
    assert main(["say", str(run.run_dir), "use pytest"]) == 0
    assert main(["say", str(run.run_dir), "--stop"]) == 0
    entries = [json.loads(line) for line in (run.run_dir / "inbox.jsonl").read_text().splitlines()]
    assert [e["type"] for e in entries] == ["message", "stop"] and entries[0]["text"] == "use pytest"
    assert main(["say", str(ws / "nope"), "x"]) == 2 and "no run record" in capsys.readouterr().err


def test_harness_say_tells_when_the_run_has_ended(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    going = Agent(FakeModel([]), ws)
    going.transcript.start("explore", "q", {})
    assert main(["say", str(going.run_dir), "use pytest"]) == 0 and capsys.readouterr().err == ""
    main(["say", str(Agent(FakeModel([ANSWER]), ws).run("q").run_dir), "use pytest"])
    assert "already ended (done); nobody reads" in capsys.readouterr().err
    main(["say", str(Agent(FakeModel([calls(call("list"))]), ws, Config(max_turns=1)).run("q").run_dir), "use pytest"])
    assert "already ended (turn_limit); the agent reads messages only after `harness resume`" in capsys.readouterr().err


def test_the_live_view_shows_messages_and_a_stop(ws: Path) -> None:
    import io

    from agent_harness.ui.terminal import TerminalView
    out = io.StringIO()
    box: list[Agent] = []

    def first(_: object) -> Reply:
        inbox = Inbox(box[0].run_dir / "inbox.jsonl")
        inbox.post({"type": "message", "text": "check the tests too"})
        inbox.post({"type": "stop"})
        return calls(call("list"))

    a = Agent(FakeModel([first]), ws, Config(), listeners=[TerminalView(out, color=False)])
    box.append(a)
    a.run("q")
    text = out.getvalue()
    assert "💬 Message from the person: check the tests too" in text and "⏹  Stopped by the person" in text
