"""One test per finding accepted from review round 10."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel, call, calls
from agent_harness.loop import DONE
from agent_harness.modes import split_report, urls
from agent_harness.tools import Context, ToolError
from agent_harness.tools.files import SEARCH_TOOL, WRITE_TOOL
from agent_harness.tools.shell import run_command, sandbox_kind
from agent_harness.tools.web import check_url, norm_url
from agent_harness.workspace import Workspace

from . import conftest


@pytest.mark.skipif(sandbox_kind() != "sandbox-exec", reason="macOS only")
def test_macos_sandbox_cannot_signal_processes_outside_itself(ctx: Context) -> None:
    victim = subprocess.Popen(["sleep", "30"])
    try:
        _, out = run_command(ctx, f"kill -TERM {victim.pid}; echo rc=$?; sleep 5 & kill -TERM $! && echo own-child-ok")
        assert "rc=1" in out and "own-child-ok" in out and victim.poll() is None
    finally:
        victim.kill()


@pytest.mark.skipif(sys.platform != "darwin", reason="needs a disk that ignores letter case")
def test_folders_that_do_not_exist_yet_take_the_spelling_of_the_disk(tmp_path: Path) -> None:
    (tmp_path / "MyRepo").mkdir()
    ws = Workspace.make(str(tmp_path / "myrepo"), (str(tmp_path / "myrepo" / "out"),), str(tmp_path / "myrepo" / ".harness" / "runs" / "r1"))
    assert ws.write_roots[0].parent.name == "MyRepo" and ws.run_dir.parents[2].name == "MyRepo"


def test_search_glob_can_name_folders(ctx: Context, ws: Path) -> None:
    (ws / "src" / "a" / "b").mkdir(parents=True)
    (ws / "src" / "a" / "b" / "c.py").write_text("needle here\n")
    (ws / "docs").mkdir()
    (ws / "docs" / "n.py").write_text("needle there\n")
    assert SEARCH_TOOL.run(ctx, {"pattern": "needle", "glob": "src/**/*.py"}) == "src/a/b/c.py:1: needle here"
    assert SEARCH_TOOL.run(ctx, {"pattern": "needle", "glob": "*.py"}).count("\n") == 1
    for bad in ["/", "/etc/*", "../*"]:
        with pytest.raises(ToolError, match="glob"):
            SEARCH_TOOL.run(ctx, {"pattern": "x", "glob": bad})


def test_a_new_file_gets_the_usual_permissions(ctx: Context, ws: Path) -> None:
    old = os.umask(0o022)
    try:
        WRITE_TOOL.run(ctx, {"path": "new_script.py", "content": "x = 1\n"})
    finally:
        os.umask(old)
    assert (ws / "new_script.py").stat().st_mode & 0o777 == 0o644


@pytest.mark.parametrize("url", ["http://[fec0::1]/", "http://[64:ff9b:1::1]/"])
def test_site_local_and_local_nat64_are_refused(url: str) -> None:
    with pytest.raises(ToolError, match="private or local"):
        check_url(url)


def test_urls_in_capitals_are_seen() -> None:
    assert urls("Claim (HTTPS://Never-Fetched.example/x) and http://a.example/y.") == ["HTTPS://Never-Fetched.example/x", "http://a.example/y"]


def test_ipv6_urls_keep_their_brackets() -> None:
    assert norm_url("http://[2606:4700::1]:8080/a") == "http://[2606:4700::1]:8080/a"
    assert norm_url("http://[2606:4700::1:8080]/a") != norm_url("http://[2606:4700::1]:8080/a")


def test_two_quotes_with_sources_in_angle_brackets_are_two_blocks() -> None:
    _, blocks = split_report('> "First quoted sentence of the page." <https://a.example/p>\n> "Second quoted sentence of the page." <https://a.example/p>\n')
    assert len(blocks) == 2


def test_a_source_without_a_quote_is_reported_even_if_its_url_is_part_of_another(ws: Path, site: str) -> None:
    conftest.PAGES["/api"] = (200, "text/plain", "The first page has this sentence in it.", {})
    conftest.PAGES["/api/v2"] = (200, "text/plain", "The second page has that sentence in it.", {})
    report = f'See {site}/api for the old one.\n\n> "short" ({site}/api/v2)\n'
    model = FakeModel([calls(call("web_fetch", url=site + "/api"), call("web_fetch", url=site + "/api/v2")),
                       calls(call("write", path="out/report.md", content=report)), *["Done."] * 4])
    r = Agent(model, ws, Config(mode="research", report_dir=str(ws / "out"), options={"allow_private_urls": True})).run("q")
    assert r.status != DONE and any(p.startswith(f"{site}/api has no word-for-word quote") for p in r.problems)
