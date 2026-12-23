"""Command line: harness explore|research|code "task", and harness resume RUN_DIR."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shlex
import signal
import sys
import time
from collections.abc import Callable, Iterator
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from .checkpoints import CheckpointError, describe, undo
from .inbox import Inbox
from .lessons import USABLE_WITHOUT_APPROVAL, problem_of, store_for
from .loop import DONE, TOKEN_LIMIT, Agent, Config, Result
from .messages import Reply, ToolCall
from .model import FakeModel, Model, ModelError
from .modes import MODES, REPORT_NAME, warnings
from .transcript import Listener, load
from .ui.input import TerminalInput, start_reader, visible
from .ui.terminal import TerminalView, follow
from .ui.web import WebPage


def fake_from_file(path: str) -> FakeModel:
    """A script for offline runs: a JSON list; each step is a text, or {"text": ..., "tool_calls": [{"name":..., "args":...}]}."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("the top level must be a list of steps")
        steps: list[Reply | str | Callable[[object], Reply]] = []
        for n, s in enumerate(data, 1):
            if isinstance(s, str):
                steps.append(s)
            elif isinstance(s, dict):
                reply = Reply(str(s.get("text", "")), tuple(ToolCall("", str(c["name"]), dict(c.get("args", {}))) for c in s.get("tool_calls", [])))
                wait = float(s.get("wait", 0))
                steps.append(_after(wait, reply) if wait > 0 else reply)
            else:
                raise ValueError(f"step {n} is neither a text nor an object")
    except (OSError, KeyError, TypeError, AttributeError, ValueError) as e:
        raise ValueError(f"bad model script {path}: {type(e).__name__}: {e}") from e
    return FakeModel(steps)


def _after(seconds: float, reply: Reply) -> Callable[[object], Reply]:
    """A scripted step that takes a while, as a real model does (used to test typing while the agent works)."""
    def step(_: object) -> Reply:
        time.sleep(seconds)
        return reply
    return step


def make_model(name: str, allow_api_key: bool) -> Model:
    if name.startswith("fake:"):
        return fake_from_file(name[5:])
    if find_spec("claude_agent_sdk") is None:
        raise ModelError("the Claude client is not installed. In the repository: uv sync --extra claude. "
                         'For a harness command on your path: uv tool install ".[claude]"')
    from .claude_sdk import ClaudeSDKModel

    return ClaudeSDKModel(None if name == "claude" else name, allow_api_key=allow_api_key)


