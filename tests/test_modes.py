from __future__ import annotations

import json
import os
import time
import unicodedata
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, call, calls
from agent_harness.cli import main, report
from agent_harness.loop import CHECK_FAILED, DONE
from agent_harness.modes import fold, references, urls
from agent_harness.tools.shell import sandbox_kind

from . import conftest

sandboxed = pytest.mark.skipif(not sandbox_kind(), reason="no sandbox-exec or bwrap on this system")
OPTS = {"allow_private_urls": True}


def test_references_and_urls_are_found() -> None:
    assert references("See `src/app.py:4`, (tests/test_a.py:12) and a/b-c/d_e.test.ts:7. Not 10:30 or http://e.org:80/x.") == [
        ("src/app.py", 4), ("tests/test_a.py", 12), ("a/b-c/d_e.test.ts", 7)]
    assert urls("A [paper](https://e.org/a_(b)), <https://f.org/x>. And https://g.org/y?q=1.") == [
        "https://e.org/a_(b)", "https://f.org/x", "https://g.org/y?q=1"]


@pytest.mark.parametrize("ref", ["src/app.py:4\u20139999", "src/app.py:4\u20119999", "src/app.py:4,9999", "src/app.py:1, 4, 9999.", "src/app.py:1, 4-9999",
                                 "src/app.py#L9999", "src/app.py#L4-L9999"])
def test_every_line_of_a_range_or_a_list_must_exist(ws: Path, ref: str) -> None:
    a = Agent(FakeModel([f"See README.md:1 and {ref}"]), ws, Config(check_rounds=0))
    r = a.run("Where?")
    assert r.status == CHECK_FAILED and "9999: the file has 5 lines" in r.problems[0]


@pytest.mark.parametrize("text", ["src/app.py:4\u20135", "src/app.py:1, 4 and 5.", "src/app.py:4, 5", "src/app.py#L4-L5", "In src/app.py:4, 9999 items are read.",
                                  "It is in src/app.py:4, 2026-12-05 was the date.", "src/app.py:4,\n9999 is the limit"])
def test_right_lines_and_numbers_that_are_not_lines_pass(ws: Path, text: str) -> None:
    assert Agent(FakeModel([text]), ws, Config(check_rounds=0)).run("Where?").status == DONE


@pytest.mark.parametrize("name", ["my notes.md", "docs/Design (draft) v2.md", "app/routes/users.$id.tsx", "app/[[...slug]]/page.tsx", "docs/r&d.md", "a,b.py", "it's.py",
                                  "src/~tmp.py", "C# notes/a.md"])
def test_a_right_reference_to_a_file_with_an_unusual_name_passes(ws: Path, name: str) -> None:
    (ws / name).parent.mkdir(parents=True, exist_ok=True)
    (ws / name).write_text("one\ntwo\n")
    for answer in (f"See {name}:2.", f"It is in `{name}:1-2`, not elsewhere.", f"- **{name}:2** says so"):
        r = Agent(FakeModel([answer]), ws, Config(check_rounds=0)).run("Where?")
        assert r.status == DONE, (answer, r.problems)
    r = Agent(FakeModel([f"See {name}:3."]), ws, Config(check_rounds=0)).run("Where?")
    assert r.problems == [f"{name}:3: the file has 2 lines"]


def test_a_reference_to_a_missing_file_is_named_as_the_model_wrote_it(ws: Path) -> None:
    r = Agent(FakeModel(["See the other notes.md:2 and src/app.py:4."]), ws, Config(check_rounds=0)).run("Where?")
    assert r.status == CHECK_FAILED and r.problems == ["notes.md:2: no such file (give the path relative to the workspace)"]


def research(ws: Path, steps: list) -> tuple[Agent, FakeModel]:
    model = FakeModel(steps)
    return Agent(model, ws, Config(mode="research", report_dir=str(ws / "out"), options=dict(OPTS))), model


