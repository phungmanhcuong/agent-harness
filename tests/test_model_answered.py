"""The record names the model that answered, not only the one asked for: the two can differ."""

from __future__ import annotations

import dataclasses
import json
import os
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

import pytest

from agent_harness import Agent, Config, Message, Reply, call, calls


class Named:
    def __init__(self, replies: list[Reply]) -> None:
        self.replies = replies

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> Reply:
        return self.replies.pop(0)


def test_the_record_names_the_model_that_answered_once(ws: Path) -> None:
    name = "claude-sonnet-5-5-20261201"
    first = dataclasses.replace(calls(call("list")), model=name)
    a = Agent(Named([first, Reply("It is at src/app.py:4.", model=name)]), ws, Config())
    a.run("Where is parse_config?")
    rows = [json.loads(line) for line in (a.run_dir / "transcript.jsonl").read_text().splitlines()]
    assert [r["model"] for r in rows if r.get("name") == "model_answered"] == [name]


def test_the_sdk_model_reports_which_model_answered(monkeypatch: pytest.MonkeyPatch) -> None:
    claude_agent_sdk = pytest.importorskip("claude_agent_sdk")
    from claude_agent_sdk import AssistantMessage, ResultMessage

    from agent_harness.claude_sdk import ClaudeSDKModel

    async def fake_query(prompt: Any, options: Any) -> AsyncIterator[Any]:
        yield AssistantMessage(content=[], model="claude-sonnet-5-5-20261201")
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s",
                            structured_output={"text": "hi", "tool_calls": []}, usage={"input_tokens": 3, "output_tokens": 2},
                            total_cost_usd=0.0)

    monkeypatch.setattr(claude_agent_sdk, "query", fake_query)
    for n in [n for n in os.environ if n in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL") or n.startswith("CLAUDE_CODE_USE_")]:
        monkeypatch.delenv(n)
    r = ClaudeSDKModel("claude-sonnet-5-5").complete("system", [Message("user", "q")], [])
    assert r.text == "hi" and r.model == "claude-sonnet-5-5-20261201"


def test_a_model_call_leaves_no_copy_of_the_conversation_in_the_home_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude Code writes every call to ~/.claude/projects unless told not to: one file per step, each with the whole conversation."""
    claude_agent_sdk = pytest.importorskip("claude_agent_sdk")
    from agent_harness.claude_sdk import ClaudeSDKModel

    seen: list[Any] = []

    async def fake_query(prompt: Any, options: Any) -> AsyncIterator[Any]:
        seen.append(options)
        yield claude_agent_sdk.ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id="s",
                                             structured_output={"text": "hi", "tool_calls": []})

    monkeypatch.setattr(claude_agent_sdk, "query", fake_query)
    ClaudeSDKModel(allow_api_key=True).complete("system", [Message("user", "q")], [])
    assert seen[0].env.get("CLAUDE_CODE_SKIP_PROMPT_HISTORY") == "1"