def _common(p: argparse.ArgumentParser, resume: bool = False) -> None:
    p.add_argument("--model", default="claude", help="'claude' (the Claude Code default), a Claude model id, or fake:SCRIPT.json")
    p.add_argument("--allow-api-key", action="store_true", help="run even when ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL or a CLAUDE_CODE_USE_* switch is set (calls then do not go through the Claude Code login)")
    kept = "; default: the value in the run's record" if resume else ""
    p.add_argument("--max-turns", type=int, default=None,
                   help="model calls before the run stops" + (f", counted from this resume{kept}" if resume else " (default 50)"))
    shown = p.add_mutually_exclusive_group()
    shown.add_argument("--quiet", action="store_true", help="do not show the steps while the agent works; only the result and what needs you")
    shown.add_argument("--verbose", action="store_true", help="show the steps and the result of every tool call (its first 2,000 characters)")
    p.add_argument("--max-tokens", type=int, default=None, help="token limit for the whole run, sub-agents and earlier parts of a resumed run included" + (kept if resume else " (default 3,000,000)"))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="harness", description="A small agent harness with three modes: explore, research, code.")
    sub = p.add_subparsers(dest="command", required=True)
    for mode in MODES:
        m = sub.add_parser(mode, help={"explore": "answer a question about a code base (read-only)",
                                       "research": "answer a question from web sources, as a report with checked citations",
                                       "code": "change code in a folder, inside a sandbox"}[mode])
        m.add_argument("task")
        m.add_argument("--dir", default=".", help="the workspace folder (default: the current folder)")
        m.add_argument("--no-lessons", action="store_true", help="do not use or write lessons from earlier runs")
        m.add_argument("--lessons-read-only", action="store_true", help="use lessons from earlier runs, but write no new ones")
        m.add_argument("--use-unapproved-lessons", action="store_true",
                       help="also use lessons built on outside text (command output, web pages) that nobody approved yet")
        m.add_argument("--web", action="store_true", help="also show the run on a web page on this computer, where you can approve and send messages")
        _common(m)
        if mode == "research":
            m.add_argument("--out", default="", help="folder that gets the report file report.md (default: <dir>/reports/<run>)")
            m.add_argument("--read-workspace", action="store_true",
                           help="let the agent read the files in --dir (off by default: web pages are untrusted, and what it can read it can leak)")
        if mode == "code":
            m.add_argument("--check", default="", type=str.strip, help="a command that must exit with 0 before the run counts as done, e.g. 'pytest -q'")
            m.add_argument("--net", action="store_true", help="allow the shell to use the network")
            m.add_argument("--unsafe-shell", action="store_true", help="run shell commands without a sandbox")
            m.add_argument("--yes", action="store_true", help="do not ask before edits, new files and commands (the default without a terminal and without --web)")
    r = sub.add_parser("resume", help="continue an interrupted run")
    r.add_argument("run_dir")
    _common(r, resume=True)
    s = sub.add_parser("say", help="send a message to a running agent, or ask it to stop")
    s.add_argument("run_dir")
    s.add_argument("text", nargs="?", default="", help="the message")
    s.add_argument("--stop", action="store_true", help="ask the run to stop after the step in progress")
    ls = sub.add_parser("lessons", help="see and manage the lessons learned in a project")
    ls.add_argument("action", choices=("list", "show", "approve", "retire", "delete"))
    ls.add_argument("lesson", nargs="?", default="", help="the lesson id, such as L3 (not for list)")
    ls.add_argument("--dir", default=".", help="the project (default: the current folder)")
    wb = sub.add_parser("web", help="show a run on a web page on this computer, until you press Ctrl-C")
    wb.add_argument("run_dir")
    u = sub.add_parser("undo", help="put back every file a code run changed, as it was before the run")
    u.add_argument("run_dir")
    u.add_argument("--force", action="store_true",
                   help="undo although someone else changed the run's files too (those changes are lost), the run was cut off during a step, "
                        "its snapshots stopped, or something that is not the run's would be deleted")
    w = sub.add_parser("watch", help="follow a run from another terminal, from its start until it ends")
    w.add_argument("run_dir")
    w.add_argument("--verbose", action="store_true", help="also show the result of every tool call (its first 2,000 characters)")
    return p


def no_reader() -> None:
    """Whoever read our output has gone (`| head`). That is no error, but without this Python prints one when it ends."""
    os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


STEERS = re.compile("\r(?!\n)|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")   # control and direction characters


