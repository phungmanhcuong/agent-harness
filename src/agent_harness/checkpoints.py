"""Snapshots of the project during a code run, so a person can see every change and undo the run.

A hidden git repository records the project's files before the run, and before and after every step that could change
them. It sees changes made by shell commands too, not only by the edit and write tools. What changed between two steps
was not the run (you, or another run in the same project): undo leaves it alone.

The hidden repository is kept outside the project, in HARNESS_HOME (by default ~/.local/share/agent-harness), under
snapshots/. It must not live in the project: a cloned project could ship one with git settings that run a program
(a "clean" filter, for example), and git runs outside the sandbox. Your own git setup is not used either: personal
and system git settings are switched off, because a setting such as core.fsmonitor can also start a program. The
project's own .gitattributes cannot change what is stored either (line endings, $Id$, encodings): the snapshots keep
the exact bytes.

Not covered, and said so: files that git ignores (.gitignore), and files inside another git repository in the
project (a submodule, a vendored repository, or an empty one).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .lessons import home, inside
from .workspace import outside_program

TIMEOUT = 60
EXCLUDE = (".harness/", "node_modules/", ".venv/", "venv/", "__pycache__/", ".mypy_cache/", ".pytest_cache/", ".ruff_cache/")
CACHE = re.compile(r"(?:^|/)(?:\.harness|__pycache__|\.\w+_cache)/")   # left out, and not worth a word either
# Highest-priority attributes: no conversion of any kind, so a snapshot holds the bytes as they are on disk.
ATTRIBUTES = "* -text -ident -filter !eol !working-tree-encoding\n"
SAFE = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false", "-c", "core.quotepath=false",
        "-c", "core.safecrlf=false", "-c", "gc.auto=0", "-c", "advice.addEmbeddedRepo=false",
        # The person's own attributes file (~/.config/git/attributes) is read even without a global config.
        "-c", f"core.attributesFile={os.devnull}")
REPOSITORY = "160000"   # git's mode for a folder that is another repository
EMPTY_REPO = re.compile(r"'([^']+?)/?' does not have a commit checked out")


class CheckpointError(Exception):
    def __init__(self, message: str, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr   # git's whole message (the exception text is cut short for display)


def copy_index(src: Path, dst: Path) -> None:
    """Copy a git index with its file time. Git uses that time to tell which files may have changed since the index
    was written; a newer time would make it skip a file edited in the same second (git's "racy" check)."""
    shutil.copy2(src, dst)


def store_dir(root: Path, base: Path | None = None) -> Path:
    """Where the snapshots of the project at root are kept: outside the project, one folder per project path."""
    key = hashlib.sha256(os.path.realpath(root).encode()).hexdigest()[:16]
    return (base or home()) / "snapshots" / key


def _pattern(path: str) -> str:
    """An ignore-file line for exactly this folder."""
    return "/" + re.sub(r"([*?\[\]!#\\ ])", r"\\\1", path) + "/"


class Checkpoints:
    def __init__(self, root: Path, run_dir: Path, index_name: str = "shadow.index", base: Path | None = None) -> None:
        self.root = Path(root)
        store = store_dir(self.root, base)
        self.git_dir = store / "repo.git"
        self.seed = store / "last.index"     # the index of the last snapshot of any run: git need not read every file again
        self.index = Path(run_dir) / index_name
        self.exclude = Path(run_dir) / f"{index_name}.exclude"   # folders left out for this run (empty repositories)
        self.there = Path(run_dir) / f"{index_name}.there"   # what git ignored in the project when the run began
        self.private = Path(run_dir) / f"{index_name}.private"   # the files that only their owner could read then
        self.git = outside_program("git", self.root) or ""
        self.ok = bool(self.git)
        self.reason = "" if self.ok else "git is not installed (one inside the project is not used)"
        if self.ok and inside(store, self.root):   # the agent can change files in the project: it could change its snapshots
            self.ok, self.reason = False, f"the snapshot store would be inside the project ({store})"
        self.start: str | None = None
        self.last: str | None = None
        self.taken: list[str] = []        # every snapshot of the run, and of these the ones that show what changed while no step was working
        self.outside: set[str] = set()
        self.files = ""   # git's id of the project's content at the last snapshot: the same files give the same id
        self.seeded = False
        self.begun = time.time()
        self.left_out: list[str] = []
        if self.exclude.exists():   # a later Checkpoints for the same run (undo) keeps the folders left out before
            for line in self.exclude.read_text(encoding="utf-8").splitlines():
                if len(line) > 2 and line.startswith("/") and line.endswith("/"):
                    self.left_out.append(re.sub(r"\\(.)", r"\1", line[1:-1]))

    def _git(self, *args: str, data: bytes | None = None, index: Path | None = None) -> str:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update({"GIT_DIR": str(self.git_dir), "GIT_WORK_TREE": str(self.root), "GIT_INDEX_FILE": str(index or self.index),
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
                    "GIT_LITERAL_PATHSPECS": "1",   # a file named a[1].py is that file, not a pattern that also matches a1.py
                    "LC_ALL": "C", "LANGUAGE": "C",   # git's messages in English: EMPTY_REPO matches one of them
                    "GIT_AUTHOR_NAME": "agent-harness", "GIT_AUTHOR_EMAIL": "harness@localhost",
                    "GIT_COMMITTER_NAME": "agent-harness", "GIT_COMMITTER_EMAIL": "harness@localhost"})
        # The person's own ignore file is never read; this run's list of left-out folders is.
        excludes = str(self.exclude) if self.exclude.exists() else os.devnull
        try:
            # A session of its own: Ctrl-C in the terminal is for the run (it pauses), not for a git that is taking a snapshot.
            out = subprocess.run([self.git, *SAFE, "-c", f"core.excludesFile={excludes}", *args], cwd=self.root, env=env, input=data,
                                 capture_output=True, timeout=TIMEOUT, check=False, start_new_session=True)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise CheckpointError(f"git {args[0]}: {e}") from e
        if out.returncode != 0:
            full = out.stderr.decode(errors="replace").strip()
            raise CheckpointError(f"git {args[0]}: {full[:300]}", full)
        return out.stdout.decode("utf-8", errors="replace")

    def _init(self) -> None:
        if not (self.git_dir / "HEAD").exists():
            self.git_dir.parent.mkdir(parents=True, exist_ok=True)
            self._git("init", "--quiet")
        self.git_dir.parent.chmod(0o700)   # copies of the project's files, also of private ones
        info = self.git_dir / "info"
        info.mkdir(parents=True, exist_ok=True)
        for name, text in (("exclude", "\n".join(EXCLUDE) + "\n"), ("attributes", ATTRIBUTES)):
            f = info / name
            if not f.exists() or f.read_text(encoding="utf-8") != text:
                f.write_text(text, encoding="utf-8")

    def _forget(self, paths: list[str], index: Path) -> None:
        """Take paths out of the index, without looking at the files."""
        if paths:
            self._git("update-index", "--force-remove", "-z", "--stdin", data="\0".join(paths).encode(), index=index)

    def _add(self, target: Path) -> None:
        """git add -A, leaving out (and naming) empty repositories inside the project: git refuses to add those."""
        # For a repository that is already in the index, git add starts `git status` inside it, and its settings can name a program
        # (a "clean" filter) that git then runs, outside the sandbox. As a new entry it is only looked up, never entered.
        entries = self._git("ls-files", "-s", "-z", index=target).split("\0")
        self._forget([e.partition("\t")[2] for e in entries if e.startswith(REPOSITORY + " ")], target)
        for _ in range(20):
            try:
                self._git("add", "-A", "--", ".", index=target)
                return
            except CheckpointError as e:
                found = EMPTY_REPO.search(e.stderr or str(e))
                if not found or found.group(1) in self.left_out:
                    raise
                self.left_out.append(found.group(1))
                self.exclude.parent.mkdir(parents=True, exist_ok=True)
                self.exclude.write_text("".join(_pattern(p) + "\n" for p in self.left_out), encoding="utf-8")
        raise CheckpointError("git add: too many empty repositories inside the project")

    def tree(self, index: Path | None = None) -> str:
        """The project as it is now, stored, without making a snapshot of it."""
        self._init()
        target = index or self.index
        target.parent.mkdir(parents=True, exist_ok=True)
        if index is None and not self.index.exists() and self.seed.exists():
            copy_index(self.seed, self.index)
            self.seeded = True
            try:
                self._forget_ignored(target)   # a file ignored since the last run is not snapshotted any more
                self._add(target)
            except CheckpointError:
                self.index.unlink(missing_ok=True)   # a damaged shared index: start this run without it
                self.seeded = False
                self._add(target)
        else:
            self._add(target)
        return self._git("write-tree", index=target).strip()

    def snapshot(self, label: str, own: bool = True) -> str | None:
        """Store the project as it is now. None (and snapshots stop for this run) if that is not possible. own=False: no step of
        the run was working since the last snapshot; if nothing changed, that one is given back."""
        if not self.ok:
            return None
        for wait in (0.1, 0.3, 0.9, 0):
            try:
                return self._snapshot(label, own)
            except (CheckpointError, OSError) as e:
                self.reason = str(e)
                if isinstance(e.__cause__, subprocess.TimeoutExpired):
                    break
                time.sleep(wait)   # another program can be the reason: a file vanished while git read it, or a second run sets up the same store
        self.ok = False
        return None

    def _snapshot(self, label: str, own: bool) -> str | None:
        Path(f"{self.index}.lock").unlink(missing_ok=True)   # left by a git that was killed; nobody else uses the index of this run
        tree = self.tree()
        if not own and tree == self.files:
            return self.last
        if self.start is None:   # if the run changes .gitignore, these files will look new, but they were there
            there = self._git("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z")
            self.there.write_text(there + "".join(f"{r}/\0" for r in self.repositories(tree)), encoding="utf-8")
            files = [p for p in self._git("ls-files", "-z").split("\0") if p]
            self.private.write_text("\0".join(p for p in files if stat.S_ISREG(m := (self.root / p).lstat().st_mode) and not m & 0o077), encoding="utf-8")
        commit = self._git("commit-tree", tree, "-m", label, *(["-p", self.last] if self.last else [])).strip()
        # Written whole, then moved into place: a run cut in the middle never leaves a broken shared index.
        fd, part = tempfile.mkstemp(prefix=".last.", suffix=".index", dir=self.seed.parent)
        os.close(fd)
        copy_index(self.index, Path(part))
        os.replace(part, self.seed)
        if self.start is None:
            self.start = commit
        self.last, self.files = commit, tree
        self.taken.append(commit)
        if not own:
            self.outside.add(commit)
        return commit

    def _forget_ignored(self, index: Path) -> None:
        self._forget([p for p in self._git("ls-files", "-i", "-c", "--exclude-standard", "-z", index=index).split("\0") if p], index)

    def changed_paths(self, a: str, b: str, index: Path | None = None) -> list[str]:
        """Only which paths differ (cheaper than changes(): no line counts)."""
        parts = self._git("diff", "--no-renames", "--raw", "-z", a, b, index=index).split("\0")
        return [path for meta, path in zip(parts[0::2], parts[1::2], strict=False) if meta]

    def changes(self, a: str, b: str) -> list[dict[str, Any]]:
        """What differs between two snapshots (or trees): path, status (added, modified, deleted, or repository for
        another repository inside the project, whose files are not tracked), lines added and removed."""
        # -z: names exactly as they are (no quoting of ", \\ or control characters, no splitting at odd line breaks).
        status: dict[str, str] = {}
        parts = self._git("diff", "--no-renames", "--raw", "-z", a, b).split("\0")
        for meta, path in zip(parts[0::2], parts[1::2], strict=False):
            if not meta:
                continue
            fields = meta.lstrip(":").split()
            if REPOSITORY in fields[:2]:
                status[path] = "repository"
            else:
                status[path] = {"A": "added", "D": "deleted"}.get(fields[-1][:1], "modified")
        out = []
        for record in self._git("diff", "--no-renames", "--numstat", "-z", a, b).split("\0"):
            if not record:
                continue
            added, removed, path = record.split("\t", 2)
            out.append({"path": path, "status": status.get(path, "modified"),
                        "added": None if added == "-" else int(added), "removed": None if removed == "-" else int(removed)})
        return sorted(out, key=lambda c: c["path"])

    def run_changes(self, taken: list[str], outside: set[str]) -> tuple[list[dict[str, Any]], list[str], list[str]]:
        """(what the run changed, which of these files someone else changed too, the files that only someone else changed)."""
        before = dict(zip(taken[1:], taken, strict=False))
        runs: set[str] = set()
        others: set[str] = set()
        now = runs
        data = "".join(f"{b} {a}\n" for b, a in before.items()).encode()
        for part in self._git("diff-tree", "--stdin", "-r", "--no-renames", "--name-only", "-z", data=data).split("\0"):
            if part in before:
                now = others if part in outside else runs
            elif part:
                now.add(part)
        changes = self.changes(taken[0], taken[-1])
        there = sorted(self.there.read_text(encoding="utf-8").split("\0")) if self.there.exists() else []
        # git names a wholly ignored folder once ("build/"), and a folder with some ignored files together with these files.
        folders = tuple(p for p, after in zip(there, [*there[1:], ""], strict=False) if p.endswith("/") and not after.startswith(p))
        runs -= {c["path"] for c in changes if c["status"] == "added" and (c["path"] in there or c["path"].startswith(folders))}
        paths = [c["path"] for c in changes]
        return [c for c in changes if c["path"] in runs], [p for p in paths if p in runs & others], [p for p in paths if p not in runs]

    def ignored_changes(self) -> list[str]:
        """Files changed since this run (or its resume) began that no snapshot covers, because git ignores them: .env, a package
        in node_modules/. A deleted one is not seen."""
        try:
            names = self._git("ls-files", "-z", "--others", "--ignored", "--exclude-standard").split("\0")
        except CheckpointError:
            return []
        out = []
        for name in names:
            try:   # ctime: unlike the file's own date, a program cannot set it
                if name and not CACHE.search(name) and (self.root / name).lstat().st_ctime >= self.begun:
                    out.append(name)
            except OSError:
                continue
        return sorted(out)

    def repositories(self, tree: str) -> list[str]:
        """Folders in this snapshot that are other git repositories, and empty ones left out: their files are not
        in the snapshots."""
        out = []
        for record in self._git("ls-tree", "-r", "-z", tree).split("\0"):
            meta, _, path = record.partition("\t")
            if meta.startswith(REPOSITORY + " "):
                out.append(path)
        return sorted({*out, *self.left_out})


def describe(changes: list[dict[str, Any]]) -> str:
    """For example: a.py (+1 -1), made.txt (new, +1), README.md (deleted). The minus sign shown is a real one."""
    parts = []
    for c in changes:
        lines = "binary" if c["added"] is None else f"+{c['added']} −{c['removed']}"
        if c["status"] == "added":
            lines = "new" if c["added"] is None else f"new, +{c['added']}"
        elif c["status"] == "deleted":
            lines = "deleted"
        elif c["status"] == "repository":
            lines = "a separate repository: its files are not tracked"
        parts.append(f"{c['path']} ({lines})")
    return ", ".join(parts) or "nothing"


def _overlaps(a: str, b: str) -> bool:
    """The same file, or one is inside the other (a file that became a folder, or the reverse)."""
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _linked(root: Path, rel: str, ignore: set[str] = frozenset()) -> bool:  # type: ignore[assignment]
    """True if a folder on the way from the project root to this file is a link (it may lead out of the project),
    not counting links in `ignore` (the run's own new links, removed first)."""
    p, parts = root, Path(rel).parts[:-1]
    for i, part in enumerate(parts):
        p = p / part
        if p.is_symlink() and "/".join(parts[: i + 1]) not in ignore:
            return True
    return False


def _not_the_runs(root: Path, rel: str, added: set[str]) -> list[str]:
    """What is inside the folder at rel that the run did not make: files, links, and folders without any of the
    run's new files. Links are not followed."""
    out = []
    for here, dirs, files in os.walk(root / rel, followlinks=False):
        base = Path(here).relative_to(root).as_posix()
        for name in files:
            path = f"{base}/{name}"
            if path not in added:
                out.append(path)
        for name in dirs:
            path = f"{base}/{name}"
            if (root / path).is_symlink() or not any(a.startswith(path + "/") for a in added):
                out.append(path)
    return sorted(out)


def undo(run_dir: Path, force: bool = False) -> str:
    """Put every file the run changed back as it was before the run. Refuses files changed after the run, unless forced."""
    from .transcript import alone

    run_dir = Path(run_dir).resolve()
    with alone(run_dir / "transcript.jsonl"):
        return _undo(run_dir, force)


def _undo(run_dir: Path, force: bool) -> str:
    from .transcript import Transcript, load

    loaded = load(run_dir / "transcript.jsonl")
    if loaded.undone:
        raise ValueError("this run was already undone")
    if not loaded.checkpoints:
        raise ValueError(f"this run has no snapshots ({loaded.checkpoints_stopped or 'it was not a code run'}), so it cannot be undone")
    if loaded.end is None and loaded.working and not force:
        raise ValueError("this run was cut off before its end, so what its last step changed is not known. Nothing was undone. Continue it with harness "
                         "resume, or use --force to put back what the snapshots show.")
    if loaded.checkpoints_stopped and not force:
        raise ValueError(f"snapshots stopped during this run ({loaded.checkpoints_stopped[:200]}), so changes made after that are "
                         "not known. Nothing was undone. Use --force to put back only what the snapshots show.")
    root = run_dir.parents[2]
    cp = Checkpoints(root, run_dir)
    if not cp.ok:   # git is missing, or the snapshot store would be inside the project (where the project controls it)
        raise ValueError(f"undo is not possible: {cp.reason}. Nothing was undone.")
    # A fresh index of its own each time (no lock left by an interrupted undo can block the next one), starting from
    # the run's index: only files changed since are read again, and a file the run tracked stays tracked.
    fd, name = tempfile.mkstemp(prefix="undo-", suffix=".index", dir=run_dir)
    os.close(fd)
    index = Path(name)
    try:
        if cp.index.exists():
            copy_index(cp.index, index)
        else:
            index.unlink()
        start, last = loaded.checkpoints[0], loaded.checkpoints[-1]
        touched, both, foreign = cp.run_changes(loaded.checkpoints, loaded.outside)
        if both and not force:
            raise ValueError(f"someone else changed these files too while the run was not working on them: {', '.join(both)}. Nothing was undone. "
                             "Use --force to put them back as they were before the run (the other changes to them are lost).")
        now = cp.tree(index)   # a file that is as before the run again (put back by hand, or by an undo that was cut) is no clash
        later = {*cp.changed_paths(last, now, index=index)} & {*cp.changed_paths(start, now, index=index)}
        clash = sorted({c["path"] for c in touched for path in later if _overlaps(c["path"], path)})
        if clash and not force:
            raise ValueError(f"these files were changed after the run: {', '.join(clash)}. Nothing was undone. "
                             "Use --force to put them back anyway (your later changes to them are lost).")
        added = {c["path"] for c in touched if c["status"] == "added"}
        run_links = {p for p in added if (root / p).is_symlink() and not _linked(root, p)}   # the run's own new links
        skipped = [c["path"] for c in touched if _linked(root, c["path"], run_links)]
        left = [c["path"] for c in touched if c["status"] == "repository"]
        done = [c for c in touched if c["path"] not in skipped and c["path"] not in left]
        # A file the run replaced by a folder comes back only if that folder holds nothing but the run's new files:
        # git would delete anything else in it, also files that git ignores, links and empty folders.
        others = [o for c in done if c["status"] != "added" and (root / c["path"]).is_dir() and not (root / c["path"]).is_symlink()
                  for o in _not_the_runs(root, c["path"], added)]
        if others and not force:
            raise ValueError(f"putting back {', '.join(sorted({o.split('/')[0] for o in others}))} would delete what is not "
                             f"the run's: {', '.join(others[:10])}. Nothing was undone. Move them, or use --force.")
        # New files and links first, deepest first, so that a file the run replaced by a folder or a link can come back.
        for c in sorted((c for c in done if c["status"] == "added"), key=lambda c: c["path"].count("/"), reverse=True):
            target = root / c["path"]
            if target.is_file() or target.is_symlink():
                target.unlink()
        back = [c["path"] for c in done if c["status"] != "added"]
        private = set(cp.private.read_text(encoding="utf-8").split("\0")).intersection(back) if cp.private.exists() else ()
        if back:   # one git call for all of them
            cp._git("checkout", start, "--pathspec-from-file=-", "--pathspec-file-nul", data="\0".join(back).encode(), index=index)
        for p in private:   # git knows only the executable bit: a file that only its owner may read stays so
            if (root / p).is_file() and not (root / p).is_symlink():   # never the file a link points to
                (root / p).chmod((root / p).stat().st_mode & 0o700)
    finally:
        index.unlink(missing_ok=True)
    Transcript(run_dir / "transcript.jsonl").event("undone", files=[c["path"] for c in done], skipped=skipped + left + foreign, forced=force)
    note = f" Left alone, because a folder on the way is now a link: {', '.join(skipped)}." if skipped else ""
    note += f" Left alone, because they are separate repositories: {', '.join(left)}." if left else ""
    note += f" Left alone, because they were there before the run (git ignored them, so no snapshot has them), or someone else changed them: {', '.join(foreign)}." if foreign else ""
    return f"{len(done)} files put back as they were before the run: {describe(done)}.{note}"
