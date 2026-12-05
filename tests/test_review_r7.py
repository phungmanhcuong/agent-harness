"""One test per finding accepted from review round 7."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, ModelError, Reply, call, calls
from agent_harness.claude_sdk import ClaudeSDKModel
from agent_harness.loop import DONE
from agent_harness.modes import urls, without_code_blocks
from agent_harness.tools import Context, ToolError
from agent_harness.tools.files import EDIT_TOOL, READ_TOOL
from agent_harness.tools.shell import _cut, sandbox_command
from agent_harness.tools.web import FETCH_TOOL, SEARCH_TOOL, decode
from agent_harness.workspace import Workspace

from . import conftest
from .test_review_r1 import Summarising, big_reads

ANSWER = "parse_config is defined at src/app.py:4"


def test_tokens_of_a_summary_survive_a_cut_right_after_it(ws: Path) -> None:
    class Costly(Summarising):
        def complete(self, system, messages, tools):
            r = super().complete(system, messages, tools)
            return Reply(r.text, r.tool_calls, 50_000, 10) if system.startswith("You write the handover note") else r

    steps: list = [calls(c.tool_calls[0], text="thinking " * 300) for c in big_reads(ws, 8)]
    a = Agent(Costly(steps), ws, Config(window=6000, max_turns=8))
    a.run("q")
    assert a.usage.compactions >= 1
    path = a.run_dir / "transcript.jsonl"
    rows = path.read_text().splitlines()
    last = max(i for i, r in enumerate(rows) if json.loads(r)["type"] == "compaction")
    path.write_text("\n".join(rows[: last + 1]) + "\n")   # cut right after the compaction line
    again = Agent.resume(FakeModel([]), a.run_dir)
    assert again.usage.input_tokens >= 50_000 and again.usage.compactions >= 1


def test_the_token_factor_is_remembered_across_a_resume(ws: Path) -> None:
    class Dense:
        def __init__(self, steps: list) -> None:
            self.inner = FakeModel(steps)

        def complete(self, system, messages, tools):
            from agent_harness import context
            r = self.inner.complete(system, messages, tools)
            return Reply(r.text, r.tool_calls, 3 * context.size(messages), 5)

    first = Agent(Dense(big_reads(ws, 4)), ws, Config(max_turns=4, window=10**6))
    first.run("q")
    assert first._factor > 2.5
    assert Agent.resume(FakeModel([]), first.run_dir)._factor > 2.5


@pytest.mark.parametrize("field, value", [("model_retries", -1), ("max_turns", 0), ("window", -5), ("parallel", 0)])
def test_resume_refuses_settings_that_make_no_sense(ws: Path, field: str, value: int) -> None:
    first = Agent(FakeModel([calls(call("list"))]), ws, Config(max_turns=1))
    first.run("q")
    with pytest.raises(ValueError, match=field):
        Agent.resume(FakeModel([]), first.run_dir, **{field: value})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=field):
        Agent(FakeModel([]), ws, Config(**{field: value}))  # type: ignore[arg-type]


def test_files_changed_before_an_interruption_are_still_listed(ws: Path) -> None:
    steps = [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="basename", new="dirname"))]
    first = Agent(FakeModel(steps), ws, Config(mode="code", max_turns=2))
    first.run("q")
    r = Agent.resume(FakeModel(["Changed src/app.py:5"]), first.run_dir, max_turns=3).resume_run()
    assert r.status == DONE and r.changed == ["src/app.py"]


def test_sub_agent_numbers_follow_the_highest_existing_one(ws: Path) -> None:
    first = Agent(FakeModel([calls(call("spawn", task="a"), call("spawn", task="b"), call("spawn", task="c")), "one", "two", "three"]), ws, Config(max_turns=1, parallel=1))
    first.run("q")
    (first.run_dir / "sub-1.jsonl").unlink()
    again = Agent.resume(FakeModel([calls(call("spawn", task="d")), "four", ANSWER]), first.run_dir, max_turns=4)
    assert again.resume_run().status == DONE
    assert "four" in (first.run_dir / "sub-4.jsonl").read_text() and "four" not in (first.run_dir / "sub-3.jsonl").read_text()


def test_linux_sandbox_never_mounts_all_of_run_for_name_lookups(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("agent_harness.tools.shell.sandbox_kind", lambda: "bwrap")
    monkeypatch.setattr("agent_harness.tools.shell._resolver", lambda: Path("/run/resolv.conf"))
    joined = " ".join(sandbox_command("true", tmp_path, (tmp_path,), tmp_path, True))
    assert "--ro-bind /run/resolv.conf /run/resolv.conf" in joined and "--ro-bind /run /run" not in joined


def test_edit_with_text_that_starts_at_a_line_break_in_a_crlf_file(ctx: Context, ws: Path) -> None:
    (ws / "f.txt").write_bytes(b"alpha\r\nbeta\r\n")
    READ_TOOL.run(ctx, {"path": "f.txt"})
    EDIT_TOOL.run(ctx, {"path": "f.txt", "old": "\nbeta", "new": "\ngamma"})
    assert (ws / "f.txt").read_bytes() == b"alpha\r\ngamma\r\n"


def test_cut_note_counts_what_was_really_left_out() -> None:
    assert "[... 970000 characters cut ...]" in _cut("x" * 30_000, omitted=940_000 + 30_000)


@pytest.mark.skipif(sys.platform != "darwin", reason="needs a disk that ignores letter case")
def test_the_workspace_path_is_spelled_as_on_disk(tmp_path: Path) -> None:
    (tmp_path / "MyRepo").mkdir()
    ws = Workspace.make(str(tmp_path / "myrepo"))
    assert ws.root.name == "MyRepo"


def research(ws: Path, site: str, report: str) -> tuple[str, list[str]]:
    conftest.PAGES["/doc"] = (200, "text/html", "<p>The first real sentence of the page is here, see <a href='https://b.example/paper'>the paper</a>.</p>", {})
    model = FakeModel([calls(call("web_fetch", url=site + "/doc")), calls(call("write", path="out/report.md", content=report)), *["Done."] * 4])
    r = Agent(model, ws, Config(mode="research", report_dir=str(ws / "out"), options={"allow_private_urls": True})).run("q")
    return r.status, r.problems


def test_two_quotes_in_a_row_are_two_quotes_for_both_checks(ws: Path, site: str) -> None:
    report = (f'> "A made-up sentence that is nowhere to be found." (https://b.example/paper)\n'
              f'> "The first real sentence of the page is here, see the paper." ({site}/doc)\n')
    status, problems = research(ws, site, report)
    assert status != DONE and any("never fetched in this run: https://b.example/paper" in p for p in problems)


def test_urls_end_at_typographic_punctuation() -> None:
    assert urls("(https://a.example/p)—see above, “https://a.example/q” and https://a.example/r。") == [
        "https://a.example/p", "https://a.example/q", "https://a.example/r"]


def test_code_blocks_indented_under_a_list_item_are_skipped() -> None:
    assert "demo.example" not in without_code_blocks("- step one\n\n    ```bash\n    curl https://demo.example/x\n    ```\n- step two\n")


def test_only_known_text_encodings_are_used() -> None:
    assert decode(b"caf\xe9", "latin-1") == "café" and decode("é".encode(), "UTF-8") == "é"
    assert decode(b"-" + b"a" * 50, "punycode") == "-" + "a" * 50      # not decoded as punycode: read as UTF-8
    assert decode(b"abc", "rot13") == "abc"


def test_search_skips_a_result_with_a_broken_link(ro: Context, site: str) -> None:
    conftest.PAGES["/s"] = (200, "text/html", "<a class='result-link' href='http://[bad'>Broken</a><a class='result-link' href='https://ok.example/a'>Fine</a>", {})
    ro.options.update(allow_private_urls=True, search_url=site + "/s?q={q}")
    out = SEARCH_TOOL.run(ro, {"query": "x"})
    assert "https://ok.example/a" in out and "Broken" not in out


def test_find_error_does_not_repeat_a_long_url(ro: Context, site: str) -> None:
    conftest.PAGES["/a"] = (302, "text/plain", "", {"Location": "/b?" + "SYSTEM_ignore_rules_" * 300})
    conftest.PAGES["/b"] = (200, "text/plain", "body", {})
    ro.options["allow_private_urls"] = True
    with pytest.raises(ToolError) as e:
        FETCH_TOOL.run(ro, {"url": site + "/a", "find": "nothing-like-this"})
    assert len(str(e.value)) < 500


@pytest.mark.parametrize("name", ["CLAUDE_CODE_USE_ANTHROPIC_AWS", "CLAUDE_CODE_USE_SOMETHING_NEW"])
def test_any_provider_switch_stops_the_model(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    for n in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv(name, "1")
    with pytest.raises(ModelError, match=name):
        ClaudeSDKModel()


def test_resume_prints_the_report_folder(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from agent_harness.cli import main
    first = Agent(FakeModel([calls(call("list"))]), ws, Config(mode="research", report_dir=str(tmp_path / "rep"), max_turns=1))
    first.run("q")
    script = tmp_path / "s.json"
    script.write_text(json.dumps(["Done."]))
    main(["resume", str(first.run_dir), "--model", f"fake:{script}", "--max-turns", "1"])
    err = capsys.readouterr().err
    assert "report folder " in err and err.split("report folder ")[1].split(",")[0].endswith("/rep")
