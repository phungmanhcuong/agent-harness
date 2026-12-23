from __future__ import annotations

import json
import shutil
import threading
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, Message, ModelError, Reply, call, calls, context
from agent_harness.loop import CHECK_FAILED, DONE, MODEL_ERROR, STUCK, TOKEN_LIMIT, TURN_LIMIT
from agent_harness.transcript import load

from .conftest import agent

ANSWER = "parse_config is defined at src/app.py:4"


def test_explore_run_ends_when_the_answer_has_valid_references(ws: Path) -> None:
    a, model = agent(ws, [calls(call("search", pattern="def parse_config")), ANSWER])
    r = a.run("Where is parse_config?")
    assert (r.status, r.answer, r.usage.model_calls, r.usage.tool_calls) == (DONE, ANSWER, 2, 1)
    sent = model.calls[1][1]
    assert [m.role for m in sent] == ["user", "assistant", "tool"] and sent[2].text == "src/app.py:4: def parse_config(path):"
    assert {t["name"] for t in model.calls[0][2]} == {"read", "list", "search", "spawn", "plan"}


@pytest.mark.parametrize("bad, word", [("It is in the app module.", "no path:line reference"), ("See src/app.py:99", "has 5 lines"),
                                       ("See src/nope.py:1", "no such file"), ("See ../x.py:1", "outside the workspace")])
def test_explore_check_sends_the_model_back(ws: Path, bad: str, word: str) -> None:
    (ws.parent / "x.py").write_text("x\n")
    a, model = agent(ws, [bad, ANSWER])
    r = a.run("Where is parse_config?")
    assert r.status == DONE and r.answer == ANSWER
    assert word in model.calls[1][1][-1].text and model.calls[1][1][-1].role == "user"


def test_check_that_keeps_failing_ends_as_check_failed(ws: Path) -> None:
    a, _ = agent(ws, ["no refs"] * 4, check_rounds=3)
    r = a.run("q")
    assert r.status == CHECK_FAILED and not r.ok and "no path:line" in r.problems[0] and r.usage.model_calls == 4


@pytest.mark.parametrize("odd", ["src/secret.py:1", "src/app.py:" + "9" * 5000], ids=["a file nobody may read", "5,000 digits"])
def test_an_answer_that_breaks_the_end_check_is_sent_back(ws: Path, odd: str) -> None:
    (ws / "src" / "secret.py").write_text("x = 1\n")
    (ws / "src" / "secret.py").chmod(0o200)
    a, model = agent(ws, [f"See {odd}.", ANSWER])
    assert a.run("q").status == DONE
    assert "The end check could not run" in model.calls[1][1][-1].text


def test_a_tool_that_the_mode_does_not_have_is_refused(ws: Path) -> None:
    a, model = agent(ws, [calls(call("edit", path="src/app.py", old="os", new="sys"), call("shell", command="rm -rf src"),
                                call("write", path="x.txt", content="x")), ANSWER])
    before = (ws / "src" / "app.py").read_text()
    assert a.run("q").status == DONE
    results = [m for m in model.calls[1][1] if m.role == "tool"]
    assert len(results) == 3 and all(m.is_error and "no tool named" in m.text for m in results)
    assert (ws / "src" / "app.py").read_text() == before and not (ws / "x.txt").exists()


def test_tool_errors_go_back_to_the_model_and_the_run_goes_on(ws: Path) -> None:
    a, model = agent(ws, [calls(call("read", path="/etc/passwd"), call("read"), call("read", path="nope")), ANSWER])
    assert a.run("q").status == DONE
    texts = [m.text for m in model.calls[1][1] if m.role == "tool"]
    assert texts[0].startswith("ERROR: outside the workspace") and "missing argument 'path'" in texts[1] and "not a file" in texts[2]


def test_turn_limit(ws: Path) -> None:
    steps = [calls(call("read", path="src/app.py", offset=i + 1)) for i in range(5)]
    a, _ = agent(ws, steps, max_turns=3)
    r = a.run("q")
    assert r.status == TURN_LIMIT and r.usage.model_calls == 3 and "turn limit of 3" in r.problems[0]


def test_a_limit_right_after_a_failed_check_says_what_the_check_found(ws: Path) -> None:
    a, _ = agent(ws, ["See src/app.py:99."], max_turns=1)
    r = a.run("q")
    assert r.status == TURN_LIMIT and r.problems[1:] == ["the last answer did not pass the check: src/app.py:99: the file has 5 lines"]
    a, _ = agent(ws, ["See src/app.py:99.", calls(call("list"))], max_turns=2)
    assert a.run("q").problems == ["the turn limit of 2 was reached"]     # the model was working on it


def test_same_calls_again_and_again_end_the_run(ws: Path) -> None:
    model = FakeModel([calls(call("read", path="src/app.py"))], repeat_last=True)
    a = Agent(model, ws, Config(same_call_limit=5))
    r = a.run("q")
    assert r.status == STUCK and r.usage.model_calls == 5
    assert "returned the same result 3 times" in [m for m in a.messages if m.role == "tool"][2].text


