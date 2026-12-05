"""What a person sees before approving: the diff of an edit, the start of a new file, or the exact command."""

from __future__ import annotations

import difflib
import stat
from typing import Any

from ..tools import Context
from ..workspace import Denied
from .input import visible

MAX_LINES = 60
MAX_BYTES = 1_000_000   # a bigger file is not read or compared for the preview: it would take too long


def _lines(text: str) -> list[str]:
    """Lines split at newlines only: a carriage return stays in its line (and is shown). splitlines() would also split
    at form feeds and Unicode line separators and drop them. A last newline is not a line of its own."""
    parts = text.split("\n")
    if parts[-1] == "":
        parts.pop()
    return parts


def _ending(old: str, new: str) -> str:
    """A note when only the end of the file changes: it is written on a line of its own, never mixed into the text."""
    if bool(old) and old.endswith("\n") and not new.endswith("\n"):
        return "\\ after this change the file does not end with a newline"
    if new and new.endswith("\n") and old and not old.endswith("\n"):
        return "\\ after this change the file ends with a newline"
    return ""


def _diff(old: str, new: str, path: str) -> str:
    lines = list(difflib.unified_diff(_lines(old), _lines(new), f"{path} (now)", f"{path} (after)", lineterm="", n=2))
    if len(lines) > MAX_LINES:
        lines = [*lines[:MAX_LINES], f"[... {len(lines) - MAX_LINES} more lines of the diff]"]
    note = _ending(old, new)
    if note:
        lines.append(note)
    return "\n".join(lines) or "(no change)"


def preview(ctx: Context, kind: str, args: dict[str, Any]) -> str:
    """The text shown with an approval question. Invisible characters are written out."""
    if kind == "command":
        command = str(args.get("command", ""))
        net = "on" if ctx.options.get("net") else "off"
        sandbox = "OFF (--unsafe-shell)" if ctx.options.get("unsafe_shell") else "on"
        return visible(f"{command}\nnetwork: {net} · sandbox: {sandbox}")
    path = str(args.get("path", ""))
    content = str(args.get("content", ""))
    try:
        full = ctx.workspace.writable(path)
    except Denied as e:
        return visible(f"{kind} {path}: not allowed ({e})")
    old: str | None = None
    if full.exists():
        try:
            st = full.stat()
            if not stat.S_ISREG(st.st_mode):   # reading a named pipe or a device could block for ever
                return visible(f"{kind} {path}: not a regular file, so the change cannot be shown")
            size = st.st_size
            if size > MAX_BYTES or len(content) > MAX_BYTES:
                return visible(f"{kind} {path}: the file is {max(size, len(content)) / 1e6:.1f} MB, too large to show the change here")
            # Read as the edit tool reads: bytes, no newline translation (read_text would turn \r\n into \n).
            old = full.read_bytes().decode("utf-8", errors="replace")
        except OSError as e:
            return visible(f"{kind} {path}: the file exists but cannot be read ({e.strerror or e}), so the change cannot be shown")
    if kind == "edit":
        if old is None:
            return visible(f"edit {path} (the file does not exist, so there is nothing to change)")
        a, b = str(args.get("old", "")), str(args.get("new", ""))
        if not a:
            return visible(f"edit {path}: the text to replace is empty, so the edit tool will refuse this edit")
        count = old.count(a) if args.get("replace_all") else min(1, old.count(a))
        result = len(old) + count * (len(b) - len(a))   # measured first: a huge result is never built
        if result > MAX_BYTES or len(b) > MAX_BYTES:
            return visible(f"edit {path}: the result would be {result / 1e6:.1f} MB, too large to show the change here")
        new = old.replace(a, b) if args.get("replace_all") else old.replace(a, b, 1)
        return visible(_diff(old, new, path))
    if old is not None:
        return visible(_diff(old, content, path))
    if len(content) > MAX_BYTES:
        return visible(f"new file {path}: {len(content) / 1e6:.1f} MB, too large to show here")
    lines = _lines(content)
    head = "\n".join("+" + line for line in lines[:MAX_LINES])
    more = f"\n[... {len(lines) - MAX_LINES} more lines]" if len(lines) > MAX_LINES else ""
    return visible(f"new file {path}, {len(lines)} lines\n{head}{more}")