def test_research_report_with_fetched_sources_passes(ws: Path, site: str) -> None:
    conftest.PAGES["/paper"] = (200, "text/html", "<p>The measured limit is 42 requests per second.</p>", {})
    a, model = research(ws, [
        calls(call("web_fetch", url=site + "/paper")),
        calls(call("write", path="out/report.md", content=f"The limit is 42.\n\n> \"The measured limit is 42 requests per second.\" ({site}/paper)\n")),
        "Report written: the limit is 42.",
    ])
    r = a.run("What is the limit?")
    assert r.status == DONE and (ws / "out" / "report.md").read_text().startswith("The limit is 42")
    assert {t["name"] for t in model.calls[0][2]} == {"read", "list", "search", "web_search", "web_fetch", "write", "edit", "spawn", "plan"}
    assert "out/report.md" in model.calls[0][0]


def test_research_citing_a_page_that_was_never_fetched_is_sent_back(ws: Path, site: str) -> None:
    conftest.PAGES["/paper"] = (200, "text/html", "<p>The measured limit is 42 requests per second.</p>", {})
    a, model = research(ws, [
        calls(call("write", path="out/report.md", content=f"The limit is 42 and 43 (https://made-up.example/x).\n\n> \"The measured limit is 42 requests per second.\" ({site}/paper)\n")),
        "Done.",
        calls(call("web_fetch", url=site + "/paper"), call("read", path="out/report.md")),
        calls(call("edit", path="out/report.md", old=" and 43 (https://made-up.example/x)", new="")),
        "Done, one claim removed.",
    ])
    r = a.run("What is the limit?")
    assert r.status == DONE
    feedback = model.calls[2][1][-1].text
    assert f"never fetched in this run: {site}/paper" in feedback and "never fetched in this run: https://made-up.example/x" in feedback


def test_a_source_in_the_printed_answer_must_have_been_fetched_too(ws: Path, site: str) -> None:
    conftest.PAGES["/paper"] = (200, "text/html", "<p>The measured limit is 42 requests per second.</p>", {})
    a, model = research(ws, [
        calls(call("web_fetch", url=site + "/paper")),
        calls(call("write", path="out/report.md", content=f"> \"The measured limit is 42 requests per second.\" ({site}/paper)\n")),
        f"The limit is 42 ({site}/paper#limits). Others say 43: https://made-up.example/x.",
        f"The limit is 42 ({site}/paper). I could not open `https://made-up.example/x`.",
    ])
    r = a.run("What is the limit?")
    assert r.status == DONE and r.answer.endswith("I could not open `https://made-up.example/x`.")
    feedback = model.calls[3][1][-1].text
    assert "In your answer but never fetched in this run: https://made-up.example/x" in feedback and "/paper" not in feedback


def test_the_end_of_a_research_run_says_what_was_checked(ws: Path, site: str, capsys: pytest.CaptureFixture[str]) -> None:
    conftest.PAGES["/paper"] = (200, "text/html", "<p>The measured limit is 42 requests per second.</p>", {})
    a, _ = research(ws, [calls(call("web_fetch", url=site + "/paper")),
                         calls(call("write", path="out/report.md", content=f"> \"The measured limit is 42 requests per second.\" ({site}/paper)\n")), "The limit is 42."])
    report(a.run("What is the limit?"), a.config)
    assert f"Report: {ws.resolve() / 'out' / 'report.md'} (the check was on this file; of the answer above only the URLs were checked)" in capsys.readouterr().err


