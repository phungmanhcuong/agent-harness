"""The plan tool: a short checklist the agent keeps, so a person can see where the work stands."""

from __future__ import annotations

from typing import Any

from . import PLAN, Context, Tool, ToolError

STATUSES = ("todo", "doing", "done")
MAX_ITEMS = 20
MAX_TEXT = 200


def _plan(ctx: Context, a: dict[str, Any]) -> str:
    items = a["items"]
    if not items:
        raise ToolError("a plan needs at least one item")
    if len(items) > MAX_ITEMS:
        raise ToolError(f"a plan has at most {MAX_ITEMS} items; keep it short")
    clean = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ToolError(f"item {i} must be an object with text and status")
        text, status = " ".join(str(item.get("text", "")).split()), item.get("status")
        if not text:
            raise ToolError(f"item {i} is empty")
        if len(text) > MAX_TEXT:
            raise ToolError(f"item {i} is longer than {MAX_TEXT} characters")
        if status not in STATUSES:
            raise ToolError(f"item {i}: status must be one of {', '.join(STATUSES)}")
        clean.append({"text": text, "status": status})
    if ctx.agent is not None:
        ctx.agent.transcript.event("plan", items=clean)
    counts = {s: sum(1 for c in clean if c["status"] == s) for s in STATUSES}
    return f"Plan saved: {len(clean)} items ({counts['done']} done, {counts['doing']} doing, {counts['todo']} to do)."


PLAN_TOOL = Tool(
    "plan", PLAN,
    "Keep a short plan for a task with several steps: the whole list each time, each item with a status (todo, doing, done). "
    "A person may be watching it. Update it when a step is done or the plan changes.",
    {"type": "object", "properties": {"items": {"type": "array", "description": "The steps, in order: [{\"text\": ..., \"status\": \"todo|doing|done\"}]"}},
     "required": ["items"]},
    _plan,
)
