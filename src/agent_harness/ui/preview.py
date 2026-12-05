"""What a person sees before approving: the diff of an edit, the start of a new file, or the exact command."""

from __future__ import annotations

import difflib
from typing import Any

from ..tools import Context
from ..workspace import Denied
from .input import visible

MAX_LINES = 60


def _lines(text: str) -> list[str]:
    """Lines split at newlines only: a carriage return stays in its line (and is shown), and a missing last newline
    shows as a change. splitlines() would also split at form feeds and Unicode line separators and drop them."""
    parts = text.split("\n")
    if parts[-1] == "":
        parts.pop()
    else:
        parts[-1] += "  [no newline at end of file]"
    return parts


def _diff(old: str, new: str, path: str) -> str:
    lines = list(difflib.unified_diff(_lines(old), _lines(new), f"{path} (now)", f"{path} (after)", lineterm="", n=2))
    if len(lines) > MAX_LINES:
        lines = [*lines[:MAX_LINES], f"[... {len(lines) - MAX_LINES} more lines of the diff]"]
    return "\n".join(lines) or "(no change)"


def preview(ctx: Context, kind: str, args: dict[str, Any]) -> str:
    """The text shown with an approval question. Invisible characters are written out."""
    if kind == "command":
        command = str(args.get("command", ""))
        net = "on" if ctx.options.get("net") else "off"
        sandbox = "OFF (--unsafe-shell)" if ctx.options.get("unsafe_shell") else "on"
        return visible(f"{command}\nnetwork: {net} · sandbox: {sandbox}")
    path = str(args.get("path", ""))
    try:
        full = ctx.workspace.writable(path)
        # Read as the edit tool reads: bytes, no newline translation (read_text would turn \r\n into \n).
        old = full.read_bytes().decode("utf-8", errors="replace") if full.is_file() else None
    except (Denied, OSError):
        old = None
    if kind == "edit":
        if old is None:
            return visible(f"edit {path} (the file cannot be read, so the change cannot be shown)")
        a, b = str(args.get("old", "")), str(args.get("new", ""))
        new = old.replace(a, b) if args.get("replace_all") else old.replace(a, b, 1)
        return visible(_diff(old, new, path))
    content = str(args.get("content", ""))
    if old is not None:
        return visible(_diff(old, content, path))
    lines = _lines(content)
    head = "\n".join("+" + line for line in lines[:MAX_LINES])
    more = f"\n[... {len(lines) - MAX_LINES} more lines]" if len(lines) > MAX_LINES else ""
    return visible(f"new file {path}, {len(lines)} lines\n{head}{more}")