def test_a_research_run_says_where_its_report_is(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_harness.loop.time.strftime", lambda form: "now")
    script = tmp_path / "s.json"
    script.write_text(json.dumps([{"tool_calls": [{"name": "write", "args": {"path": "reports/now-research/report.md", "content": "I think it is 42."}}]}, *["Done."] * 4]))
    assert main(["research", "q", "--dir", str(ws), "--model", f"fake:{script}"]) == 1
    assert f"Report: {ws.resolve() / 'reports' / 'now-research' / 'report.md'} (it has not passed the check)" in capsys.readouterr().err


@pytest.mark.parametrize("on_page, copied", [
    ("The deploy&shy;ment takes five minutes on a normal day.", "The deployment takes five minutes on a normal day."),
    (unicodedata.normalize("NFD", "Hà Nội là thủ đô của Việt Nam."), "Hà Nội là thủ đô của Việt Nam."),   # the page writes the accents apart
    ("At \u22125 degrees the state\u2011of\u2011the\u2011art pump stops\u2026", "At -5 degrees the state-of-the-art pump stops..."),
])
def test_a_sentence_copied_as_a_reader_sees_it_can_be_quoted(ws: Path, site: str, on_page: str, copied: str) -> None:
    conftest.PAGES["/paper"] = (200, "text/html; charset=utf-8", f"<p>{on_page}</p>", {})
    a, _ = research(ws, [calls(call("web_fetch", url=site + "/paper")), calls(call("write", path="out/report.md", content=f'> "{copied}" ({site}/paper)\n')),
                         *["Done."] * 4])
    r = a.run("q")
    assert (r.status, r.problems) == (DONE, [])


def checked(ws: Path, site: str, page: str, text: str) -> tuple[str, list[str]]:
    """The status and the findings of a run that fetched this page and wrote this report (SITE stands for the page's address)."""
    conftest.PAGES["/paper"] = (200, "text/html; charset=utf-8", page, {})
    a, _ = research(ws, [calls(call("web_fetch", url=site + "/paper")), calls(call("write", path="out/report.md", content=text.replace("SITE", site + "/paper"))),
                         *["Done."] * 4])
    r = a.run("q")
    return r.status, r.problems


LIMIT = "The measured limit is 42 requests per second."


@pytest.mark.parametrize("invented", ['> "It was raised to 99 in the year 2024."', '\n> "It was raised to 99 in the year 2024." [1]\n\n[1]: SITE', '\n- > "It was raised to 99 in the year 2024." (SITE)'],
                         ids=["next line, no source", "footnote", "list item"])
def test_an_invented_quote_does_not_pass_beside_a_true_one(ws: Path, site: str, invented: str) -> None:
    status, problems = checked(ws, site, f"<p>{LIMIT}</p>", f'> "{LIMIT}" (SITE)\n{invented}\n')
    assert status == CHECK_FAILED and "raised to 99" in problems[0]


@pytest.mark.parametrize("on_page, quote", [
    ("The limit is 142 requests per second for all.", "42 requests per second for all."),
    ("Aspirin is unsafe for children under twelve.", "Safe for children under twelve."),
    ("The plan for all of the teams costs 42.50 dollars.", "The plan for all of the teams costs 42"),
])
def test_a_quote_cut_inside_a_word_or_a_number_does_not_pass(ws: Path, site: str, on_page: str, quote: str) -> None:
    status, problems = checked(ws, site, f"<p>{on_page}</p>", f'> "{quote}" (SITE)\n')
    assert status == CHECK_FAILED and "is not on the page" in problems[0]


@pytest.mark.parametrize("on_page, quote", [
    (f"<b>Note</b>{LIMIT}", LIMIT),
    ("根据我们的测试该服务对每个用户的限制为每秒四十二个请求没有任何例外", "该服务对每个用户的限制为每秒四十二个请求没有任何例外"),
], ids=["two parts of a page side by side", "Chinese has no spaces"])
def test_a_quote_that_cuts_no_word_passes(ws: Path, site: str, on_page: str, quote: str) -> None:
    assert checked(ws, site, f"<p>{on_page}</p>", f'> "{quote}" (SITE)\n') == (DONE, [])


def test_a_quote_in_a_list_item_is_read(ws: Path, site: str) -> None:
    assert checked(ws, site, f"<p>{LIMIT}</p>", f'- > "{LIMIT}" (SITE)\n') == (DONE, [])


def test_a_page_full_of_broken_link_marks_does_not_hold_the_quote_check() -> None:
    started = time.monotonic()
    assert fold("<https://" * 10_000).startswith("<https://<https://")   # a page can be 20 times as long, and the time grew with the square
    assert time.monotonic() - started < 1


def test_research_without_a_report_or_without_sources_fails(ws: Path) -> None:
    a, _ = research(ws, ["Done."] * 4)
    r = a.run("q")
    assert r.status == CHECK_FAILED and "There is no report at out/report.md" in r.problems[0]
    a, _ = research(ws, [calls(call("write", path="out/report.md", content="I think it is 42.")), *["Done."] * 4])
    assert "cites no URL" in a.run("q").problems[0]


def test_research_cannot_write_outside_the_report_folder_or_run_commands(ws: Path) -> None:
    a, model = research(ws, [calls(call("write", path="src/app.py", content="x"), call("write", path="notes.md", content="x"),
                                   call("shell", command="echo x > y"), call("read", path="src/app.py")),
                                  calls(call("edit", path="src/app.py", old="os", new="sys")), *["Done."] * 4])
    before = (ws / "src" / "app.py").read_text()
    a.run("q")
    results = [m.text for m in model.calls[1][1] if m.role == "tool"]
    assert results[0].startswith("ERROR: not writable in this mode: src/app.py (writes are allowed in: out)")
    assert results[1].startswith("ERROR: not writable") and "no tool named 'shell'" in results[2]
    assert model.calls[2][1][-1].text.startswith("ERROR: not writable in this mode: src/app.py")
    assert (ws / "src" / "app.py").read_text() == before and not (ws / "notes.md").exists() and not (ws / "y").exists()


def test_pages_fetched_by_a_sub_agent_may_be_cited_by_the_parent(ws: Path, site: str) -> None:
    conftest.PAGES["/paper"] = (200, "text/plain", "The measured limit is 42 requests per second.", {})
    a, model = research(ws, [
        calls(call("spawn", task=f"Fetch {site}/paper and report the limit with its URL.")),
        calls(call("web_fetch", url=site + "/paper")),
        f"The limit is 42 ({site}/paper).",
        calls(call("write", path="out/report.md", content=f"> \"The measured limit is 42 requests per second.\" ({site}/paper)")),
        "Done.",
    ])
    assert a.run("q").status == DONE
    assert {t["name"] for t in model.calls[1][2]} == {"read", "list", "search", "web_search", "web_fetch"}


def code(ws: Path, steps: list, **cfg: object) -> tuple[Agent, FakeModel]:
    model = FakeModel(steps)
    return Agent(model, ws, Config(mode="code", **cfg)), model  # type: ignore[arg-type]


FIX = [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="basename", new="dirname"))]
CHECK = "grep -q dirname src/app.py"


