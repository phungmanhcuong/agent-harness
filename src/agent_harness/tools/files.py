"""File tools: read, list, search, edit, write."""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any

from ..workspace import Denied
from . import READ, WRITE, Context, Tool, ToolError, params

MAX_LINES = 2000
MAX_LINE_CHARS = 2000      # read shows and search looks at this much of a line: .*a.*b on a longer one can take minutes, and nothing can stop it
MAX_FILE_BYTES = 5_000_000
MAX_MATCHES = 200
MAX_ENTRIES = 500
SKIP_DIRS = frozenset({".git", ".harness", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"})


def _text(full: Path, shown: str) -> str:
    if not full.is_file():
        raise ToolError(f"not a file: {shown}")
    if full.stat().st_size > MAX_FILE_BYTES:
        raise ToolError(f"file is larger than {MAX_FILE_BYTES} bytes: {shown}")
    data = full.read_bytes()
    if b"\x00" in data[:8192]:
        raise ToolError(f"binary file: {shown}")
    return data.decode("utf-8", errors="replace")


def _lines(text: str) -> list[str]:
    """The lines as an editor and the end check count them. str.splitlines() also ends a line at a form feed, U+2028 and
    others, so every number after such a character would be wrong."""
    lines = text.split("\n")
    if not lines[-1]:
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


def _replace(full: Path, data: bytes) -> None:
    """Write the new content beside the file and move it into place. The file is never seen half
    written, and another name for the same content (a hard link, possibly outside the workspace)
    keeps the old content."""
    # A new file with a random name, created exclusively: a name that could be guessed could be
    # prepared as a link to some other file.
    fd, name = tempfile.mkstemp(dir=full.parent, prefix=f".{full.name}.", suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if full.exists():
            shutil.copymode(full, tmp)
        else:   # a new file gets what any program would give it, not the private mode of a temp file
            mask = os.umask(0)
            os.umask(mask)
            tmp.chmod(0o666 & ~mask)
        os.replace(tmp, full)
    finally:
        tmp.unlink(missing_ok=True)


def _stamp(full: Path) -> tuple[int, int]:
    st = full.stat()
    return (st.st_mtime_ns, st.st_size)


def _read(ctx: Context, a: dict[str, Any]) -> str:
    full = ctx.workspace.readable(a["path"])
    shown = ctx.workspace.show(full)
    lines = _lines(_text(full, shown))
    offset = max(1, int(a.get("offset", 1)))
    limit = min(MAX_LINES, max(1, int(a.get("limit", MAX_LINES))))
    part = lines[offset - 1 : offset - 1 + limit]
    if lines and not part:
        raise ToolError(f"{shown} has {len(lines)} lines; offset {offset} is past the end")
    ctx.seen[str(full)] = _stamp(full)   # only a read that showed something counts as having read the file
    if not lines:
        return f"{shown}: empty file"
    out = [f"{offset + i}\t{line[:MAX_LINE_CHARS]}" + (f" [... {len(line) - MAX_LINE_CHARS} more characters of this line are not shown]" if len(line) > MAX_LINE_CHARS else "")
           for i, line in enumerate(part)]
    last = offset + len(part) - 1
    if last < len(lines):
        out.append(f"[lines {offset}-{last} of {len(lines)}; read more with offset={last + 1}]")
    return "\n".join(out)


def _walk(root: Path) -> Any:
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d.casefold() not in SKIP_DIRS)
        for name in sorted(files):
            yield Path(folder) / name


def _list(ctx: Context, a: dict[str, Any]) -> str:
    full = ctx.workspace.readable(a.get("path", "."))
    if not full.is_dir():
        raise ToolError(f"not a folder: {ctx.workspace.show(full)}")
    pattern = a.get("glob", "")
    out: list[str] = []
    more = 0
    if pattern:
        if pattern.startswith(("/", "~")) or ".." in Path(pattern).parts:
            raise ToolError(f"the glob must be relative and without '..': {pattern}")
        try:
            found = sorted(p for p in full.glob(pattern) if not ({x.casefold() for x in p.relative_to(full).parts} & SKIP_DIRS))
        except (ValueError, NotImplementedError, OSError) as e:
            raise ToolError(f"bad glob '{pattern}': {e}") from e
        for n, p in enumerate(found):
            if len(out) == MAX_ENTRIES:
                more = len(found) - n   # not shown, so not looked at any further: that is the slow part
                break
            # glob can follow a symlink out of the workspace; show only what read would accept.
            try:
                ctx.workspace.readable(str(p))
            except Denied:
                continue
            out.append(ctx.workspace.show(p) + ("/" if p.is_dir() else ""))
    else:
        found = sorted(full.iterdir())
        for n, p in enumerate(found):
            if len(out) == MAX_ENTRIES:
                more = len(found) - n
                break
            try:
                ctx.workspace.readable(str(p))   # a link that leads out of the readable folders is not shown
            except Denied:
                continue
            out.append(ctx.workspace.show(p) + ("/" if p.is_dir() else ""))
    if not out:
        return "no entries"
    more += max(0, len(out) - MAX_ENTRIES)
    return "\n".join(out[:MAX_ENTRIES]) + (f"\n[{more} more not shown; narrow the glob]" if more else "")


def _search(ctx: Context, a: dict[str, Any]) -> str:
    try:
        rx = re.compile(a["pattern"], re.IGNORECASE if a.get("ignore_case") else 0)
    except re.error as e:
        raise ToolError(f"bad regular expression: {e}") from e
    most = MAX_LINE_CHARS if re.search(r"[*+?{]", a["pattern"]) else MAX_FILE_BYTES   # without a repeat no line takes long
    start = ctx.workspace.readable(a.get("path", "."))
    if not os.path.lexists(start):
        raise ToolError(f"no such file or folder: {ctx.workspace.show(start)}")
    glob = a.get("glob", "")
    if glob and (glob.startswith(("/", "~")) or ".." in Path(glob).parts or not glob.strip("/")):
        raise ToolError(f"the glob must be relative and without '..': {glob}")
    files = [start] if start.is_file() else _walk(start)
    base = start if start.is_dir() else start.parent
    real: dict[Path, bool] = {}   # is this folder its own real path? Asked once for a folder, not for each file in it
    hits: list[str] = []
    cut = ""   # said when a line was too long to be searched whole
    for f in files:
        if glob and not _glob_match(f.relative_to(base).as_posix() if _under(f, base) else f.name, glob):
            continue
        try:
            st = f.lstat()
            # Only plain files: reading a named pipe would wait for ever, and a link is searched where its target really is.
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE_BYTES:
                continue
            if f.parent not in real:
                real[f.parent] = os.path.realpath(f.parent) == str(f.parent)
            if not real[f.parent]:
                continue
            data = ctx.workspace.may_read(f, str(f)).read_bytes()   # a plain file in a real folder: its path is the real one
        except (OSError, Denied):
            continue
        if b"\x00" in data[:8192]:
            continue
        for n, line in enumerate(_lines(data.decode("utf-8", errors="replace")), 1):
            if len(line) > most:
                cut = cut or f"\n[only the first {most} characters of each line were searched; the first longer line is {ctx.workspace.show(f)}:{n}]"
            if m := rx.search(line[:most]):
                hits.append(f"{ctx.workspace.show(f)}:{n}: {line[max(0, m.start() - 200) if m.end() > 300 else 0:].strip()[:300]}")
                if len(hits) > MAX_MATCHES:
                    return "\n".join(hits[:MAX_MATCHES]) + f"\n[more than {MAX_MATCHES} matches; narrow the pattern, path or glob]" + cut
    return ("\n".join(hits) if hits else "no matches") + cut


def _under(path: Path, base: Path) -> bool:
    return path == base or base in path.parents


def _glob_match(rel: str, glob: str) -> bool:
    """Does the path (relative to where the search starts) match? A glob without '/' is compared with
    the file name; with '/', with the whole path, and '**/' stands for any number of folders."""
    if "/" not in glob:
        return fnmatch.fnmatchcase(rel.rsplit("/", 1)[-1], glob)
    rx = "".join("(?:.*/)?" if part == "**/" else "[^/]*" if part == "*" else "[^/]" if part == "?" else re.escape(part)
                 for part in re.split(r"(\*\*/|\*|\?)", glob))
    return re.fullmatch(rx, rel) is not None


def _must_be_current(ctx: Context, full: Path, shown: str) -> None:
    known = ctx.seen.get(str(full))
    if known is None:
        raise ToolError(f"read {shown} before changing it")
    if known != _stamp(full):
        raise ToolError(f"{shown} changed since it was read; read it again")


def _edit(ctx: Context, a: dict[str, Any]) -> str:
    full = ctx.workspace.writable(a["path"])
    shown = ctx.workspace.show(full)
    old, new = a["old"], a["new"]
    if old == new:
        raise ToolError("old and new are the same")
    if not old:
        raise ToolError("old must not be empty; use write to create a file")
    _text(full, shown)  # the file checks: exists, size, not binary
    try:
        text = full.read_bytes().decode("utf-8")
    except UnicodeDecodeError as e:
        raise ToolError(f"{shown} is not UTF-8 text; edit would damage it") from e
    _must_be_current(ctx, full, shown)
    if "\r\n" in text and "\n" not in text.replace("\r\n", ""):
        # The file has Windows line ends throughout, which read shows as plain line breaks. Match and write in the file's own form.
        new = new.replace("\r\n", "\n").replace("\n", "\r\n")
        old = old.replace("\r\n", "\n").replace("\n", "\r\n")
    count = text.count(old)
    if count == 0:
        raise ToolError(f"old text not found in {shown}; it must match exactly, with its whitespace")
    if count > 1 and not a.get("replace_all"):
        raise ToolError(f"old text is found {count} times in {shown}; add lines around it to make it unique, or set replace_all")
    _replace(full, (text.replace(old, new) if a.get("replace_all") else text.replace(old, new, 1)).encode("utf-8"))
    ctx.seen[str(full)] = _stamp(full)
    ctx.changed.add(shown)
    return f"edited {shown}: {count if a.get('replace_all') else 1} replacement(s)"


def _write(ctx: Context, a: dict[str, Any]) -> str:
    full = ctx.workspace.writable(a["path"])
    shown = ctx.workspace.show(full)
    if full.is_dir():
        raise ToolError(f"is a folder: {shown}")
    existed = full.exists()
    if existed:
        _must_be_current(ctx, full, shown)
    full.parent.mkdir(parents=True, exist_ok=True)
    _replace(full, a["content"].encode("utf-8"))
    ctx.seen[str(full)] = _stamp(full)
    ctx.changed.add(shown)
    return f"{'replaced' if existed else 'created'} {shown} ({len(_lines(a['content']))} lines)"


READ_TOOL = Tool(
    "read", READ,
    f"Read a text file with line numbers. At most {MAX_LINES} lines per call; use offset and limit for more.",
    params(("path",), path=("string", "File path, relative to the workspace"),
           offset=("integer", "First line to read, from 1"), limit=("integer", "Number of lines")),
    _read,
)
LIST_TOOL = Tool(
    "list", READ,
    "List a folder, or the paths under it that match a glob such as '**/*.py'.",
    params((), path=("string", "Folder, default the workspace"), glob=("string", "Glob pattern, optional")),
    _list,
)
SEARCH_TOOL = Tool(
    "search", READ,
    f"Search file contents with a Python regular expression. Returns path:line: text, at most {MAX_MATCHES} matches.",
    params(("pattern",), pattern=("string", "Regular expression"), path=("string", "File or folder, default the workspace"),
           glob=("string", "Only files matching this glob, such as '*.py'"), ignore_case=("boolean", "Ignore case")),
    _search,
)
EDIT_TOOL = Tool(
    "edit", WRITE,
    "Replace exact text in a file that was read in this run. old must match exactly once, unless replace_all is set.",
    params(("path", "old", "new"), path=("string", "File path"), old=("string", "Exact text to replace"),
           new=("string", "Replacement text"), replace_all=("boolean", "Replace every match")),
    _edit,
)
WRITE_TOOL = Tool(
    "write", WRITE,
    "Create a file, or replace a file that was read in this run, with the given content.",
    params(("path", "content"), path=("string", "File path"), content=("string", "Full new content")),
    _write,
)
