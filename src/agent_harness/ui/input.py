"""What a person types while the agent works, and how text is made safe to show.

A typed line is an answer only when a question is open and the line is one of the answers: y, n, n <reason>, a (for
edits), s (for commands). Anything else is a message to the agent, and the question is shown again. So a sentence
that was being typed when a question appeared can never approve or refuse anything by accident.
"""

from __future__ import annotations

import select
import sys
import threading
import time
import unicodedata
from collections.abc import Callable
from typing import Any, TextIO

FILE_KINDS = ("edit", "write")


# Characters that show as nothing, or look like a plain space, though they are not one: the Unicode default-ignorable
# code points, blank "filler" letters and symbols, and spaces other than the ASCII one. Ordinary accent marks are not
# here: real languages need them.
_INVISIBLE = (set(range(0x180B, 0x1810)) | set(range(0xFE00, 0xFE10)) | set(range(0xE0100, 0xE01F0)) | set(range(0x1D173, 0x1D17B))
              | {0x034F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x3164, 0xFFA0, 0x2800})


def visible(text: str) -> str:
    """The text with invisible and control characters written out, so that what a person approves is what will run.
    (Bidirectional overrides can make a command look harmless: CVE-2021-42574, "Trojan Source"; an invisible mark or a
    no-break space can make two different words look the same.)"""
    out = []
    for ch in text:
        if ch in "\n\t":
            out.append(ch)
        elif ch == "\x1b":
            out.append("⟨ESC⟩")
        elif (unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") or ord(ch) in _INVISIBLE
              or (unicodedata.category(ch) == "Zs" and ch != " ")):
            out.append(f"⟨U+{ord(ch):04X}⟩")
        else:
            out.append(ch)
    return "".join(out)


def choices(kind: str) -> str:
    extra = "a yes to all file changes in this run (edits and new files)" if kind in FILE_KINDS else "s yes, and do not ask again for this same command"
    return f"   y yes · n no (or: n <your reason>) · {extra}"


MAX_LINE = 1023 if sys.platform == "darwin" else 4095   # bytes: a terminal passes on no more of one line, and drops the rest without a word
GUARD = 0.8   # seconds after a question appears during which a typed line is not taken as its answer