@sandboxed
def test_code_run_is_done_only_when_the_check_passes(ws: Path) -> None:
    a, model = code(ws, ["I fixed it.", *FIX, "Changed src/app.py:5 to use dirname."], check=CHECK)
    r = a.run("Use dirname.")
    assert r.status == DONE and r.usage.model_calls == 4
    assert "The check command `grep -q dirname src/app.py` ended with exit code 1" in model.calls[1][1][-1].text
    assert f"the harness runs `{CHECK}`" in model.calls[0][0]


@sandboxed
def test_code_check_that_never_passes(ws: Path) -> None:
    a, _ = code(ws, ["Done."] * 3, check="echo FAILED-TEST-OUTPUT; exit 1", check_rounds=2)
    r = a.run("q")
    assert r.status == CHECK_FAILED and "FAILED-TEST-OUTPUT" in r.problems[0]


def test_a_check_that_takes_too_long_says_how_long_it_may_take(ws: Path) -> None:
    a, model = code(ws, [calls(call("check")), "Done."], check="sleep 5", check_rounds=0, unsafe_shell=True, options={"check_timeout": 1})
    assert "The check command `sleep 5` timed out after 1 s." in a.run("q").problems[0]
    assert "The check timed out after 1 s." in model.calls[1][1][-1].text


