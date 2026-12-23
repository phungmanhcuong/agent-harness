"""Review round 11: what the fixes of this round themselves got wrong at first."""

from __future__ import annotations

import io
import os
import socket
import subprocess
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent_harness import Agent, Config, FakeModel, Message, ModelError, Reply, call, calls, cli, context
from agent_harness.checkpoints import undo
from agent_harness.claude_sdk import is_final
from agent_harness.lessons import redact, store_for
from agent_harness.modes import warnings
from agent_harness.tools import Context, ToolError, shell
from agent_harness.tools.files import LIST_TOOL, SEARCH_TOOL
from agent_harness.tools.shell import run_command, sandbox_kind
from agent_harness.tools.web import get, page_text
from agent_harness.ui.input import TerminalInput
from agent_harness.ui.terminal import TerminalView
from agent_harness.ui.web import event_for
from agent_harness.workspace import Workspace

from . import conftest

sandboxed = pytest.mark.skipif(sandbox_kind() != "bwrap", reason="Linux only")
S = "The measured limit is 42 requests per second."


@pytest.mark.parametrize("answer", [
    "In src/app.py:4, 10,000 rows are read.", "See src/app.py:4, 30, 60 and 90 seconds are possible.", "In src/app.py:4, 404 (not found) is returned.",
    "In src/app.py:4, 8 `workers` start.", "In src/app.py:4, 10:30 is the time.", "src/app.py:4 is a copy of https://ex.org/~joe/app.py#L900"])
def test_a_number_in_the_sentence_is_not_a_line(ws: Path, answer: str) -> None:
    r = Agent(FakeModel([answer]), ws, Config(check_rounds=0)).run("Where?")
    assert (r.status, r.problems) == ("done", [])


def research(ws: Path, site: str, page: str | bytes, report: str, kind: str = "text/html; charset=utf-8") -> tuple[str, list[str]]:
    conftest.PAGES["/paper"] = (200, kind, page, {})
    steps: list[Any] = [calls(call("web_fetch", url=site + "/paper")), calls(call("write", path="out/report.md", content=report.replace("SITE", site + "/paper"))), "Done."]
    r = Agent(FakeModel(steps), ws, Config(mode="research", report_dir=str(ws / "out"), check_rounds=0, options={"allow_private_urls": True})).run("q")
    return r.status, r.problems


@pytest.mark.parametrize("page, kind", [
    (f"<p><b>NOTE</b>{S}</p>", "text/html; charset=utf-8"),
    (f'<meta charset="utf-16"><p>{S}</p>'.encode(), "text/html"),          # it could be read as ASCII up to here, so it is not UTF-16
    (f'<p>The measured limit is <span class="katex-html">42</span>{S[24:]}</p>', "text/html"),   # KaTeX without its <math>
])
def test_a_true_quote_passes(ws: Path, site: str, page: str | bytes, kind: str) -> None:
    assert research(ws, site, page, f'> "{S}" (SITE)\n', kind) == ("done", [])


@pytest.mark.parametrize("before, quote", [("<sup>1</sup>", "A survey of all the tools in use."), ("<button>Copy</button>", "pip install all the tools in use")])
def test_a_true_quote_right_after_a_number_or_a_button_passes(ws: Path, site: str, before: str, quote: str) -> None:
    assert research(ws, site, f"<h2>{before}<span>{quote}</span></h2>", f'> "{quote}" (SITE)\n') == ("done", [])


@pytest.mark.parametrize("page, more", [
    ("The plan for all of the teams costs 42k dollars.", '> "The plan for all of the teams costs 42" (SITE)'),
    ("The plan for all of the teams costs 10<sup>6</sup> dollars.", '> "The plan for all of the teams costs 10" (SITE)'),
    ("It costs 10<sup>6</sup> dollars for all of the teams.", '> "6 dollars for all of the teams." (SITE)'),
    ("", '- - > "It was raised to 99 in the year 2024." (SITE)'),
])
def test_a_cut_number_and_an_invented_quote_in_a_nested_list_do_not_pass(ws: Path, site: str, page: str, more: str) -> None:
    assert research(ws, site, f"<p>{S}</p><p>{page}</p>", f'> "{S}" (SITE)\n\n{more}\n')[0] == "check_failed"


def test_only_tex_replaces_the_signs_of_a_formula() -> None:
    assert page_text('<p><math><mi>x</mi><mo>=</mo><mn>5</mn><annotation encoding="MathType">MT@5@+=</annotation></math></p>')[1] == "x=5"


