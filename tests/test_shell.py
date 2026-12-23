from __future__ import annotations

import os
from pathlib import Path

import pytest

from agent_harness.tools import Context, ToolError
from agent_harness.tools.shell import SHELL_TOOL, clean_env, run_command, sandbox_command, sandbox_kind
from agent_harness.workspace import Workspace

from . import conftest

sandboxed = pytest.mark.skipif(not sandbox_kind(), reason="no sandbox-exec or bwrap on this system")


def test_env_is_cleaned_of_secrets() -> None:
    env = clean_env({"PATH": "/bin", "GH_TOKEN": "x", "MY_API_KEY": "x", "AWS_PROFILE": "x", "Db_Password": "x", "HOME": "/h"})
    assert env == {"PATH": "/bin", "HOME": "/h"}


def test_no_sandbox_means_no_shell(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_harness.tools.shell.sandbox_kind", lambda: "")
    with pytest.raises(ToolError, match="no sandbox"):
        SHELL_TOOL.run(ctx, {"command": "echo hi"})
    ctx.options["unsafe_shell"] = True
    assert SHELL_TOOL.run(ctx, {"command": "echo hi"}) == "hi\n"


def test_sandbox_profile_quotes_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("agent_harness.tools.shell.sandbox_kind", lambda: "sandbox-exec")
    odd = tmp_path / 'a"b'
    argv = sandbox_command("true", odd, (odd,), tmp_path, False)
    assert '(subpath "' + str(odd).replace('"', '\\"') + '")' in argv[2] and "(deny network*)" in argv[2]


@sandboxed
def test_runs_in_the_workspace_and_reports_failure(ctx: Context, ws: Path) -> None:
    assert SHELL_TOOL.run(ctx, {"command": "echo hi > out.txt && cat out.txt && pwd"}).splitlines() == ["hi", str(ws)]
    with pytest.raises(ToolError, match="exit code 3"):
        SHELL_TOOL.run(ctx, {"command": "echo oops; exit 3"})
    assert SHELL_TOOL.run(ctx, {"command": "true"}) == "(no output)"


@sandboxed
def test_uv_gets_a_cache_that_it_can_write(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    """`uv run pytest` stops at once when uv cannot write its cache, and that is in the home folder."""
    monkeypatch.delenv("UV_CACHE_DIR", raising=False)
    assert run_command(ctx, 'mkdir "$UV_CACHE_DIR" && echo ok > "$UV_CACHE_DIR/x" && cat "$UV_CACHE_DIR/x"') == (0, "ok\n")


@sandboxed
def test_cannot_write_outside_the_workspace(ctx: Context, ws: Path) -> None:
    # Next to the workspace. On Linux this is under /tmp, which the command sees as an empty folder of its
    # own: the write may "work" there, but it must never reach the real disk.
    target = ws.parent / "evil.txt"
    run_command(ctx, f"echo x > '{target}'")
    assert not target.exists()
    # In the home folder, which is the real one on both systems: the write must fail.
    home_target = Path.home() / f".agent-harness-test-{os.getpid()}"
    try:
        code, _ = run_command(ctx, f"echo x > '{home_target}'")
        assert code != 0 and not home_target.exists()
    finally:
        home_target.unlink(missing_ok=True)


@sandboxed
def test_cannot_write_into_git_or_the_run_folder(ctx: Context, ws: Path) -> None:
    (ws / ".git" / "hooks").mkdir(parents=True)
    (ws / ".harness").mkdir()
    code, _ = run_command(ctx, "echo x > .git/hooks/pre-commit")
    assert code != 0 and not (ws / ".git" / "hooks" / "pre-commit").exists()
    code, _ = run_command(ctx, "echo x > .harness/x")
    assert code != 0 and not (ws / ".harness" / "x").exists()


@sandboxed
def test_the_records_of_a_project_below_this_one_are_closed_for_commands(ctx: Context, ws: Path) -> None:
    old = ws / "packages" / "a" / ".harness" / "runs" / "old"
    old.mkdir(parents=True)
    (old / "transcript.jsonl").write_text("SECRET-OF-AN-OLD-RUN")
    code, out = run_command(ctx, "cat packages/a/.harness/runs/old/transcript.jsonl")
    assert code != 0 and "SECRET" not in out
    code, _ = run_command(ctx, "echo x > packages/a/.harness/x")
    assert code != 0 and not (ws / "packages" / "a" / ".harness" / "x").exists()
    assert run_command(ctx, "echo ok > packages/a/code.py && cat packages/a/code.py") == (0, "ok\n")


@pytest.mark.skipif(sandbox_kind() != "sandbox-exec", reason="bwrap can only protect a folder that exists")
def test_cannot_create_git_folder_on_macos(ctx: Context, ws: Path) -> None:
    code, _ = run_command(ctx, "mkdir -p .git/hooks && echo x > .git/hooks/pre-commit")
    assert code != 0 and not (ws / ".git").exists()


@sandboxed
def test_read_only_mode_shell_cannot_write_at_all(ws: Path) -> None:
    code, _ = run_command(Context(Workspace.make(ws, ())), "echo x > a.txt")
    assert code != 0 and not (ws / "a.txt").exists()


@sandboxed
def test_secrets_are_not_visible(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "do-not-leak")
    assert "do-not-leak" not in run_command(ctx, "env")[1]
    fake_home = Path.home() / ".ssh"
    if fake_home.exists():
        code, out = run_command(ctx, "ls ~/.ssh")
        assert code != 0, out


@sandboxed
def test_login_files_of_common_tools_are_not_readable(ctx: Context, ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = ws / "home"   # inside the workspace: a home under /tmp would be hidden from the command as a whole
    monkeypatch.setenv("HOME", str(home))
    logins = [".config/git/credentials", ".azure/msal_token_cache.json", ".terraform.d/credentials.tfrc.json", ".cargo/credentials.toml",
              ".pgpass", ".codex/auth.json", ".gemini/mcp-oauth-tokens.json", ".cache/huggingface/token",
              ".local/share/uv/credentials/credentials.toml", ".config/containers/auth.json"]
    for name in [*logins, ".cargo/config.toml"]:
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text("plain" if name.endswith("config.toml") else "do-not-leak")
    _, out = run_command(ctx, "cd ~ && cat " + " ".join(logins) + "; cat .cargo/config.toml")
    assert "do-not-leak" not in out and out.endswith("plain")   # the settings beside a login file stay readable


@sandboxed
def test_no_network_by_default(ctx: Context, site: str) -> None:
    conftest.PAGES["/x"] = (200, "text/plain", "ok", {})
    probe = f"python3 -c \"import urllib.request as u; u.urlopen('{site}/x', timeout=5)\""
    assert run_command(ctx, probe)[0] != 0
    ctx.options["net"] = True   # the same command works with the network on, so the line above says something
    assert run_command(ctx, probe)[0] == 0


@sandboxed
def test_timeout_stops_the_command_and_its_children(ctx: Context) -> None:
    with pytest.raises(ToolError, match="timed out after 1 s"):
        SHELL_TOOL.run(ctx, {"command": "sleep 30 & sleep 30", "timeout": 1})


@sandboxed
def test_long_output_is_cut_in_the_middle(ctx: Context) -> None:
    out = SHELL_TOOL.run(ctx, {"command": "python3 -c \"print('A' * 50000 + 'END')\""})
    assert len(out) < 31_000 and out.rstrip().endswith("END") and "characters cut" in out


def test_env_values_with_a_password_in_a_url_are_dropped() -> None:
    env = clean_env({"DATABASE_URL": "postgres://app:s3cret@db/x", "DOCS_URL": "https://example.org/a", "GIT_AUTHOR_NAME": "A"})
    assert env == {"DOCS_URL": "https://example.org/a", "GIT_AUTHOR_NAME": "A"}


def test_a_webhook_address_is_dropped() -> None:
    # Whoever has the address can post to the channel: the address itself is the secret.
    env = clean_env({"SLACK_WEBHOOK_URL": "https://hooks.example/services/x", "DOCS_URL": "https://example.org/a"})
    assert env == {"DOCS_URL": "https://example.org/a"}


@pytest.mark.skipif(sandbox_kind() != "sandbox-exec", reason="macOS only")
def test_macos_sandbox_cannot_start_programs_outside_itself(ctx: Context) -> None:
    # `open` asks the system to start a program, which would then run outside the sandbox.
    _, out = run_command(ctx, "open -g -a Calculator 2>&1; echo rc=$?")
    assert "rc=0" not in out, out
    _, out = run_command(ctx, "osascript -e 'tell application \"Finder\" to return count of windows' 2>&1; echo rc=$?")
    assert "rc=0" not in out, out


def test_linux_sandbox_has_its_own_session_and_process_list(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("agent_harness.tools.shell.sandbox_kind", lambda: "bwrap")
    argv = sandbox_command("true", tmp_path, (tmp_path,), tmp_path, False)
    assert {"--new-session", "--unshare-pid", "--unshare-net", "--die-with-parent"} <= set(argv)
    assert "--unshare-net" not in sandbox_command("true", tmp_path, (tmp_path,), tmp_path, True)


@pytest.mark.skipif(sandbox_kind() != "bwrap", reason="Linux only")
def test_linux_sandbox_cannot_see_the_harness_process(ctx: Context, monkeypatch: pytest.MonkeyPatch) -> None:
    # A name that is not passed on to the command: it can only be seen by reading the harness's own process.
    monkeypatch.setenv("PROBE_TOKEN", "visible-in-parent")
    _, out = run_command(ctx, "cat /proc/*/environ 2>/dev/null | tr '\\0' '\\n' | grep -c visible-in-parent; ls /proc | grep -c '^[0-9]'")
    assert out.splitlines()[0] == "0", out