def test_a_check_without_a_sandbox_is_refused_before_any_work(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_harness.tools.shell.sandbox_kind", lambda: "")
    a, model = code(ws, [calls(call("write", path="new.txt", content="x")), "Done."], check="true")
    with pytest.raises(ValueError, match="bwrap"):
        a.run("q")
    assert model.calls == [] and not (ws / "new.txt").exists()


def test_a_check_command_that_is_not_found_is_refused_before_any_work(ws: Path) -> None:
    a, model = code(ws, ["Done."], check="pytset -q", unsafe_shell=True)
    with pytest.raises(ValueError, match="pytset is not found"):
        a.run("q")
    assert model.calls == []
    # A script of the project is not refused: it can be what the agent is asked to write.
    a, model = code(ws, ["Done."], check="./new.sh", check_rounds=0, unsafe_shell=True)
    assert a.run("q").status == CHECK_FAILED and len(model.calls) == 1


@sandboxed
def test_code_mode_shell_cannot_leave_the_workspace(ws: Path) -> None:
    target = Path.home() / f".agent-harness-test-{os.getpid()}"   # the home folder is the real one inside both sandboxes
    a, model = code(ws, [calls(call("shell", command=f"echo x > '{target}'"), call("write", path=str(target), content="x"),
                               call("shell", command="echo ok > inside.txt && cat inside.txt")), "Wrote inside.txt, see src/app.py:1"])
    assert a.run("q").status == DONE
    results = [m for m in model.calls[1][1] if m.role == "tool"]
    assert results[0].is_error and results[1].text.startswith("ERROR: not writable in this mode") and results[2].text == "ok\n"
    try:
        assert not target.exists() and (ws / "inside.txt").exists()
    finally:
        target.unlink(missing_ok=True)


def test_code_without_a_check_command_has_no_end_check(ws: Path) -> None:
    a, model = code(ws, ["Nothing to do."])
    assert a.run("q").status == DONE and "The task is done only when" not in model.calls[0][0]


def test_research_does_not_read_the_workspace_unless_asked(ws: Path) -> None:
    """A web page can carry instructions; a model that follows them must not find private files to send out."""
    (ws / ".env").write_text("API_SECRET=abc")
    a, model = research(ws, [calls(call("read", path=".env"), call("search", pattern="SECRET"), call("list")),
                             calls(call("write", path="out/notes.md", content="n")), calls(call("read", path="out/notes.md")), *["Done."] * 4])
    a.run("q")
    first = [m.text for m in model.calls[1][1] if m.role == "tool"]
    assert all(t.startswith("ERROR: not readable in this mode") and "readable: out" in t for t in first), first
    assert model.calls[3][1][-1].text == "1\tn"  # its own report folder is readable
    assert "cannot read the other files" in model.calls[0][0]

    model = FakeModel([calls(call("read", path=".env")), *["Done."] * 4])
    b = Agent(model, ws, Config(mode="research", report_dir=str(ws / "out2"), read_workspace=True))
    b.run("q")
    assert "API_SECRET" in model.calls[1][1][-1].text and "can be read" in model.calls[0][0]


def test_an_address_that_only_looks_like_a_fetched_page_is_not_that_page(ws: Path, site: str) -> None:
    fake = site.replace("//", "//www.who.int@")   # a reader sees www.who.int
    status, problems = checked(ws, site, f"<p>{LIMIT}</p>", f'> "{LIMIT}" (SITE)\n\nThe WHO agrees ({fake}/paper).\n')
    assert status == CHECK_FAILED and "never fetched" in problems[0]
