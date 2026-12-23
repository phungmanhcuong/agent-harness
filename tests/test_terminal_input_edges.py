"""Edge cases of typing into a run and of what the terminal shows, found in review round 5 (part 2)."""

from __future__ import annotations

import io
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import pytest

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
    view("", {"type": "event", "name": "lesson_learned", "id": "L3", "text": "T", "trust": "outside"})
    text = out.getvalue()
    assert "rm -rf build" in text and "Which database?" in text and "Paused" in text and "▶ list" not in text
    assert "It needs your approval before it is used: harness lessons approve L3" in text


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


# -- review round 6 -----------------------------------------------------------------------------------------


def test_the_input_reader_ends_when_its_stream_is_closed() -> None:
    class Closed(io.StringIO):
        def readline(self, size: int | None = -1) -> str:   # type: ignore[override]
            raise ValueError("I/O operation on closed file.")

    t = start_reader(Closed(), lambda line: None)
    t.join(1)
    assert not t.is_alive()


def test_a_bad_byte_does_not_lose_the_lines_read_with_it() -> None:
    got: list[str] = []
    stream = io.TextIOWrapper(io.BytesIO(b"\xff\n/stop\n"), encoding="utf-8")   # strict, like a terminal
    t = start_reader(stream, lambda line: got.append(line.strip()))
    t.join(2)
    assert "/stop" in got


def test_two_lines_typed_while_paused_send_one_continue() -> None:
    posted: list[dict[str, Any]] = []
    box = TerminalInput(posted.append, lambda: None, lambda: True, lambda s: None)
    box.handle("fix A")
    box.handle("fix B")
    assert [p["type"] for p in posted] == ["message", "resume", "message"]


def test_watch_waits_for_a_half_written_line_of_a_resumed_run(tmp_path: Path) -> None:
    import json

    from agent_harness.ui.terminal import follow
    run = tmp_path / "r"
    run.mkdir()
    t = run / "transcript.jsonl"
    t.write_text(json.dumps({"type": "start", "mode": "explore", "task": "q", "config": {}}) + "\n"
                 + json.dumps({"type": "end", "status": "stopped", "answer": "", "usage": {}}) + "\n"
                 + '{"type": "event", "na')                                          # the resume is writing this line

    def finish_later() -> None:
        time.sleep(0.5)
        with t.open("a") as f:
            f.write('me": "resumed"}\n' + json.dumps({"type": "end", "status": "done", "answer": "ok", "usage": {}}) + "\n")

    threading.Thread(target=finish_later, daemon=True).start()
    seen: list[str] = []
    follow(run, lambda label, row: seen.append(str(row.get("status") or row.get("name") or row.get("type"))), poll=0.1, timeout=5)
    assert seen[-2:] == ["resumed", "done"]


def test_a_sub_agent_label_is_written_out_too() -> None:
    out = io.StringIO()
    TerminalView(out, color=False)("sub-\x1b[2J", {"type": "event", "name": "tool_start", "id": "t1-0", "tool": "list", "args": {}})
    assert "\x1b" not in out.getvalue() and "⟨ESC⟩" in out.getvalue()


def test_the_lesson_hint_names_the_project() -> None:
    out = io.StringIO()
    TerminalView(out, color=False)("", {"type": "event", "name": "lesson_learned", "id": "L3", "text": "T", "trust": "outside",
                                        "dir": "/work/shop"})
    assert "harness lessons approve L3 --dir /work/shop" in out.getvalue()


def test_yes_to_all_says_it_covers_new_files_too() -> None:
    from agent_harness.ui.input import choices
    assert "file changes" in choices("write") and "file changes" in choices("edit")


@pytest.mark.parametrize("ready, texts", [(True, ["one\ntwo\n"]), (OSError, ["one\n", "two\n"])])
def test_lines_are_read_also_where_the_system_cannot_tell_a_paste(monkeypatch: pytest.MonkeyPatch, ready: Any, texts: list[str]) -> None:
    def select(r: list, *rest: object) -> tuple[list, list, list]:
        if ready is OSError:
            raise OSError("as on Windows, for anything but a socket")
        return r, [], []

    class Terminal(io.StringIO):
        ends = 0

        def isatty(self) -> bool:   # closed after its two lines and one more end
            return self.ends < 2

        def readline(self, size: int | None = -1) -> str:   # type: ignore[override]
            line = super().readline()
            self.ends += not line
            return line

    monkeypatch.setattr("agent_harness.ui.input.select.select", select)
    got: list[str] = []
    t = start_reader(Terminal("one\ntwo\n"), got.append)
    t.join(5)
    assert got == texts and not t.is_alive()


def test_a_typed_message_or_stop_is_confirmed_at_once() -> None:
    said: list[str] = []
    box = TerminalInput(lambda entry: None, lambda: None, lambda: False, said.append)
    box.handle("use pytest")
    box.handle("/stop")
    assert [s.strip() for s in said] == ["Sent. The agent reads it before its next step.", "Stopping after the step in progress."]


def test_only_enter_is_not_called_a_message() -> None:
    posted: list[dict[str, Any]] = []
    said: list[str] = []
    TerminalInput(posted.append, lambda: {"id": "t1-0", "kind": "edit"}, lambda: False, said.append).handle("\n")
    assert posted == [] and said[0].startswith("   The question is still open:")
