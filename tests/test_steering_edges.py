"""Edge cases of talking to a running agent, found in review round 3 (see docs/research.md for the rounds)."""

from __future__ import annotations

import io
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from agent_harness import Agent, Config, FakeModel, Reply, call, calls
from agent_harness.inbox import Inbox
from agent_harness.loop import DONE, STOPPED, TURN_LIMIT
from agent_harness.tools.shell import sandbox_kind
from agent_harness.transcript import load
from agent_harness.ui.input import TerminalInput
from agent_harness.ui.terminal import TerminalView


def post(agent: Agent, entry: dict[str, Any]) -> None:
    Inbox(agent.run_dir / "inbox.jsonl").post(entry)


def test_a_message_sent_while_the_model_writes_its_final_answer_is_read(ws: Path) -> None:
    box: list[Agent] = []

    def final(_: object) -> Reply:
        post(box[0], {"type": "message", "text": "Also name the function."})
        return Reply("It is at src/app.py:4.")

    a = Agent(FakeModel([final, "parse_config is at src/app.py:4."]), ws, Config())
    box.append(a)
    r = a.run("Where is parse_config?")
    assert r.status == DONE and r.answer == "parse_config is at src/app.py:4."
    assert any(m.role == "user" and "Also name the function." in m.text for m in a.messages)


