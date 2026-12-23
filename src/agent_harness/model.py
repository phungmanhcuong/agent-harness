"""The model interface, and a scripted model for tests."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from .messages import Message, Reply, ToolCall


class ModelError(Exception):
    """The model call failed (no answer, or an answer that is not a valid reply).

    final: the same call would fail again (no client installed, a request the API refuses), so there is no second try.
    used: the tokens and the cost the failed call reported, if it did. They are paid for too."""

    def __init__(self, message: str = "", final: bool = False, used: Reply | None = None) -> None:
        super().__init__(message)
        self.final = final
        self.used = used


class Model(Protocol):
    def complete(
        self, system: str, messages: Sequence[Message], tools: Sequence[dict[str, Any]]
    ) -> Reply:
        """One model call. `tools` are dicts with name, description and parameters (JSON schema)."""
        ...


Step = Reply | str | Callable[[Sequence[Message]], Reply | str]


class FakeModel:
    """Answers from a script, in order. A step is a Reply, a text, or a function of the messages.

    Every call is kept in `calls` as (system, messages, tools), so a test can check what was sent.
    """

    def __init__(self, steps: Sequence[Step], repeat_last: bool = False) -> None:
        self._steps = list(steps)
        self._repeat_last = repeat_last
        self._lock = threading.Lock()
        self.calls: list[tuple[str, list[Message], list[dict[str, Any]]]] = []

    def complete(
        self, system: str, messages: Sequence[Message], tools: Sequence[dict[str, Any]]
    ) -> Reply:
        with self._lock:
            self.calls.append((system, list(messages), list(tools)))
            if not self._steps:
                raise ModelError("FakeModel: the script has no step left", final=True)
            step = self._steps[0] if self._repeat_last and len(self._steps) == 1 else self._steps.pop(0)
        if callable(step):
            step = step(messages)
        return Reply(text=step) if isinstance(step, str) else step


def call(name: str, _id: str = "", **args: Any) -> ToolCall:
    """Shorthand for tests and scripts: call("read", path="a.py")."""
    return ToolCall(id=_id, name=name, args=args)


def calls(*tool_calls: ToolCall, text: str = "") -> Reply:
    return Reply(text=text, tool_calls=tuple(tool_calls))
