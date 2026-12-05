"""Snapshots of the project during a code run, the list of everything changed, and undo."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, call, calls
from agent_harness.checkpoints import Checkpoints, undo
from agent_harness.cli import main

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
