"""The check tool: the agent runs the same check the harness runs at the end.

A good agent tests its own work before it answers. When it does that through this tool (or runs the check command in
the shell), the harness sees a failed check too, not only a failed end check, and can learn from it.
"""

from __future__ import annotations

from typing import Any

from ..lessons import redact
from . import CHECK, Context, Tool, ToolError, fenced
from .shell import CHECK_TIMEOUT, run_command

TAIL = 4000


def _check(ctx: Context, a: dict[str, Any]) -> str:
    command = ctx.options.get("check")
    if not command:
        raise ToolError("no check command is set for this run")
    limit = int(ctx.options.get("check_timeout", CHECK_TIMEOUT))
    code, out = run_command(ctx, str(command), limit)
    out = redact(out)   # secrets out before the cut below
    tail = fenced("command output", out[-TAIL:].strip("\n") or "(no output)")
    if code == 0:
        return f"The check passed (exit code 0).\n{tail}"
    if code is None and out.endswith("[cancelled by the person]"):
        raise ToolError(f"the person cancelled this command\n{tail}")
    what = f"timed out after {limit} s" if code is None else f"failed (exit code {code})"
    raise ToolError(f"The check {what}. Its output (last part):\n{tail}")


CHECK_TOOL = Tool(
    "check", CHECK,
    "Run the project's check: the same command the harness runs when you finish. Use it to test your work before "
    "you answer. No arguments.",
    {"type": "object", "properties": {}},
    _check,
)