class TerminalInput:
    """Turns typed lines into inbox entries. `pending()` gives the open question ({"id", "kind"}) or None."""

    def __init__(self, post: Callable[[dict[str, Any]], None], pending: Callable[[], dict[str, Any] | None],
                 paused: Callable[[], bool], show: Callable[[str], None]) -> None:
        self.post, self.pending, self.paused, self.show = post, pending, paused, show
        self._answered: object = None   # the id of the question this terminal last answered
        self._resumed = False           # a continue was already sent for the pause now on

    @staticmethod
    def _answer_word(text: str) -> bool:
        """Only a real answer: one of the single words, or a no with its reason ("a quick note" is a message)."""
        word, _, rest = text.lower().partition(" ")
        return text.lower() in ("y", "yes", "n", "no", "a", "s") or (word in ("n", "no") and bool(rest.strip()))

    def handle(self, line: str) -> None:
        text = line.strip()
        if any(len(part.encode("utf-8", "replace")) >= MAX_LINE for part in line.split("\n")):
            self.show(f"   Only the first {MAX_LINE:,} bytes of your line arrived: a terminal passes on no more. Put a long text into a file and name it.")
        if not self.paused():
            self._resumed = False   # here, at the top: every path below may return early
        if text == "/stop":   # works at any moment, also while a question waits
            self.post({"type": "stop"})
            self.show("   Stopping after the step in progress.")
            return
        question = self.pending()
        if question is None:
            self._answered = None
        elif question.get("id") == self._answered:
            question = None   # answered from here; the loop has not taken the answer yet, so this line is a message
        if question and 0 <= time.time() - float(question.get("shown_at", 0) or 0) < GUARD:   # (a clock that went back: no guard)
            # It appeared as this line was typed: the line was meant for something else, so it answers nothing.
            again = "" if question.get("kind") == "question" else "\n" + choices(str(question.get("kind", "")))
            if text.lower() in ("y", "yes", "n", "no", "a", "s"):
                self.show(f"   A new question just appeared, so your line '{text}' was not used. Read the question, then answer.{again}")
            elif text:
                self.post({"type": "message", "text": text})
                self.show(f"   A new question just appeared; your line was sent as a message. Read the question, then answer.{again}")
            return
        if question and question.get("kind") == "question":
            if text:
                self._answered = question["id"]
                self.post({"type": "answer", "id": question["id"], "answer": text})
            else:
                self.show("   Type your answer and press Enter.")
            return
        if question:
            word, _, rest = text.partition(" ")
            word = word.lower()
            kind = str(question.get("kind", ""))
            if word in ("y", "yes") and not rest:
                self._answered = question["id"]
                self.post({"type": "answer", "id": question["id"], "answer": "yes"})
            elif word in ("n", "no") and "\n" not in text:   # several lines are a paste, never an answer
                # "n wrong file": the reason is "wrong file". "no need to touch docs": the whole sentence is the reason.
                reason = rest.strip() if word == "n" else text
                self._answered = question["id"]
                self.post({"type": "answer", "id": question["id"], "answer": "no", "reason": reason if rest.strip() else ""})
            elif word == "a" and not rest and kind in FILE_KINDS:
                self._answered = question["id"]
                self.post({"type": "answer", "id": question["id"], "answer": "all"})
            elif word == "s" and not rest and kind == "command":
                self._answered = question["id"]
                self.post({"type": "answer", "id": question["id"], "answer": "same"})
            else:
                if text:
                    self.post({"type": "message", "text": text})
                self.show(("   That was sent as a message. " if text else "   ") + "The question is still open:\n" + choices(kind))
            return
        if self.paused():
            if text == "/stop":
                self.post({"type": "stop"})
            elif text:
                self.post({"type": "message", "text": text})
            if text != "/stop" and not self._resumed:   # one continue per pause: a second could cancel someone's new pause
                self.post({"type": "resume"})
                self._resumed = True
            return
        if text == "/stop":
            self.post({"type": "stop"})
        elif text:
            self.post({"type": "message", "text": text})
            self.show("   Sent. The agent reads it before its next step.")   # said now: the model can take minutes


def start_reader(stream: TextIO, handle: Callable[[str], None]) -> threading.Thread:
    """Read lines from the terminal in the background until it closes."""
    raw = getattr(stream, "buffer", None)   # read bytes when we can: a bad byte is replaced, the rest of the line is kept

    def one_line() -> str:
        return raw.readline().decode("utf-8", errors="replace") if raw is not None else stream.readline()

    def pasted() -> bool:
        """Is another line there already? Then both were pasted: nobody types that fast."""
        try:
            return stream.isatty() and bool(select.select([stream], [], [], 0.05)[0])
        except (ValueError, OSError):   # Windows cannot tell: each line is handled alone there
            return False

    def read() -> None:
        while True:
            try:
                line = one_line()
                while line.endswith("\n") and pasted():   # one text, so a "y" in a pasted log is not taken as an answer
                    more = one_line()
                    if not more:
                        break
                    line += more
                if not line and stream.isatty():   # Ctrl-D ends one read, not the terminal: an open question still needs its answer
                    time.sleep(0.2)
                    continue
            except UnicodeDecodeError:
                continue   # (only for a stream without bytes underneath) this line is lost, the next one is read
            except (ValueError, OSError):
                return     # the stream was closed: nothing more will come
            if not line:
                return
            try:
                handle(line)
            except Exception as e:   # one bad line must not stop all later input (/stop, answers)
                print(f"harness: that line could not be used ({type(e).__name__}: {e})", file=sys.stderr, flush=True)

    t = threading.Thread(target=read, name="harness-input", daemon=True)
    t.start()
    return t
