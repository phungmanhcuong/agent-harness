"""A model that answers through the Claude Agent SDK, which uses the Claude Code login.

The SDK is a full agent of its own. Here it is used as a plain model call: its built-in tools are
off, no settings or project files are loaded, and it answers once, as structured output. The loop,
the tools and the rules stay in this harness.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from .messages import Message, Reply, ToolCall
from .model import ModelError

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "What you say this turn; the final answer when tool_calls is empty."},
        "tool_calls": {
            "type": "array",
            "description": "The tool calls to run now; empty when the work is finished.",
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "args": {"type": "object"}},
                "required": ["name", "args"],
            },
        },
    },
    "required": ["text", "tool_calls"],
}

PROTOCOL = """How you answer: only through the structured output, with two fields.
- text: what you say this turn.
- tool_calls: a list of {name, args}. args must follow the tool's parameters. An empty list means you are finished and text is your final answer.

How tools work here. The tools listed below are not functions you can call directly: trying to invoke one directly fails with "No such tool available".
To use a tool, put it in the tool_calls list of your answer and end your turn. The harness then runs every call in the list and gives you the results
in the next turn, as messages with the role "tool". Example of a turn that uses two tools:
{"text": "I look for the definition.", "tool_calls": [{"name": "search", "args": {"pattern": "def main"}}, {"name": "read", "args": {"path": "README.md"}}]}
Never say a tool is unavailable when it is in the list below; ask for it through tool_calls.

The conversation so far is given as a JSON list of messages. Roles: user (the task and later instructions), assistant (your earlier turns),
tool (the result of one of your tool calls), summary (a note that replaces older turns)."""


def _prompt(messages: Sequence[Message]) -> str:
    return ("Conversation so far (JSON):\n" + json.dumps([m.to_dict() for m in messages], ensure_ascii=False)
            + "\n\nGive your next turn.")


def _system(system: str, tools: Sequence[dict[str, Any]]) -> str:
    listed = "\n".join(f"- {t['name']}: {t['description']}\n  parameters: {json.dumps(t['parameters'])}" for t in tools)
    return f"{system}\n\n{PROTOCOL}\n\nTools:\n{listed or '(none: answer in text)'}"


def parse(data: Any) -> Reply:
    """A Reply from the structured output; ModelError when it does not have the agreed form.
    Nothing is guessed: a missing field must not be read as "no tool calls", which would end the run."""
    if not isinstance(data, dict) or not isinstance(data.get("text"), str) or not isinstance(data.get("tool_calls"), list):
        raise ModelError(f"the model's answer is not {{text, tool_calls}}: {str(data)[:200]}")
    out = []
    for i, c in enumerate(data["tool_calls"]):
        if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not isinstance(c.get("args"), dict):
            raise ModelError(f"tool call {i + 1} is not {{name, args}}: {str(c)[:200]}")
        out.append(ToolCall("", c["name"], c["args"]))
    return Reply(data["text"], tuple(out))


def usage_tokens(usage: Any) -> tuple[int, int]:
    """(input, output) tokens from the SDK's usage record; a missing or null field counts as 0."""
    u = usage if isinstance(usage, dict) else {}

    def n(key: str) -> int:
        v = u.get(key)
        return int(v) if isinstance(v, (int, float)) else 0

    return n("input_tokens") + n("cache_creation_input_tokens") + n("cache_read_input_tokens"), n("output_tokens")


def is_final(error: object) -> bool:
    """Would the same call fail again? True when the client is missing, or when the API refused the request itself (wrong login,
    too long, unknown model): Claude Code has by then repeated what can be repeated."""
    status = getattr(error, "api_error_status", None)
    refused = isinstance(status, int) and 400 <= status < 500 and status not in (408, 409, 429)
    signed_out = "Not logged in" in str(getattr(error, "result", ""))   # it comes without a status
    return refused or signed_out or isinstance(error, ImportError) or type(error).__name__ == "CLINotFoundError"


