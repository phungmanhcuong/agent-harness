"""Path rules: which files a run may read and which it may write."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Never written by a tool: a hook or config written here would run code outside the rules.
PROTECTED_DIRS = (".git", ".harness")


class Denied(Exception):
    """The rules of the current mode do not allow this action."""


def _resolve(path: Path) -> Path:
    # realpath follows every symlink, also for a path that does not exist yet.
    return Path(os.path.realpath(path))


def _as_on_disk(path: Path) -> Path:
    """The path of an existing folder with the letter case the disk has. On a disk that ignores case,
    /Users/me/myrepo opens /Users/me/MyRepo, but the sandbox compares with the real spelling."""
    if sys.platform != "darwin":
        return path
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return path
    try:
        import fcntl
        return Path(fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024).rstrip(b"\0").decode())
    except (OSError, AttributeError, UnicodeDecodeError):
        return path
    finally:
        os.close(fd)


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def outside_program(name: str, root: Path) -> str | None:
    """The full path of the first program of this name on the PATH that is not in the project. What the harness starts itself
    (git, the sandbox) has no sandbox around it, and the agent can write in the project: also in a virtualenv or a
    node_modules/.bin there that is on the PATH."""
    def usable(file: str) -> bool:
        return (os.path.isabs(file) and os.path.isfile(file) and os.access(file, os.X_OK)
                and not any(_inside(_resolve(Path(p)), _resolve(root)) for p in (file, os.path.dirname(file))))

    first = shutil.which(name)
    if first is None or usable(first):
        return first
    return next((f for d in os.environ.get("PATH", "").split(os.pathsep) if usable(f := os.path.join(d, name))), None)


def _protected(full: Path, root: Path) -> str:
    """The protected folder `full` is in, or "". Letter case is ignored: on a disk that ignores
    case (the macOS default) .GIT and .git are the same folder."""
    if _inside(full, root) and ".harness" in (x.casefold() for x in full.relative_to(root).parts):   # a project below this one has records too
        return ".harness"
    # .git anywhere in the path, also in a write folder outside the workspace: a vendored repository
    # or a submodule has hooks and a config too.
    return ".git" if ".git" in (x.casefold() for x in full.parts) else ""


@dataclass(frozen=True)
class Workspace:
    """`root` is what a run may read; `write_roots` is where it may write (empty = read-only)."""

    root: Path
    write_roots: tuple[Path, ...] = ()
    run_dir: Path = field(default=Path())
    # None: the whole workspace is readable. A tuple: only these folders (and the run's own folder).
    read_roots: tuple[Path, ...] | None = None

    @staticmethod
    def make(
        root: Path | str, write_roots: tuple[Path | str, ...] = (), run_dir: Path | str | None = None,
        read_roots: tuple[Path | str, ...] | None = None,
    ) -> Workspace:
        r = _resolve(Path(root))
        if not r.is_dir():
            raise Denied(f"workspace is not a folder: {root}")
        r = _as_on_disk(r)

        def real(x: Path | str) -> Path:
            # Spelled as on disk; a folder that does not exist yet takes the spelling of the part that does.
            p = _resolve(Path(x))
            missing: list[str] = []
            while not p.exists() and p != p.parent:
                missing.insert(0, p.name)
                p = p.parent
            return _as_on_disk(p).joinpath(*missing)

        rd = real(run_dir) if run_dir else r / ".harness" / "runs" / "run"
        rr = None if read_roots is None else tuple(real(x) for x in read_roots)
        return Workspace(r, tuple(real(w) for w in write_roots), rd, rr)

    def _full(self, path: str) -> Path:
        if "\x00" in path:
            raise Denied("path contains a NUL byte")
        p = Path(path).expanduser()
        return _resolve(p if p.is_absolute() else self.root / p)

    def readable(self, path: str) -> Path:
        return self.may_read(self._full(path), path)

    def may_read(self, full: Path, path: str) -> Path:
        """The rules of readable() for a path that is already the real one (no link in it)."""
        if _inside(full, self.run_dir):
            return full
        if self.read_roots is not None:
            if not any(_inside(full, r) for r in self.read_roots):
                where = ", ".join(self.show(r) for r in self.read_roots) or "only the run's own folder"
                raise Denied(f"not readable in this mode: {path} (readable: {where})")
        elif not _inside(full, self.root):
            raise Denied(f"outside the workspace: {path}")
        inner = full.relative_to(self.root).parts if _inside(full, self.root) else ()
        if ".harness" in (x.casefold() for x in inner[:-1]):   # at any depth; any letter case: .HARNESS is .harness on a macOS disk
            raise Denied(f"the records of other runs are not readable: {path}")
        return full

    def writable(self, path: str) -> Path:
        full = self._full(path)
        if not any(_inside(full, w) for w in self.write_roots):
            where = ", ".join(self.show(w) for w in self.write_roots) or "nowhere (read-only mode)"
            raise Denied(f"not writable in this mode: {path} (writes are allowed in: {where})")
        name = _protected(full, self.root)
        if name == ".git" and not any(".git" in (x.casefold() for x in full.relative_to(w).parts) for w in self.write_roots if _inside(full, w)):
            name = ""   # the .git is above the write folder (the workspace itself lies inside a repository's .git: unusual, but not ours to judge)
        if name:
            raise Denied(f"{name}/ is protected and is never written by a tool: {path}")
        return full

    def show(self, full: Path) -> str:
        """A path as the model should see it: relative to the workspace when inside it."""
        try:
            rel = full.relative_to(self.root)
        except ValueError:
            return str(full)
        return str(rel) if rel.parts else "."
