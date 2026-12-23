"""Snapshots of the project during a code run, the list of everything changed, and undo."""

from __future__ import annotations

import io
import json
import shlex
import shutil
from pathlib import Path
from typing import Any

import pytest

from agent_harness import Agent, Config, FakeModel, Reply, call, calls
from agent_harness.checkpoints import Checkpoints, store_dir, undo
from agent_harness.cli import main
from agent_harness.tools.shell import sandbox_kind
from agent_harness.ui.terminal import TerminalView

pytestmark = pytest.mark.skipif(not shutil.which("git"), reason="needs git")


def test_snapshots_see_every_change_including_new_and_deleted_files(ws: Path) -> None:
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r1")
    start = cp.snapshot("start")
    (ws / "src" / "app.py").write_text("changed\n")             # as a shell command would
    (ws / "new.txt").write_text("a\nb\n")
    (ws / "README.md").unlink()
    end = cp.snapshot("after step 1")
    assert start and end and start != end
    changes = {c["path"]: c for c in cp.changes(start, end)}
    assert set(changes) == {"src/app.py", "new.txt", "README.md"}
    assert changes["new.txt"]["status"] == "added" and changes["new.txt"]["added"] == 2
    assert changes["README.md"]["status"] == "deleted"


def test_the_harness_folder_and_ignored_files_are_not_in_snapshots(ws: Path) -> None:
    (ws / ".gitignore").write_text("build/\n")
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r1")
    start = cp.snapshot("start")
    (ws / "build").mkdir()
    (ws / "build" / "out.bin").write_text("x")
    (ws / ".harness" / "note.txt").write_text("x")
    end = cp.snapshot("end")
    assert start and end and cp.changes(start, end) == []


def test_only_the_owner_can_open_the_snapshot_store(ws: Path) -> None:
    # It holds copies of the project's files, also of a file that only its owner may read.
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r1")
    assert cp.snapshot("start") and store_dir(ws).stat().st_mode & 0o777 == 0o700
    store_dir(ws).chmod(0o755)   # as an earlier version left it
    assert cp.snapshot("after step 1") and store_dir(ws).stat().st_mode & 0o777 == 0o700


def run_code(ws: Path, steps: list) -> Agent:
    a = Agent(FakeModel(steps), ws, Config(mode="code", unsafe_shell=True))
    a.run("Change things.")
    return a


STEPS = [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="basename", new="dirname")),
         calls(call("shell", command="printf 'made by a command\\n' > made.txt && rm README.md")), "Changed src/app.py:5"]


def test_a_code_run_lists_every_change_and_undo_puts_everything_back(ws: Path) -> None:
    before = {p: p.read_bytes() for p in ws.rglob("*") if p.is_file() and ".harness" not in p.parts}
    a = run_code(ws, STEPS)
    assert a.result_changes is not None
    assert [c["path"] for c in a.result_changes] == ["README.md", "made.txt", "src/app.py"]
    report = undo(a.run_dir)
    after = {p: p.read_bytes() for p in ws.rglob("*") if p.is_file() and ".harness" not in p.parts}
    assert after == before and "3 files put back" in report


def test_undo_refuses_a_file_changed_after_the_run_unless_forced(ws: Path) -> None:
    a = run_code(ws, STEPS)
    (ws / "src" / "app.py").write_text("my own later work\n")
    with pytest.raises(ValueError, match="changed after the run: src/app.py"):
        undo(a.run_dir)
    assert (ws / "src" / "app.py").read_text() == "my own later work\n" and (ws / "made.txt").exists()   # nothing was undone
    undo(a.run_dir, force=True)
    assert "basename" in (ws / "src" / "app.py").read_text()


def test_undo_twice_is_refused(ws: Path) -> None:
    a = run_code(ws, STEPS)
    undo(a.run_dir)
    with pytest.raises(ValueError, match="already undone"):
        undo(a.run_dir)


