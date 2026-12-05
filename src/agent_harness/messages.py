"""The conversation: plain data, easy to write to and read from a JSONL file."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError(f"expected text, got {type(value).__name__}")
    return value


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class Message:
    """One entry of the conversation.

    role: "user" (the task, steering, gate feedback), "assistant" (text and tool calls),
    "tool" (the result of one tool call) or "summary" (what compaction left of older turns).
    """

    role: str
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str = ""
    tool_name: str = ""
    is_error: bool = False

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"role": self.role, "text": self.text}
        if self.tool_calls:
            d["tool_calls"] = [{"id": c.id, "name": c.name, "args": c.args} for c in self.tool_calls]
        if self.role == "tool":
            d["tool_call_id"] = self.tool_call_id
            d["tool_name"] = self.tool_name
            d["is_error"] = self.is_error
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> Message:
        return Message(
            role=str(d["role"]),
            text=str(d.get("text", "")),
            tool_calls=tuple(
                ToolCall(_text(c["id"]), _text(c["name"]), dict(c.get("args") or {}))
                for c in d.get("tool_calls", [])
            ),
            tool_call_id=str(d.get("tool_call_id", "")),
            tool_name=str(d.get("tool_name", "")),
            is_error=bool(d.get("is_error", False)),
        )


@dataclass(frozen=True)
class Reply:
    """What a model returns for one call."""

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0   # what the call would cost at API prices, if the model says; 0 if unknown
    model: str = ""         # the model that answered, if the model says (it can differ from the one asked for)


@dataclass
class Usage:
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0
    compactions: int = 0
    seconds: float = 0.0     # wall time of the run, resumed parts added
    cost_usd: float = 0.0    # estimated, from the model's own figures; 0 if the model gives none
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens
