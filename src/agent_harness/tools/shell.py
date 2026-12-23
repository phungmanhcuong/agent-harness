"""The shell tool, and the sandbox it runs in.

A shell cannot be kept inside a folder by checking its command text, so the command runs under
the operating system's sandbox: macOS `sandbox-exec`, Linux `bwrap`. Writes are allowed only in
the write folders and a private temp folder; the network is off unless the run allows it.
Without a sandbox the tool refuses to run, unless the run was started with unsafe_shell.
"""

from __future__ import annotations

import functools
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from ..workspace import outside_program
from . import SHELL, Context, Tool, ToolError, params

DEFAULT_TIMEOUT = 120
MAX_TIMEOUT = 600
CHECK_TIMEOUT = 600   # for the check command
MAX_OUTPUT = 30_000
# Variables with these words in the name are not passed to the command.
SECRET_WORDS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "PASS", "CREDENTIAL", "COOKIE", "SESSION", "DSN", "WEBHOOK")
SECRET_NAME = re.compile(r"AUTH(?!OR(?:_|$))|_PWD$|^(NETRC|KUBECONFIG|DOCKER_CONFIG)$")   # GIT_AUTHOR_NAME stays; AUTHORIZATION goes
SECRET_PREFIXES = ("AWS_", "GH_", "GITHUB_", "GITLAB_", "ANTHROPIC_", "OPENAI_", "OPENROUTER_", "GOOGLE_", "AZURE_", "SSH_")
# Read access to these is denied inside the sandbox (best effort; the home folder as a whole stays readable).
SECRET_PATHS = (".ssh", ".aws", ".gnupg", ".netrc", ".zshrc", ".zshenv", ".zprofile", ".bashrc", ".bash_profile",
                ".profile", ".config/gh", ".config/gcloud", ".claude", ".claude.json", ".docker/config.json",
                ".npmrc", ".pypirc", ".kube", ".git-credentials", "Library/Keychains", "Library/Cookies",
                ".config/git/credentials", ".azure", ".terraform.d/credentials.tfrc.json", ".cargo/credentials.toml", ".cargo/credentials",
                ".pgpass", ".codex", ".gemini", ".cache/huggingface/token", ".cache/huggingface/stored_tokens",
                ".local/share/uv/credentials", ".config/containers/auth.json")


_URL_WITH_PASSWORD = re.compile(r"://[^/@\s]+@")   # user:password@ or token@ before the host


def clean_env(env: dict[str, str]) -> dict[str, str]:
    """The environment for a command: no secrets, and not the harness's own Python environment
    (with `uv run harness ...` the project's `pytest` would otherwise be the harness's)."""
    own = os.path.realpath(sys.prefix)
    own_venv = bool(env.get("VIRTUAL_ENV")) and os.path.realpath(env["VIRTUAL_ENV"]) == own
    out = {}
    for k, v in env.items():
        up = k.upper()
        if any(w in up for w in SECRET_WORDS) or SECRET_NAME.search(up) or up.startswith(SECRET_PREFIXES) or _URL_WITH_PASSWORD.search(v):
            continue
        if own_venv and up in ("VIRTUAL_ENV", "UV_RUN_RECURSION_DEPTH", "UV_INTERNAL__PARENT_INTERPRETER"):
            continue
        if up == "PATH" and own_venv:
            v = os.pathsep.join(p for p in v.split(os.pathsep) if os.path.realpath(p) != os.path.join(own, "bin"))
        out[k] = v
    return out


def sandbox_trial(platform: str) -> tuple[str, list[str]]:
    """(name, a harmless command) that shows whether the sandbox works here. It uses the same options
    as a real command, so "works" in the trial means "works" later."""
    if platform == "darwin":
        return "sandbox-exec", ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"]
    if platform.startswith("linux"):
        return "bwrap", ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--unshare-pid", "--proc", "/proc", "--unshare-ipc",
                         "--new-session", "--die-with-parent", "--tmpfs", "/tmp", "--tmpfs", "/var/tmp", "--tmpfs", "/run", "--unshare-net", "true"]
    return "", []


@functools.lru_cache(maxsize=1)
def sandbox_kind() -> str:
    """Which sandbox works here: "sandbox-exec", "bwrap" or "" (none). Found once by a trial run,
    because an installed bwrap can still be blocked by the system's own rules."""
    name, argv = sandbox_trial(sys.platform)
    if not name or not shutil.which(name):
        return ""
    try:
        ok = subprocess.run(argv, capture_output=True, timeout=10, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    return name if ok else ""


def sandbox_program(root: Path) -> str | None:
    """The full path of the sandbox program. ToolError when the first one on the PATH is in the project."""
    name = sandbox_trial(sys.platform)[0]
    program = outside_program(name, root)
    if program != shutil.which(name):
        raise ToolError(f"the {name} found first on the PATH is inside the project, where the agent can write, so the shell tool "
                        "is off. Take that folder off the PATH.")
    return program


def _git_dirs(root: Path, limit: int = 200) -> list[Path]:
    """The .git folders (or files) and the .harness folders under root, the top ones first. bwrap protects by mounting, so
    they must be listed. A .harness that is a link is left out: bwrap cannot mount onto a link."""
    found: list[Path] = []
    for folder, dirs, files in os.walk(root):
        for name in [*dirs, *files]:
            if name.casefold() == ".git" or (name.casefold() == ".harness" and not (Path(folder) / name).is_symlink()):
                found.append(Path(folder) / name)
        dirs[:] = [d for d in dirs if d.casefold() not in (".git", ".harness") and d != "__pycache__"]
        if len(found) >= limit:
            break
    return found[:limit]


def _secret_paths(home: Path) -> list[Path]:
    """The secret locations, and where they really are when they are links (dotfiles kept in another folder)."""
    out: list[Path] = []
    for s in SECRET_PATHS:
        p = home / s
        for x in (p, Path(os.path.realpath(p))):
            if x not in out:
                out.append(x)
    return out


def _q(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _resolver() -> Path | None:
    """The file under /run that /etc/resolv.conf points to, if it does: name lookups need it."""
    real = Path(os.path.realpath("/etc/resolv.conf"))
    return real if real.is_file() and Path("/run") in real.parents else None


def sandbox_command(command: str, cwd: Path, write_roots: tuple[Path, ...], tmp: Path, net: bool, run_dir: Path | None = None) -> list[str]:
    """The argv that runs `command` in the sandbox. Raises ToolError when there is none."""
    kind = sandbox_kind()
    home = Path.home()
    if kind == "sandbox-exec":
        rules = ["(version 1)", "(allow default)", "(deny file-write*)"]
        for w in (*write_roots, tmp):
            rules.append(f"(allow file-write* (subpath {_q(w)}))")
        rules.append('(allow file-write* (literal "/dev/null") (literal "/dev/tty") (literal "/dev/dtracehelper"))')
        for w in write_roots:
            rules.append(f"(deny file-write* (subpath {_q(w / '.harness')}))")
        # In any letter case, also before the folder exists (.HARNESS is .harness on a disk that ignores case).
        rules.append('(deny file-write* (regex #"/\\.[hH][aA][rR][nN][eE][sS][sS](/|$)"))')
        # .git at any depth and in any letter case: a vendored repository or a submodule has hooks too.
        rules.append('(deny file-write* (regex #"/\\.[gG][iI][tT](/|$)"))')
        for p in _secret_paths(home):
            rules.append(f"(deny file-read* (subpath {_q(p)}))")
        # Asking the system to start a program (open, launchd jobs, AppleEvents to other programs) would
        # run it outside this sandbox; asking it to store a preference would write outside the write
        # folders. The keychain is closed as well.
        rules += [
            "(deny lsopen)", "(deny job-creation)", "(deny appleevent-send)", "(deny user-preference-write)",
            "(deny signal)", "(allow signal (target same-sandbox))",   # it may stop its own children, nobody else's
            '(deny mach-lookup (global-name "com.apple.coreservices.launchservicesd") (global-name "com.apple.lsd.open")'
            ' (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd"))',
        ]
        # The records of other runs are not readable; the run's own folder (large tool results) is.
        rules.append(f"(deny file-read* (subpath {_q(cwd / '.harness' / 'runs')}))")
        rules.append('(deny file-read* (regex #"/\\.[hH][aA][rR][nN][eE][sS][sS]/[rR][uU][nN][sS](/|$)"))')   # also of a project below this one
        if run_dir is not None:
            rules.append(f"(allow file-read* (subpath {_q(run_dir)}))")
        if not net:
            rules.append("(deny network*)")
        else:
            # With the network on, local sockets of other programs (an SSH agent, a container service) stay
            # closed; the one for name lookups is needed.
            rules.append("(deny network-outbound (remote unix-socket))")
            rules.append('(allow network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))')
        return ["sandbox-exec", "-p", "\n".join(rules), "/bin/sh", "-c", command]
    if kind == "bwrap":
        # --new-session: no access to the caller's terminal. --unshare-pid with a fresh /proc: the harness
        # process and its environment are not visible.
        argv = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--unshare-pid", "--proc", "/proc",
                "--unshare-ipc", "--new-session", "--die-with-parent",
                # Empty folders of its own instead of the system's: builds can write to /tmp, and sockets of
                # other programs under /run and /tmp (a container service, the desktop session) are not there.
                "--tmpfs", "/tmp", "--tmpfs", "/var/tmp", "--tmpfs", "/run"]
        resolver = _resolver() if net else None
        if resolver is not None:
            argv += ["--ro-bind", str(resolver), str(resolver)]   # name lookups need this one file, not its folder
        above = [p for p in _secret_paths(home) if p in cwd.parents]   # the project lies in one (~/.codex/worktrees/...): hide the rest of it
        for p in above:
            argv += ["--tmpfs", str(p)]
        argv += ["--ro-bind", str(cwd), str(cwd)]   # the workspace may lie under one of the folders just emptied
        for w in (*write_roots, tmp):
            argv += ["--bind", str(w), str(w)]
        for w in write_roots:
            for g in dict.fromkeys([w / ".harness", *_git_dirs(w)]):
                if g.exists():
                    argv += ["--ro-bind", str(g), str(g)]
                if g.name.casefold() == ".harness" and (g / "runs").is_dir() and not (g / "runs").is_symlink():
                    argv += ["--tmpfs", str(g / "runs")]   # records, also those of a project below this one
        # The records of other runs are not readable; the run's own folder (large tool results) is.
        if (cwd / ".harness" / "runs").is_dir():
            argv += ["--tmpfs", str(cwd / ".harness" / "runs")]
            if run_dir is not None and run_dir.is_dir():
                argv += ["--ro-bind", str(run_dir), str(run_dir)]
        for p in _secret_paths(home):
            if os.path.realpath(p) != str(p) or p in above:
                continue   # bwrap cannot mount onto or below a link; the real path is in the list as well
            if p.is_dir():
                argv += ["--tmpfs", str(p)]
            elif p.exists():
                argv += ["--ro-bind", "/dev/null", str(p)]
        if not net:
            argv.append("--unshare-net")
        return [*argv, "--chdir", str(cwd), "/bin/sh", "-c", command]
    raise ToolError(
        "no sandbox on this system (macOS sandbox-exec or Linux bwrap), so the shell tool is off. "
        "Start the run with unsafe_shell (--unsafe-shell) to run commands without one."
    )


def _cut(text: str, omitted: int = 0) -> str:
    """The two ends of a long output. `omitted` is what was already left out before `text` was read."""
    if len(text) <= MAX_OUTPUT and not omitted:
        return text
    half = MAX_OUTPUT // 2
    return f"{text[:half]}\n[... {max(0, len(text) - MAX_OUTPUT) + omitted} characters cut ...]\n{text[-half:]}"


def run_command(ctx: Context, command: str, timeout: int = DEFAULT_TIMEOUT) -> tuple[int | None, str]:
    """Run one command in the workspace. Returns (exit code or None on timeout, output)."""
    ws = ctx.workspace
    tmp = Path(tempfile.mkdtemp(prefix="harness-"))
    try:
        if ctx.options.get("unsafe_shell"):
            argv = ["/bin/sh", "-c", command]
        else:
            program = sandbox_program(ws.root)   # nothing starts one in the project, not even the trial run
            argv = sandbox_command(command, ws.root, ws.write_roots, Path(os.path.realpath(tmp)), bool(ctx.options.get("net")), ws.run_dir)
            argv[0] = program or argv[0]
        env = clean_env(dict(os.environ))
        env.update({"TMPDIR": str(tmp), "HARNESS": "1"})
        if not ctx.options.get("unsafe_shell") and ws.root not in Path(os.path.realpath(env.get("UV_CACHE_DIR") or "/")).parents:
            env["UV_CACHE_DIR"] = str(tmp / "uv-cache")   # uv stops when it cannot write its cache, and the home folder is closed
        # Output goes to a file, not a pipe: a child that outlives the command cannot hold the tool by
        # keeping a pipe open, and a flood of output does not sit in memory.
        with tempfile.TemporaryFile() as out:
            proc = subprocess.Popen(argv, cwd=ws.root, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
            # Wait in small steps, so that a person's Ctrl-C (ctx.cancel) stops the command at once.
            deadline = time.monotonic() + timeout
            code: int | None = None
            cancelled = False
            while True:
                try:
                    code = proc.wait(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    if ctx.cancel.is_set():
                        cancelled = True
                        break
                    if time.monotonic() >= deadline:
                        break
            # The whole process group, also after a normal end: a background child must not live on.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            size = out.seek(0, os.SEEK_END)
            out.seek(0)
            omitted = 0
            if size <= 2 * MAX_OUTPUT * 4:
                raw = out.read()
            else:  # only the two ends are needed
                head = out.read(MAX_OUTPUT * 4)
                out.seek(size - MAX_OUTPUT * 4)
                raw = head + out.read()
                omitted = size - len(raw)
        text = _cut(raw.decode("utf-8", errors="replace"), omitted)
        if cancelled:
            text += "\n[cancelled by the person]"
        return code, text
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _shell(ctx: Context, a: dict[str, Any]) -> str:
    command = a["command"]
    if not command.strip():
        raise ToolError("empty command")
    timeout = min(MAX_TIMEOUT, max(1, int(a.get("timeout", DEFAULT_TIMEOUT))))
    code, out = run_command(ctx, command, timeout)
    if code is None and out.endswith("[cancelled by the person]"):
        raise ToolError(f"the person cancelled this command\n{out}")
    if code is None:
        raise ToolError(f"timed out after {timeout} s and was stopped\n{out}")
    body = out if out.strip() else "(no output)"
    if code != 0:
        raise ToolError(f"exit code {code}\n{body}")
    return body


SHELL_TOOL = Tool(
    "shell", SHELL,
    f"Run a shell command in the workspace folder. Sandboxed: files outside the workspace cannot be written, "
    f"and there is no network unless the run allows it. Default timeout {DEFAULT_TIMEOUT} s, at most {MAX_TIMEOUT} s. "
    "Not interactive: no input can be typed.",
    params(("command",), command=("string", "The command line"), timeout=("integer", "Seconds before the command is stopped")),
    _shell,
)
