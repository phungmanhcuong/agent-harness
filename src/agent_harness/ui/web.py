"""The optional web page: watch and guide a run in a browser, on this computer only.

Safety rules (from the design review, each tested in tests/test_web_page.py):
- It listens on 127.0.0.1 only, on a random port.
- The key is in the part of the address after "#", which the browser never sends to any server, and the page sends
  it in a header on every request. No cookie: cookies are shared by every port of 127.0.0.1.
- Every request must name exactly 127.0.0.1:PORT as its Host (against DNS rebinding). Every action must also come
  from this page (Origin), as JSON, with the key.
- No cross-site access headers. A strict Content-Security-Policy. Agent text is always shown as text, with
  invisible characters written out.
- It stops when asked; open event streams end.
"""

from __future__ import annotations

import hmac
import io
import json
import secrets
import selectors
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from ..inbox import Inbox
from .input import visible
from .terminal import TerminalView, follow

MAX_BODY = 64_000
MAX_STREAMS = 8
MAX_CONNECTIONS = 32      # connections served at once; more are closed at once, so slow senders cannot use up threads
ANSWERS = ("yes", "no", "all", "same")
STATE_FIELDS = ("type", "name", "status", "id", "kind", "shown", "items", "question", "answer", "reason", "task", "mode")


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return visible(value)
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    return value


def event_for(label: str, row: dict[str, Any], view: TerminalView, lines: list[tuple[str, str]]) -> dict[str, Any]:
    """What the page gets for one line of the run record: the lines the terminal would show, and a little state."""
    lines.clear()
    view(label, row)
    # The page has buttons and boxes for these; the terminal's typing hints would only confuse.
    shown = [(t.split(" Press Enter")[0] if t.startswith("⏸  Paused.") else t, s) for t, s in lines if not t.strip().startswith(("y yes", "(Type your answer"))]
    state = {k: row[k] for k in STATE_FIELDS if k in row}
    state["label"] = label
    return {"lines": [[visible(text), style] for text, style in shown], "row": _clean(state)}


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler]) -> None:
        super().__init__(address, handler)
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)   # too many at once: this one is closed now
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        return   # never print a traceback into the person's terminal


class WebPage:
    def __init__(self, run_dir: Path) -> None:
        self.run_dir = Path(run_dir)
        self.key = secrets.token_urlsafe(32)
        self.inbox = Inbox(self.run_dir / "inbox.jsonl")
        self.closing = threading.Event()
        self.streams = 0
        self._lock = threading.Lock()
        page = self

        class Handler(_Handler):
            web = page

        self.server = _Server(("127.0.0.1", 0), Handler)
        self.port = int(self.server.server_address[1])
        self.address = f"http://127.0.0.1:{self.port}/#key={self.key}"
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.2}, name="harness-web", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.closing.set()   # event streams see this and end
        if self._thread is not None:   # shutdown() waits for serve_forever, which only runs after start()
            self.server.shutdown()
        self.server.server_close()
        if self._thread is not None:
            self._thread.join(5)


