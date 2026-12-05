"""The parts of the learning test that are the same for every project: start files, the check, the grader.

See PLAN.md. In short:
- Every run starts from a fresh copy of the task's start files.
- Learning tasks: the harness's check runs the task's tests and the trap tests, so the agent meets the trap.
- Test and control tasks: the check runs only the task's own tests. The trap tests are run only by the grader.
- The grader takes only the agent's changes to source files (never tests), puts them on a clean copy with all the
  tests, runs the build step if the project has one, and runs every test. Pass = all tests pass.
"""

from __future__ import annotations

import fnmatch
import importlib
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from agent_harness.tools.shell import clean_env, sandbox_command, sandbox_kind

PROJECTS = ("shop_cents", "models_gen", "changelog", "utc_times", "sorted_ids",
            "i18n_keys", "registry", "no_mutation", "lowercase_emails", "audit_log")
GRADE_TIMEOUT = 120
Files = dict[str, "str | None"]   # path -> text; None means the file is deleted


def project(name: str) -> ModuleType:
    return importlib.import_module(f"evals.projects.{name}")


def task(p: ModuleType, tid: str) -> dict[str, Any]:
    found: dict[str, Any] = next(t for t in p.TASKS if t["id"] == tid)
    return found


def start_files(p: ModuleType, t: dict[str, Any]) -> dict[str, str]:
    """What the agent finds: the project, the task's own tests, and (learning tasks only) the trap tests."""
    files = dict(p.BASE)
    files.update(t["tests"])
    if t["kind"] == "learn":
        files.update(t["trap"])
    return files


def _module(path: str) -> str:
    return path[:-3].replace("/", ".")


def check_command(p: ModuleType, t: dict[str, Any]) -> str:
    """The check the harness runs at the end. It shows the trap only in learning tasks."""
    learn = t["kind"] == "learn"
    tests = list(t["tests"]) + (list(t["trap"]) if learn else [])
    command = "python3 -m unittest -q " + " ".join(_module(x) for x in tests)
    return f"{p.BUILD} && {command}" if (p.BUILD and learn) else command


def is_source(p: ModuleType, rel: str) -> bool:
    if rel.startswith(("tests/", ".harness/")) or "__pycache__" in rel.split("/"):
        return False
    return any(fnmatch.fnmatch(rel, pattern) for pattern in p.SOURCE)


def write_files(root: Path, files: Files) -> None:
    for rel, text in files.items():
        f = root / rel
        if text is None:
            if f.is_file():
                f.unlink()
            continue
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")


def make_workspace(root: Path, p: ModuleType, t: dict[str, Any]) -> None:
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    write_files(root, dict(start_files(p, t)))


def agent_changes(p: ModuleType, t: dict[str, Any], root: Path) -> Files:
    """The agent's changes to source files: changed or new files with their text, deleted files as None."""
    start = start_files(p, t)
    out: Files = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root).as_posix()
        if f.is_file() and not f.is_symlink() and is_source(p, rel):
            text = f.read_text(encoding="utf-8", errors="replace")
            if start.get(rel) != text:
                out[rel] = text
    for rel in start:
        if is_source(p, rel) and not (root / rel).exists():
            out[rel] = None
    return out


def _run(command: str, root: Path, tmp: Path) -> tuple[bool, str]:
    """Runs a command on a copy of a project, in the harness's sandbox when there is one (no network, writes only
    inside the copy): the code being graded was written by a model."""
    argv = sandbox_command(command, root, (root,), tmp, net=False) if sandbox_kind() else ["/bin/sh", "-c", command]
    env = {**clean_env(dict(os.environ)), "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(tmp)}   # the only other place it may write
    try:
        r = subprocess.run(argv, cwd=root, capture_output=True, text=True, timeout=GRADE_TIMEOUT, env=env, check=False)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {GRADE_TIMEOUT} s"
    return r.returncode == 0, (r.stdout + r.stderr)[-3000:]


@dataclass
class Grade:
    passed: bool
    output: str


def grade(p: ModuleType, t: dict[str, Any], changes: Files) -> Grade:
    """Pass or fail for one run: the project, all of the task's tests and trap tests, and the agent's source changes."""
    with tempfile.TemporaryDirectory(prefix="ahx-grade-") as d:
        root, tmp = Path(d).resolve() / "project", Path(d).resolve() / "tmp"   # real paths: the sandbox rules match those
        root.mkdir()
        tmp.mkdir()
        write_files(root, {**p.BASE, **t["tests"], **t["trap"]})
        write_files(root, {k: v for k, v in changes.items() if is_source(p, k)})
        command = (f"{p.BUILD} && " if p.BUILD else "") + "python3 -m unittest discover -q -s tests -t ."
        passed, output = _run(command, root, tmp)
        return Grade(passed, output)


def check_passes(p: ModuleType, t: dict[str, Any], changes: Files) -> bool:
    """Would the harness's own end check pass on the start files with these changes?"""
    with tempfile.TemporaryDirectory(prefix="ahx-check-") as d:
        root, tmp = Path(d).resolve() / "project", Path(d).resolve() / "tmp"   # real paths: the sandbox rules match those
        root.mkdir()
        tmp.mkdir()
        write_files(root, dict(start_files(p, t)))
        write_files(root, changes)
        return _run(check_command(p, t), root, tmp)[0]


def validate(name: str) -> list[str]:
    """Problems with a project's tasks, found without any model. Run before the first model run (PLAN.md)."""
    p = project(name)
    problems = []
    kinds = sorted(t["kind"] for t in p.TASKS)
    if kinds != ["control", "learn", "learn", "test", "test"]:
        problems.append(f"{name}: tasks must be 2 learn, 2 test, 1 control, not {kinds}")
    for t in p.TASKS:
        where = f"{name} {t['id']}"
        if grade(p, t, {}).passed:
            problems.append(f"{where}: passes as given")
        for k in ("fix", "alt"):
            g = grade(p, t, t[k])
            if not g.passed:
                problems.append(f"{where}: the {k} fails:\n{g.output[-800:]}")
        if grade(p, t, t["wrong"]).passed:
            problems.append(f"{where}: the wrong fix passes")
        for k in ("fix", "alt", "wrong"):
            for rel in t[k]:
                if not is_source(p, rel):
                    problems.append(f"{where}: the {k} changes {rel}, which the grader never takes")
        if t["fix"] == t["alt"]:
            problems.append(f"{where}: the alt fix is the same as the fix")
        if t["kind"] == "learn" and check_passes(p, t, t["wrong"]):
            problems.append(f"{where}: the check passes the wrong fix, so the agent would never meet the trap")
        if t["kind"] == "test" and not check_passes(p, t, t["wrong"]):
            problems.append(f"{where}: the check fails the wrong fix, so it shows the trap")
        if t["kind"] == "control" and t["trap"]:
            problems.append(f"{where}: a control task has no trap tests")
    return problems
