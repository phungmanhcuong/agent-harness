"""A failed model call is tried again after a wait, and the person can step in between the tries."""

from __future__ import annotations

import io
import threading
import time
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, ModelError, Reply, call, calls
from agent_harness.ui.terminal import TerminalView

ANSWER = "parse_config is defined at src/app.py:4"


def test_the_wait_grows_from_try_to_try_and_is_shown(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_harness.loop.RETRY_WAIT", 0.2)
    at: list[float] = []

    def busy(_: object) -> Reply:
        at.append(time.monotonic())
        raise ModelError("529 overloaded")

    screen = io.StringIO()
    r = Agent(FakeModel([busy] * 3), ws, Config(), listeners=[TerminalView(screen)]).run("q")
    assert r.status == "model_error" and at[1] - at[0] >= 0.2 and at[2] - at[1] >= 0.8
    assert screen.getvalue().count("Next try in") == 2


def test_a_call_that_cannot_work_is_not_repeated(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(_: object) -> Reply:
        raise ModelError("the client is not installed", final=True)

    m = FakeModel([refused, ANSWER])
    assert Agent(m, ws, Config()).run("q").status == "model_error" and len(m.calls) == 1


@pytest.mark.parametrize("sub", [False, True], ids=["main agent", "sub-agent"])
def test_a_stop_during_the_wait_ends_the_run_at_once(ws: Path, monkeypatch: pytest.MonkeyPatch, sub: bool) -> None:
    monkeypatch.setattr("agent_harness.loop.RETRY_WAIT", 30.0)
    box: list[Agent] = []

    def cut(_: object) -> Reply:   # as with Ctrl-C twice in a terminal, which also ends the model client's own process
        assert box[0].inbox is not None
        box[0].inbox.post({"type": "stop"})
        raise ModelError("the call was cut off")

    m = FakeModel([*([calls(call("spawn", task="look"))] if sub else []), cut, ANSWER, ANSWER])
    box.append(Agent(m, ws, Config()))
    started = time.monotonic()
    r = box[0].run("q")
    assert (r.status, len(m.calls)) == ("stopped", 2 if sub else 1) and time.monotonic() - started < 10


def test_no_model_call_is_made_while_the_run_is_paused(ws: Path) -> None:
    box: list[Agent] = []

    def cut(_: object) -> Reply:
        box[0].pause()
        raise ModelError("the call was cut off")

    m = FakeModel([cut, ANSWER])
    box.append(Agent(m, ws, Config()))
    t = threading.Thread(target=box[0].run, args=("q",), daemon=True)
    t.start()
    time.sleep(0.6)
    during = len(m.calls)
    assert box[0].inbox is not None
    box[0].inbox.post({"type": "resume"})
    t.join(20)
    assert (during, len(m.calls), t.is_alive()) == (1, 2, False)
