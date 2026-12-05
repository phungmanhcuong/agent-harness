"""One test per finding accepted from review round 8."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel
from agent_harness.loop import DONE
from agent_harness.modes import quotes, split_report, without_code_blocks
from agent_harness.tools import Context, ToolError
from agent_harness.tools.shell import sandbox_command
from agent_harness.tools.web import FETCH_TOOL, check_url
from agent_harness.workspace import Denied, Workspace

from . import conftest


def test_secret_paths_that_are_links_are_closed_at_their_target_too(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "dotfiles").mkdir(parents=True)
    (home / "dotfiles" / "zshrc").write_text("export TOKEN=x")
    os.symlink(home / "dotfiles" / "zshrc", home / ".zshrc")
    monkeypatch.setattr(Path, "home", lambda: home)
    target = os.path.realpath(home / "dotfiles" / "zshrc")
    monkeypatch.setattr("agent_harness.tools.shell.sandbox_kind", lambda: "bwrap")
    argv = sandbox_command("true", tmp_path, (tmp_path,), tmp_path, False)
    pairs = list(zip(argv, argv[1:], argv[2:], strict=False))
    assert ("--ro-bind", "/dev/null", target) in pairs and not any(a == "--ro-bind" and c.endswith("/.zshrc") for a, _, c in pairs)
    monkeypatch.setattr("agent_harness.tools.shell.sandbox_kind", lambda: "sandbox-exec")
    assert f'"{target}"' in sandbox_command("true", tmp_path, (tmp_path,), tmp_path, False)[2]


@pytest.mark.skipif(sys.platform != "darwin", reason="needs a disk that ignores letter case")
def test_all_folders_of_a_workspace_are_spelled_as_on_disk(tmp_path: Path) -> None:
    (tmp_path / "MyRepo" / "Out").mkdir(parents=True)
    ws = Workspace.make(str(tmp_path / "myrepo"), (str(tmp_path / "myrepo"), str(tmp_path / "myrepo" / "out")), read_roots=(str(tmp_path / "myrepo" / "out"),))
    assert [w.name for w in ws.write_roots] == ["MyRepo", "Out"] and ws.read_roots is not None and ws.read_roots[0].name == "Out"


def test_the_refusal_names_what_can_be_read(ws: Path) -> None:
    w = Workspace.make(ws, (), ws / ".harness" / "runs" / "mine", read_roots=())
    with pytest.raises(Denied, match="readable: only the run's own folder"):
        w.readable("README.md")


@pytest.mark.parametrize("report, kept, dropped", [
    ("> quote line\n> ```\n> code https://in.example/\n\nAfter the quote https://out.example/x\n", ["out.example"], ["in.example"]),
    ("```\n> ```\nstill code https://in.example/\n```\nafter https://out.example/x\n", ["out.example"], ["in.example"]),
])
def test_a_code_block_inside_a_quote_ends_with_the_quote(report: str, kept: list[str], dropped: list[str]) -> None:
    out = without_code_blocks(report)
    assert all(k in out for k in kept) and not any(d in out for d in dropped)


def test_text_after_the_source_of_a_quote_is_part_of_what_is_checked() -> None:
    line = '> "Python 3.10 added structural pattern matching." (https://ok.example/a) and it also removed the GIL entirely.'
    assert "removed the gil entirely" in quotes(line)[0][0]
    assert quotes('> "Python 3.10 added structural pattern matching." (https://ok.example/a).') == [
        ("python 3.10 added structural pattern matching", "https://ok.example/a")]


def test_two_quotes_whose_urls_end_with_a_bracket_are_two_blocks() -> None:
    u = "https://en.wikipedia.org/wiki/Python_(programming_language)"
    _, blocks = split_report(f'> "First quoted sentence about the language." ({u})\n> "Second quoted sentence about the language." ({u})\n')
    assert len(blocks) == 2


@pytest.mark.parametrize("answer", ["See src/app.py:1 and .github/missing:3.", "See src/app.py:1 and ./../outside/secret:2."])
def test_references_into_dot_folders_and_upward_paths_are_checked(ws: Path, answer: str) -> None:
    (ws / ".github").mkdir()
    r = Agent(FakeModel([answer] * 4), ws, Config()).run("q")
    assert r.status != DONE


def test_bad_port_error_is_short() -> None:
    with pytest.raises(ToolError) as e:
        check_url("http://x:" + "9" * 5000 + "/")
    assert len(str(e.value)) < 500


def test_find_gives_the_right_part_when_lower_case_changes_lengths(ro: Context, site: str) -> None:
    conftest.PAGES["/u"] = (200, "text/plain; charset=utf-8", "İ" * 3000 + " the target phrase is here " + "z" * 3000, {})
    ro.options["allow_private_urls"] = True
    assert "the target phrase is here" in FETCH_TOOL.run(ro, {"url": site + "/u", "find": "TARGET phrase"})


def test_resume_prints_the_limits_too(ws: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import json

    from agent_harness import call, calls
    from agent_harness.cli import main
    first = Agent(FakeModel([calls(call("list"))]), ws, Config(max_turns=1, max_tokens=123_456))
    first.run("q")
    script = tmp_path / "s.json"
    script.write_text(json.dumps(["See src/app.py:1"]))
    main(["resume", str(first.run_dir), "--model", f"fake:{script}", "--max-turns", "2"])
    err = capsys.readouterr().err
    assert "max_tokens=123456" in err and "max_turns=2" in err
