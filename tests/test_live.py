"""The live view: every step reaches the display as it happens, and a second terminal can follow a run."""

from __future__ import annotations

import io
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from agent_harness import Agent, Config, FakeModel, Reply, call, calls
from agent_harness.ui.terminal import TerminalView, follow

ANSWER = "parse_config is defined at src/app.py:4"


def kinds(rows: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [f"{label}:{r.get('name', r['type'])}" if r["type"] == "event" else f"{label}:{r['type']}" for label, r in rows]


def test_every_step_reaches_a_listener_as_it_happens(ws: Path) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    a = Agent(FakeModel([calls(call("search", pattern="def parse_config"), text="I look for it."), ANSWER]), ws, Config(),
              listeners=[lambda label, row: seen.append((label, row))])
    a.run("Where is parse_config?")
    assert kinds(seen) == [":start", ":message", ":message", ":tool_start", ":tool_end", ":message", ":message", ":finished", ":end"]
    start, end = seen[3][1], seen[4][1]
    assert start["tool"] == "search" and start["args"] == {"pattern": "def parse_config"}
    assert end["ok"] is True and end["seconds"] >= 0 and end["summary"] == "1 match"


def test_steps_of_a_sub_agent_are_labelled(ws: Path) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    a = Agent(FakeModel([calls(call("spawn", task="find it")), calls(call("list")), "found src/app.py:4", ANSWER]), ws, Config(),
              listeners=[lambda label, row: seen.append((label, row))])
    a.run("q")
    assert "sub-1:tool_start" in kinds(seen) and "sub-1:end" in kinds(seen)


def test_a_display_that_fails_does_not_stop_the_run(ws: Path) -> None:
    def broken(label: str, row: dict[str, Any]) -> None:
        raise RuntimeError("display broke")

    assert Agent(FakeModel([ANSWER]), ws, Config(), listeners=[broken]).run("q").status == "done"


def render(rows: list[tuple[str, dict[str, Any]]], **kw: Any) -> str:
    out = io.StringIO()
    view = TerminalView(out, color=False, **kw)
    for label, row in rows:
        view(label, row)
    return out.getvalue()


def run_rows(ws: Path, steps: list) -> list[tuple[str, dict[str, Any]]]:
    seen: list[tuple[str, dict[str, Any]]] = []
    Agent(FakeModel(steps), ws, Config(), listeners=[lambda label, row: seen.append((label, row))]).run("Where is parse_config?")
    return seen


def test_the_terminal_shows_thinking_tools_results_and_the_check(ws: Path) -> None:
    text = render(run_rows(ws, [calls(call("search", pattern="def parse_config"), text="I look for the definition."),
                                "It is at src/app.py:99.", ANSWER]))
    lines = text.splitlines()
    assert "💭 I look for the definition." in lines
    assert any(line.startswith("▶ search ") and "def parse_config" in line for line in lines)
    assert any(line.startswith("  ✓ 1 match (") for line in lines)
    assert any(line.startswith("✗ The harness's check failed") for line in lines) and any("src/app.py:99" in line for line in lines)
    assert "Task: Where is parse_config?" in lines[0]
    assert "\x1b[" not in text   # no colour codes when colour is off


def test_whoever_watches_sees_the_warnings_of_the_end(ws: Path) -> None:
    rows: list[tuple[str, dict[str, Any]]] = []
    steps: list = [calls(call("write", path="tests/test_new.py", content="def test(): pass\n")), "Done."]
    Agent(FakeModel(steps), ws, Config(mode="code"), listeners=[lambda label, row: rows.append((label, row))]).run("q")
    end = render(rows).split("✅ Done")[1]
    assert "Test files changed by the agent: tests/test_new.py." in end and "nothing verified this run" in end


def test_the_terminal_shows_why_the_check_failed(ws: Path) -> None:
    out = io.StringIO()
    config = Config(mode="code", check="echo noise; echo 'E  assert 4 == 5'; false", check_rounds=1, unsafe_shell=True)
    Agent(FakeModel(["Done.", "Done."]), ws, config, listeners=[TerminalView(out)]).run("q")
    assert "\n      E assert 4 == 5\n" in out.getvalue() and "command output" not in out.getvalue()


def test_quiet_shows_nothing_and_verbose_shows_whole_results(ws: Path) -> None:
    rows = run_rows(ws, [calls(call("read", path="src/app.py")), ANSWER])
    assert render(rows, level="quiet") == ""
    assert "return os.path.basename(path)" in render(rows, level="verbose")
    assert "return os.path.basename(path)" not in render(rows)


def test_colour_only_in_a_real_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    assert TerminalView(io.StringIO()).color is False            # not a terminal
    monkeypatch.setenv("NO_COLOR", "1")

    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True

    assert TerminalView(Tty()).color is False                     # NO_COLOR wins
    monkeypatch.delenv("NO_COLOR")
    assert TerminalView(Tty()).color is True


def test_a_second_terminal_can_follow_a_run_as_it_is_written(ws: Path) -> None:
    gate = threading.Event()

    def slow(_: object) -> Reply:
        gate.wait(5)
        return Reply(ANSWER)

    agent = Agent(FakeModel([calls(call("list"), text="Looking around."), slow]), ws, Config())
    worker = threading.Thread(target=agent.run, args=("q",))
    worker.start()
    out = io.StringIO()
    follower = threading.Thread(target=follow, args=(agent.run_dir, TerminalView(out, color=False)), kwargs={"poll": 0.05})
    follower.start()
    time.sleep(0.3)
    assert "💭 Looking around." in out.getvalue() and "Done" not in out.getvalue()   # seen while the run is still going
    gate.set()
    worker.join(5)
    follower.join(5)
    assert not follower.is_alive() and "✅ Done" in out.getvalue()


@pytest.mark.parametrize("tool, text, ok, expected", [
    ("read", "1\tline one\n2\tline two\n3\tline three", True, "3 lines"),
    ("read", "1\ta\n2\tb\n[lines 1-2 of 40; read more with offset=3]", True, "lines 1-2 of 40"),
    ("list", "README.md\nsrc/", True, "2 entries"),
    ("search", "a.py:1: x\nb.py:2: y\nc.py:3: z", True, "3 matches"),
    ("search", "a.py:1: x", True, "1 match"),
    ("search", "no matches", True, "no matches"),
    ("web_search", "--- search results 1 (x) ---\n1. A\n   https://a\n2. B\n   https://b\n--- end of search results 1 ---", True, "2 results"),
    ("web_fetch", "--- page content 1 (x) ---\nURL: https://e.org/\nTitle: Example Domain\n\nbody\n--- end of page content 1 ---", True, 'page "Example Domain"'),
    ("shell", "Ran 3 tests in 0.001s\n\nOK", True, "3 lines of output, last: OK"),
    ("shell", "(no output)", True, "no output"),
    ("edit", "edited a.py: 1 replacement(s)", True, "edited a.py: 1 replacement(s)"),
    ("read", "ERROR: not a file: nope.py", False, "not a file: nope.py"),
])
def test_each_tool_result_is_summed_up_in_a_few_words(tool: str, text: str, ok: bool, expected: str) -> None:
    from agent_harness.tools import brief
    assert brief(tool, text, ok) == expected


def test_the_live_lines_use_the_summaries(ws: Path) -> None:
    text = render(run_rows(ws, [calls(call("search", pattern="def"), call("read", path="src/app.py")), ANSWER]))
    assert "  ✓ 1 matches" not in text and "  ✓ 1 match " in text and "  ✓ 5 lines (" in text
