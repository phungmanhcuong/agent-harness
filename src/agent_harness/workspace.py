"""Path rules: which files a run may read and which it may write."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# Never written by a tool: a hook or config written here would run code outside the rules.
PROTECTED_DIRS = (".git", ".harness")


class Denied(Exception):
    """The rules of the current mode do not allow this action."""


def _resolve(path: Path) -> Path:
    # realpath follows every symlink, also for a path that does not exist yet.
    return Path(os.path.realpath(path))


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


@dataclass(frozen=True)
class Workspace:
    """`root` is what a run may read; `write_roots` is where it may write (empty = read-only)."""

    root: Path
    write_roots: tuple[Path, ...] = ()
    run_dir: Path = field(default=Path())

    @staticmethod
    def make(root: Path | str, write_roots: tuple[Path | str, ...] = (), run_dir: Path | str | None = None) -> Workspace:
        r = _resolve(Path(root))
        if not r.is_dir():
            raise Denied(f"workspace is not a folder: {root}")
        rd = _resolve(Path(run_dir)) if run_dir else r / ".harness" / "runs" / "run"
        return Workspace(r, tuple(_resolve(Path(w)) for w in write_roots), rd)

    def _full(self, path: str) -> Path:
        if "\x00" in path:
            raise Denied("path contains a NUL byte")
        p = Path(path).expanduser()
        return _resolve(p if p.is_absolute() else self.root / p)

    def readable(self, path: str) -> Path:
        full = self._full(path)
        if not (_inside(full, self.root) or _inside(full, self.run_dir)):
            raise Denied(f"outside the workspace: {path}")
        return full

    def writable(self, path: str) -> Path:
        full = self._full(path)
        if not any(_inside(full, w) for w in self.write_roots):
            where = ", ".join(self.show(w) for w in self.write_roots) or "nowhere (read-only mode)"
            raise Denied(f"not writable in this mode: {path} (writes are allowed in: {where})")
        if _inside(full, self.root):
            parts = full.relative_to(self.root).parts
            if parts and parts[0] in PROTECTED_DIRS:
                raise Denied(f"{parts[0]}/ is protected and is never written by a tool: {path}")
        return full

    def show(self, full: Path) -> str:
        """A path as the model should see it: relative to the workspace when inside it."""
        try:
            rel = full.relative_to(self.root)
        except ValueError:
            return str(full)
        return str(rel) if rel.parts else "."
