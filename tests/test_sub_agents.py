"""One of several sub-agents fails: the others' answers arrive, and the parent learns why the one failed."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agent_harness import Agent, Config, Message, ModelError, Reply, call, calls


class ByTask:
    """Answers by what the conversation is about, because four sub-agents ask at the same time."""

    def __init__(self) -> None:
        self.main = [calls(*[call("spawn", task=f"part {i}") for i in range(4)]), Reply("See src/app.py:4.")]

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> Reply:
        if messages[0].text == "part 2":
            raise ModelError("usage limit reached, resets 3pm")
        return Reply(f"found for {messages[0].text}", (), 100, 10) if messages[0].text.startswith("part") else self.main.pop(0)


def test_the_parent_learns_why_a_sub_agent_stopped(ws: Path) -> None:
    a = Agent(ByTask(), ws, Config())
    r = a.run("q")
    results = [m.text for m in a.messages if m.role == "tool"]
    assert r.status == "done" and [t.startswith("found for part") for t in results] == [True, True, False, True]
    assert "stopped early: model_error (usage limit reached, resets 3pm)" in results[2]
    assert r.usage.tokens >= 330