def report(result: Result, config: Config, no_snapshots: str = "") -> None:
    # On a terminal the model's text must not move the cursor or turn words around. A file or a pipe gets the exact text.
    answer = STEERS.sub(lambda m: visible(m[0]), result.answer) if sys.stdout and sys.stdout.isatty() else result.answer
    try:
        print(answer, flush=True)   # before the lines on standard error, so they arrive in this order
    except BrokenPipeError:
        no_reader()                 # the summary below still comes
    u = result.usage

    def say(text: str) -> None:   # a file name or the output of the check can hold such characters too
        print(visible(text), file=sys.stderr)

    cost = f", about ${u.cost_usd:.2f} at API prices" if u.cost_usd else ""
    say(f"\n[{result.status}] {u.seconds:.0f} s, {u.model_calls} model calls, {u.tool_calls} tool calls, {u.tokens} tokens{cost}, "
        f"{u.compactions} compactions. Run folder: {result.run_dir}")
    if config.mode == "code":
        if result.changes is not None:
            say(f"  Changed: {describe(result.changes[:20])}{f' and {len(result.changes) - 20} more' if len(result.changes) > 20 else ''}")
            paths = [c["path"] for c in result.changes]
            if result.repositories:
                say(f"  Not tracked: {', '.join(result.repositories)} (a separate repository inside the project)")
            by_tools = sorted(set(result.changed) - set(paths))
            uncovered = by_tools + sorted(set(result.ignored) - set(by_tools))
            if uncovered:
                more = f" and {len(uncovered) - 8} more" if len(uncovered) > 8 else ""
                say(f"  Also changed, not covered by undo: {', '.join(uncovered[:8])}{more} (git ignores them, or they are inside another "
                    "repository)")
                paths += by_tools
            if result.changes:
                say(f"  Undo all changes of this run: harness undo {shlex.quote(str(result.run_dir))}")
        else:
            say(f"  Files changed by edit and write: {', '.join(result.changed) or 'none'}. Changes made by shell commands are not "
                f"tracked (no snapshots: {no_snapshots or 'the reason is not known'}); look at the diff.")
            paths = list(result.changed)
        for warning in warnings(config.check, paths):
            say(f"  {warning}")
        if config.check and result.ok:
            say(f"  The check `{config.check}` ended with exit code 0. Its last lines:")
            for line in [x.strip() for x in result.check_output.split("\n") if x.strip()][-3:] or ["(no output)"]:
                say(f"    {line[:160]}")
    file = Path(config.report_dir) / REPORT_NAME
    if config.mode == "research" and file.is_file():
        say(f"  Report: {file} (" + ("the check was on this file; of the answer above only the URLs were checked)" if result.ok
                                     else "it has not passed the check)"))
    for problem in result.problems:
        say(f"  - {problem}")


@contextlib.contextmanager
def talking(agent: Agent, view: TerminalView, someone_there: bool, can_continue: bool, same: str = "") -> Iterator[None]:
    """While the agent works: lines typed in the terminal go to its inbox, and Ctrl-C pauses (once), stops (twice)
    or quits at once (three times)."""
    inbox = agent.inbox
    if inbox is None:
        yield
        return
    if someone_there:
        start_reader(sys.stdin, TerminalInput(inbox.post, lambda: agent.pending, lambda: agent.paused,
                                              lambda text: view.note(text)).handle)
        view.hint = "   (Type a message and press Enter to send it to the agent. Ctrl-C pauses.)"
    presses: list[float] = [] if can_continue else [0.0]   # nobody could end a pause: the first Ctrl-C stops the run

    def on_interrupt(signum: int, frame: Any) -> None:
        if can_continue and not (agent._pause_requested.is_set() or agent._stop_requested.is_set()):
            presses.clear()   # the run went on after the last pause: this press is a first one again
        try:
            interrupt(agent, presses, view.note)
        except KeyboardInterrupt:   # the third press. A normal exit would wait for the model calls of sub-agents
            view.note(f"⏹  Quit. The run can go on later: harness resume {shlex.quote(str(agent.run_dir))}{same}")
            os._exit(130)

    try:
        old = signal.signal(signal.SIGINT, on_interrupt)
    except ValueError:      # not the main thread (tests): no Ctrl-C handling
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, old)


def interrupt(agent: Agent, presses: list[float], note: Callable[[str], None]) -> None:
    """Ctrl-C: the first press pauses, the second stops, the third quits. The pause or stop is asked for before the
    running command is cancelled, so the harness never takes the cancel for a leftover one and clears it."""
    presses.append(time.monotonic())
    if len(presses) == 1:
        agent.pause()
        agent.ctx.cancel.set()          # a running command stops at once
        note("⏸  Pausing after this step (a running command is cancelled). Ctrl-C again stops the run.")
    elif len(presses) == 2:
        agent.stop()
        agent.ctx.cancel.set()
        note("⏹  Stopping after this step. Ctrl-C again quits at once.")
    else:
        raise KeyboardInterrupt