class _Handler(BaseHTTPRequestHandler):
    web: WebPage
    timeout = 30   # seconds for each read; a slow sender can still hold a thread, but at most MAX_CONNECTIONS of them
    default_request_version = "HTTP/1.1"   # also for a broken request line: every reply has a status line and headers
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    # -- checks -----------------------------------------------------------------------------------

    def _host_ok(self) -> bool:
        # A request line with no version ("GET /", HTTP/0.9) has no headers: Python 3.13 then sets a plain dict.
        get_all = getattr(self.headers, "get_all", None)
        hosts = (get_all("Host") if get_all else None) or []
        return len(hosts) == 1 and hosts[0] == f"127.0.0.1:{self.web.port}"

    def _key_ok(self) -> bool:
        # As bytes: compare_digest refuses a str with non-ASCII characters, and a header can hold any byte.
        got = self.headers.get("X-Harness-Key", "").encode("utf-8", "surrogateescape")
        return hmac.compare_digest(got, self.web.key.encode("ascii"))

    def _same_origin_ok(self) -> bool:
        site = self.headers.get("Sec-Fetch-Site")
        return site in (None, "same-origin")

    # -- answers ----------------------------------------------------------------------------------

    def _send(self, status: int, body: bytes = b"", content_type: str = "text/plain; charset=utf-8", csp: str = "") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", csp or "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Connection", "close")
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._send(403, b"wrong host")
        if self.path == "/":
            nonce = secrets.token_urlsafe(16)
            csp = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; "
                   "img-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            return self._send(200, PAGE.replace("{NONCE}", nonce).encode(), "text/html; charset=utf-8", csp)
        if self.path == "/events":
            if not (self._key_ok() and self._same_origin_ok()):
                return self._send(403, b"no key")
            return self._events()
        return self._send(403 if "key=" in self.path else 404, b"not here")

    def _events(self) -> None:
        with self.web._lock:
            if self.web.streams >= MAX_STREAMS:
                return self._send(503, b"too many open pages")
            self.web.streams += 1
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            lines: list[tuple[str, str]] = []
            view = TerminalView(io.StringIO(), color=False)   # its lines go to `sink`, never to this
            view.sink = lambda text, style: lines.append((text, style))
            broken = threading.Event()

            def send(label: str, row: dict[str, Any]) -> None:
                if broken.is_set():
                    return
                try:
                    data = json.dumps(event_for(label, row, view, lines), ensure_ascii=False) + "\n"
                    self.wfile.write(data.encode("utf-8"))
                    self.wfile.flush()
                except OSError:
                    broken.set()

            sock, checked = self.connection, [0.0]

            def gone() -> bool:
                """The page was closed or reloaded: noticed even while nothing new happens in the run."""
                now = time.monotonic()
                if now - checked[0] < 0.5:
                    return False
                checked[0] = now
                try:
                    # selectors uses kqueue or epoll where there is one (no limit of 1024 open files), and select elsewhere.
                    with selectors.DefaultSelector() as watch:
                        watch.register(sock, selectors.EVENT_READ)
                        if not watch.select(0):
                            return False
                    # The page sends nothing after its request on this stream: any data, or the end, means it is gone.
                    sock.recv(4096)
                    return True
                except (OSError, ValueError):
                    return True

            follow(self.web.run_dir, send, poll=0.2, stop=lambda: self.web.closing.is_set() or broken.is_set() or gone())
        finally:
            with self.web._lock:
                self.web.streams -= 1

    def do_POST(self) -> None:
        if not self._host_ok():
            return self._send(403, b"wrong host")
        if not (self._key_ok() and self.headers.get("Origin") == f"http://127.0.0.1:{self.web.port}" and self._same_origin_ok()):
            return self._send(403, b"not allowed")
        if not str(self.headers.get("Content-Type", "")).startswith("application/json"):
            return self._send(415, b"send JSON")
        if self.headers.get("Transfer-Encoding"):
            return self._send(400, b"send a Content-Length")
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._send(400, b"bad length")
        if size < 0:
            return self._send(400, b"bad length")
        if size > MAX_BODY:
            return self._send(413, b"too large")
        try:
            body = json.loads(self.rfile.read(size).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return self._send(400, b"not JSON")
        if not isinstance(body, dict):
            return self._send(400, b"not an object")
        entry = self._entry(self.path, body)
        if entry is None:
            return self._send(404 if self.path not in ("/message", "/answer") else 400, b"no such action")
        if len(entry.get("answer", "")) > 2000 or len(entry.get("reason", "")) > 500:   # the run would cut them there
            return self._send(413, b"too long")
        self.web.inbox.post(entry)
        return self._send(204)

    def _entry(self, path: str, body: dict[str, Any]) -> dict[str, Any] | None:
        if path == "/message":
            text = body.get("text")
            return {"type": "message", "text": text.strip()} if isinstance(text, str) and text.strip() else None
        if path == "/answer":
            qid, answer, reason = body.get("id"), body.get("answer"), body.get("reason", "")
            if not (isinstance(qid, str) and isinstance(answer, str) and isinstance(reason, str)):
                return None
            if qid.startswith("q") and answer.strip():          # an answer to the agent's question: any text
                return {"type": "answer", "id": qid, "answer": answer.strip()}
            if answer in ANSWERS:                                 # an answer to an approval question
                return {"type": "answer", "id": qid, "answer": answer, "reason": reason.strip()}
            return None
        if path in ("/stop", "/pause", "/resume"):
            return {"type": path[1:]}
        return None

    def do_OPTIONS(self) -> None:
        if not self._host_ok():
            return self._send(403, b"wrong host")
        return self._send(405, b"no")

    do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Every error goes out with the same checks and headers as any other answer (not Python's own error page)."""
        if getattr(self, "headers", None) is not None and not self._host_ok():
            return self._send(403, b"wrong host")
        return self._send(code, {400: b"bad request", 404: b"not here", 405: b"no", 501: b"no"}.get(code, b"error"))   # never echoes the request


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>agent-harness run</title>
<style nonce="{NONCE}">
:root{--bg:#ffffff;--fg:#1f2328;--dim:#59636e;--line:#d1d9e0;--card:#f6f8fa;--blue:#0969da;--green:#1a7f37;--red:#cf222e;--yellow:#9a6700}
@media (prefers-color-scheme: dark){:root{--bg:#0d1117;--fg:#e6edf3;--dim:#9198a1;--line:#3d444d;--card:#151b23;--blue:#4493f8;--green:#3fb950;--red:#f85149;--yellow:#d29922}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 -apple-system,Segoe UI,Helvetica,Arial,sans-serif}
header{padding:14px 16px;border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:center;flex-wrap:wrap}
h1{font-size:17px;margin:0}#task{color:var(--dim);flex:1;min-width:200px;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}
#task,#plan,#question-text{overflow-wrap:anywhere}
.pill{border-radius:999px;padding:2px 10px;font-size:13px;border:1px solid var(--line)}
main{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:16px;padding:16px;max-width:1200px;margin:0 auto}
@media (max-width:800px){main{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:14px}
.card h2{font-size:14px;margin:0 0 8px}
#steps{font:13px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;word-break:break-word;max-height:70vh;overflow-y:auto}
#result-text{white-space:pre-wrap;overflow-wrap:anywhere}
#sent{color:var(--green);font-size:13px;min-height:1.4em;margin-top:6px}
#approval-shown{unicode-bidi:bidi-override;direction:ltr}
.green{color:var(--green)}.red{color:var(--red)}.yellow{color:var(--yellow)}.dim{color:var(--dim)}.cyan{color:var(--blue)}.bold{font-weight:600}
pre{font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre-wrap;word-break:break-word;margin:8px 0;padding:8px;border:1px solid var(--line);border-radius:6px;background:var(--bg)}
button{font:inherit;padding:6px 12px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--fg);cursor:pointer;margin:4px 6px 0 0}
button:disabled{opacity:.5;cursor:default}
button.yes{border-color:var(--green);color:var(--green)}button.no{border-color:var(--red);color:var(--red)}
input,textarea{font:inherit;width:100%;padding:6px 8px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--fg)}
#approval,#question{border-color:var(--yellow)}.hidden{display:none}footer{color:var(--dim);font-size:12px;padding:0 16px 24px;text-align:center}
</style></head><body>
<header><h1>agent-harness</h1><span id="task">Connecting…</span><span id="status" class="pill">connecting</span></header>
<main><section>
<div id="approval" class="card hidden"><h2 id="approval-title" aria-live="assertive"></h2><pre id="approval-shown"></pre>
<input id="reason" aria-label="Reason for no" placeholder="Reason for no (optional, goes to the agent)">
<div><button id="yes" class="yes">Yes</button><button id="no" class="no">No</button><button id="always"></button></div></div>
<div id="question" class="card hidden"><h2>The agent asks</h2><p id="question-text" aria-live="assertive"></p><input id="answer" aria-label="Your answer" placeholder="Your answer"><button id="send-answer">Answer</button></div>
<div id="result" class="card hidden"><h2 id="result-title"></h2><div id="result-text"></div></div>
<div class="card"><h2>Steps</h2><div id="steps" tabindex="0" role="region" aria-label="Steps"></div></div></section>
<aside><div class="card"><h2>Plan</h2><div id="plan" class="dim">No plan yet.</div></div>
<div class="card"><h2>Talk to the agent</h2><textarea id="message" rows="3" aria-label="Message to the agent" placeholder="It reads this before its next step"></textarea>
<button id="send">Send</button><button id="pause">Pause</button><button id="resume" class="hidden">Continue</button><button id="stop" class="no">Stop</button>
<div id="sent" aria-live="polite"></div></div></aside></main>
<footer>This page works only on this computer. Closing it does not stop the run.</footer>
<script nonce="{NONCE}">
"use strict";
const key = new URLSearchParams(location.hash.slice(1)).get("key");
history.replaceState(null, "", location.pathname);   // the key does not stay in the address bar or the history
const $ = (id) => document.getElementById(id);
const talk = $("message").placeholder;
let openApproval = null, openQuestion = null, over = false;
function text(el, value) { el.textContent = value; }
function line(t, style) {
  const box = $("steps"); const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  const d = document.createElement("div"); d.textContent = t; if (style) d.className = style; box.appendChild(d);
  if (atEnd) box.scrollTop = box.scrollHeight;   // follow new steps, unless the person scrolled up to read
}
function sent(t) { text($("sent"), t); setTimeout(() => { if ($("sent").textContent === t) text($("sent"), ""); }, 6000); }
function busy(ids, on) { for (const id of ids) $(id).disabled = on; }
async function post(path, body) {
  try {
    const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json", "X-Harness-Key": key}, body: JSON.stringify(body || {})});
    if (r.ok) return true;
    if (r.status === 413) { sent("Not sent: this text is too long."); return false; }
    line("Could not send (" + r.status + "). Try again.", "red");
  } catch (e) { line("Could not send: the harness is not reachable. Try again.", "red"); }
  return false;
}
function setStatus(s) { text($("status"), s); }
function handle(ev) {
  for (const [t, style] of ev.lines) line(t, style);
  const row = ev.row;
  if (row.label) return;   // a sub-agent's rows are lines only, never page state (plan, cards, pause, status)
  if (row.name === "resumed") {   // the run goes on after its end, or after it was cut: open the page again, drop cards that nobody waits for
    over = false; openApproval = openQuestion = null; for (const id of ["approval", "question", "result", "resume"]) $(id).classList.add("hidden");
    $("pause").classList.remove("hidden"); busy(["send", "pause", "resume", "stop", "message"], false); $("message").placeholder = talk; setStatus("working");
  }
  if (row.type === "start" && !row.label) { text($("task"), row.task + "  (" + row.mode + " mode)"); $("task").title = row.task; setStatus("working"); }
  if (row.name === "plan") {
    const marks = {done: "✓", doing: "▶", todo: "○"}; const box = $("plan"); box.textContent = ""; box.className = "";
    for (const item of row.items) { const d = document.createElement("div"); d.textContent = (marks[item.status] || "○") + " " + item.text; box.appendChild(d); }
  }
  if (row.name === "approval_needed") {
    openApproval = row; $("reason").value = ""; busy(["yes", "no", "always"], true);
    // A new card cannot be approved by a click that was meant for the card before it.
    setTimeout(() => { if (openApproval === row) busy(["yes", "no", "always"], false); }, 800);
    $("approval").classList.remove("hidden"); text($("approval-shown"), row.shown);
    text($("approval-title"), {edit: "The agent wants to make this edit", write: "The agent wants to write this file", command: "The agent wants to run this command"}[row.kind] || "The agent wants to act");
    text($("always"), row.kind === "command" ? "Yes, and don't ask again for this command" : "Yes to all edits and new files in this run");
  }
  if (row.name === "approval" && openApproval && row.id === openApproval.id) { openApproval = null; $("approval").classList.add("hidden"); }
  if (row.name === "question") { openQuestion = row; busy(["send-answer"], false); $("question").classList.remove("hidden"); text($("question-text"), row.question); }
  if (row.name === "answered" && openQuestion && row.id === openQuestion.id) { openQuestion = null; $("question").classList.add("hidden"); }
  if (row.name === "paused") { setStatus("paused"); $("pause").classList.add("hidden"); $("resume").classList.remove("hidden"); }
  if (row.name === "resumed_by_person") { setStatus("working"); $("resume").classList.add("hidden"); $("pause").classList.remove("hidden"); }
  if (row.type === "end" && !row.label) {
    over = true;
    setStatus(row.status === "done" ? "done" : "not done: " + row.status);
    if (row.answer) { text($("result-title"), row.status === "done" ? "Answer" : "The last thing the agent said"); text($("result-text"), row.answer); $("result").classList.remove("hidden"); }
    busy(["send", "pause", "resume", "stop"], true);      // nothing can reach a run that has ended
    $("message").disabled = true; $("message").placeholder = "The run has ended; messages can no longer reach it.";
    $("approval").classList.add("hidden"); $("question").classList.add("hidden");
  }
}
function lost() {   // the stream ended or broke: nothing more will come
  if (!over) { setStatus("not connected"); line("The harness has closed this page or was stopped. What is shown here may be out of date.", "red"); }
}
async function listen() {
  if (!key) { text($("task"), "Open the address printed in the terminal: it includes the key."); setStatus("no key"); return; }
  const r = await fetch("/events", {headers: {"X-Harness-Key": key}});
  if (!r.ok) { setStatus("refused (" + r.status + ")"); return; }
  const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
  for (;;) {
    const {value, done} = await reader.read(); if (done) break;
    buf += dec.decode(value, {stream: true}); let i;
    while ((i = buf.indexOf("\\n")) >= 0) {
      const one = buf.slice(0, i); buf = buf.slice(i + 1);
      if (one) { try { handle(JSON.parse(one)); } catch (e) { console.error("harness: could not show a row", e); } }
    }
  }
  lost();
}
async function answer(choice) {
  if (!openApproval) return;
  // One answer per question (disabled = true: no double sends); the card closes when the agent has the answer.
  const ids = ["yes", "no", "always"], card = openApproval;
  for (const id of ids) $(id).disabled = true;
  const ok = await post("/answer", {id: card.id, answer: choice, reason: choice === "no" ? $("reason").value : ""});
  if (!ok && openApproval === card) busy(ids, false);   // only for the same card: a newer one keeps its wait
}
$("yes").onclick = () => answer("yes");
$("no").onclick = () => answer("no");
$("always").onclick = () => answer(openApproval && openApproval.kind === "command" ? "same" : "all");
$("send-answer").onclick = async () => {
  if (!(openQuestion && $("answer").value.trim())) return;
  const q = openQuestion;
  $("send-answer").disabled = true;
  const ok = await post("/answer", {id: q.id, answer: $("answer").value});
  if (ok) $("answer").value = ""; else if (openQuestion === q) busy(["send-answer"], false);
};
$("answer").onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) $("send-answer").click(); };   // composing: Enter then only picks a word
$("send").onclick = async () => {
  const m = $("message").value.trim(); if (!m) return;
  const ok = await post("/message", {text: m});
  if (ok) { $("message").value = ""; sent("Sent. The agent reads it before its next step."); }
};
async function wish(path, status) {   // the run takes it after the step in progress, which can last minutes: show at once that it is known
  if (await post(path)) { sent("Received. It takes effect after the step in progress."); if (!over && $("status").textContent !== "paused") setStatus(status); }
}
$("pause").onclick = () => wish("/pause", "pausing…"); $("resume").onclick = () => post("/resume"); $("stop").onclick = () => wish("/stop", "stopping…");
listen().catch(lost);
</script></body></html>
"""
