"""What a person types while the agent works, and how text is made safe to show.

A typed line is an answer only when a question is open and the line is one of the answers: y, n, n <reason>, a (for
edits), s (for commands). Anything else is a message to the agent, and the question is shown again. So a sentence
that was being typed when a question appeared can never approve or refuse anything by accident.
"""

from __future__ import annotations

import threading
import time
import unicodedata
from collections.abc import Callable
from typing import Any, TextIO

FILE_KINDS = ("edit", "write")


def visible(text: str) -> str:
    """The text with invisible and control characters written out, so that what a person approves is what will run.
    (Bidirectional overrides can make a command look harmless: CVE-2021-42574, "Trojan Source".)"""
    out = []
    for ch in text:
        if ch in "\n\t":
            out.append(ch)
        elif ch == "\x1b":
            out.append("⟨ESC⟩")
        elif unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") or ch in "  ":
            out.append(f"⟨U+{ord(ch):04X}⟩")
        else:
            out.append(ch)
    return "".join(out)


def choices(kind: str) -> str:
    extra = "a yes to all edits in this run" if kind in FILE_KINDS else "s yes, and do not ask again for this same command"
    return f"   y yes · n no (or: n <your reason>) · {extra}"


GUARD = 0.8   # seconds after a question appears during which a typed line is not taken as its answer


class TerminalInput:
    """Turns typed lines into inbox entries. `pending()` gives the open question ({"id", "kind"}) or None."""

    def __init__(self, post: Callable[[dict[str, Any]], None], pending: Callable[[], dict[str, Any] | None],
                 paused: Callable[[], bool], show: Callable[[str], None]) -> None:
        self.post, self.pending, self.paused, self.show = post, pending, paused, show

    @staticmethod
    def _answer_word(text: str) -> bool:
        return text.split(" ", 1)[0].lower() in ("y", "yes", "n", "no", "a", "s")

    def handle(self, line: str) -> None:
        text = line.strip()
        if text == "/stop":   # works at any moment, also while a question waits
            self.post({"type": "stop"})
            return
        question = self.pending()
        if question and time.time() - float(question.get("shown_at", 0) or 0) < GUARD:
            # It appeared as this line was typed: the line was meant for something else, so it answers nothing.
            if text and not self._answer_word(text):
                self.post({"type": "message", "text": text})
            self.show("   A new question just appeared. Read it, then answer." + ("" if question.get("kind") == "question" else "\n" + choices(str(question.get("kind", "")))))
            return
        if question and question.get("kind") == "question":
            if text:
                self.post({"type": "answer", "id": question["id"], "answer": text})
            else:
                self.show("   Type your answer and press Enter.")
            return
        if question:
            word, _, rest = text.partition(" ")
            word = word.lower()
            kind = str(question.get("kind", ""))
            if word in ("y", "yes") and not rest:
                self.post({"type": "answer", "id": question["id"], "answer": "yes"})
            elif word in ("n", "no"):
                # "n wrong file": the reason is "wrong file". "no need to touch docs": the whole sentence is the reason.
                reason = rest.strip() if word == "n" else text
                self.post({"type": "answer", "id": question["id"], "answer": "no", "reason": reason if rest.strip() else ""})
            elif word == "a" and not rest and kind in FILE_KINDS:
                self.post({"type": "answer", "id": question["id"], "answer": "all"})
            elif word == "s" and not rest and kind == "command":
                self.post({"type": "answer", "id": question["id"], "answer": "same"})
            else:
                if text:
                    self.post({"type": "message", "text": text})
                self.show("   That was sent as a message. The question is still open:\n" + choices(kind))
            return
        if self.paused():
            if text == "/stop":
                self.post({"type": "stop"})
            elif text:
                self.post({"type": "message", "text": text})
                self.post({"type": "resume"})
            else:
                self.post({"type": "resume"})
            return
        if text == "/stop":
            self.post({"type": "stop"})
        elif text:
            self.post({"type": "message", "text": text})


def start_reader(stream: TextIO, handle: Callable[[str], None]) -> threading.Thread:
    """Read lines from the terminal in the background until it closes."""
    def read() -> None:
        for line in stream:
            handle(line)

    t = threading.Thread(target=read, name="harness-input", daemon=True)
    t.start()
    return t