def lessons_command(action: str, lid: str, folder: Path) -> int:
    store = store_for(folder)
    if not folder.is_dir() and not store.path.exists():   # the lessons of a project that is gone can still be seen and deleted
        print(f"harness: not a folder: {folder}", file=sys.stderr)
        return 2
    if action == "list":
        rows = store.all()
        if not rows:
            print(f"No lessons yet for {store.workspace}.")
            return 0
        for x in rows:
            needs = " (needs approval)" if x["status"] == "new" and x.get("trust") not in USABLE_WITHOUT_APPROVAL else ""
            print(f"{x['id']}  {x['status']}{needs}  {x['mode']}  shown {x.get('shown', 0)}, done {x.get('done', 0)}, failed {x.get('failed', 0)}")
            print(f"      {visible(x['text'])}")
            if problem_of(x):
                print(f"      evidence: {visible(problem_of(x))}")
        print(f"\nStored in {store.path} (outside the project).")
        return 0
    lesson = store.get(lid)
    if lesson is None:
        what = f"no lesson {lid!r}" if lid else "which lesson? Give its id, such as L3"
        print(f"harness: {what} (project: {store.workspace}; `harness lessons list` shows its lessons)", file=sys.stderr)
        return 2
    if action == "show":
        print(visible(json.dumps(lesson, indent=2, ensure_ascii=False)))   # its evidence is outside text
    elif action == "delete":
        store.delete(lid)
        print(f"{lid} deleted.")
    else:
        store.set_status(lid, {"approve": "approved", "retire": "retired"}[action])
        print(f"{lid} is now {store.get(lid)['status']}.")  # type: ignore[index]
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        code = _main(argv)
        if sys.stdout:
            sys.stdout.flush()   # here, not when Python ends: whoever read it may be gone
        return code
    except BrokenPipeError:
        no_reader()
        return 0
    except KeyboardInterrupt:
        print("harness: interrupted", file=sys.stderr)
        return 130


