"""Edge cases of typing into a run and of what the terminal shows, found in review round 5 (part 2)."""

from __future__ import annotations

import io
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from agent_harness.inbox import Inbox
from agent_harness.ui.input import TerminalInput, start_reader, visible
from agent_harness.ui.terminal import TerminalView


def _post_big(job: tuple[str, int]) -> None:
    path, n = job
    box = Inbox(Path(path))
    for i in range(5):
        box.post({"type": "message", "text": f"{n}-{i} " + "x" * 20_000})
        box.post({"type": "stop"})


def test_big_entries_from_several_writers_never_mix(tmp_path: Path) -> None:
    path = tmp_path / "inbox.jsonl"
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(_post_big, [(str(path), n) for n in range(4)]))
    entries = Inbox(path).read_new()
    assert len(entries) == 40 and sum(e["type"] == "message" for e in entries) == 20


def test_invisible_marks_odd_spaces_and_blank_fillers_are_written_out() -> None:
    for ch in ("͏", "️", " ", " ", "ㅤ", "⠀"):
        assert f"⟨U+{ord(ch):04X}⟩" in visible(f"a{ch}b"), hex(ord(ch))
    assert visible("café") == "café" and visible("café") == "café"   # accents stay: real languages need them


def test_a_line_typed_right_after_an_answer_is_a_message() -> None:
    posted: list[dict[str, Any]] = []
    question = {"id": "q1", "kind": "question", "shown_at": 0.0}
    box = TerminalInput(posted.append, lambda: question, lambda: False, lambda s: None)
    box.handle("Postgres")
    box.handle("also add tests")                     # the loop has not read the answer yet: q1 still looks open
    assert posted == [{"type": "answer", "id": "q1", "answer": "Postgres"}, {"type": "message", "text": "also add tests"}]


def test_a_message_typed_as_a_question_appears_is_kept() -> None:
    posted: list[dict[str, Any]] = []
    just_now = {"id": "t2-0", "kind": "edit", "shown_at": time.time()}
    TerminalInput(posted.append, lambda: just_now, lambda: False, lambda s: None).handle("a quick note: keep auth.py untouched")
    assert posted == [{"type": "message", "text": "a quick note: keep auth.py untouched"}]


def test_quiet_still_shows_what_needs_the_person() -> None:
    out = io.StringIO()
    view = TerminalView(out, color=False, level="quiet")
    view("", {"type": "event", "name": "tool_start", "id": "t1-0", "tool": "list", "args": {}})
    view("", {"type": "event", "name": "approval_needed", "id": "t1-0", "kind": "command", "tool": "shell", "shown": "rm -rf build"})
    view("", {"type": "event", "name": "question", "id": "q1", "question": "Which database?"})
    view("", {"type": "event", "name": "paused"})
    text = out.getvalue()
    assert "rm -rf build" in text and "Which database?" in text and "Paused" in text and "▶ list" not in text


def test_the_input_reader_survives_an_error() -> None:
    got: list[str] = []

    def handle(line: str) -> None:
        if line.startswith("bad"):
            raise ValueError("broken line")
        got.append(line.strip())

    t = start_reader(io.StringIO("bad\n/stop\n"), handle)
    t.join(2)
    assert got == ["/stop"]


def test_a_note_never_lands_inside_an_approval_diff() -> None:
    class Slow(io.StringIO):
        def write(self, s: str) -> int:
            time.sleep(0.002)
            return super().write(s)

    out = Slow()
    view = TerminalView(out, color=False)
    shown = "\n".join(f"-old line {i}\n+new line {i}" for i in range(20))
    def write_notes() -> None:
        for i in range(30):
            view.note(f"NOTE {i}")

    notes = threading.Thread(target=write_notes)
    notes.start()
    view("", {"type": "event", "name": "approval_needed", "id": "t1-0", "kind": "edit", "tool": "edit", "shown": shown})
    notes.join()
    lines = out.getvalue().splitlines()
    first = next(i for i, x in enumerate(lines) if "old line 0" in x)
    last = next(i for i, x in enumerate(lines) if "new line 19" in x)
    assert not any("NOTE" in x for x in lines[first:last])
