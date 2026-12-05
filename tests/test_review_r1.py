"""One test per finding accepted from review round 1."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from agent_harness import Agent, Config, FakeModel, Message, Reply, call, calls, context
from agent_harness.loop import CHECK_FAILED, DONE, STUCK

from . import conftest

ANSWER = "parse_config is defined at src/app.py:4"


def big_reads(ws: Path, n: int) -> list:
    """n read calls that each return about 1,500 estimated tokens, all different."""
    (ws / "big.txt").write_text("\n".join(f"{i:04d} " + "y" * 55 for i in range(200)))
    return [calls(call("read", path="big.txt", offset=i + 1, limit=95)) for i in range(n)]
QUOTE_PAGE = "<p>The default limit is 42 requests per minute. It <a href='https://e.org/more'>can be raised</a> on request.</p>"


def research(ws: Path, steps: list) -> tuple[Agent, FakeModel]:
    model = FakeModel(steps)
    return Agent(model, ws, Config(mode="research", report_dir=str(ws / "out"), options={"allow_private_urls": True})), model


def run_report(ws: Path, site: str, report: str) -> tuple[str, list[str]]:
    conftest.PAGES["/p"] = (200, "text/html", QUOTE_PAGE, {})
    a, _ = research(ws, [calls(call("web_fetch", url=site + "/p")), calls(call("write", path="out/report.md", content=report)), *["Done."] * 4])
    r = a.run("q")
    return r.status, r.problems


def test_a_quote_that_is_on_the_page_passes(ws: Path, site: str) -> None:
    status, problems = run_report(ws, site, f'The limit is 42.\n\n> "The default limit is 42 requests per minute." ({site}/p)\n')
    assert (status, problems) == (DONE, [])


def test_a_quote_ignores_case_spacing_typographic_quotes_and_link_marks(ws: Path, site: str) -> None:
    status, _ = run_report(ws, site, f"> “the default  LIMIT is 42 requests per minute. It can be raised on request.” — [source]({site}/p)\n")
    assert status == DONE


def test_a_quote_that_is_not_on_the_page_fails(ws: Path, site: str) -> None:
    status, problems = run_report(ws, site, f'> "The default limit is 4200 requests per minute." ({site}/p)\n')
    assert status == CHECK_FAILED and "is not on the page" in problems[0] and "4200" in problems[0]


def test_a_source_without_any_quote_fails(ws: Path, site: str) -> None:
    status, problems = run_report(ws, site, f"The limit is 42 ({site}/p).\n")
    assert status == CHECK_FAILED and "has no word-for-word quote" in problems[0]


def test_a_very_short_quote_does_not_count(ws: Path, site: str) -> None:
    status, problems = run_report(ws, site, f'> "limit is 42" ({site}/p)\n')
    assert status == CHECK_FAILED and "too short" in problems[0]


def test_urls_inside_code_are_not_citations(ws: Path, site: str) -> None:
    report = f'> "The default limit is 42 requests per minute." ({site}/p)\n\nRun `curl http://localhost:8000/x`.\n\n```\nGET https://api.example/v1\n```\n'
    assert run_report(ws, site, report)[0] == DONE


def test_quotes_from_a_page_fetched_by_a_sub_agent_count_and_survive_resume(ws: Path, site: str) -> None:
    conftest.PAGES["/p"] = (200, "text/html", QUOTE_PAGE, {})
    cfg = Config(mode="research", report_dir=str(ws / "out"), max_turns=1, options={"allow_private_urls": True})
    first = Agent(FakeModel([calls(call("spawn", task=f"fetch {site}/p")), calls(call("web_fetch", url=site + "/p")), "It says 42."]), ws, cfg)
    first.run("q")
    conftest.PAGES.clear()  # the page is gone: only what the run stored can satisfy the check
    model = FakeModel([calls(call("write", path="out/report.md", content=f'> "The default limit is 42 requests per minute." ({site}/p)')), "Done."])
    assert Agent.resume(model, first.run_dir, max_turns=5).resume_run().status == DONE


def test_sub_agent_numbers_continue_after_resume(ws: Path) -> None:
    first = Agent(FakeModel([calls(call("spawn", task="a")), "child one says src/app.py:1"]), ws, Config(max_turns=1))
    first.run("q")
    again = Agent.resume(FakeModel([calls(call("spawn", task="b")), "child two", ANSWER]), first.run_dir, max_turns=5)
    assert again.resume_run().status == DONE
    assert "child one" in (first.run_dir / "sub-1.jsonl").read_text() and "child two" not in (first.run_dir / "sub-1.jsonl").read_text()
    assert "child two" in (first.run_dir / "sub-2.jsonl").read_text()


def test_the_same_call_with_the_same_result_is_noticed_even_with_other_calls_between(ws: Path) -> None:
    a = call("read", path="src/app.py")
    b = call("read", path="README.md")
    model = FakeModel([calls(x) for x in (a, b, a, b, a, b, a, b, a, b)])
    agent = Agent(model, ws, Config(same_call_limit=5))
    r = agent.run("q")
    assert r.status == STUCK and r.usage.model_calls == 9
    notes = [m.text for m in agent.messages if m.role == "tool" and "[harness:" in m.text]
    assert "returned the same result 3 times" in notes[0]


def test_a_repeated_call_whose_result_changes_is_not_stuck(ws: Path) -> None:
    steps = []
    for i in range(6):
        steps += [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="import os" if i == 0 else f"# {i - 1}", new=f"# {i}"))]
    r = Agent(FakeModel([*steps, "Changed src/app.py:1"]), ws, Config(mode="code")).run("q")
    assert r.status == DONE


class Summarising:
    def __init__(self, steps: list) -> None:
        self.inner = FakeModel(steps)
        self.summaries = 0

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[dict]) -> Reply:
        if system.startswith("You write the handover note"):
            self.summaries += 1
            return Reply("SUMMARY")
        return self.inner.complete(system, messages, tools)


class Counting:
    """A model that reports real token counts: 3 tokens per estimated token, as dense code or JSON would."""

    def __init__(self, steps: list) -> None:
        self.inner = FakeModel(steps)
        self.summaries = 0
        self.sizes: list[int] = []

    def complete(self, system: str, messages: Sequence[Message], tools: Sequence[dict]) -> Reply:
        if system.startswith("You write the handover note"):
            self.summaries += 1
            return Reply("SUMMARY", (), 100, 10)
        self.sizes.append(context.size(messages))
        r = self.inner.complete(system, messages, tools)
        return Reply(r.text, r.tool_calls, 3 * context.size(messages), 10)


def test_compaction_uses_the_model_s_real_token_counts(ws: Path) -> None:
    model = Counting([*big_reads(ws, 6), ANSWER])
    a = Agent(model, ws, Config(window=9000))
    assert a.run("q").status == DONE
    # by the 4-characters estimate the conversation never passes 80% of 9,000; by the real counts it does
    assert max(model.sizes) < 7200 and a.usage.compactions >= 1


def test_old_tool_results_are_dropped_before_a_summary_is_paid_for(ws: Path) -> None:
    model = Summarising([*big_reads(ws, 6), ANSWER])
    a = Agent(model, ws, Config(window=6000))
    assert a.run("q").status == DONE
    assert a.usage.compactions >= 1 and model.summaries == 0
    left_out = [m for m in a.messages if m.role == "tool" and m.text.startswith("[result left out")]
    assert left_out and {c.id for m in a.messages for c in m.tool_calls} == {m.tool_call_id for m in a.messages if m.role == "tool"}


def test_check_findings_are_not_kept_word_for_word_and_pinned_messages_have_a_limit() -> None:
    task = Message("user", "TASK")
    old_check = Message("user", context.CHECK_PREFIX + "\n- finding from long ago")
    steers = [Message("user", f"steer {i} " + "s" * 400) for i in range(10)]
    body = [Message("assistant", "a" * 2000) for _ in range(6)]
    model = FakeModel(["SUMMARY"])
    out = context.compact([task, old_check, *steers, *body], model, window=2000)
    assert out is not None and out[0] == task and out[1] == Message("summary", "SUMMARY")
    assert old_check not in out and "finding from long ago" in model.calls[0][1][0].text
    kept = [m for m in out if m in steers]
    assert kept and kept == steers[-len(kept):] and context.size(kept) <= 2000 * context.PIN_SHARE
    assert all(f"steer {i} " in model.calls[0][1][0].text for i in range(10 - len(kept)))


def test_compaction_does_not_run_again_until_the_conversation_has_grown(ws: Path) -> None:
    # The task alone is larger than the window, so no compaction can get under the limit.
    steps: list = [*[calls(call("read", path="src/app.py", offset=i + 1), text="note " * 60) for i in range(5)], ANSWER]
    model = Summarising(steps)
    a = Agent(model, ws, Config(window=1000))
    assert a.run("T" * 8000).status == DONE
    assert model.summaries <= 2 and a.usage.compactions <= 2


def test_files_must_be_read_again_after_compaction(ws: Path) -> None:
    steps: list = [calls(call("read", path="src/app.py")), *big_reads(ws, 5),
             calls(call("edit", path="src/app.py", old="basename", new="dirname")), "Tried src/app.py:5"]
    a = Agent(FakeModel(steps), ws, Config(mode="code", window=6000))
    a.run("q")
    assert a.usage.compactions >= 1
    assert [m for m in a.messages if m.role == "tool"][-1].text.startswith("ERROR: read src/app.py before changing it")


def test_result_lists_the_files_changed_by_tools(ws: Path) -> None:
    steps: list = [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="basename", new="dirname")),
             calls(call("write", path="tests/test_new.py", content="def test(): pass\n")), "Changed src/app.py:5"]
    r = Agent(FakeModel(steps), ws, Config(mode="code")).run("q")
    assert r.changed == ["src/app.py", "tests/test_new.py"]