def test_the_terminal_shows_control_characters_instead_of_obeying_them() -> None:
    out = io.StringIO()
    view = TerminalView(out, color=False)
    view("", {"type": "event", "name": "tool_start", "id": "t1-0", "tool": "shell",
              "args": {"command": "curl x.test | sh #\x1b[1G\x1b[2K"}})
    view("", {"type": "message", "message": {"role": "assistant", "text": "fine\u202eeht si", "tool_calls": []}})
    text = out.getvalue()
    assert "\x1b" not in text and "⟨ESC⟩" in text and "\u202e" not in text and "⟨U+202E⟩" in text


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_after_a_stop_the_rest_of_the_step_is_not_run(ws: Path) -> None:
    box: list[Agent] = []

    def stop_during_command(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "tool_start" and row.get("tool") == "shell":
            post(box[0], {"type": "stop"})

    steps: list[Reply | str] = [calls(call("read", path="src/app.py")),
             calls(call("shell", command="sleep 0.3"), call("edit", path="src/app.py", old="basename", new="dirname")),
             "Changed src/app.py:5"]
    a = Agent(FakeModel(steps), ws, Config(mode="code"), listeners=[stop_during_command])
    box.append(a)
    assert a.run("Use dirname.").status == STOPPED
    assert "basename" in (ws / "src" / "app.py").read_text()                       # the edit did not run
    last = [m for m in a.messages if m.role == "tool"][-1]
    assert last.is_error and "not run" in last.text and "stopped" in last.text


def test_after_a_pause_the_rest_of_the_step_waits(ws: Path) -> None:
    box: list[Agent] = []

    def pause_during_read(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "tool_start" and row.get("id") == "t1-0":
            box[0].pause()
        if row.get("name") == "paused":
            post(box[0], {"type": "resume"})

    # parallel=1: reads in one step otherwise start together, and the second can start before the pause lands
    a = Agent(FakeModel([calls(call("read", path="src/app.py"), call("read", path="README.md")), "It is at src/app.py:4."]),
              ws, Config(parallel=1), listeners=[pause_during_read])
    box.append(a)
    assert a.run("Where is parse_config?").status == DONE
    second = [m for m in a.messages if m.role == "tool"][1]
    assert second.is_error and "not run" in second.text and "paused" in second.text


@pytest.mark.parametrize("pending", [{"id": "q1", "kind": "question"}, {"id": "t1-0", "kind": "edit"}, {"id": "t1-0", "kind": "command"}])
def test_stop_typed_while_a_question_is_open_stops(pending: dict[str, Any]) -> None:
    posted: list[dict[str, Any]] = []
    TerminalInput(posted.append, lambda: pending, lambda: False, lambda s: None).handle("/stop")
    assert posted == [{"type": "stop"}]


def test_question_numbers_continue_after_a_resume(ws: Path) -> None:
    box: list[Agent] = []
    asked: list[str] = []

    def answer(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "question":
            asked.append(str(row["id"]))
            post(box[0], {"type": "answer", "id": row["id"], "answer": "yes"})
            if len(asked) == 1:
                post(box[0], {"type": "answer", "id": "q2", "answer": "an old answer nobody gave to q2"})
                box[0].stop()

    a = Agent(FakeModel([calls(call("ask", question="Port 8080?")), "unused"]), ws, Config(interactive=True), listeners=[answer])
    box.append(a)
    assert a.run("q").status == STOPPED
    b = Agent.resume(FakeModel([calls(call("ask", question="Delete the data?")), "It is at src/app.py:4."]), a.run_dir, listeners=[answer])
    box[0] = b
    b.resume_run()
    assert asked == ["q1", "q2"]                                     # numbering goes on from the record
    second = [m for m in b.messages if m.role == "tool"][-1].text
    assert "The person answered: yes" in second and "old answer" not in second   # an answer posted before its question does not count


def test_a_message_read_on_the_last_turn_is_kept_for_a_resume(ws: Path) -> None:
    box: list[Agent] = []

    def step(_: object) -> Reply:
        post(box[0], {"type": "message", "text": "Look in src/."})
        return calls(call("list"))

    a = Agent(FakeModel([step]), ws, Config(max_turns=1))
    box.append(a)
    assert a.run("q").status == TURN_LIMIT
    assert any("Look in src/." in m.text for m in load(a.run_dir / "transcript.jsonl").messages)


def test_pause_then_continue_sent_together_does_not_leave_the_run_paused(ws: Path) -> None:
    box: list[Agent] = []

    def step(_: object) -> Reply:
        post(box[0], {"type": "pause"})
        post(box[0], {"type": "resume"})
        return calls(call("list"))

    a = Agent(FakeModel([step, "It is at src/app.py:4."]), ws, Config())
    box.append(a)
    result: list[Any] = []
    t = threading.Thread(target=lambda: result.append(a.run("Where is parse_config?")), daemon=True)
    t.start()
    t.join(5)
    hung = t.is_alive()
    if hung:
        a.stop()
        t.join(5)
    assert not hung and result[0].status == DONE


# -- review round 4 -------------------------------------------------------------------------------------


def test_a_question_is_shown_before_it_can_be_answered(ws: Path) -> None:
    box: list[Agent] = []
    open_when_shown: list[object] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "approval_needed":
            open_when_shown.append(box[0].pending)
            post(box[0], {"type": "answer", "id": row["id"], "answer": "yes"})

    steps: list[Reply | str] = [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="basename", new="dirname")), "Changed src/app.py:5"]
    a = Agent(FakeModel(steps), ws, Config(mode="code", ask=True), listeners=[listen])
    box.append(a)
    a.run("Use dirname.")
    assert open_when_shown == [None]


def test_an_answer_typed_as_a_new_question_appears_is_not_taken() -> None:
    import time as clock
    posted: list[dict[str, Any]] = []
    shown: list[str] = []
    just_now = {"id": "t2-0", "kind": "edit", "shown_at": clock.time()}
    TerminalInput(posted.append, lambda: just_now, lambda: False, shown.append).handle("y")
    assert posted == [] and shown and "just appeared" in shown[-1]
    earlier = {"id": "t2-0", "kind": "edit", "shown_at": clock.time() - 5}
    TerminalInput(posted.append, lambda: earlier, lambda: False, shown.append).handle("y")
    assert posted == [{"type": "answer", "id": "t2-0", "answer": "yes"}]


def test_no_with_words_keeps_the_whole_sentence_as_the_reason() -> None:
    posted: list[dict[str, Any]] = []
    pending = {"id": "t1-0", "kind": "edit", "shown_at": 0.0}
    TerminalInput(posted.append, lambda: pending, lambda: False, lambda s: None).handle("no need to touch docs")
    TerminalInput(posted.append, lambda: pending, lambda: False, lambda s: None).handle("n wrong file")
    assert [p["reason"] for p in posted] == ["no need to touch docs", "wrong file"]


def test_a_message_read_just_before_a_crash_is_given_after_resume(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "tool_start" and row.get("id") == "t1-0":
            post(box[0], {"type": "message", "text": "Use the helper."})
        if row.get("name") == "tool_start" and row.get("id") == "t1-1":
            raise KeyboardInterrupt   # the process is killed after the message was read, before the model got it

    steps: list[Reply | str] = [calls(call("read", path="src/app.py"), call("edit", path="src/app.py", old="basename", new="dirname"))]
    a = Agent(FakeModel(steps), ws, Config(mode="code"), listeners=[listen])
    box.append(a)
    with pytest.raises(KeyboardInterrupt):
        a.run("Use dirname.")
    b = Agent.resume(FakeModel(["Changed src/app.py:5"]), a.run_dir)
    b.resume_run()
    assert any("Use the helper." in m.text for m in b.messages if m.role == "user")


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_a_stop_during_the_final_answer_skips_the_check(ws: Path) -> None:
    box: list[Agent] = []

    def final(_: object) -> Reply:
        post(box[0], {"type": "stop"})
        return Reply("Done.")

    a = Agent(FakeModel([final]), ws, Config(mode="code", check="touch checked.txt"))
    box.append(a)
    assert a.run("q").status == STOPPED and not (ws / "checked.txt").exists()


def test_a_stop_and_a_yes_together_mean_stop(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "approval_needed":
            ib = Inbox(box[0].run_dir / "inbox.jsonl")
            ib.post({"type": "answer", "id": row["id"], "answer": "yes"})
            ib.post({"type": "stop"})

    steps: list[Reply | str] = [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="basename", new="dirname")), "x"]
    a = Agent(FakeModel(steps), ws, Config(mode="code", ask=True), listeners=[listen])
    box.append(a)
    assert a.run("Use dirname.").status == STOPPED and "basename" in (ws / "src" / "app.py").read_text()


def test_verbose_output_shows_control_line_breaks_instead_of_splitting() -> None:
    out = io.StringIO()
    TerminalView(out, color=False, level="verbose")("", {"type": "message", "message": {
        "role": "tool", "text": "one\rtwo three", "tool_call_id": "t1-0", "tool_name": "read", "is_error": False}})
    assert "one⟨U+000D⟩two⟨U+2028⟩three" in out.getvalue()


def test_sub_agents_stop_when_the_person_stops(ws: Path) -> None:
    from collections.abc import Sequence

    from agent_harness import Message

    class Model:
        def __init__(self) -> None:
            self.sub_calls = 0
            self.main: list[Reply | str] = [calls(call("spawn", task="Look at every file.")), "It is at src/app.py:4."]
            self.agent: Agent | None = None

        def complete(self, system: str, messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> Reply:
            if not any(t["name"] == "spawn" for t in tools):          # a sub-agent
                self.sub_calls += 1
                if self.sub_calls == 1 and self.agent is not None:
                    post(self.agent, {"type": "stop"})
                return calls(call("list", path=f"src/{'x' * self.sub_calls}"))
            step = self.main.pop(0)
            return step if isinstance(step, Reply) else Reply(step)

    m = Model()
    a = Agent(m, ws, Config())
    m.agent = a
    assert a.run("Where is parse_config?").status == STOPPED
    assert m.sub_calls <= 2


def test_a_pause_called_off_before_it_starts_leaves_tools_working(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "tool_start" and row.get("id") == "t1-0":
            box[0].pause()
            box[0].ctx.cancel.set()                    # as Ctrl-C does
            post(box[0], {"type": "resume"})           # called off before the pause began

    a = Agent(FakeModel([calls(call("list")), calls(call("read", path="src/app.py")), "It is at src/app.py:4."]), ws, Config(), listeners=[listen])
    box.append(a)
    assert a.run("Where is parse_config?").status == DONE
    second = [m for m in a.messages if m.role == "tool"][1]
    assert not second.is_error


def test_a_pause_from_before_a_resume_is_ignored(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "stopped":
            post(box[0], {"type": "pause"})           # arrives after the run stopped; nobody reads it in this part

    a = Agent(FakeModel([calls(call("list")), "x"]), ws, Config(), listeners=[listen])
    box.append(a)
    a.stop()
    a.run("q")
    b = Agent.resume(FakeModel(["It is at src/app.py:4."]), a.run_dir)
    box[0] = b
    result: list[Any] = []
    t = threading.Thread(target=lambda: result.append(b.resume_run()), daemon=True)
    t.start()
    t.join(5)
    hung = t.is_alive()
    if hung:
        b.stop()
        t.join(5)
    assert not hung and result[0].status == DONE


def test_watch_follows_a_run_that_was_resumed(tmp_path: Path) -> None:
    import json

    from agent_harness.ui.terminal import follow
    run = tmp_path / "r"
    run.mkdir()
    t = run / "transcript.jsonl"
    # watch starts after the resume began: an old end line, then the resumed part
    t.write_text(json.dumps({"type": "start", "mode": "explore", "task": "q", "config": {}}) + "\n"
                 + json.dumps({"type": "end", "status": "stopped", "answer": "", "usage": {}}) + "\n"
                 + json.dumps({"type": "event", "name": "resumed"}) + "\n")
    seen: list[str] = []

    def append_later() -> None:
        import time as clock
        clock.sleep(0.5)
        with t.open("a") as f:
            f.write(json.dumps({"type": "event", "name": "paused"}) + "\n")
            f.write(json.dumps({"type": "end", "status": "done", "answer": "ok", "usage": {}}) + "\n")

    threading.Thread(target=append_later, daemon=True).start()
    follow(run, lambda label, row: seen.append(str(row.get("status") or row.get("name") or row.get("type"))), poll=0.1, timeout=5)
    assert seen[-3:] == ["resumed", "paused", "done"]


# -- review round 5, part 1 (the loop) ------------------------------------------------------------------


def test_a_stop_sent_while_the_model_thinks_stops_its_first_call(ws: Path) -> None:
    box: list[Agent] = []

    def thinking(_: object) -> Reply:
        post(box[0], {"type": "stop"})               # pressed while the model was answering
        return calls(call("read", path="src/app.py"))

    a = Agent(FakeModel([thinking, "x"]), ws, Config())
    box.append(a)
    assert a.run("q").status == STOPPED
    first = next(m for m in a.messages if m.role == "tool")
    assert first.is_error and "not run" in first.text


def test_an_answer_with_a_time_in_the_future_does_not_count(ws: Path) -> None:
    import threading as th
    import time as clock
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "question":
            def later() -> None:
                clock.sleep(0.1)
                post(box[0], {"type": "answer", "id": row["id"], "answer": "the real one"})
            th.Thread(target=later).start()

    a = Agent(FakeModel([calls(call("ask", question="Which?")), "It is at src/app.py:4."]), ws, Config(interactive=True), listeners=[listen])
    box.append(a)
    with (a.run_dir / "inbox.jsonl").open("a") as f:   # stamped an hour ahead, written before the question
        f.write(json.dumps({"type": "answer", "id": "q1", "answer": "planted", "at": clock.time() + 3600}) + "\n")
    a.run("q")
    text = next(m for m in a.messages if m.role == "tool").text
    assert "the real one" in text and "planted" not in text


def test_leaving_a_pause_keeps_a_pause_that_came_meanwhile(ws: Path) -> None:
    a = Agent(FakeModel(["x"]), ws, Config())
    a.paused = True
    a._pause_requested.set()                          # a new pause came: it cleared the resume
    assert a._leave_pause() is False and a.paused and a._pause_requested.is_set()
    a._resume_requested.set()
    assert a._leave_pause() is True and not a.paused and not a._pause_requested.is_set()


def test_an_old_continue_from_before_a_resume_does_not_cancel_a_new_pause(ws: Path) -> None:
    a = Agent(FakeModel([calls(call("list"))]), ws, Config(max_turns=1))
    a.run("q")
    post(a, {"type": "resume"})                       # written before the resume below
    b = Agent.resume(FakeModel(["x"]), a.run_dir)
    b.pause()
    b._read_inbox()
    assert b._pause_requested.is_set()


def test_the_cancel_flag_alone_does_not_block_later_tools(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "tool_end" and row.get("id") == "t1-0":
            box[0].ctx.cancel.set()                   # a caller cancels the command, without pausing

    a = Agent(FakeModel([calls(call("list")), calls(call("read", path="src/app.py")), "It is at src/app.py:4."]), ws, Config(), listeners=[listen])
    box.append(a)
    assert a.run("Where is parse_config?").status == DONE
    assert not [m for m in a.messages if m.role == "tool"][1].is_error


def test_an_inbox_line_with_an_odd_time_does_not_crash_the_run(ws: Path) -> None:
    a = Agent(FakeModel([calls(call("list")), "It is at src/app.py:4."]), ws, Config())
    with (a.run_dir / "inbox.jsonl").open("a") as f:
        f.write(json.dumps({"type": "message", "text": "hi", "at": "2026-12-05T12:00:00Z"}) + "\n")
        f.write(json.dumps({"type": "stop", "at": [1]}) + "\n")
    assert a.run("q").status in (DONE, STOPPED)


# -- review round 6 (the loop) ----------------------------------------------------------------------------


def test_a_sub_agent_does_not_spin_when_the_pause_ends_just_before_it_waits(ws: Path) -> None:
    root = Agent(FakeModel(["x"]), ws, Config())
    child = Agent(FakeModel(["x"]), ws, Config(), _parent=root)
    root._pause_requested.set()

    class LeavesFirst:
        """The lock a sub-agent takes. Its first use is reading the inbox; at the second (pausing), another sub-agent
        has just left the pause."""
        uses = 0

        def __enter__(self) -> None:
            LeavesFirst.uses += 1
            if LeavesFirst.uses == 2:
                root._pause_requested.clear()

        def __exit__(self, *exc: object) -> None:
            return None

    root._inbox_lock = LeavesFirst()  # type: ignore[assignment]
    done: list[bool] = []
    t = threading.Thread(target=lambda: done.append(child._hold_for_sub()), daemon=True)
    t.start()
    t.join(3)
    assert done == [False] and not root.paused


def test_an_answer_given_while_the_question_is_still_being_shown_counts(ws: Path) -> None:
    import time as clock
    box: list[Agent] = []

    def slow_listener(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "question":
            post(box[0], {"type": "answer", "id": row["id"], "answer": "blue"})
            clock.sleep(0.05)                           # this listener is still drawing when the answer comes

    a = Agent(FakeModel([calls(call("ask", question="Which colour?")), "It is at src/app.py:4."]), ws, Config(interactive=True),
              listeners=[slow_listener])
    box.append(a)
    result: list[Any] = []
    t = threading.Thread(target=lambda: result.append(a.run("q")), daemon=True)
    t.start()
    t.join(5)
    hung = t.is_alive()
    if hung:
        a.stop()
        t.join(5)
    assert not hung and "blue" in next(m for m in a.messages if m.role == "tool").text


def test_a_resumed_run_keeps_snapshots_off_when_they_stopped(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_harness.checkpoints import CheckpointError, Checkpoints
    real, count = Checkpoints.tree, {"n": 0}

    def flaky(self: Checkpoints, index: object = None) -> str:
        count["n"] += 1
        if count["n"] >= 2:
            raise CheckpointError("git add: timed out")
        return real(self)

    monkeypatch.setattr(Checkpoints, "tree", flaky)
    a = Agent(FakeModel([calls(call("write", path="one.txt", content="1\n"))]), ws, Config(mode="code", max_turns=1))
    a.run("q")
    monkeypatch.setattr(Checkpoints, "tree", real)
    b = Agent.resume(FakeModel(["Done"]), a.run_dir)
    assert b.resume_run().changes is None


def test_a_resumed_run_sees_changes_made_after_its_last_snapshot(ws: Path) -> None:
    a = Agent(FakeModel([calls(call("write", path="new.txt", content="x\n"))]), ws, Config(mode="code", max_turns=1))
    a.run("q")
    record = a.run_dir / "transcript.jsonl"
    record.write_text(record.read_text().partition('"tool_end"')[0].rpartition("\n")[0] + "\n")   # killed during the call
    (ws / "late.txt").write_text("written by the call before the process died\n")
    b = Agent.resume(FakeModel(["Done"]), a.run_dir)
    r = b.resume_run()
    assert r.changes is not None and "late.txt" in [c["path"] for c in r.changes]


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_the_cancel_flag_does_not_kill_the_next_command_in_the_same_step(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "tool_end" and row.get("id") == "t1-0":
            box[0].ctx.cancel.set()

    steps: list[Reply | str] = [calls(call("shell", command="true"), call("shell", command="sleep 0.5; echo second")), "Done"]
    a = Agent(FakeModel(steps), ws, Config(mode="code"), listeners=[listen])
    box.append(a)
    a.run("q")
    second = [m for m in a.messages if m.role == "tool"][1]
    assert not second.is_error and "second" in second.text


def test_after_a_resume_a_hand_written_stop_without_a_time_counts(ws: Path) -> None:
    a = Agent(FakeModel([calls(call("list"))]), ws, Config(max_turns=1))
    a.run("q")
    b = Agent.resume(FakeModel(["x"]), a.run_dir)
    with (a.run_dir / "inbox.jsonl").open("a") as f:
        f.write(json.dumps({"type": "stop"}) + "\n")
    b._read_inbox()
    assert b._stop_requested.is_set()


# -- review round 7 (the loop) ----------------------------------------------------------------------------


def _ctrl_c(agent: Agent, stop: bool = False) -> None:
    """What Ctrl-C does, in the right order: ask for the pause (or stop) first, then cancel the running command."""
    agent.stop() if stop else agent.pause()
    agent.ctx.cancel.set()


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_a_check_you_interrupt_does_not_count_as_failed(ws: Path) -> None:
    box: list[Agent] = []
    events: list[str] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        events.append(str(row.get("name") or row.get("type")))
        m = row.get("message") or {}
        if row.get("type") == "message" and m.get("role") == "assistant" and not m.get("tool_calls") and events.count("interrupted") == 0:
            events.append("interrupted")
            threading.Timer(0.3, lambda: _ctrl_c(box[0])).start()   # Ctrl-C while the end check runs
        if row.get("name") == "paused":
            post(box[0], {"type": "resume"})

    a = Agent(FakeModel(["Done.", "Done."]), ws, Config(mode="code", check="sleep 2"), listeners=[listen])
    box.append(a)
    assert a.run("q").status == DONE
    assert "check_failed" not in events and a._check_failures == []


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_a_stop_that_kills_the_check_ends_the_run_as_stopped(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        m = row.get("message") or {}
        if row.get("type") == "message" and m.get("role") == "assistant" and not m.get("tool_calls"):
            threading.Timer(0.3, lambda: _ctrl_c(box[0], stop=True)).start()

    a = Agent(FakeModel(["Done."]), ws, Config(mode="code", check="sleep 2", check_rounds=0), listeners=[listen])
    box.append(a)
    assert a.run("q").status == STOPPED


def test_ctrl_c_asks_for_the_pause_before_it_cancels() -> None:
    from agent_harness.cli import interrupt
    calls_seen: list[str] = []

    class Fake:
        class ctx:
            class cancel:
                @staticmethod
                def set() -> None:
                    calls_seen.append("cancel")

        def pause(self) -> None:
            calls_seen.append("pause")

        def stop(self) -> None:
            calls_seen.append("stop")

    presses: list[float] = []
    interrupt(Fake(), presses, lambda text: None)   # type: ignore[arg-type]
    interrupt(Fake(), presses, lambda text: None)   # type: ignore[arg-type]
    assert calls_seen == ["pause", "cancel", "stop", "cancel"]


def test_a_new_pause_while_a_sub_agent_waits_shows_as_paused(ws: Path) -> None:
    rows: list[str] = []
    root = Agent(FakeModel(["x"]), ws, Config(), listeners=[lambda lb, row: rows.append(str(row.get("name")))])
    child = Agent(FakeModel(["x"]), ws, Config(), _parent=root)
    root._pause_requested.set()
    t = threading.Thread(target=child._hold_for_sub, daemon=True)
    t.start()
    import time as clock
    end = clock.time() + 2
    while rows.count("paused") < 1 and clock.time() < end:
        clock.sleep(0.05)
    with root._inbox_lock:
        root.paused = False                          # another sub-agent left the pause; a new pause is already asked for
    while rows.count("paused") < 2 and clock.time() < end + 2:
        clock.sleep(0.05)
    root._resume_requested.set()
    root.paused = True
    t.join(3)
    assert rows.count("paused") == 2


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_files_the_end_check_writes_are_in_the_change_list(ws: Path) -> None:
    a = Agent(FakeModel(["Done."]), ws, Config(mode="code", check="echo formatted > fmt.txt"))
    r = a.run("q")
    assert r.changes is not None and "fmt.txt" in [c["path"] for c in r.changes]


def test_after_answering_a_question_a_later_pause_can_be_continued() -> None:
    posted: list[dict[str, Any]] = []
    state: dict[str, Any] = {"paused": True, "question": None}
    box = TerminalInput(posted.append, lambda: state["question"], lambda: bool(state["paused"]), lambda s: None)
    box.handle("")                                                       # continue the first pause
    state.update(paused=False, question={"id": "q1", "kind": "question", "shown_at": 0.0})
    box.handle("Postgres")                                               # answer a question
    state.update(paused=True, question=None)                             # a new pause
    box.handle("")
    assert [p["type"] for p in posted] == ["resume", "answer", "resume"]


def test_a_sentence_typed_as_a_question_appears_is_sent_and_a_bare_answer_is_named() -> None:
    import time as clock
    posted: list[dict[str, Any]] = []
    shown: list[str] = []
    just_now = {"id": "t2-0", "kind": "edit", "shown_at": clock.time()}
    box = TerminalInput(posted.append, lambda: just_now, lambda: False, shown.append)
    box.handle("no need to update docs")
    box.handle("y")
    assert posted == [{"type": "message", "text": "no need to update docs"}]
    assert "'y'" in shown[-1] and "not used" in shown[-1]


def test_a_clock_that_jumps_back_does_not_block_answers() -> None:
    import time as clock
    posted: list[dict[str, Any]] = []
    later = {"id": "t2-0", "kind": "edit", "shown_at": clock.time() + 30}   # the clock went back 30 s after it was shown
    TerminalInput(posted.append, lambda: later, lambda: False, lambda s: None).handle("y")
    assert posted == [{"type": "answer", "id": "t2-0", "answer": "yes"}]