# Plus every CLAUDE_CODE_USE_* switch (Bedrock, Vertex, Foundry and whatever comes next).
OTHER_BILLING = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")


class ClaudeSDKModel:
    def __init__(self, model: str | None = None, allow_api_key: bool = False, timeout: float = 600) -> None:
        # The point of this model is the Claude Code login. Each of these settings sends the calls somewhere
        # else (an API key, a cloud account, another server), usually with a bill.
        found = [n for n in os.environ if os.environ[n] and (n in OTHER_BILLING or n.startswith("CLAUDE_CODE_USE_"))]
        if found and not allow_api_key:
            raise ModelError(
                f"{', '.join(found)} is set, so calls would not go through the Claude Code login and may be billed elsewhere. "
                "Unset it, or pass allow_api_key (--allow-api-key) if that is what you want."
            )
        self.model = model
        self.timeout = timeout

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> Reply:
        try:
            return asyncio.run(asyncio.wait_for(self._call(system, messages, tools), self.timeout))
        except ModelError:
            raise
        except asyncio.TimeoutError as e:
            raise ModelError(f"no answer from the model within {self.timeout:.0f} s") from e
        except Exception as e:
            raise ModelError(f"{type(e).__name__}: {e}", final=is_final(e)) from e

    async def _call(self, system: str, messages: Sequence[Message], tools: Sequence[dict[str, Any]]) -> Reply:
        from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, query

        result: Any = None
        answered = ""
        # An empty folder of its own: the CLI must not start in the workspace, where a project's own
        # .claude settings, hooks or MCP servers could be picked up.
        with tempfile.TemporaryDirectory(prefix="harness-model-") as empty:
            options = ClaudeAgentOptions(
                tools=[], system_prompt=_system(system, tools), max_turns=3, setting_sources=[], strict_mcp_config=True,
                permission_mode="dontAsk", cwd=empty, output_format={"type": "json_schema", "schema": SCHEMA}, model=self.model,
                # The prompt holds files, pages and command output. Without this, an @/path in them makes Claude Code itself
                # read that file, outside every rule of this harness, and send it to the model.
                verbatim_prompts=True,
                # No session file: Claude Code would keep one per call, each with the whole conversation, in ~/.claude/projects.
                env={"CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1"},
            )
            # Also when the wait is cancelled (a timeout), the SDK's stream and its CLI process are closed
            # here, before the folder goes away.
            stream = query(prompt=_prompt(messages), options=options)
            try:
                async for m in stream:
                    if isinstance(m, AssistantMessage) and m.model:
                        answered = m.model
                    if isinstance(m, ResultMessage):
                        result = m
            except Exception:
                if result is None:   # the SDK also raises after a result that says what failed: that result is used below
                    raise
            finally:
                close = getattr(stream, "aclose", None)
                if close is not None:
                    await close()
        if result is None:
            raise ModelError("the SDK returned no result message")
        inp, out = usage_tokens(result.usage)
        # The SDK prices the call at API rates. On a Claude Code subscription that is an estimate, not a bill.
        cost = result.total_cost_usd if isinstance(result.total_cost_usd, (int, float)) and result.total_cost_usd >= 0 else 0.0
        if not answered and isinstance(getattr(result, "model_usage", None), dict) and result.model_usage:
            answered = ",".join(sorted(result.model_usage))
        used = Reply("", (), inp, out, float(cost), answered)
        if result.is_error:
            said = "; ".join(result.errors or []) or result.result or result.subtype
            raise ModelError(f"the model call failed: {said[:300]}", final=is_final(result), used=used)
        data = result.structured_output
        try:
            if data is None and result.result:
                try:
                    data = json.loads(result.result)
                except json.JSONDecodeError as e:
                    raise ModelError(f"the answer is not JSON: {result.result[:200]}") from e
            reply = parse(data)
        except ModelError as e:
            e.used = used
            raise
        return replace(used, text=reply.text, tool_calls=reply.tool_calls)
