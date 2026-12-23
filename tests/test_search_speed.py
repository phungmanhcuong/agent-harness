"""search and list ask the disk once for a folder's real path, not once for every file, and still follow no link."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from agent_harness.tools import Context
from agent_harness.tools.files import _list, _search


@pytest.fixture
def lookups(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    real = os.path.realpath

    def counted(p: str, **k: bool) -> str:
        seen.append(str(p))
        return real(p, **k)

    monkeypatch.setattr(os.path, "realpath", counted)
    return seen


def test_the_number_of_lookups_does_not_grow_with_the_files(ro: Context, ws: Path, lookups: list[str]) -> None:
    for i in range(700):
        (ws / "src" / f"m{i:03d}.py").write_text("x = 1\n")
    lookups.clear()
    assert _search(ro, {"pattern": "parse_config"}).count("\n") == 1 and len(lookups) <= 5
    lookups.clear()
    assert _list(ro, {"glob": "**/*.py"}).endswith("[201 more not shown; narrow the glob]") and len(lookups) <= 510


def test_links_and_other_runs_are_still_left_out(ro: Context, ws: Path) -> None:
    outside = ws.parent / "outside"
    outside.mkdir()
    (outside / "a.txt").write_text("needle\n")
    (ws / "link.txt").symlink_to(outside / "a.txt")
    (ws / "linked").symlink_to(outside)
    (ws / ".harness" / "runs" / "other").mkdir(parents=True)
    for f in (ws / ".harness" / "notes.txt", ws / ".harness" / "runs" / "other" / "transcript.jsonl"):
        f.write_text("needle\n")
    assert _search(ro, {"pattern": "needle"}) == "no matches"
    assert _search(ro, {"pattern": "needle", "path": ".harness"}) == "no matches"
