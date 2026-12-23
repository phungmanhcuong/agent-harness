"""`stuck` ends a run that goes in circles, and only such a run."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, Reply, call, calls

FAIL = "echo '1 failed'; exit 1"


def edit(i: int) -> Reply:
    return calls(call("write", path=f"src/new{i}.py", content=f"x = {i}\n"))


def run(ws: Path, steps: list[Reply | str], repeat_last: bool = False) -> tuple[str, int]:
    m = FakeModel(steps, repeat_last)
    r = Agent(m, ws, Config(mode="code", unsafe_shell=True, lessons="off", max_turns=40)).run("q")
    return r.status, len(m.calls)


@pytest.mark.parametrize("step", [lambda i: [edit(i), calls(call("shell", command="echo All checks passed!"))],
                                  lambda i: [calls(call("write", path=f"src/new{i}.py", content="x\n"), call("shell", command="echo ok"))],
                                  lambda i: [calls(call("shell", command=f"echo {i} > n.txt")), calls(call("shell", command="echo ok"))]],
                         ids=["edit, then check", "both in one reply", "changed by a command"])
def test_the_same_good_result_after_each_new_change_is_not_a_loop(ws: Path, step: object) -> None:
    steps = [s for i in range(7) for s in step(i)]   # type: ignore[operator]
    assert run(ws, [*steps, "Done."])[0] == "done"


def test_a_change_made_and_taken_back_again_and_again_is_a_loop(ws: Path) -> None:
    there, back = call("edit", path="src/app.py", old="basename", new="dirname"), call("edit", path="src/app.py", old="dirname", new="basename")
    test = calls(call("shell", command=FAIL))
    status, used = run(ws, [calls(call("read", path="src/app.py")), *[calls(there), test, calls(back), test] * 9])
    assert status == "stuck" and used <= 13


def test_a_command_that_writes_a_log_each_time_is_still_a_loop(ws: Path) -> None:
    status, used = run(ws, [calls(call("shell", command="date +%s%N >> run.log; " + FAIL))], repeat_last=True)
    assert status == "stuck" and used <= 6


def test_reading_between_runs_of_such_a_command_is_a_loop_too(ws: Path) -> None:
    noisy = calls(call("shell", command="date +%s%N | tee -a run.log; exit 1"))       # its output differs each time
    status, used = run(ws, [s for _ in range(20) for s in (noisy, calls(call("read", path="src/app.py")))])
    assert status == "stuck" and used <= 13
