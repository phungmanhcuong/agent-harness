"""Lessons from the ShellBench paper (arXiv 2611.32946): report time and cost, and point at changed tests."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, Reply, call
from agent_harness.cli import main
from agent_harness.modes import looks_like_test

ANSWER = "parse_config is defined at src/app.py:4"


def test_time_and_cost_of_a_run_are_counted(ws: Path) -> None:
    def slow(_: object) -> Reply:
        time.sleep(0.2)
        return Reply("", (call("list"),), 100, 10, cost_usd=0.01)

    model = FakeModel([slow, Reply(ANSWER, (), 100, 10, cost_usd=0.02)])
    r = Agent(model, ws, Config()).run("q")
    assert r.usage.seconds >= 0.2 and r.usage.cost_usd == pytest.approx(0.03)


def test_cost_of_sub_agents_and_summaries_counts_for_the_run(ws: Path) -> None:
    model = FakeModel([Reply("", (call("spawn", task="x"),), 10, 1, cost_usd=0.01), Reply("child", (), 10, 1, cost_usd=0.5), Reply(ANSWER, (), 10, 1, cost_usd=0.01)])
    assert Agent(model, ws, Config()).run("q").usage.cost_usd == pytest.approx(0.52)


def test_time_and_cost_continue_after_resume(ws: Path) -> None:
    def step(reply: Reply) -> Callable[[object], Reply]:
        def run(_: object) -> Reply:
            time.sleep(0.05)   # long enough to measure, so the test does not depend on the machine's speed
            return reply
        return run

    first = Agent(FakeModel([step(Reply("", (call("list"),), 10, 1, cost_usd=0.25))]), ws, Config(max_turns=1))
    one = first.run("q").usage.seconds
    r = Agent.resume(FakeModel([step(Reply(ANSWER, (), 10, 1, cost_usd=0.25))]), first.run_dir, max_turns=3).resume_run()
    assert r.usage.cost_usd == pytest.approx(0.5)
    assert one >= 0.05 and r.usage.seconds >= one + 0.05   # the second part's time is added to the first part's


def test_time_of_a_part_cut_by_a_crash_is_kept(ws: Path) -> None:
    def slow(_: object) -> Reply:
        time.sleep(0.1)
        return Reply("", (call("list"),), 10, 1)

    first = Agent(FakeModel([slow, slow]), ws, Config(max_turns=2))
    first.run("q")
    path = first.run_dir / "transcript.jsonl"
    rows = path.read_text().splitlines()
    path.write_text("\n".join(r for r in rows if '"finished"' not in r and '"type": "end"' not in r) + "\n")   # as after a crash
    assert Agent.resume(FakeModel([]), first.run_dir).usage.seconds >= 0.1


@pytest.mark.parametrize("path, test", [
    ("tests/test_cart.py", True), ("src/app_test.go", True), ("web/cart.spec.ts", True), ("web/cart.test.js", True),
    ("test/helpers.rb", True), ("conftest.py", True), ("src/app.py", False), ("docs/testing.md", False), ("src/contest.py", False),
    ("shop/tests.py", True), ("test.py", True), ("src/CartTest.java", True), ("Tests/Cart.cs", True), ("Shop.Tests/Cart.cs", True), ("cart_spec.rb", True),
])
def test_what_looks_like_a_test_file(path: str, test: bool) -> None:
    assert looks_like_test(path) is test


def test_status_line_shows_time_cost_and_changed_tests(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (ws / "tests").mkdir()
    (ws / "tests" / "test_app.py").write_text("def test(): assert False\n")
    steps = [{"tool_calls": [{"name": "read", "args": {"path": "tests/test_app.py"}}]},
             {"tool_calls": [{"name": "edit", "args": {"path": "tests/test_app.py", "old": "assert False", "new": "assert True"}}]},
             "Fixed it, see tests/test_app.py:1"]
    script = tmp_path / "s.json"
    script.write_text(json.dumps(steps))
    assert main(["code", "q", "--dir", str(ws), "--model", f"fake:{script}"]) == 0
    err = capsys.readouterr().err
    status = next(line for line in err.splitlines() if line.startswith("[done]"))
    assert " s, " in status and "Test files changed by the agent: tests/test_app.py" in err


def test_the_end_shows_the_last_lines_of_the_check(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The exit code can hide that no test ran, or that tests failed: `pytest | tail` ends with the code of tail."""
    script = tmp_path / "s.json"
    script.write_text(json.dumps(["Done."]))
    check = "printf 'F\\nRan 1 test in 0.001s\\n\\nFAILED (failures=1)\\n' | tail -3"
    assert main(["code", "q", "--dir", str(ws), "--model", f"fake:{script}", "--unsafe-shell", "--check", check]) == 0
    assert "Ran 1 test in 0.001s\n    FAILED (failures=1)\n" in capsys.readouterr().err


@pytest.mark.parametrize("name, check", [("check.sh", "sh check.sh"), ("package.json", "true")])
def test_a_change_to_what_the_check_runs_is_named(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str, check: str) -> None:
    script = tmp_path / "s.json"
    script.write_text(json.dumps([{"tool_calls": [{"name": "write", "args": {"path": p, "content": "exit 0\n"}} for p in (name, "src/other.py")]}, "Done."]))
    assert main(["code", "q", "--dir", str(ws), "--model", f"fake:{script}", "--unsafe-shell", "--check", check]) == 0
    assert f"Files that decide what the check does were changed: {name}." in capsys.readouterr().err


def test_a_blank_check_is_no_check(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    script = tmp_path / "s.json"
    script.write_text(json.dumps(["Done."]))
    assert main(["code", "q", "--dir", str(ws), "--model", f"fake:{script}", "--unsafe-shell", "--check", " "]) == 0   # --check "$TESTS " with TESTS not set
    assert "nothing verified this run" in capsys.readouterr().err
