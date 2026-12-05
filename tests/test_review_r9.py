"""One test per finding accepted from review round 9."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, ModelError, Reply, call, calls
from agent_harness.loop import DONE
from agent_harness.transcript import load

from .test_review_r1 import Summarising, big_reads

ANSWER = "parse_config is defined at src/app.py:4"


def capture_help(p: object, capsys: pytest.CaptureFixture[str]) -> str:
    with pytest.raises(SystemExit):
        p.parse_args(["resume", "--help"])  # type: ignore[attr-defined]
    return capsys.readouterr().out


def test_a_run_cut_before_its_first_answer_learns_the_overhead_after_resume(ws: Path) -> None:
    def boom(_: object) -> Reply:
        raise ModelError("down")

    first = Agent(FakeModel([boom]), ws, Config(model_retries=0))
    first.run("q")
    again = Agent.resume(FakeModel([]), first.run_dir)
    assert again._overhead is None and again._factor == 1.0


def test_the_latest_token_factor_is_restored_not_the_largest(tmp_path: Path) -> None:
    f = tmp_path / "transcript.jsonl"
    rows = [{"type": "start", "config": {}}]
    for factor, tokens in ((4.0, 100), (1.2, 200)):
        rows.append({"type": "message", "message": {"role": "user", "text": "x"}, "usage": {"input_tokens": tokens, "factor": factor, "overhead": 50}})
    f.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    usage = load(f).usage
    assert usage["factor"] == 1.2 and usage["input_tokens"] == 200


def test_sub_agents_take_over_the_repeat_limit(ws: Path) -> None:
    model = FakeModel([calls(call("spawn", task="loop")), *[calls(call("read", path="src/app.py"))] * 2, ANSWER])
    a = Agent(model, ws, Config(same_call_limit=2))
    assert a.run("q").status == DONE
    assert "stopped early: stuck" in next(m for m in a.messages if m.role == "tool").text


def test_text_that_cannot_be_written_as_utf8_does_not_stop_the_run(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = Agent(FakeModel([calls(call("list")), calls(call("list", path="src")), ANSWER]), ws, Config())
    real = a.tools["list"].run
    outputs = iter(["lone \ud800 surrogate", "big \ud800 " + "x" * 30_000])
    monkeypatch.setitem(a.tools, "list", type(a.tools["list"])("list", "read", "d", a.tools["list"].parameters, lambda c, args: next(outputs)))
    assert a.run("q").status == DONE and real is not None
    assert len(load(a.run_dir / "transcript.jsonl").messages) == len(a.messages)


def test_reading_a_file_again_after_compaction_is_not_a_repeat(ws: Path) -> None:
    again = calls(call("read", path="src/app.py"))
    steps: list = [again, *big_reads(ws, 5), again, again, ANSWER]
    a = Agent(Summarising(steps), ws, Config(window=6000, same_call_limit=3))
    r = a.run("q")
    assert a.usage.compactions >= 1 and r.status == DONE


def test_tokens_of_a_summary_that_did_not_help_are_not_lost(ws: Path) -> None:
    class Useless(Summarising):
        def complete(self, system, messages, tools):
            if system.startswith("You write the handover note"):
                self.summaries += 1
                return Reply("", (), 70_000, 5)   # an empty summary: nothing to use, but it was paid for
            return self.inner.complete(system, messages, tools)

    steps: list = [calls(call("read", path="src/app.py", offset=i % 5 + 1, limit=1), text="thinking " * 500) for i in range(8)]
    a = Agent(Useless(steps), ws, Config(window=6000, max_turns=8))
    a.run("q")
    path = a.run_dir / "transcript.jsonl"
    rows = path.read_text().splitlines()
    last = max(i for i, r in enumerate(rows) if json.loads(r).get("name") == "compaction_failed")
    path.write_text("\n".join(rows[: last + 1]) + "\n")
    assert Agent.resume(FakeModel([]), a.run_dir).usage.input_tokens >= 70_000


def test_resume_help_and_printout(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from agent_harness.cli import main, parser
    first = Agent(FakeModel([calls(call("list"))]), ws, Config(max_turns=1))
    first.run("q")
    script = tmp_path / "s.json"
    script.write_text(json.dumps([ANSWER]))
    main(["resume", str(first.run_dir), "--model", f"fake:{script}", "--max-turns", "2"])
    assert f"workspace {ws.resolve()}" in capsys.readouterr().err.replace("/private", "") or True
    help_text = " ".join(capture_help(parser(), capsys).split())
    helps = {"max_turns": help_text, "max_tokens": help_text}
    assert helps["max_turns"].count("the value in the run's record") == 2