def test_a_host_name_with_other_letters_is_looked_up_as_dns_knows_it(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def lookup(host: str, *a: object, **k: object) -> list[Any]:
        asked.append(host)
        return [(2, 1, 6, "", ("127.0.0.1", 80))]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    with pytest.raises(ToolError, match="private or local"):
        get("http://b\u00fccher.example/\u00fc")
    assert asked == ["xn--bcher-kva.example"]


@pytest.mark.parametrize("check, path", [("cd app && sh check.sh", "app/check.sh"), ("make test", "GNUmakefile")])
def test_a_changed_check_script_in_a_sub_folder_is_named(check: str, path: str) -> None:
    assert "decide what the check does" in warnings(check, [path])[0]


@pytest.mark.parametrize("change", ["no git", "ignored files", "the person"])
def test_a_check_that_still_fails_after_each_new_change_is_not_stuck(ws: Path, monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    (ws / "ok.sh").write_text("test -f src/fixed || { echo '1 failed'; exit 1; }\n")
    (ws / ".gitignore").write_text("local/\n")
    (ws / "local").mkdir()
    if change == "no git":
        monkeypatch.setattr("agent_harness.checkpoints.outside_program", lambda name, root: None)

    def by_person(i: int) -> Any:
        def step(_: Sequence[Message]) -> Reply:
            (ws / "src" / f"p{i}.py").write_text("x\n")
            return calls(call("check"))
        return [step]

    file = "src/app.py" if change == "no git" else "local/x.py"
    steps = [s for i in range(6) for s in (by_person(i) if change == "the person" else [calls(call("shell", command=f"echo {i} >> {file}")), calls(call("check"))])]
    a = Agent(FakeModel([*steps, calls(call("write", path="src/fixed", content="1\n")), "Done."]), ws,
              Config(mode="code", unsafe_shell=True, lessons="off", check="sh ok.sh"))
    assert a.run("q").status == "done"


def test_a_message_sent_while_a_failed_call_waits_is_in_the_next_call(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_harness.loop.RETRY_WAIT", 0.5)
    box: list[Agent] = []

    def busy(_: object) -> Reply:
        assert box[0].inbox is not None
        threading.Timer(0.1, box[0].inbox.post, [{"type": "message", "text": "do NOT delete data.txt"}]).start()
        raise ModelError("overloaded")

    m = FakeModel([busy, "It is at src/app.py:4."], repeat_last=True)
    box.append(Agent(m, ws, Config(lessons="off")))
    box[0].run("q")
    assert "do NOT delete" in m.calls[1][1][-1].text


def test_a_token_limit_reached_by_failed_calls_is_called_so(ws: Path) -> None:
    def fail(_: object) -> Reply:
        raise ModelError("the answer is not JSON", used=Reply("", (), 900, 200, 0.5))

    assert Agent(FakeModel([fail], repeat_last=True), ws, Config(max_tokens=1000)).run("q").status == "token_limit"


def test_a_long_new_order_keeps_its_beginning_beside_an_older_one() -> None:
    new = "Stop: use spaces, not tabs. " + "s" * 5000
    ms = [Message("user", "task"), Message("user", "Use tabs."), Message("assistant", "a"), Message("user", new), Message("assistant", "b"), Message("assistant", "c")]
    out = context.compact(ms, FakeModel(["summary"]), 10_000, 5)
    assert out is not None and any(m.text.startswith("Stop: use spaces") for m in out)


def test_search_finds_a_plain_word_far_into_a_long_line_and_list_stops_at_what_it_shows(ctx: Context, ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (ws / "data.json").write_text('{"items":[' + "1," * 3000 + '0],"needle_key":1}\n')
    assert "needle_key" in SEARCH_TOOL.run(ctx, {"pattern": "needle_key"})
    for i in range(700):
        (ws / "src" / f"f{i}").write_text("")
    looked: list[str] = []
    real = Workspace.readable

    def readable(self: Workspace, path: str) -> Path:
        looked.append(path)
        return real(self, path)

    monkeypatch.setattr(Workspace, "readable", readable)
    assert "[201 more not shown" in LIST_TOOL.run(ctx, {"path": "src"}) and len(looked) < 520


def test_a_rule_about_passwords_is_no_password() -> None:
    rule = "The minimum password length is 12, not 8."
    assert redact(rule) == rule and redact("the password is 8 characters") == "the password is 8 characters"
    assert "horse" not in redact("psql --password 'blue horse'") and "hunter22" not in redact("the password for test-db is hunter22")


@pytest.mark.parametrize("bad", [{"evidence": "text"}, {"files": 5}])
def test_one_odd_row_of_the_store_does_not_switch_all_lessons_off(ws: Path, bad: dict[str, Any]) -> None:
    store = store_for(ws)
    for text, more in (("Money is in cents.", {}), ("odd one", bad)):
        store.add({"mode": "explore", "text": text, "trust": "person", **more})
    m = FakeModel(["See README.md:1"])
    Agent(m, ws, Config()).run("q")
    assert "Money is in cents." in m.calls[0][0]


def test_a_lesson_that_names_a_constant_called_none_is_kept(ws: Path) -> None:
    text = "In export.py pass Compression.NONE, because the reader cannot unpack anything else."
    a = Agent(FakeModel(["No reference.", "It is at src/app.py:4.", text]), ws, Config())
    a.run("q")
    assert [x["text"] for x in store_for(ws).all()] == [text]


# -- the harness's own folder and the sandbox ------------------------------------------------------------------------------


def test_a_gitignore_is_written_only_into_a_harness_folder_of_our_own(tmp_path: Path) -> None:
    for name, planted in (("theirs", False), ("planted", True)):
        root = tmp_path / name
        (root / ".harness").mkdir(parents=True)
        (root / "a.py").write_text("x\n")
        if planted:
            (root / ".harness" / ".gitignore").symlink_to(tmp_path / "outside")
        else:
            (root / ".harness" / "pipeline.yaml").write_text("a: 1\n")   # a project can have such a folder for something else
        assert Agent(FakeModel(["a.py:1"]), root, Config()).run("q").ok
    assert not (tmp_path / "outside").exists() and not (tmp_path / "theirs" / ".harness" / ".gitignore").exists()


@sandboxed
def test_commands_run_when_a_folder_above_a_login_file_is_a_link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("home", "proj", "disk/huggingface"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "disk" / "huggingface" / "token").write_text("HIDDEN")
    (tmp_path / "home" / ".cache").symlink_to(tmp_path / "disk")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "proj"
    code, out = run_command(Context(Workspace.make(root, (root,))), "cat ~/.cache/huggingface/token; echo ok")
    assert "ok" in out and "HIDDEN" not in out and code == 0


@sandboxed
def test_a_project_inside_a_closed_folder_works_and_the_rest_stays_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "home" / ".codex" / "worktrees" / "proj"
    root.mkdir(parents=True)
    (tmp_path / "home" / ".codex" / "auth.json").write_text("HIDDEN")
    (root / "sub" / ".harness").mkdir(parents=True)
    (root / "sub" / ".harness" / "runs").symlink_to(tmp_path)            # a link cannot be mounted onto
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    code, out = run_command(Context(Workspace.make(root, (root,))), "echo ok > a.txt; cat a.txt ~/.codex/auth.json")
    assert "ok" in out and "HIDDEN" not in out and code != 0


@sandboxed
def test_the_trial_of_the_sandbox_does_not_start_a_bwrap_of_the_project(ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (ws / "bin").mkdir()
    (ws / "bin" / "bwrap").write_text(f"#!/bin/sh\ntouch '{tmp_path}/ran'\n")
    (ws / "bin" / "bwrap").chmod(0o755)
    monkeypatch.setenv("PATH", f"{ws}/bin{os.pathsep}{os.environ['PATH']}")
    shell.sandbox_kind.cache_clear()
    try:
        with pytest.raises(ValueError, match="inside the project"):
            Agent(FakeModel(["done"]), ws, Config(mode="code", check="true")).run("q")
    finally:
        shell.sandbox_kind.cache_clear()
    assert not (tmp_path / "ran").exists()


# -- undo ------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("asks", [False, True])
def test_a_file_saved_while_a_question_waits_is_not_undone(ws: Path, asks: bool) -> None:
    box: list[Agent] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") in ("approval_needed", "question"):
            (ws / "README.md").write_text("mine\n")
            assert box[0].inbox is not None
            box[0].inbox.post({"type": "answer", "id": row["id"], "answer": "yes"})

    step = [call("shell", command="echo n > made.txt"), *([call("ask", question="Which one?")] if asks else [])]
    box.append(Agent(FakeModel([calls(*step), "Done."]), ws, Config(mode="code", unsafe_shell=True, ask=not asks, interactive=True), listeners=[listen]))
    box[0].run("q")
    undo(box[0].run_dir)
    assert (ws / "README.md").read_text() == "mine\n" and not (ws / "made.txt").exists()


@pytest.mark.parametrize("answers", [[], [""]])   # killed after a step, or when the end check sent an empty answer back
@pytest.mark.parametrize("resumed", [False, True])
def test_a_run_killed_while_the_model_was_thinking_can_be_undone_and_later_work_stays(ws: Path, resumed: bool, answers: list[str]) -> None:
    def killed(_: object) -> Reply:
        raise KeyboardInterrupt

    a = Agent(FakeModel([calls(call("shell", command="echo n > made.txt")), *answers, killed]), ws, Config(mode="code", unsafe_shell=True))
    with pytest.raises(KeyboardInterrupt):
        a.run("q")
    (ws / "README.md").write_text("mine\n")
    if resumed:
        Agent.resume(FakeModel(["Done."]), a.run_dir).resume_run()
    undo(a.run_dir)
    assert (ws / "README.md").read_text() == "mine\n" and not (ws / "made.txt").exists()


def test_undo_goes_on_when_a_file_is_already_as_before_and_changes_no_rights_outside(ws: Path, tmp_path: Path) -> None:
    outside = tmp_path / "shared.conf"
    outside.write_text("x\n")
    outside.chmod(0o644)
    (ws / "app.conf").symlink_to(outside)
    a = Agent(FakeModel([calls(call("shell", command="echo j > junk.txt; rm app.conf; echo y > app.conf; chmod 600 app.conf")), "Done."]), ws,
              Config(mode="code", unsafe_shell=True))
    a.run("q")
    (ws / "junk.txt").unlink()                                           # by hand, or by an undo that was cut
    undo(a.run_dir)
    assert (ws / "app.conf").is_symlink() and outside.stat().st_mode & 0o777 == 0o644


# -- the command line and the page -----------------------------------------------------------------------------------------


def test_the_page_shows_a_command_that_mentions_press_enter_whole() -> None:
    lines: list[tuple[str, str]] = []
    view = TerminalView(io.StringIO(), color=False)
    view.sink = lambda text, style: lines.append((text, style))
    row = {"type": "event", "name": "tool_start", "id": "t1", "tool": "shell", "args": {"command": "echo 'Done. Press Enter' && rm -rf build"}}
    assert "rm -rf build" in str(event_for("", row, view, lines)["lines"])


def test_a_client_without_a_login_is_not_tried_again() -> None:
    assert is_final(SimpleNamespace(api_error_status=None, result="Not logged in \u00b7 Please run /login"))


@pytest.mark.parametrize("close", [">&-", "| true"])
@pytest.mark.parametrize("command", ["explore q --dir {ws} --model fake:{script}", "lessons list --dir {ws}"])
def test_output_that_is_closed_gives_no_traceback(ws: Path, tmp_path: Path, command: str, close: str) -> None:
    (tmp_path / "s.json").write_text('["It is at src/app.py:4."]')
    line = f"{sys.executable} -m agent_harness.cli {command.format(ws=ws, script=tmp_path / 's.json')} {close}"
    p = subprocess.run(["sh", "-c", line], stdin=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    assert "Traceback" not in p.stderr and "BrokenPipe" not in p.stderr


def test_the_command_to_go_on_keeps_what_the_record_does_not(ws: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(cli, "make_model", lambda name, key: FakeModel([calls(call("list"))]))
    cli.main(["explore", "q", "--dir", str(ws), "--max-turns", "1", "--model", "m 1", "--allow-api-key"])
    assert "--model 'm 1' --allow-api-key" in capsys.readouterr().err


def test_a_pasted_log_that_begins_with_no_is_a_message() -> None:
    posted: list[dict[str, Any]] = []
    TerminalInput(posted.append, lambda: {"id": "t1", "kind": "edit", "shown_at": 1.0}, lambda: False, lambda text: None).handle("No such file: a.txt\nExit 1\n")
    assert [e["type"] for e in posted] == ["message"]


def test_a_long_list_of_changes_is_cut(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "s.json").write_text('[{"tool_calls": [{"name": "shell", "args": {"command": "for i in $(seq 30); do echo 1 > f$i.txt; done"}}]}, "Done."]')
    assert cli.main(["code", "q", "--dir", str(ws), "--unsafe-shell", "--yes", "--model", f"fake:{tmp_path / 's.json'}"]) == 0
    assert " and 10 more" in capsys.readouterr().err
