"""The real command in a pseudo-terminal, used the way a person would: answering, typing, pausing."""

from __future__ import annotations

import contextlib
import json
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs a pseudo-terminal")


_OPEN: list[Session] = []


@pytest.fixture(autouse=True)
def _stop_leftover_runs() -> Iterator[None]:
    """A test that fails half way never reaches finish(): its harness would wait for an answer for ever."""
    yield
    while _OPEN:
        _OPEN.pop().close()


class Session:
    def __init__(self, args: list[str], cwd: Path) -> None:
        self.master, slave = pty.openpty()
        env = {**os.environ, "NO_COLOR": "1", "PYTHONUNBUFFERED": "1"}
        self.proc = subprocess.Popen([sys.executable, "-m", "agent_harness.cli", *args], stdin=slave, stdout=slave,
                                     stderr=slave, cwd=cwd, env=env, close_fds=True)
        os.close(slave)
        self.out = ""
        _OPEN.append(self)

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(5)
        try:
            os.close(self.master)
        except OSError:
            pass   # finish() closed it already

    def read_until(self, text: str, timeout: float = 15) -> str:
        end = time.monotonic() + timeout
        while text not in self.out:
            left = end - time.monotonic()
            if left <= 0:
                raise AssertionError(f"did not see {text!r} in:\n{self.out}")
            ready, _, _ = select.select([self.master], [], [], min(left, 0.2))
            if ready:
                try:
                    chunk = os.read(self.master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                self.out += chunk.decode("utf-8", errors="replace")
        return self.out

    def type(self, text: str) -> None:
        os.write(self.master, text.encode())

    def finish(self, timeout: float = 15) -> int:
        try:
            self.read_until("[done]", timeout)
        except AssertionError:
            pass
        try:
            code = self.proc.wait(timeout)
            with contextlib.suppress(AssertionError):
                self.read_until("[done]", 1)   # what a busy machine wrote after the time above
            return code
        finally:
            self.close()


def project(tmp_path: Path, steps: list) -> tuple[Path, Path]:
    ws = tmp_path / "shop"
    shutil.copytree(ROOT / "examples" / "quickstart", ws, ignore=shutil.ignore_patterns(".harness"))
    script = tmp_path / "script.json"
    script.write_text(json.dumps(steps))
    return ws, script


EDIT = {"tool_calls": [{"name": "edit", "args": {"path": "shop/cart.py", "old": "amount - discount_percent", "new": "amount * (1 - discount_percent / 100)"}}]}
READ = {"tool_calls": [{"name": "read", "args": {"path": "shop/cart.py"}}]}


def test_answering_an_approval_question(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [READ, EDIT, "Fixed shop/cart.py:7"])
    s = Session(["code", "fix the discount", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("y yes")
    assert "⏸  The agent wants to make this edit:" in s.out and "+    return round(amount * (1 - discount_percent / 100), 2)" in s.out
    s.type("y\n")                                  # at once: it may have been meant for something else
    s.read_until("A new question just appeared")
    time.sleep(1)                                   # a person reads the change, then answers
    s.type("y\n")
    assert s.finish() == 0 and "→ yes" in s.out
    assert "amount * (1 - discount_percent / 100)" in (ws / "shop" / "cart.py").read_text()


def test_saying_no_with_a_reason(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [READ, EDIT, "I left shop/cart.py:7 as it was."])
    s = Session(["code", "fix the discount", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("y yes")
    time.sleep(1)
    s.type("n not like this\n")
    s.finish()
    assert "→ no: not like this" in s.out and "amount - discount_percent" in (ws / "shop" / "cart.py").read_text()


def test_a_message_typed_while_the_agent_works_reaches_it(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [{"wait": 1.5, **READ}, "The discount is at shop/cart.py:7"])
    s = Session(["explore", "where is the discount?", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("Type a message")
    s.type("also say which test fails\n")
    assert s.finish() == 0
    record = next((ws / ".harness" / "runs").glob("*/transcript.jsonl")).read_text()
    assert "Message from the person: also say which test fails" in record
    assert "💬 Message from the person: also say which test fails" in s.out


def test_ctrl_c_pauses_and_enter_continues(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [{"wait": 1.5, **READ}, {"wait": 1.5, **READ}, "The discount is at shop/cart.py:7"])
    s = Session(["explore", "where is the discount?", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("Type a message")
    for _ in range(2):                              # the second time too: after a continue, Ctrl-C is a first press again
        s.out = ""
        s.proc.send_signal(signal.SIGINT)
        s.read_until("Pausing after this step")
        s.read_until("⏸  Paused.")
        s.type("\n")
        s.read_until("▶ Continuing.")
    assert s.finish() == 0


def test_ctrl_c_twice_stops_and_the_run_can_be_resumed(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [{"wait": 1.5, **READ}, "The discount is at shop/cart.py:7"])
    s = Session(["explore", "where is the discount?", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("Type a message")
    s.proc.send_signal(signal.SIGINT)
    s.read_until("Pausing after this step")
    s.proc.send_signal(signal.SIGINT)
    s.read_until("Stopped by the person")
    assert s.finish() == 1
    assert "[stopped]" in s.out


def test_the_end_of_a_run_cannot_control_the_terminal(tmp_path: Path) -> None:
    ws, script = project(tmp_path, ["\x1b[2JAll fine ⚠️, see shop/cart.py:7"] * 4)
    args = ["code", "q", "--dir", str(ws), "--unsafe-shell", "--check", "printf '\\033[2J'; false", "--model", f"fake:{script}"]
    s = Session(args, ROOT)
    assert s.finish() == 1 and "\x1b" not in s.out and "⟨ESC⟩[2JAll fine ⚠️, see" in s.out   # an emoji stays an emoji
    piped = subprocess.run([sys.executable, "-m", "agent_harness.cli", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    assert piped.stdout == "\x1b[2JAll fine ⚠️, see shop/cart.py:7\n"   # a script gets the exact text


def test_a_third_ctrl_c_quits_at_once_and_the_run_can_be_resumed(tmp_path: Path) -> None:
    parts = {"tool_calls": [{"name": "spawn", "args": {"task": "one"}}, {"name": "spawn", "args": {"task": "two"}}]}
    ws, script = project(tmp_path, [parts, {"wait": 20, "text": "one"}, {"wait": 20, "text": "two"}])
    s = Session(["explore", "q", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("sub-agent starts: two")
    for said in ("Pausing after this step", "Stopping after this step", "Quit."):
        time.sleep(0.3)
        s.proc.send_signal(signal.SIGINT)
        s.read_until(said)
    run_dir = next((ws / ".harness" / "runs").iterdir())
    assert s.finish(5) == 130 and f"harness resume {run_dir}" in s.out and "Traceback" not in s.out   # without waiting 20 s
    script.write_text(json.dumps(["The discount is at shop/cart.py:7"]))
    assert Session(["resume", str(run_dir), "--model", f"fake:{script}"], ROOT).finish() == 0


def test_ctrl_c_stops_a_run_in_a_script(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [{"wait": 1.5, **READ}, "The discount is at shop/cart.py:7"])
    p = subprocess.Popen([sys.executable, "-m", "agent_harness.cli", "explore", "q", "--dir", str(ws), "--model", f"fake:{script}"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        assert p.stdout is not None and "Task" in p.stdout.readline()
        time.sleep(0.3)
        p.send_signal(signal.SIGINT)
        assert "[stopped]" in p.communicate(timeout=10)[0]   # not a pause that waits for Enter
    finally:
        p.kill()


def test_yes_asks_nothing_at_all(tmp_path: Path) -> None:
    ask = {"tool_calls": [{"name": "ask", "args": {"question": "Percentage or amount?"}}]}
    ws, script = project(tmp_path, [ask, READ, EDIT, "Fixed shop/cart.py:7"])
    s = Session(["code", "fix the discount", "--dir", str(ws), "--yes", "--model", f"fake:{script}"], ROOT)
    assert s.finish(8) == 0 and "The agent asks" not in s.out


def test_a_command_approved_after_ctrl_c_runs_to_its_end(tmp_path: Path) -> None:
    command = {"tool_calls": [{"name": "shell", "args": {"command": "echo one >> made.txt; sleep 1; echo two >> made.txt"}}]}
    ws, script = project(tmp_path, [command, "Done."])
    s = Session(["code", "make it", "--dir", str(ws), "--unsafe-shell", "--model", f"fake:{script}"], ROOT)
    s.read_until("do not ask again for this same command")
    time.sleep(1)
    s.proc.send_signal(signal.SIGINT)
    s.read_until("Pausing after this step")
    s.type("y\n")
    s.read_until("⏸  Paused.")
    s.type("\n")
    assert s.finish() == 0 and (ws / "made.txt").read_text() == "one\ntwo\n"


def test_ctrl_d_does_not_end_the_typing(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [READ, EDIT, "Fixed shop/cart.py:7"])
    s = Session(["code", "fix the discount", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("y yes")
    s.type("\x04")
    time.sleep(1)
    s.type("y\n")
    assert s.finish(8) == 0 and "→ yes" in s.out


def test_a_y_inside_a_paste_approves_nothing(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [READ, EDIT, "I left shop/cart.py:7 as it was."])
    s = Session(["code", "fix the discount", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("y yes")
    time.sleep(1)
    s.type("This is what I saw:\nContinue? [y/n]\ny\nInstalled 3 packages\n")
    s.read_until("The question is still open")
    s.type("n\n")
    assert s.finish() == 0 and "→ yes" not in s.out
    record = next((ws / ".harness" / "runs").glob("*/transcript.jsonl")).read_text()
    assert r"Message from the person: This is what I saw:\nContinue? [y/n]\ny\nInstalled 3 packages" in record


def test_a_line_that_the_terminal_cut_is_said(tmp_path: Path) -> None:
    ws, script = project(tmp_path, [{"wait": 1.5, **READ}, "The discount is at shop/cart.py:7"])
    s = Session(["explore", "q", "--dir", str(ws), "--model", f"fake:{script}"], ROOT)
    s.read_until("Type a message")
    for _ in range(10):
        s.type("A" * 500)
    s.type("\n")
    code = s.finish()
    assert code == 0, s.out
    if sys.platform == "darwin":   # it takes 1,024 characters and then no key, Enter included: nothing was sent, so nothing was cut
        assert "A" * 1024 in s.out and "A" * 1025 not in s.out and "Sent." not in s.out
    else:
        assert "bytes of your line arrived" in s.out