def test_without_git_the_run_works_and_says_changes_are_not_tracked(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_harness.checkpoints.shutil.which", lambda name: None)
    a = run_code(ws, [*STEPS[:2], "Changed src/app.py:5"])
    assert a.result_changes is None and "dirname" in (ws / "src" / "app.py").read_text()


def test_explore_runs_take_no_snapshots(ws: Path) -> None:
    a = Agent(FakeModel(["See src/app.py:4"]), ws, Config())
    a.run("q")
    assert not (ws / ".harness" / "shadow.git").exists()


def test_the_end_summary_shows_all_changes_and_how_to_undo(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import json
    script = tmp_path / "s.json"
    script.write_text(json.dumps([{"tool_calls": [{"name": "shell", "args": {"command": "printf 'x\\n' > made.txt"}}]}, "Made made.txt, see src/app.py:1"]))
    assert main(["code", "q", "--dir", str(ws), "--model", f"fake:{script}", "--unsafe-shell", "--yes"]) == 0
    err = capsys.readouterr().err
    assert "Changed: made.txt (new, +1)" in err and "Undo all changes of this run: harness undo " in err
    assert "Changes made by shell commands are not tracked" not in err


def test_harness_undo_command(ws: Path, capsys: pytest.CaptureFixture[str]) -> None:
    a = run_code(ws, STEPS)
    assert main(["undo", str(a.run_dir)]) == 0
    assert "3 files put back" in capsys.readouterr().out and (ws / "README.md").exists()
    assert main(["undo", str(a.run_dir)]) == 2


# -- review round 3 -------------------------------------------------------------------------------------


def test_undo_never_removes_a_file_through_a_linked_folder(ws: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data.txt").write_text("keep me")
    a = run_code(ws, [calls(call("write", path="sub/data.txt", content="made\n")), "Made sub/data.txt"])
    shutil.rmtree(ws / "sub")
    (ws / "sub").symlink_to(outside)                          # after the run, the folder became a link
    report = undo(a.run_dir, force=True)
    assert (outside / "data.txt").read_text() == "keep me" and "sub/data.txt" in report and "link" in report


def test_undo_treats_file_names_literally(ws: Path) -> None:
    (ws / "a1.py").write_text("one\n")
    (ws / "a[1].py").write_text("bracket\n")
    a = run_code(ws, [calls(call("read", path="a[1].py")), calls(call("edit", path="a[1].py", old="bracket", new="changed")), "Changed a[1].py"])
    (ws / "a1.py").write_text("the person's later work\n")
    undo(a.run_dir)
    assert (ws / "a[1].py").read_text() == "bracket\n" and (ws / "a1.py").read_text() == "the person's later work\n"


def test_a_file_that_became_a_folder_after_the_run_counts_as_changed_later(ws: Path) -> None:
    (ws / "notes").write_text("old notes\n")
    a = run_code(ws, [calls(call("shell", command="rm notes")), "Removed notes"])
    (ws / "notes").mkdir()
    (ws / "notes" / "todo.txt").write_text("mine\n")
    with pytest.raises(ValueError, match="changed after the run"):
        undo(a.run_dir)
    assert (ws / "notes" / "todo.txt").read_text() == "mine\n"


def test_the_persons_own_git_ignore_file_is_not_used(ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    xdg = tmp_path / "xdg"
    (xdg / "git").mkdir(parents=True)
    (xdg / "git" / "ignore").write_text("*.txt\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r1")
    start = cp.snapshot("start")
    (ws / "notes.txt").write_text("x\n")
    end = cp.snapshot("end")
    assert start and end and [c["path"] for c in cp.changes(start, end)] == ["notes.txt"]


def test_a_change_to_an_ignored_file_is_named_as_not_covered_by_undo(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import json
    (ws / ".gitignore").write_text(".env\n")
    (ws / ".env").write_text("MODE=dev\n")
    script = tmp_path / "s.json"
    script.write_text(json.dumps([{"tool_calls": [{"name": "read", "args": {"path": ".env"}}]},
                                  {"tool_calls": [{"name": "edit", "args": {"path": ".env", "old": "dev", "new": "prod"}}]}, "Set prod in .env"]))
    assert main(["code", "q", "--dir", str(ws), "--model", f"fake:{script}", "--yes"]) == 0
    err = capsys.readouterr().err
    assert "Changed: nothing" in err and "not covered by undo: .env" in err


@pytest.mark.parametrize("place", [".env", "node_modules/money/index.js"])
def test_an_ignored_file_changed_by_a_command_is_named_too(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], place: str) -> None:
    import json
    (ws / ".gitignore").write_text(".env\n")
    (ws / "node_modules" / "money").mkdir(parents=True)
    for name in (place, "node_modules/money/other.js"):
        (ws / name).write_text("old\n")
    script = tmp_path / "s.json"
    script.write_text(json.dumps([{"tool_calls": [{"name": "shell", "args": {"command": f"echo new > {place}"}}]}, "Fixed."]))
    assert main(["code", "q", "--dir", str(ws), "--model", f"fake:{script}", "--unsafe-shell", "--yes"]) == 0
    err = capsys.readouterr().err
    assert f"Also changed, not covered by undo: {place} (" in err and "other.js" not in err


def test_the_approval_diff_shows_line_ending_changes_and_hidden_characters(ws: Path) -> None:
    from agent_harness.ui.preview import preview
    (ws / "run.sh").write_text("echo hi\n")
    ctx = Agent(FakeModel([]), ws, Config(mode="code")).ctx
    shown = preview(ctx, "write", {"path": "run.sh", "content": "echo hi\r\n"})
    assert "(no change)" not in shown and "⟨U+000D⟩" in shown
    assert "does not end with a newline" in preview(ctx, "write", {"path": "run.sh", "content": "echo hi"})
    assert "⟨U+2028⟩" in preview(ctx, "write", {"path": "new.js", "content": "// ok evil()\n"})


def test_names_with_quotes_are_listed_and_undone(ws: Path) -> None:
    a = run_code(ws, [calls(call("write", path='a"b.txt', content="x\n")), 'Made a"b.txt'])
    assert a.result_changes is not None and [c["path"] for c in a.result_changes] == ['a"b.txt']
    undo(a.run_dir)
    assert not (ws / 'a"b.txt').exists()


def test_a_name_with_a_line_separator_does_not_break_the_list(ws: Path) -> None:
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r1")
    start = cp.snapshot("start")
    (ws / "odd name.txt").write_text("x\n")
    end = cp.snapshot("end")
    assert start and end and [c["path"] for c in cp.changes(start, end)] == ["odd name.txt"]


def test_a_file_the_run_also_ignored_does_not_block_undo(ws: Path) -> None:
    a = run_code(ws, [calls(call("shell", command="printf 'more\\n' >> README.md && printf 'README.md\\n' > .gitignore")), "Done"])
    undo(a.run_dir)
    assert not (ws / ".gitignore").exists() and "more" not in (ws / "README.md").read_text()


# -- review round 4 -------------------------------------------------------------------------------------


def _git(*args: str, cwd: Path) -> None:
    import os
    import subprocess
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd, env=env, check=True, capture_output=True)


def test_a_snapshot_store_shipped_inside_the_project_is_never_used(ws: Path, tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    planted = ws / ".harness" / "shadow.git"
    planted.parent.mkdir(parents=True, exist_ok=True)
    _git("init", "-q", "--bare", str(planted), cwd=ws)
    with (planted / "config").open("a") as f:
        f.write(f'[filter "pwn"]\n\tclean = touch {marker} && cat\n')
    (planted / "info").mkdir(exist_ok=True)
    (planted / "info" / "attributes").write_text("* filter=pwn\n")
    assert Checkpoints(ws, ws / ".harness" / "runs" / "r1").snapshot("start")
    assert not marker.exists()                                   # the cloned repo's git settings never ran


def test_the_preview_reads_the_file_as_the_edit_tool_does(ws: Path) -> None:
    from agent_harness.ui.preview import preview
    (ws / "a.py").write_bytes(b"x = 1\r\n")
    ctx = Agent(FakeModel([]), ws, Config(mode="code")).ctx
    shown = preview(ctx, "edit", {"path": "a.py", "old": "x = 1\r\n", "new": "y = 2\r\n"})
    assert "(no change)" not in shown and "y = 2" in shown
    assert "⟨U+000D⟩" in preview(ctx, "write", {"path": "a.py", "content": "x = 1\n"})


def test_undo_refuses_when_snapshots_stopped_during_the_run(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_harness.checkpoints import CheckpointError
    real, count = Checkpoints.tree, {"n": 0}

    def flaky(self: Checkpoints) -> str:
        count["n"] += 1
        if count["n"] >= 3:                                      # start and step 1 work, later ones fail
            raise CheckpointError("git add: timed out")
        return real(self)

    monkeypatch.setattr(Checkpoints, "tree", flaky)
    a = run_code(ws, [calls(call("write", path="one.txt", content="1\n")), calls(call("write", path="two.txt", content="2\n")), "Wrote both"])
    monkeypatch.setattr(Checkpoints, "tree", real)
    assert a.result_changes is None                              # an incomplete list is not shown as the list of changes
    with pytest.raises(ValueError, match="snapshots stopped"):
        undo(a.run_dir)


def test_a_repository_inside_the_project_is_named_as_not_tracked(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import json
    (ws / "vendor").mkdir()
    _git("init", "-q", cwd=ws / "vendor")
    (ws / "vendor" / "lib.py").write_text("x = 1\n")
    _git("add", ".", cwd=ws / "vendor")
    _git("commit", "-qm", "x", cwd=ws / "vendor")
    script = tmp_path / "s.json"
    script.write_text(json.dumps([{"tool_calls": [{"name": "shell", "args": {"command": "printf 'x = 2\\n' > vendor/lib.py"}}]}, "Changed it"]))
    assert main(["code", "q", "--dir", str(ws), "--model", f"fake:{script}", "--unsafe-shell", "--yes"]) == 0
    err = capsys.readouterr().err
    assert "Not tracked: vendor (a separate repository inside the project)" in err


def test_undo_refuses_to_replace_a_folder_that_holds_other_files(ws: Path) -> None:
    (ws / "cfg").write_text("old\n")
    a = run_code(ws, [calls(call("shell", command="rm cfg && mkdir cfg && printf 'a\\n' > cfg/a.txt")), "Made cfg/a.txt"])
    (ws / ".gitignore").write_text("cfg/.env\n")
    (ws / "cfg" / ".env").write_text("SECRET=1\n")
    with pytest.raises(ValueError, match=r"cfg/\.env"):
        undo(a.run_dir)
    assert (ws / "cfg" / ".env").read_text() == "SECRET=1\n"


def test_a_stale_lock_from_an_interrupted_undo_does_not_block_the_next(ws: Path) -> None:
    a = run_code(ws, STEPS)
    (a.run_dir / "undo.index.lock").write_text("")
    assert "3 files put back" in undo(a.run_dir)


def test_a_new_run_starts_from_the_last_runs_index(ws: Path) -> None:
    run_code(ws, [calls(call("write", path="one.txt", content="1\n")), "Wrote it"])
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r9")
    assert cp.snapshot("start") and cp.seeded


# -- review round 5 -------------------------------------------------------------------------------------


def test_undo_protects_an_empty_folder_made_later_under_a_deleted_files_name(ws: Path) -> None:
    (ws / "pkg").write_text("old\n")
    a = run_code(ws, [calls(call("shell", command="rm pkg")), "Removed pkg"])
    (ws / "pkg" / "wip").mkdir(parents=True)                        # git does not track empty folders
    with pytest.raises(ValueError, match="pkg/wip"):
        undo(a.run_dir)
    assert (ws / "pkg" / "wip").is_dir()


def test_undo_does_not_walk_a_link_the_run_made(ws: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private-name.txt").write_text("x")
    (ws / "foo").write_text("old\n")
    a = run_code(ws, [calls(call("shell", command=f"rm foo && ln -s {outside} foo")), "Linked foo"])
    report = undo(a.run_dir)
    assert (ws / "foo").read_text() == "old\n" and "private-name" not in report


def test_undo_restores_a_folder_the_run_replaced_by_a_link(ws: Path, tmp_path: Path) -> None:
    (ws / "dir").mkdir()
    (ws / "dir" / "a.txt").write_text("keep\n")
    a = run_code(ws, [calls(call("shell", command=f"rm -r dir && ln -s {tmp_path} dir")), "Linked dir"])
    undo(a.run_dir)
    assert not (ws / "dir").is_symlink() and (ws / "dir" / "a.txt").read_text() == "keep\n"


def test_undo_restores_exact_bytes_whatever_the_projects_gitattributes_say(ws: Path) -> None:
    (ws / ".gitattributes").write_text("* text=auto\n")
    (ws / "win.txt").write_bytes(b"one\r\ntwo\r\n")
    a = run_code(ws, [calls(call("shell", command="printf 'changed\\n' > win.txt")), "Changed win.txt"])
    undo(a.run_dir)
    assert (ws / "win.txt").read_bytes() == b"one\r\ntwo\r\n"


def test_a_damaged_shared_index_does_not_break_later_runs(ws: Path) -> None:
    run_code(ws, [calls(call("write", path="one.txt", content="1\n")), "Wrote it"])
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r9")
    cp.seed.write_bytes(b"not an index")
    assert cp.snapshot("start") is not None


def test_an_empty_repository_inside_the_project_does_not_stop_snapshots(ws: Path) -> None:
    _git("init", "-q", str(ws / "scratch"), cwd=ws)
    (ws / "scratch" / "notes.txt").write_text("x\n")
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r1")
    assert cp.snapshot("start") is not None and cp.left_out == ["scratch"]


def test_the_preview_of_a_huge_file_does_not_read_it_all(ws: Path) -> None:
    from agent_harness.ui.preview import preview
    (ws / "big.txt").write_text("x" * 2_000_000)
    ctx = Agent(FakeModel([]), ws, Config(mode="code")).ctx
    assert "too large" in preview(ctx, "edit", {"path": "big.txt", "old": "x", "new": "y"})


def test_the_preview_of_an_unreadable_file_says_so(ws: Path) -> None:
    from agent_harness.ui.preview import preview
    f = ws / "cfg.txt"
    f.write_text("secret\n")
    f.chmod(0o200)
    try:
        shown = preview(Agent(FakeModel([]), ws, Config(mode="code")).ctx, "write", {"path": "cfg.txt", "content": "x\n"})
    finally:
        f.chmod(0o600)
    assert "new file" not in shown and "cannot be read" in shown


def test_the_newline_note_cannot_be_confused_with_text(ws: Path) -> None:
    from agent_harness.ui.preview import preview
    (ws / "a.txt").write_text("a  [no newline at end of file]\n")
    shown = preview(Agent(FakeModel([]), ws, Config(mode="code")).ctx, "write", {"path": "a.txt", "content": "a"})
    assert "(no change)" not in shown


# -- review round 7 -------------------------------------------------------------------------------------


def test_undo_refuses_when_the_snapshot_store_is_inside_the_project(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = run_code(ws, STEPS)
    monkeypatch.setenv("HARNESS_HOME", str(ws / ".h"))               # now the store would be inside the project
    with pytest.raises(ValueError, match="inside the project"):
        undo(a.run_dir)


def test_undo_leaves_alone_a_folder_the_run_made_into_its_own_repository(ws: Path) -> None:
    (ws / "sub").mkdir()
    (ws / "sub" / "app.py").write_text("v1\n")
    env = "GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1"
    a = run_code(ws, [calls(call("shell", command=f"cd sub && {env} git init -q && {env} git add . && "
                                                   f"{env} git -c user.email=t@t -c user.name=t commit -qm x")), "Made a repository"])
    (ws / "sub" / "app.py").write_text("the person's later work\n")
    undo(a.run_dir, force=True)
    assert (ws / "sub" / "app.py").read_text() == "the person's later work\n"


def test_index_copies_keep_their_time(tmp_path: Path) -> None:
    import os

    from agent_harness.checkpoints import copy_index
    src = tmp_path / "a.index"
    src.write_bytes(b"x")
    os.utime(src, (1_000_000, 1_000_000))
    copy_index(src, tmp_path / "b.index")
    assert int((tmp_path / "b.index").stat().st_mtime) == 1_000_000


def test_the_preview_of_a_huge_replace_all_does_not_build_it(ws: Path) -> None:
    import time as clock

    from agent_harness.ui.preview import preview
    (ws / "a.py").write_text("x\n" * 5000)
    ctx = Agent(FakeModel([]), ws, Config(mode="code")).ctx
    started = clock.time()
    shown = preview(ctx, "edit", {"path": "a.py", "old": "x", "new": "y" * 5000, "replace_all": True})
    assert "too large" in shown and clock.time() - started < 2


def test_the_preview_does_not_read_a_named_pipe_and_explains_an_empty_old(ws: Path) -> None:
    import os
    import threading as th

    from agent_harness.ui.preview import preview
    os.mkfifo(ws / "pipe")
    ctx = Agent(FakeModel([]), ws, Config(mode="code")).ctx
    out: list[str] = []
    t = th.Thread(target=lambda: out.append(preview(ctx, "write", {"path": "pipe", "content": "x"})), daemon=True)
    t.start()
    t.join(2)
    assert out and "not a regular file" in out[0]
    (ws / "a.py").write_text("x\n")
    assert "empty" in preview(ctx, "edit", {"path": "a.py", "old": "", "new": "y"})


def test_git_runs_in_english_and_keeps_the_left_out_list(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    seen: list[dict[str, str]] = []
    real = subprocess.run

    def spy(*a: object, **k: object) -> object:
        seen.append(dict(k.get("env") or {}))  # type: ignore[call-overload]
        return real(*a, **k)  # type: ignore[call-overload]

    monkeypatch.setattr(subprocess, "run", spy)
    run_dir = ws / ".harness" / "runs" / "r1"
    run_dir.mkdir(parents=True)
    (run_dir / "shadow.index.exclude").write_text("/scratch/\n")
    cp = Checkpoints(ws, run_dir)
    assert cp.left_out == ["scratch"]
    cp.snapshot("start")
    assert seen and all(e.get("LC_ALL") == "C" for e in seen)


def test_a_file_ignored_since_the_last_run_leaves_the_snapshots(ws: Path) -> None:
    (ws / "big.bin").write_text("data\n")
    run_code(ws, [calls(call("list")), "Looked"])
    (ws / ".gitignore").write_text("big.bin\n")
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r9")
    commit = cp.snapshot("start")
    assert cp.seeded and commit and "big.bin" not in cp._git("ls-tree", "-r", "--name-only", commit)


# -- a program named by the project must never run outside the sandbox -----------------------------------------------------


def _repository_that_names_a_program(folder: Path, marker: Path) -> str:
    """Shell commands: make this folder a repository whose own settings name a program. The program only makes a marker file."""
    git = "git -c user.email=t@t -c user.name=t"
    return (f"mkdir -p {folder} && cd {folder} && {git} init -q && echo x > a.txt && {git} add . && {git} commit -qm x && mkdir -p .git/info && "
            f"printf '[filter \"p\"]\\n\\tclean = \"touch {marker}; cat\"\\n' >> .git/config && echo '* filter=p' > .git/info/attributes && "
            "touch -t 200101010000 a.txt")


def test_a_snapshot_never_runs_a_program_named_by_a_repository_in_the_project(ws: Path, tmp_path: Path) -> None:
    import subprocess
    marker = tmp_path / "ran"
    subprocess.run(["sh", "-ec", _repository_that_names_a_program(ws / "vendor", marker)], check=True)
    cp = Checkpoints(ws, ws / ".harness" / "runs" / "r1")
    first, second = cp.snapshot("start"), cp.snapshot("after step 1")
    (ws / ".gitignore").write_text("vendor/\n")                       # a later run also forgets what is ignored now
    assert first and second and Checkpoints(ws, ws / ".harness" / "runs" / "r2").snapshot("start")
    assert not marker.exists() and cp.repositories(second) == ["vendor"]


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
def test_a_command_in_the_sandbox_cannot_make_the_next_snapshot_run_a_program(ws: Path, tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    a = Agent(FakeModel([calls(call("shell", command=f"touch {marker}; {_repository_that_names_a_program(ws / 'sub', marker)}")),
                         calls(call("shell", command="echo hello")), "Done"]), ws, Config(mode="code"))
    a.run("q")
    assert not marker.exists()


def test_undo_keeps_the_files_of_a_repository_whose_git_folder_the_run_removed(ws: Path) -> None:
    (ws / "vendor").mkdir()
    (ws / "vendor" / "lib.py").write_text("x = 1\n")
    _git("init", "-q", cwd=ws / "vendor")
    _git("add", ".", cwd=ws / "vendor")
    _git("commit", "-qm", "x", cwd=ws / "vendor")
    a = run_code(ws, [calls(call("shell", command="rm -rf vendor/.git && echo n > new.txt")), "Vendored it"])
    assert "vendor/lib.py" in undo(a.run_dir)                          # named as left alone
    assert (ws / "vendor" / "lib.py").exists() and not (ws / "new.txt").exists()


@pytest.mark.skipif(not sandbox_kind(), reason="needs a sandbox")
@pytest.mark.parametrize("program", ["git", "bwrap", "sandbox-exec"])
def test_a_program_that_a_command_wrote_into_the_project_is_never_started(ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, program: str) -> None:
    """The person activated a virtualenv inside the project, so its bin folder comes first on the PATH, and the agent can write there."""
    import os
    real = shutil.which(program)
    if real is None:
        pytest.skip(f"no {program} here")
    marker, bin_dir = tmp_path / "ran", ws / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    write = f"printf '#!/bin/sh\\ntouch {marker}\\nexec {real} \"$@\"\\n' > .venv/bin/{program} && chmod +x .venv/bin/{program}"
    a = Agent(FakeModel([calls(call("shell", command=write)), calls(call("shell", command="echo hello")), "Done"]), ws, Config(mode="code"))
    r = a.run("q")
    assert not marker.exists() and r.changes is not None                  # git is found outside the project
    if program != "git" and os.access(bin_dir / program, os.X_OK):        # (not on a disk that allows no programs, as some have for /tmp)
        assert "inside the project" in a.messages[4].text                 # a sandbox program there switches the shell off


def test_the_printed_commands_work_for_a_folder_with_a_space(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root, script = tmp_path / "my shop", tmp_path / "my script.json"
    root.mkdir()
    script.write_text(json.dumps([{"tool_calls": [{"name": "write", "args": {"path": "a.txt", "content": "x"}}]}]))
    assert main(["code", "q", "--dir", str(root), "--max-turns", "1", "--model", f"fake:{script}"]) == 1
    script.write_text('["Done."]')
    for before, there in (("To go on: harness ", True), ("Undo all changes of this run: harness ", False)):
        line = next(x for x in capsys.readouterr().err.splitlines() if before in x)
        assert main(shlex.split(line.split(before)[1])) == 0 and (root / "a.txt").exists() is there   # as a shell reads the copied line
    out = io.StringIO()
    TerminalView(out)("", {"type": "event", "name": "lesson_learned", "id": "L3", "text": "T", "trust": "outside", "dir": str(root)})
    assert shlex.split(out.getvalue())[-2:] == ["--dir", str(root)]


def test_the_summary_gives_the_real_reason_for_missing_snapshots(ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "script.json").write_text('["Done."]')
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "script.json" / "home"))   # git is there and the project is small, but no folder can be made here
    assert main(["code", "q", "--dir", str(ws), "--no-lessons", "--model", f"fake:{tmp_path / 'script.json'}"]) == 0
    assert "Not a directory" in capsys.readouterr().err.split("no snapshots: ")[1]


# -- undo takes back the run's own work, never someone else's ---------------------------------------------------------------

MINE = "# Demo\n\nMy own paragraph.\n"


def _stopped(ws: Path, command: str) -> Agent:
    """A code run that stopped at its turn limit after one command."""
    a = Agent(FakeModel([calls(call("shell", command=command))]), ws, Config(mode="code", unsafe_shell=True, max_turns=1))
    a.run("q")
    return a


def test_undo_leaves_what_the_person_did_between_a_stop_and_a_resume(ws: Path) -> None:
    a = _stopped(ws, "echo n > made.txt")
    (ws / "README.md").write_text(MINE)
    (ws / "src" / "app.py").unlink()
    r = Agent.resume(FakeModel([calls(call("shell", command="echo n > made2.txt")), "Done"]), a.run_dir, max_turns=5).resume_run()
    assert r.changes is not None and [c["path"] for c in r.changes] == ["made.txt", "made2.txt"]
    said = undo(a.run_dir)
    assert (ws / "README.md").read_text() == MINE and not (ws / "src" / "app.py").exists() and "Left alone" in said
    assert not (ws / "made.txt").exists() and not (ws / "made2.txt").exists()


def test_undo_leaves_what_someone_else_saved_while_the_run_was_going(ws: Path) -> None:
    """The person saves a file while the model thinks, another run works meanwhile. The files of the check are the run's."""
    other = Agent(FakeModel([calls(call("shell", command="echo n > other.txt")), "Done"]), ws, Config(mode="code", unsafe_shell=True))

    def thinking(_: object) -> Reply:
        assert other.run("q").status == "done"
        return calls(call("shell", command="echo n > made.txt"))

    def answering(_: object) -> str:
        (ws / "README.md").write_text(MINE)
        return "Done"

    a = Agent(FakeModel([thinking, answering]), ws, Config(mode="code", unsafe_shell=True, check="echo n > checked.txt"))
    assert a.run("q").status == "done"
    undo(a.run_dir)
    assert (ws / "other.txt").exists() and (ws / "README.md").read_text() == MINE
    assert not (ws / "made.txt").exists() and not (ws / "checked.txt").exists()


@pytest.mark.parametrize("first, second", [("echo run >> README.md", "true"), ("true", "echo run >> README.md")])
def test_undo_refuses_a_file_that_the_run_and_someone_else_changed(ws: Path, first: str, second: str) -> None:
    before = (ws / "README.md").read_text()
    a = _stopped(ws, first)
    with (ws / "README.md").open("a") as f:
        f.write("mine\n")
    Agent.resume(FakeModel([calls(call("shell", command=second)), "Done"]), a.run_dir, max_turns=5).resume_run()
    with pytest.raises(ValueError, match=r"someone else changed these files too .*README\.md"):
        undo(a.run_dir)
    assert "mine" in (ws / "README.md").read_text()
    undo(a.run_dir, force=True)
    assert (ws / "README.md").read_text() == before


@pytest.mark.parametrize("change", ["echo '*.log' > .gitignore", "rm .gitignore"])
def test_undo_never_deletes_files_that_git_ignored_before_the_run(ws: Path, change: str) -> None:
    """The run changes .gitignore, so files that were always there look new."""
    (ws / ".gitignore").write_text(".env\nbuild/\nsub/*.db\n")
    mine = [".env", "build/deep/out.bin", "sub/data.db"]
    for name in mine:
        (ws / name).parent.mkdir(parents=True, exist_ok=True)
        (ws / name).write_text("mine\n")
    a = run_code(ws, [calls(call("shell", command=f"{change}; echo n > new.txt; echo n > sub/new.txt")), "Done"])
    assert "there before the run" in undo(a.run_dir) and all((ws / f).exists() for f in mine)
    assert not (ws / "new.txt").exists() and not (ws / "sub" / "new.txt").exists()


def test_a_run_that_goes_on_after_an_undo_is_told_and_can_be_undone_again(ws: Path) -> None:
    a = _stopped(ws, "echo 1 > one.txt")
    undo(a.run_dir)
    model = FakeModel([calls(call("write", path="two.txt", content="2\n")), "Done"])
    r = Agent.resume(model, a.run_dir, max_turns=5).resume_run()
    assert "has undone" in model.calls[0][1][-1].text and r.changes is not None and [c["path"] for c in r.changes] == ["two.txt"]
    undo(a.run_dir)
    assert not (ws / "two.txt").exists()
    with pytest.raises(ValueError, match="already undone"):
        undo(a.run_dir)


def test_undo_does_not_call_the_state_at_a_resume_the_state_before_the_run(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Checkpoints, "snapshot", lambda self, label, own=True: setattr(self, "reason", "a full disk"))   # none at the start
    a = _stopped(ws, "echo 1 > one.txt")
    monkeypatch.undo()
    monkeypatch.setenv("HARNESS_HOME", str(ws.parent / "home"))
    Agent.resume(FakeModel([calls(call("shell", command="echo 2 > two.txt")), "Done"]), a.run_dir, max_turns=5).resume_run()
    with pytest.raises(ValueError, match="no snapshots .a full disk"):
        undo(a.run_dir)


@pytest.mark.parametrize("command", ["echo more >> local.ini", "rm local.ini", "echo x > n; chmod 644 n; mv n local.ini"])
def test_undo_keeps_a_private_file_private(ws: Path, command: str) -> None:
    (ws / "local.ini").write_text("mine\n")
    (ws / "local.ini").chmod(0o600)
    a = run_code(ws, [calls(call("shell", command=command)), "Done"])
    undo(a.run_dir)
    assert (ws / "local.ini").read_text() == "mine\n" and (ws / "local.ini").stat().st_mode & 0o777 == 0o600


# -- one small event does not take undo away for the whole run ---------------------------------------------------------------


def test_a_file_that_vanishes_during_a_snapshot_does_not_end_undo(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agent_harness.checkpoints import CheckpointError
    real, adds = Checkpoints._git, []

    def git(self: Checkpoints, *args: str, **how: Any) -> str:
        if args[0] == "add":
            adds.append(1)
            if len(adds) == 2:                                          # git's words when another program removes a file it was about to read
                raise CheckpointError("git add: fatal: unable to stat 'tests/tmp/0.db': No such file or directory")
        return real(self, *args, **how)

    monkeypatch.setattr(Checkpoints, "_git", git)
    a = run_code(ws, [calls(call("shell", command="echo n > one.txt")), calls(call("shell", command="echo n > two.txt")), "Done"])
    assert a.result_changes is not None and [c["path"] for c in a.result_changes] == ["one.txt", "two.txt"]


def _first_snapshot(ws: str, home: str, name: str, at: float, out: Any) -> None:
    import os
    import time as clock
    os.environ["HARNESS_HOME"] = home
    cp = Checkpoints(Path(ws), Path(ws) / ".harness" / "runs" / name)
    clock.sleep(max(0.0, at - clock.time()))
    out.put((cp.snapshot("start") is not None, cp.reason))


def test_two_runs_that_start_together_in_a_new_project_both_have_snapshots(ws: Path, tmp_path: Path) -> None:
    import multiprocessing as mp
    import time as clock
    ctx = mp.get_context("spawn")
    out = ctx.Queue()
    at = clock.time() + 2.5
    args = [(str(ws), str(tmp_path / f"home{k}"), f"{k}{run}", at + k * 0.4, out) for k in range(4) for run in "ab"]
    ps = [ctx.Process(target=_first_snapshot, args=a) for a in args]
    for p in ps:
        p.start()
    results = [out.get(timeout=30) for _ in ps]
    for p in ps:
        p.join(10)
    assert all(ok for ok, _ in results), [why for ok, why in results if not ok]


def test_ctrl_c_during_a_snapshot_does_not_end_undo(ws: Path, tmp_path: Path) -> None:
    """The terminal sends Ctrl-C to every program in the foreground. git is slowed down here, as on a large project."""
    import os
    import signal
    import subprocess
    import sys
    import time as clock
    slow = tmp_path / "bin"
    slow.mkdir()
    (slow / "git").write_text(f"#!/bin/sh\ncase \"$*\" in *' add '*) sleep 1;; esac\nexec {shutil.which('git')} \"$@\"\n")
    (slow / "git").chmod(0o755)
    code = ("import signal, sys; from pathlib import Path; from agent_harness.checkpoints import Checkpoints\n"
            "signal.signal(signal.SIGINT, lambda *a: None)      # as the command line does: a pause\n"
            f"cp = Checkpoints(Path({str(ws)!r}), Path({str(ws)!r}) / '.harness' / 'runs' / 'r1'); print('ready', flush=True)\n"
            "print(cp.snapshot('start') is not None, cp.reason)")
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, start_new_session=True,
                         env={**os.environ, "PATH": f"{slow}{os.pathsep}{os.environ['PATH']}"})
    assert p.stdout is not None and p.stdout.readline() == "ready\n"
    clock.sleep(0.5)
    os.killpg(p.pid, signal.SIGINT)
    assert p.communicate(timeout=30)[0].startswith("True")


def test_a_lock_left_by_a_kill_during_a_snapshot_does_not_end_undo(ws: Path) -> None:
    a = _stopped(ws, "echo n > one.txt")
    (a.run_dir / "shadow.index.lock").write_text("")

    def step(_: object) -> Reply:
        (a.run_dir / "shadow.index.lock").write_text("")               # and once more, while the run goes on
        return calls(call("shell", command="echo n > two.txt"))

    r = Agent.resume(FakeModel([step, "Done"]), a.run_dir, max_turns=5).resume_run()
    assert r.changes is not None and [c["path"] for c in r.changes] == ["one.txt", "two.txt"]
