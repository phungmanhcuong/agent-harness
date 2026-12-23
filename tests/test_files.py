from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from agent_harness.tools import Context, ToolError, check_args
from agent_harness.tools.files import EDIT_TOOL, LIST_TOOL, READ_TOOL, SEARCH_TOOL, WRITE_TOOL
from agent_harness.workspace import Denied, Workspace


def test_read_gives_line_numbers(ctx: Context) -> None:
    out = READ_TOOL.run(ctx, {"path": "src/app.py"})
    assert out.splitlines()[3] == "4\tdef parse_config(path):"


def test_read_part_says_where_to_continue(ctx: Context) -> None:
    out = READ_TOOL.run(ctx, {"path": "src/app.py", "offset": 2, "limit": 2})
    assert out.splitlines()[0].startswith("2\t") and "offset=4" in out


def test_read_past_the_end_is_an_error(ctx: Context) -> None:
    with pytest.raises(ToolError, match="past the end"):
        READ_TOOL.run(ctx, {"path": "src/app.py", "offset": 99})


def test_read_refuses_binary_and_missing(ctx: Context, ws: Path) -> None:
    (ws / "b.bin").write_bytes(b"\x00\x01")
    with pytest.raises(ToolError, match="binary"):
        READ_TOOL.run(ctx, {"path": "b.bin"})
    with pytest.raises(ToolError, match="not a file"):
        READ_TOOL.run(ctx, {"path": "nope.py"})


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "~/.zshrc", "src/../../outside.txt"])
def test_read_outside_the_workspace_is_denied(ctx: Context, ws: Path, path: str) -> None:
    (ws.parent / "outside.txt").write_text("secret")
    with pytest.raises(Denied):
        READ_TOOL.run(ctx, {"path": path})


def test_symlink_out_of_the_workspace_is_denied(ctx: Context, ws: Path) -> None:
    (ws.parent / "outside.txt").write_text("secret")
    os.symlink(ws.parent / "outside.txt", ws / "link.txt")
    os.symlink(ws.parent, ws / "up")
    with pytest.raises(Denied):
        READ_TOOL.run(ctx, {"path": "link.txt"})
    with pytest.raises(Denied):
        WRITE_TOOL.run(ctx, {"path": "up/new.txt", "content": "x"})
    assert "secret" not in SEARCH_TOOL.run(ctx, {"pattern": "secret"})
    assert "outside" not in LIST_TOOL.run(ctx, {"glob": "up/*"})


def test_list_and_glob(ctx: Context) -> None:
    assert LIST_TOOL.run(ctx, {}).splitlines() == ["README.md", "src/"]
    assert LIST_TOOL.run(ctx, {"glob": "**/*.py"}) == "src/app.py"


def test_search_finds_path_and_line(ctx: Context) -> None:
    assert SEARCH_TOOL.run(ctx, {"pattern": r"def \w+"}) == "src/app.py:4: def parse_config(path):"
    assert SEARCH_TOOL.run(ctx, {"pattern": "PARSE_CONFIG", "ignore_case": True, "glob": "*.md"}).startswith("README.md:3")
    assert SEARCH_TOOL.run(ctx, {"pattern": "zzz"}) == "no matches"


def test_search_bad_pattern(ctx: Context) -> None:
    with pytest.raises(ToolError, match="regular expression"):
        SEARCH_TOOL.run(ctx, {"pattern": "("})


def test_search_skips_git_and_run_folders(ctx: Context, ws: Path) -> None:
    (ws / ".git").mkdir()
    (ws / ".git" / "config").write_text("parse_config")
    assert ".git" not in SEARCH_TOOL.run(ctx, {"pattern": "parse_config"})


def test_edit_needs_a_read_first(ctx: Context) -> None:
    with pytest.raises(ToolError, match="read src/app.py before"):
        EDIT_TOOL.run(ctx, {"path": "src/app.py", "old": "basename", "new": "dirname"})


def test_edit_replaces_exactly_one(ctx: Context, ws: Path) -> None:
    READ_TOOL.run(ctx, {"path": "src/app.py"})
    EDIT_TOOL.run(ctx, {"path": "src/app.py", "old": "basename", "new": "dirname"})
    assert "os.path.dirname(path)" in (ws / "src" / "app.py").read_text()
    # the edit itself counts as knowing the file: a second edit needs no new read
    EDIT_TOOL.run(ctx, {"path": "src/app.py", "old": "dirname", "new": "basename"})


def test_edit_not_found_and_not_unique(ctx: Context, ws: Path) -> None:
    READ_TOOL.run(ctx, {"path": "src/app.py"})
    with pytest.raises(ToolError, match="not found"):
        EDIT_TOOL.run(ctx, {"path": "src/app.py", "old": "nothing like this", "new": "x"})
    with pytest.raises(ToolError, match="found 3 times"):
        EDIT_TOOL.run(ctx, {"path": "src/app.py", "old": "path", "new": "p"})
    before = (ws / "src" / "app.py").read_text()
    assert "path" in before  # nothing was changed by the failed calls
    EDIT_TOOL.run(ctx, {"path": "src/app.py", "old": "path", "new": "p", "replace_all": True})
    assert "path" not in (ws / "src" / "app.py").read_text().replace("os.p.", "")


def test_edit_after_an_outside_change_is_refused(ctx: Context, ws: Path) -> None:
    READ_TOOL.run(ctx, {"path": "src/app.py"})
    (ws / "src" / "app.py").write_text("changed by someone else, longer than before\n" * 3)
    with pytest.raises(ToolError, match="changed since it was read"):
        EDIT_TOOL.run(ctx, {"path": "src/app.py", "old": "changed", "new": "x"})