def _main(argv: list[str] | None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):   # half an emoji, or an arrow in a pipe on Windows, is written as \u2192:
        sys.stdout.reconfigure(errors="backslashreplace")   # it must not end the command when the whole run is done
    a = parser().parse_args(argv)
    if hasattr(a, "run_dir") and not (Path(a.run_dir) / "transcript.jsonl").exists():
        print(f"harness: no run record in {a.run_dir} (a run folder is PROJECT/.harness/runs/NAME, as the end of each run names it)", file=sys.stderr)
        return 2
    if a.command == "say":
        if not a.text.strip() and not a.stop:
            print("harness: give a message, or --stop", file=sys.stderr)
            return 2
        box = Inbox(Path(a.run_dir) / "inbox.jsonl")
        if a.text.strip():
            box.post({"type": "message", "text": a.text.strip()})
        if a.stop:
            box.post({"type": "stop"})
        try:
            end = load(Path(a.run_dir) / "transcript.jsonl").end
        except ValueError:   # a damaged record: the run may still be going
            end = None
        if end is not None:
            who = "nobody reads messages to it any more" if end.get("status") == DONE else "the agent reads messages only after `harness resume`"
            print(f"harness: this run has already ended ({end.get('status')}); {who}", file=sys.stderr)
        return 0
    if a.command == "lessons":
        return lessons_command(a.action, a.lesson, Path(a.dir))
    if a.command == "web":
        page = WebPage(Path(a.run_dir))
        page.start()
        print(f"Open this address in your browser (it works only on this computer): {page.address}", flush=True)
        print("Press Ctrl-C to close the page. The run itself is not affected.", file=sys.stderr, flush=True)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            page.stop()
        return 0
    if a.command == "undo":
        try:
            print(undo(Path(a.run_dir), force=a.force))
        except (ValueError, OSError, CheckpointError) as e:
            print(f"harness: {e}", file=sys.stderr)
            return 2
        return 0
    if a.command == "watch":
        run_dir = Path(a.run_dir)
        try:
            follow(run_dir, TerminalView(sys.stdout, level="verbose" if a.verbose else "normal"))
        except KeyboardInterrupt:
            return 130
        except BrokenPipeError:
            no_reader()
        return 0
    same = ("" if a.model == "claude" else f" --model {shlex.quote(a.model)}") + (" --allow-api-key" if a.allow_api_key else "")   # the record keeps neither
    level = "quiet" if a.quiet else "verbose" if a.verbose else "normal"
    # The steps go to standard error, so standard output holds only the answer (for scripts and pipes).
    view = TerminalView(sys.stderr, level=level, show_end=False)
    listeners: list[Listener] = [view]
    at_terminal = sys.stdin.isatty()    # someone can answer questions typed in this terminal
    someone_there = at_terminal or bool(getattr(a, "web", False))   # ... or on the web page
    try:
        model = make_model(a.model, a.allow_api_key)
        changes = {k: v for k, v in (("max_turns", a.max_turns), ("max_tokens", a.max_tokens)) if v is not None}
        if a.command == "resume":
            # Who can answer is a fact of now, not of the record: it decides whether the agent gets the ask tool.
            agent = Agent.resume(model, a.run_dir, listeners=listeners, interactive=someone_there, **changes)
            config = agent.config
            # These come from the run's record, not from this command line: say so before anything runs.
            taken = [f"workspace {agent.ctx.workspace.root}", f"mode {config.mode}"]
            if config.check:
                taken.append(f"check command `{config.check}`")
            if config.unsafe_shell:
                taken.append("shell without a sandbox")
            if config.net:
                taken.append("network on")
            if config.read_workspace:
                taken.append("workspace readable")
            if config.mode == "research":
                taken.append(f"report folder {config.report_dir}")
            taken += [f"{k}={getattr(config, k)}" for k in ("max_turns", "max_tokens", "window", "check_rounds")]
            print(f"Resuming with the settings of the record: {', '.join(taken)}. Only resume a run folder you trust.", file=sys.stderr)
            agent.config.ask = config.mode == "code" and someone_there
            agent.ctx.options["ask"] = agent.config.ask
            go = agent.resume_run
        else:
            # --yes asks nothing, so the agent gets no ask tool either: its question would wait for someone who may have left.
            config = Config(mode=a.command, interactive=someone_there and not getattr(a, "yes", False), **changes)
            config.lessons = "off" if a.no_lessons else "read-only" if a.lessons_read_only else "on"
            config.use_unapproved_lessons = a.use_unapproved_lessons
            if a.command == "research":
                config.read_workspace = a.read_workspace
                if a.out:
                    config.report_dir = str(Path(a.out).resolve())
            if a.command == "code":
                config.check, config.net, config.unsafe_shell = a.check, a.net, a.unsafe_shell
                config.ask = someone_there and not a.yes
            agent = Agent(model, a.dir, config, listeners=listeners)
            task = a.task
            go = lambda: agent.run(task)  # noqa: E731
        live: WebPage | None = None
        if getattr(a, "web", False):
            live = WebPage(agent.run_dir)
            live.start()
            print(f"Watch and guide this run in your browser (on this computer only): {live.address}", file=sys.stderr, flush=True)
        try:
            with talking(agent, view, at_terminal, someone_there, same):
                result = go()
        finally:
            if live is not None:
                with contextlib.suppress(KeyboardInterrupt):   # the result is still to be printed
                    time.sleep(1.5)    # let the page receive the end of the run
                live.stop()
    except (ValueError, ModelError, OSError) as e:
        print(f"harness: {e}", file=sys.stderr)
        return 2
    # The agent's own settings: it has filled in the report folder.
    report(result, agent.config, agent.checkpoints.reason if agent.checkpoints else "")
    if not result.ok:
        limit = f" --max-tokens N   (more than the {result.usage.tokens:,} used so far)" if result.status == TOKEN_LIMIT else ""
        print(f"  To go on: harness resume {shlex.quote(str(result.run_dir))}{same}{limit}", file=sys.stderr)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