def test_token_limit(ws: Path) -> None:
    model = FakeModel([Reply("", (call("read", path="src/app.py", offset=i + 1),), 600, 10) for i in range(4)])
    r = Agent(model, ws, Config(max_tokens=1000)).run("q")
    assert r.status == TOKEN_LIMIT and r.usage.model_calls == 2


def test_model_error_is_retried_then_ends_the_run(ws: Path) -> None:
    def boom(_: object) -> Reply:
        raise ModelError("overloaded")

    a, _ = agent(ws, [boom, ANSWER])
    assert a.run("q").status == DONE
    a, _ = agent(ws, [boom, boom, boom], model_retries=2)
    r = a.run("q")
    assert r.status == MODEL_ERROR and r.problems == ["overloaded"]


def test_steering_is_read_before_the_next_model_call(ws: Path) -> None:
    box: list[Agent] = []

    def first(_: object) -> Reply:
        box[0].steer("Also say which module it imports.")
        return Reply(ANSWER)

    a, model = agent(ws, [first, ANSWER + " and it imports os (src/app.py:1)"])
    box.append(a)
    r = a.run("q")
    # the first answer did not end the run, because a message was waiting
    assert r.status == DONE and "imports os" in r.answer
    assert model.calls[1][1][-1] == Message("user", "Also say which module it imports.")


def test_read_calls_of_one_turn_run_together(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a, _ = agent(ws, [calls(*[call("list", path=".") for _ in range(4)]), ANSWER])
    active, peak, lock = [0], [0], threading.Lock()
    real = a.tools["list"].run

    def slow(ctx: object, args: dict) -> str:
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.1)
        with lock:
            active[0] -= 1
        return real(ctx, args)  # type: ignore[arg-type]

    monkeypatch.setitem(a.tools, "list", type(a.tools["list"])("list", "read", "d", a.tools["list"].parameters, slow))
    assert a.run("q").status == DONE and peak[0] > 1
    results = [m for m in a.messages if m.role == "tool"]
    assert [m.tool_call_id for m in results] == ["t1-0", "t1-1", "t1-2", "t1-3"]  # results stay in the order asked


def test_a_turn_with_a_write_runs_in_order(ws: Path) -> None:
    a, _ = agent(ws, [calls(call("read", path="src/app.py"), call("edit", path="src/app.py", old="basename", new="dirname"),
                            call("read", path="src/app.py")), "Changed src/app.py:5"], mode="code")
    assert a.run("q").status == DONE
    results = [m for m in a.messages if m.role == "tool"]
    assert "dirname" in results[2].text and not results[1].is_error


def test_large_tool_result_goes_to_a_file(ws: Path) -> None:
    (ws / "big.txt").write_text("\n".join(f"line {i} " + "x" * 80 for i in range(1000)))
    a, model = agent(ws, [calls(call("read", path="big.txt")), calls(call("read", path=".harness/runs/RUN/outputs/t1-0-read.txt", offset=500, limit=1)), ANSWER])
    step = model._steps[1]
    assert isinstance(step, Reply)
    r_dir = a.run_dir.name
    model._steps[1] = calls(call("read", path=f".harness/runs/{r_dir}/outputs/t1-0-read.txt", offset=500, limit=1))
    assert a.run("q").status == DONE
    tools = [m for m in a.messages if m.role == "tool"]
    assert len(tools[0].text) < 5000 and "The full result is in .harness/runs/" in tools[0].text
    assert "line 499" in tools[1].text  # the saved result can be read back


class Summarising:
    """Answers summary requests itself, everything else from the script."""

    def __init__(self, steps: list) -> None:
        self.inner = FakeModel(steps)
        self.summaries: list[list[Message]] = []
        self.after: list[list[Message]] = []

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[dict]) -> Reply:
        if system.startswith("You write the handover note"):
            self.summaries.append(list(messages))
            return Reply(f"SUMMARY {len(self.summaries)}")
        if any(m.role == "summary" for m in messages):
            self.after.append(list(messages))
        return self.inner.complete(system, messages, tools)


def test_compaction_keeps_the_task_the_tail_and_user_messages(ws: Path) -> None:
    (ws / "big.txt").write_text("y" * 3000)
    # long assistant turns: leaving out old tool results is not enough here, so a summary is written
    model = Summarising([*[calls(call("read", path="big.txt", limit=i + 1), text="thinking " * 300) for i in range(8)], ANSWER])
    a = Agent(model, ws, Config(window=4000))
    a.steer("Remember: answer in one line.")
    r = a.run("The task text")
    assert r.status == DONE and r.usage.compactions >= 1 and r.usage.compactions == len(model.summaries)
    assert "The task text" in model.summaries[0][0].text
    for after in model.after:
        assert after[0] == Message("user", "The task text") and after[1].role == "summary"
        assert Message("user", "Remember: answer in one line.") in after
        assert context.size(after) <= 4000
        # no tool result without its call, no call without its result
        assert {c.id for m in after for c in m.tool_calls} == {m.tool_call_id for m in after if m.role == "tool"}
    assert sum(m.role == "summary" for m in model.after[-1]) == 1  # an older summary is folded into the new one
    loaded = load(a.run_dir / "transcript.jsonl").messages
    assert loaded == a.messages and loaded[1].role == "summary"


