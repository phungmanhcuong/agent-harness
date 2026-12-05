"""The agent's plan, shown live, and the agent asking the person a question."""

from __future__ import annotations

import io
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from agent_harness import Agent, Config, FakeModel, call, calls
from agent_harness.inbox import Inbox
from agent_harness.loop import DONE
from agent_harness.tools import ToolError
from agent_harness.ui.input import TerminalInput
from agent_harness.ui.terminal import TerminalView

ANSWER = "parse_config is defined at src/app.py:4"
PLAN = [{"text": "find the function", "status": "done"}, {"text": "read it", "status": "doing"}, {"text": "answer", "status": "todo"}]


def test_the_plan_is_kept_and_shown(ws: Path) -> None:
    out = io.StringIO()
    events: list[dict[str, Any]] = []
    a = Agent(FakeModel([calls(call("plan", items=PLAN)), ANSWER]), ws, Config(),
              listeners=[TerminalView(out, color=False), lambda lb, row: events.append(row)])
    assert a.run("q").status == DONE
    plan = [e for e in events if e.get("name") == "plan"]
    assert len(plan) == 1 and plan[0]["items"] == PLAN
    assert "📋 Plan: ✓ find the function · ▶ read it · ○ answer" in out.getvalue()
    assert "▶ update the plan" not in out.getvalue()          # the plan line says it; no tool line for it


@pytest.mark.parametrize("items, word", [
    ([], "at least one"), ([{"text": "x", "status": "maybe"}], "status"), ([{"text": "", "status": "todo"}], "empty"),
    ([{"text": "x" * 300, "status": "todo"}], "200"), ([{"text": f"step {i}", "status": "todo"} for i in range(21)], "20"),
    (["a step"], "object"),
])
def test_a_bad_plan_is_refused_with_a_reason(ws: Path, items: Any, word: str) -> None:
    from agent_harness.tools import Context
    from agent_harness.tools.plan import PLAN_TOOL
    from agent_harness.workspace import Workspace
    with pytest.raises(ToolError, match=word):
        PLAN_TOOL.run(Context(Workspace.make(ws)), {"items": items})


def test_every_mode_has_the_plan_tool_but_sub_agents_do_not(ws: Path) -> None:
    model = FakeModel([calls(call("spawn", task="look")), "found src/app.py:4", ANSWER])
    Agent(model, ws, Config()).run("q")
    assert "plan" in {t["name"] for t in model.calls[0][2]} and "plan" not in {t["name"] for t in model.calls[1][2]}


def test_ask_is_offered_only_when_someone_can_answer(ws: Path) -> None:
    model = FakeModel([ANSWER])
    Agent(model, ws, Config()).run("q")
    assert "ask" not in {t["name"] for t in model.calls[0][2]}
    model = FakeModel([ANSWER])
    Agent(model, ws, Config(interactive=True)).run("q")
    assert "ask" in {t["name"] for t in model.calls[0][2]}


def test_the_agent_asks_and_gets_the_answer(ws: Path) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "question":
            def later() -> None:
                time.sleep(0.05)
                Inbox(box[0].run_dir / "inbox.jsonl").post({"type": "answer", "id": row["id"], "answer": "the one in src/"})
            threading.Thread(target=later).start()

    model = FakeModel([calls(call("ask", question="Which parse_config do you mean?")), ANSWER])
    a = Agent(model, ws, Config(interactive=True), listeners=[listen])
    box.append(a)
    assert a.run("q").status == DONE
    result = next(m for m in a.messages if m.role == "tool")
    assert result.text == "The person answered: the one in src/"


def test_a_typed_line_answers_an_open_question() -> None:
    posted: list[dict[str, Any]] = []
    shown: list[str] = []
    handle = TerminalInput(posted.append, lambda: {"id": "t1-0", "kind": "question"}, lambda: False, shown.append).handle
    handle("")
    handle("the one in src/")
    assert posted == [{"type": "answer", "id": "t1-0", "answer": "the one in src/"}] and shown