def test_edit_keeps_windows_line_ends_and_refuses_non_utf8(ctx: Context, ws: Path) -> None:
    (ws / "w.txt").write_bytes(b"a\r\nb\r\n")
    READ_TOOL.run(ctx, {"path": "w.txt"})
    EDIT_TOOL.run(ctx, {"path": "w.txt", "old": "b", "new": "c"})
    assert (ws / "w.txt").read_bytes() == b"a\r\nc\r\n"
    (ws / "latin.txt").write_bytes("caf\xe9 x\n".encode("latin-1"))
    READ_TOOL.run(ctx, {"path": "latin.txt"})
    with pytest.raises(ToolError, match="not UTF-8"):
        EDIT_TOOL.run(ctx, {"path": "latin.txt", "old": "x", "new": "y"})
    assert (ws / "latin.txt").read_bytes() == "caf\xe9 x\n".encode("latin-1")


def test_write_creates_but_does_not_replace_unread(ctx: Context, ws: Path) -> None:
    assert WRITE_TOOL.run(ctx, {"path": "new/dir/a.txt", "content": "one\ntwo\n"}).startswith("created new/dir/a.txt (2 lines)")
    with pytest.raises(ToolError, match="read README.md before"):
        WRITE_TOOL.run(ctx, {"path": "README.md", "content": "gone"})
    assert (ws / "README.md").read_text().startswith("# Demo")


def test_read_only_mode_cannot_write(ro: Context) -> None:
    with pytest.raises(Denied, match="read-only"):
        WRITE_TOOL.run(ro, {"path": "x.txt", "content": "x"})


@pytest.mark.parametrize("path", [".git/hooks/pre-commit", ".harness/runs/x/transcript.jsonl", "../out.txt"])
def test_write_to_protected_or_outside_is_denied(ctx: Context, path: str) -> None:
    with pytest.raises(Denied):
        WRITE_TOOL.run(ctx, {"path": path, "content": "x"})


def test_write_only_in_the_write_folder(ws: Path) -> None:
    (ws / "reports").mkdir()
    c = Context(Workspace.make(ws, (ws / "reports",)))
    WRITE_TOOL.run(c, {"path": "reports/report.md", "content": "ok"})
    with pytest.raises(Denied, match="writes are allowed in: reports"):
        WRITE_TOOL.run(c, {"path": "src/new.py", "content": "x"})


def test_argument_checks() -> None:
    check_args(READ_TOOL, {"path": "a", "offset": 3})
    cases: list[tuple[dict, str]] = [({}, "missing"), ({"path": 1}, "must be a string"), ({"path": "a", "zzz": 1}, "unknown"),
                      ({"path": "a", "offset": "3"}, "must be a integer"), ({"path": "a", "offset": True}, "must be a integer")]
    for bad, word in cases:
        with pytest.raises(ToolError, match=word):
            check_args(READ_TOOL, bad)


def test_protected_folders_whatever_the_letter_case(ctx: Context, ws: Path) -> None:
    # On a disk that ignores case (the macOS default) .GIT is .git.
    (ws / ".git" / "hooks").mkdir(parents=True)
    for path in [".GIT/hooks/pre-commit", ".Git/config", ".HARNESS/x", "src/../.GIT/hooks/x"]:
        with pytest.raises(Denied, match="protected"):
            WRITE_TOOL.run(ctx, {"path": path, "content": "x"})
    assert list((ws / ".git" / "hooks").iterdir()) == []


def test_other_runs_are_not_readable(ws: Path) -> None:
    old = ws / ".harness" / "runs" / "old"
    mine = ws / ".harness" / "runs" / "mine"
    old.mkdir(parents=True)
    mine.mkdir()
    (old / "transcript.jsonl").write_text("SECRET-OF-AN-OLD-RUN")
    (mine / "outputs.txt").write_text("my own output")
    c = Context(Workspace.make(ws, (), mine))
    assert "my own output" in READ_TOOL.run(c, {"path": ".harness/runs/mine/outputs.txt"})
    with pytest.raises(Denied, match="other runs"):
        READ_TOOL.run(c, {"path": ".harness/runs/old/transcript.jsonl"})
    assert "SECRET" not in SEARCH_TOOL.run(c, {"pattern": "SECRET", "path": ".harness"})
    assert "old" not in LIST_TOOL.run(c, {"glob": ".harness/runs/*/*"})


def test_the_records_of_a_project_below_this_one_are_protected_too(ctx: Context, ws: Path) -> None:
    # packages/a was the project of an earlier run, so it has a .harness folder of its own.
    old = ws / "packages" / "a" / ".harness" / "runs" / "old"
    old.mkdir(parents=True)
    (old / "transcript.jsonl").write_text("SECRET-OF-AN-OLD-RUN")
    with pytest.raises(Denied, match="other runs"):
        READ_TOOL.run(ctx, {"path": "packages/a/.harness/runs/old/transcript.jsonl"})
    for path in ["packages/a/.harness/runs/old/new.txt", "packages/a/.HARNESS/new.txt"]:
        with pytest.raises(Denied, match="protected"):
            WRITE_TOOL.run(ctx, {"path": path, "content": "x"})
    assert "SECRET" not in SEARCH_TOOL.run(ctx, {"pattern": "SECRET", "path": "packages/a/.harness"})


def test_a_very_long_line_cannot_hold_the_search(ctx: Context, ws: Path) -> None:
    (ws / "src" / "bundle.min.js").write_text("a.discount=1;" * 12_000)   # one line, as in a minified file
    began = time.monotonic()
    out = SEARCH_TOOL.run(ctx, {"pattern": ".*discount.*rate"})
    assert time.monotonic() - began < 5   # without the limit: minutes
    assert out == "no matches\n[only the first 2000 characters of each line were searched; the first longer line is src/bundle.min.js:1]"
