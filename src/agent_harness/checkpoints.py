"""Snapshots of the project during a code run, so a person can see every change and undo the run.

A hidden git repository in `<workspace>/.harness/shadow.git` (the way Cline does it) records the project's files
before the run and after every step that could change them. It sees changes made by shell commands too, not only
by the edit and write tools. The agent cannot write into `.harness/`, so it cannot change the snapshots.

Your own git setup is not used: personal git settings are switched off for these commands, because a setting such
as core.fsmonitor can make git start another program.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

TIMEOUT = 60
EXCLUDE = (".harness/", "node_modules/", ".venv/", "venv/", "__pycache__/", ".mypy_cache/", ".pytest_cache/", ".ruff_cache/")
SAFE = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false", "-c", "core.quotepath=false",
        "-c", "core.safecrlf=false", "-c", "gc.auto=0", "-c", "advice.addEmbeddedRepo=false",
        # The person's own ignore and attributes files (~/.config/git/...) are read even without a global config.
        "-c", f"core.excludesFile={os.devnull}", "-c", f"core.attributesFile={os.devnull}")


class CheckpointError(Exception):
    pass


class Checkpoints:
    def __init__(self, root: Path, run_dir: Path, index_name: str = "shadow.index") -> None:
        self.root = Path(root)
        self.git_dir = self.root / ".harness" / "shadow.git"
        self.index = Path(run_dir) / index_name
        self.ok = shutil.which("git") is not None
        self.reason = "" if self.ok else "git is not installed"
        self.start: str | None = None
        self.last: str | None = None

    def _git(self, *args: str) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update({"GIT_DIR": str(self.git_dir), "GIT_WORK_TREE": str(self.root), "GIT_INDEX_FILE": str(self.index),
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
                    "GIT_LITERAL_PATHSPECS": "1",   # a file named a[1].py is that file, not a pattern that also matches a1.py
                    "GIT_AUTHOR_NAME": "agent-harness", "GIT_AUTHOR_EMAIL": "harness@localhost",
                    "GIT_COMMITTER_NAME": "agent-harness", "GIT_COMMITTER_EMAIL": "harness@localhost"})
        try:
            out = subprocess.run(["git", *SAFE, *args], cwd=self.root, env=env, capture_output=True, timeout=TIMEOUT, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise CheckpointError(f"git {args[0]}: {e}") from e
        if out.returncode != 0:
            raise CheckpointError(f"git {args[0]}: {out.stderr.decode(errors='replace').strip()[:300]}")
        return out.stdout.decode("utf-8", errors="replace")

    def _init(self) -> None:
        if (self.git_dir / "HEAD").exists():
            return
        self.git_dir.parent.mkdir(parents=True, exist_ok=True)
        self._git("init", "--quiet")
        (self.git_dir / "info").mkdir(parents=True, exist_ok=True)
        (self.git_dir / "info" / "exclude").write_text("\n".join(EXCLUDE) + "\n", encoding="utf-8")

    def tree(self) -> str:
        """The project as it is now, stored, without making a snapshot of it."""
        self._init()
        self.index.parent.mkdir(parents=True, exist_ok=True)
        self._git("add", "-A", "--", ".")
        return self._git("write-tree").strip()

    def snapshot(self, label: str) -> str | None:
        """Store the project as it is now. None (and snapshots stop for this run) if that is not possible."""
        if not self.ok:
            return None
        try:
            tree = self.tree()
            commit = self._git("commit-tree", tree, "-m", label, *(["-p", self.last] if self.last else [])).strip()
        except (CheckpointError, OSError) as e:
            self.ok, self.reason = False, str(e)
            return None
        if self.start is None:
            self.start = commit
        self.last = commit
        return commit

    def changes(self, a: str, b: str) -> list[dict[str, Any]]:
        """What differs between two snapshots (or trees): path, status (added, modified, deleted), lines added and removed."""
        # -z: names exactly as they are (no quoting of ", \ or control characters, no splitting at odd line breaks).
        status = {}
        parts = self._git("diff", "--no-renames", "--name-status", "-z", a, b).split("\0")
        for code, path in zip(parts[0::2], parts[1::2], strict=False):
            if code:
                status[path] = {"A": "added", "D": "deleted"}.get(code[:1], "modified")
        out = []
        for record in self._git("diff", "--no-renames", "--numstat", "-z", a, b).split("\0"):
            if not record:
                continue
            added, removed, path = record.split("\t", 2)
            out.append({"path": path, "status": status.get(path, "modified"),
                        "added": None if added == "-" else int(added), "removed": None if removed == "-" else int(removed)})
        return sorted(out, key=lambda c: c["path"])


def describe(changes: list[dict[str, Any]]) -> str:
    """For example: a.py (+1 -1), made.txt (new, +1), README.md (deleted). The minus sign shown is a real one."""
    parts = []
    for c in changes:
        lines = "binary" if c["added"] is None else f"+{c['added']} −{c['removed']}"
        if c["status"] == "added":
            lines = "new" if c["added"] is None else f"new, +{c['added']}"
        elif c["status"] == "deleted":
            lines = "deleted"
        parts.append(f"{c['path']} ({lines})")
    return ", ".join(parts) or "nothing"


def _overlaps(a: str, b: str) -> bool:
    """The same file, or one is inside the other (a file that became a folder, or the reverse)."""
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _linked(root: Path, rel: str) -> bool:
    """True if a folder on the way from the project root to this file is a link: it may lead out of the project."""
    p = root
    for part in Path(rel).parts[:-1]:
        p = p / part
        if p.is_symlink():
            return True
    return False


def undo(run_dir: Path, force: bool = False) -> str:
    """Put every file the run changed back as it was before the run. Refuses files changed after the run, unless forced."""
    from .transcript import Transcript, load

    run_dir = Path(run_dir).resolve()
    loaded = load(run_dir / "transcript.jsonl")
    if not loaded.checkpoints:
        raise ValueError("this run has no snapshots (it was not a code run, or git was missing), so it cannot be undone")
    if loaded.undone:
        raise ValueError("this run was already undone")
    if loaded.end is None and not force:
        raise ValueError("the run has not ended: stop it first (harness say RUN_DIR --stop), or use --force")
    root = run_dir.parents[2]
    cp = Checkpoints(root, run_dir, "undo.index")
    if (run_dir / "shadow.index").exists():
        # Start from the run's own index: only files changed since are read again, and a file the run tracked stays
        # tracked even if it is ignored now.
        shutil.copyfile(run_dir / "shadow.index", cp.index)
    start, last = loaded.checkpoints[0], loaded.checkpoints[-1]
    touched = cp.changes(start, last)
    later = {c["path"] for c in cp.changes(last, cp.tree())}
    clash = sorted({c["path"] for c in touched for path in later if _overlaps(c["path"], path)})
    if clash and not force:
        raise ValueError(f"these files were changed after the run: {', '.join(clash)}. Nothing was undone. "
                         "Use --force to put them back anyway (your later changes to them are lost).")
    skipped = [c["path"] for c in touched if _linked(root, c["path"])]
    done = [c for c in touched if c["path"] not in skipped]
    # New files first, deepest first, so that a file the run replaced by a folder can come back.
    for c in sorted((c for c in done if c["status"] == "added"), key=lambda c: c["path"].count("/"), reverse=True):
        target = root / c["path"]
        if target.is_file() or target.is_symlink():
            target.unlink()
    for c in done:
        if c["status"] != "added":
            cp._git("checkout", start, "--", c["path"])
    Transcript(run_dir / "transcript.jsonl").event("undone", files=[c["path"] for c in done], skipped=skipped, forced=force)
    note = f" Left alone, because a folder on the way is now a link: {', '.join(skipped)}." if skipped else ""
    return f"{len(done)} files put back as they were before the run: {describe(done)}.{note}"
