"""The Claude Agent SDK as a plain model call: what it is told, and what becomes of its answers and errors."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from agent_harness import Agent, Config
from agent_harness.claude_sdk import ClaudeSDKModel

sdk = pytest.importorskip("claude_agent_sdk")

GOOD = {"text": "See src/app.py:4.", "tool_calls": []}


def turn(tokens: int) -> Any:
    """One API request inside a call of the client, with its own count of the prompt."""
    return sdk.AssistantMessage(content=[], model="claude-sonnet-5-5", usage={"input_tokens": tokens, "output_tokens": 1})


def result(data: Any = None, tokens: int = 1000, out: int = 20, cost: float = 0.01, **more: Any) -> Any:
    fields = {"subtype": "success", "is_error": False, **more}
    return sdk.ResultMessage(duration_ms=1, duration_api_ms=1, num_turns=2, session_id="s", structured_output=data,
                             usage={"input_tokens": tokens, "output_tokens": out}, total_cost_usd=cost, **fields)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[Any]]:
    """client(plan) replaces the SDK's query: plan(call number, prompt) lists what the stream gives, exceptions included."""
    for n in [n for n in os.environ if n in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL") or n.startswith("CLAUDE_CODE_USE_")]:
        monkeypatch.delenv(n)

    def install(plan: Callable[[int, str], list[Any]]) -> list[Any]:
        seen: list[Any] = []

        async def query(prompt: str, options: Any) -> AsyncIterator[Any]:
            seen.append(options)
            for m in plan(len(seen) - 1, prompt):
                if isinstance(m, Exception):
                    raise m
                yield m

        monkeypatch.setattr(sdk, "query", query)
        return seen

    return install


def test_the_conversation_is_sent_word_for_word(ws: Path, client: Callable[..., list[Any]]) -> None:
    # Without this option Claude Code replaces an @/path in the prompt by that file: a web page could read any file.
    options = client(lambda n, prompt: [turn(1000), result(GOOD)])
    assert Agent(ClaudeSDKModel(), ws, Config()).run("q").status == "done"
    assert options[0].verbatim_prompts is True


@pytest.mark.parametrize("status, tries", [(400, 1), (401, 1), (429, 3), (529, 3), (None, 3)])
def test_a_request_the_api_refuses_is_not_repeated(ws: Path, client: Callable[..., list[Any]], status: int | None, tries: int) -> None:
    seen = client(lambda n, prompt: [result(is_error=True, result="API Error", api_error_status=status)])
    assert Agent(ClaudeSDKModel(), ws, Config()).run("q").status == "model_error" and len(seen) == tries


def failed(n: int = 0, prompt: str = "") -> list[Any]:
    """Three wrong answers inside one call, as the real client reports them: an error result, and then an exception."""
    m = result(None, 300_000, 6000, 0.9, is_error=True, subtype="error_max_turns", errors=["Reached maximum number of turns (3)"])
    return [turn(100_000), turn(100_000), turn(100_000), m, sdk.ProcessError("Claude Code returned an error result", exit_code=1)]


def test_tokens_and_cost_of_failed_calls_are_counted(ws: Path, client: Callable[..., list[Any]]) -> None:
    client(lambda n, prompt: failed() if n < 2 else [turn(1000), result(GOOD)])
    r = Agent(ClaudeSDKModel(), ws, Config()).run("q")
    assert (r.status, r.usage.input_tokens, round(r.usage.cost_usd, 2)) == ("done", 601_000, 1.81)


def test_an_answer_in_the_wrong_form_is_counted_too(ws: Path, client: Callable[..., list[Any]]) -> None:
    client(lambda n, prompt: [result(None, 100_000, result="Just text.")] if n == 0 else [result(GOOD)])
    r = Agent(ClaudeSDKModel(), ws, Config()).run("q")
    assert r.status == "done" and r.usage.input_tokens == 101_000


def test_the_token_limit_also_ends_calls_that_fail(ws: Path, client: Callable[..., list[Any]]) -> None:
    seen = client(failed)
    r = Agent(ClaudeSDKModel(), ws, Config(max_tokens=500_000)).run("q")
    assert not r.ok and len(seen) == 2 and r.usage.tokens == 612_000


def test_an_answer_that_arrived_is_used_although_the_client_ends_badly(ws: Path, client: Callable[..., list[Any]]) -> None:
    seen = client(lambda n, prompt: [turn(1000), result(GOOD), sdk.ProcessError("Command failed", exit_code=143)])
    assert Agent(ClaudeSDKModel(), ws, Config()).run("q").status == "done" and len(seen) == 1
