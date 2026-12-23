"""read and search number the lines as an editor and the end check do, and a cut line says so."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_harness.modes import count_lines
from agent_harness.tools import Context
from agent_harness.tools.files import _read, _search


@pytest.mark.parametrize("odd", ["\x0c", "\x0b", "\x1c", "\x85", "\u2028", "\u2029"], ids=["form feed", "vertical tab", "file separator", "next line", "U+2028", "U+2029"])
def test_only_a_line_feed_ends_a_line(ro: Context, ws: Path, odd: str) -> None:
    (ws / "a.py").write_text(f"import os\n{odd}\nx = '{odd}'\ny = 2\n", encoding="utf-8")
    assert "\n4\ty = 2" in _read(ro, {"path": "a.py"}) and _search(ro, {"pattern": "^y = 2$"}) == "a.py:4: y = 2"
    assert count_lines(ws / "a.py") == 4


@pytest.mark.parametrize("text, shown", [("a\r\nb\r\n", "1\ta\n2\tb"), ("a\nb", "1\ta\n2\tb"), ("a\n\n", "1\ta\n2\t"), ("\n", "1\t"), ("", "f.txt: empty file")])
def test_line_ends_as_before(ro: Context, ws: Path, text: str, shown: str) -> None:
    (ws / "f.txt").write_bytes(text.encode())
    assert _read(ro, {"path": "f.txt"}) == shown
    # An empty line at the end is a match for "empty line" only if the file has one.
    assert _search(ro, {"pattern": "^$", "path": "f.txt"}).count("f.txt:") == shown.count("\t") - sum(shown.count(f"\t{c}") for c in "ab")


def test_a_line_that_is_cut_says_so(ro: Context, ws: Path) -> None:
    (ws / "a.json").write_text("x" * 2000 + "\n" + "y" * 5000 + "\nend\n")
    first, second, third = _read(ro, {"path": "a.json"}).split("\n")
    assert first == "1\t" + "x" * 2000 and third == "3\tend"
    assert second == "2\t" + "y" * 2000 + " [... 3000 more characters of this line are not shown]"