def test_split_never_separates_a_call_from_its_results() -> None:
    msgs = [Message("user", "t")]
    for i in range(6):
        msgs.append(Message("assistant", "", (call("read", f"c{i}a", path="p"), call("read", f"c{i}b", path="p"))))
        msgs += [Message("tool", "r" * 400, tool_call_id=f"c{i}a"), Message("tool", "r" * 400, tool_call_id=f"c{i}b")]
    for keep in (1, 50, 150, 250, 10_000):
        cut = context.split_point(msgs, keep)
        assert cut >= 1 and (cut == len(msgs) or msgs[cut].role != "tool")


def test_sub_agent_has_a_fresh_context_and_cannot_write_or_spawn(ws: Path) -> None:
    model = FakeModel([
        calls(call("spawn", task="Find where parse_config is defined. Return path:line.")),
        calls(call("search", pattern="def parse_config"), call("write", path="x.txt", content="x")),
        "Defined at src/app.py:4",
        ANSWER,
    ])
    a = Agent(model, ws, Config())
    r = a.run("SECRET-PARENT-TASK: where is parse_config?")
    assert r.status == DONE
    system, sub_msgs, sub_tools = model.calls[1]
    assert "You are a sub-agent" in system and [m.text for m in sub_msgs] == ["Find where parse_config is defined. Return path:line."]
    assert "SECRET-PARENT-TASK" not in json.dumps([m.to_dict() for m in sub_msgs]) + system
    assert {t["name"] for t in sub_tools} == {"read", "list", "search"}
    assert "no tool named 'write'" in model.calls[2][1][-1].text and not (ws / "x.txt").exists()
    # the parent sees only the child's final answer
    parent_tools = [m for m in a.messages if m.role == "tool"]
    assert [m.text for m in parent_tools] == ["Defined at src/app.py:4"]
    assert r.usage.model_calls == 4 and r.usage.tool_calls == 3
    assert (a.run_dir / "sub-1.jsonl").is_file()


def test_sub_agent_that_stops_early_says_so(ws: Path) -> None:
    model = FakeModel([calls(call("spawn", task="loop")), *[calls(call("read", path="src/app.py", offset=i + 1)) for i in range(2)], ANSWER])
    a = Agent(model, ws, Config(sub_turns=2))
    assert a.run("q").status == DONE
    assert "[sub-agent 1 stopped early: turn_limit" in next(m for m in a.messages if m.role == "tool").text


def test_transcript_has_every_step(ws: Path) -> None:
    a, _ = agent(ws, [calls(call("search", pattern="def")), ANSWER])
    a.run("q")
    rows = [json.loads(line) for line in (a.run_dir / "transcript.jsonl").read_text().splitlines()]
    assert [r.get("name", r["type"]) for r in rows] == ["start", "message", "message", "tool_start", "tool_end", "message", "message", "finished", "end"]
    assert rows[-2]["usage"]["model_calls"] == 2
    assert rows[0]["mode"] == "explore" and rows[-1]["status"] == "done" and rows[-1]["usage"]["model_calls"] == 2


def test_empty_task_and_unknown_mode(ws: Path) -> None:
    with pytest.raises(ValueError, match="empty"):
        agent(ws, [])[0].run("  ")
    with pytest.raises(ValueError, match="unknown mode"):
        Agent(FakeModel([]), ws, Config(mode="chat"))


def test_run_records_and_snapshots_are_private_and_stay_out_of_git(ws: Path, tmp_path: Path) -> None:
    import os
    import subprocess
    if not shutil.which("git"):
        pytest.skip("needs git")
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    old = os.umask(0o022)
    try:
        r = Agent(FakeModel([calls(call("write", path="new.txt", content="x")), "Done"]), ws, Config(mode="code")).run("q")
    finally:
        os.umask(old)
    store = next((tmp_path / "harness-home" / "snapshots").iterdir())
    assert [oct(p.stat().st_mode & 0o777) for p in (ws / ".harness", r.run_dir, store)] == ["0o700"] * 3
    seen = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=ws, capture_output=True, text=True, check=True).stdout
    assert "new.txt" in seen and ".harness" not in seen
    (ws / ".harness" / ".gitignore").write_text("")          # the person wants the records in git: that choice is kept
    Agent(FakeModel(["See src/app.py:4"]), ws, Config()).run("q")
    assert (ws / ".harness" / ".gitignore").read_text() == ""
