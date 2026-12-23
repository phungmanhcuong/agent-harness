"""The optional local web page: what it must allow, and the attacks it must refuse."""

from __future__ import annotations

import http.client
import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_harness import Agent, Config, FakeModel, call, calls
from agent_harness.inbox import Inbox
from agent_harness.ui.web import WebPage

ANSWER = "parse_config is defined at src/app.py:4"


@pytest.fixture
def page(ws: Path) -> Iterator[tuple[WebPage, Agent]]:
    agent = Agent(FakeModel([calls(call("list"), text="Looking \u202eround."), ANSWER]), ws, Config())
    agent.run("Where is parse_config?")
    web = WebPage(agent.run_dir)
    web.start()
    yield web, agent
    web.stop()


def request(web: WebPage, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None,
            host: str | None = None) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", web.port, timeout=5)
    h = {"Host": host or f"127.0.0.1:{web.port}"}
    h.update(headers or {})
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    try:
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
    except ConnectionError:   # a refused request is not read, and closing it then can reset the connection: once more
        conn.close()
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
    out = (r.status, {k.lower(): v for k, v in r.getheaders()}, r.read())
    conn.close()
    return out


def good(web: WebPage) -> dict[str, str]:
    return {"X-Harness-Key": web.key, "Origin": f"http://127.0.0.1:{web.port}", "Content-Type": "application/json",
            "Sec-Fetch-Site": "same-origin"}


def test_it_listens_on_this_computer_only(page: tuple[WebPage, Agent]) -> None:
    web, _ = page
    assert web.server.server_address[0] == "127.0.0.1"
    assert web.address.startswith(f"http://127.0.0.1:{web.port}/#key=") and web.key in web.address


def test_the_page_loads_with_strict_headers(page: tuple[WebPage, Agent]) -> None:
    web, _ = page
    status, headers, body = request(web, "GET", "/")
    assert status == 200 and b"<title>" in body
    csp = headers["content-security-policy"]
    nonce = csp.split("'nonce-")[1].split("'")[0]
    assert "default-src 'none'" in csp and "frame-ancestors 'none'" in csp and "connect-src 'self'" in csp
    assert f'<script nonce="{nonce}">'.encode() in body and b"innerHTML" not in body and b"src=\"http" not in body
    assert headers["x-content-type-options"] == "nosniff" and headers["referrer-policy"] == "no-referrer"
    assert headers["cache-control"] == "no-store" and "access-control-allow-origin" not in headers


@pytest.mark.parametrize("host", ["evil.example:1234", "localhost:{port}", "127.0.0.1", "127.0.0.1:1"])
def test_a_wrong_host_is_refused_everywhere(page: tuple[WebPage, Agent], host: str) -> None:
    web, _ = page
    host = host.format(port=web.port)
    for method, path, body in (("GET", "/", None), ("GET", "/events", None), ("POST", "/message", {"text": "x"})):
        assert request(web, method, path, body, good(web), host=host)[0] == 403


def test_the_event_stream_needs_the_key_in_a_header(page: tuple[WebPage, Agent]) -> None:
    web, _ = page
    assert request(web, "GET", "/events")[0] == 403
    assert request(web, "GET", "/events", headers={"X-Harness-Key": "wrong"})[0] == 403
    assert request(web, "GET", f"/events?key={web.key}")[0] == 403
    assert request(web, "GET", "/events", headers={"X-Harness-Key": web.key, "Sec-Fetch-Site": "cross-site"})[0] == 403


def test_the_event_stream_sends_each_step_as_safe_json(page: tuple[WebPage, Agent]) -> None:
    web, _ = page
    status, headers, body = request(web, "GET", "/events", headers={"X-Harness-Key": web.key, "Sec-Fetch-Site": "same-origin"})
    assert status == 200 and headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in body.decode().splitlines()]
    lines = [text for e in events for text, _ in e["lines"]]
    assert "💭 Looking ⟨U+202E⟩round." in lines                           # invisible characters written out
    assert events[-1]["row"]["type"] == "end" and events[-1]["row"]["status"] == "done"


@pytest.mark.parametrize("change", [
    {"X-Harness-Key": None}, {"X-Harness-Key": "wrong"}, {"Origin": None}, {"Origin": "http://evil.example"}, {"Origin": "null"},
    {"Content-Type": "text/plain"}, {"Content-Type": "application/x-www-form-urlencoded"}, {"Sec-Fetch-Site": "cross-site"},
])
def test_actions_need_the_key_the_origin_and_json(page: tuple[WebPage, Agent], change: dict[str, str | None]) -> None:
    web, agent = page
    headers = good(web)
    for k, v in change.items():
        if v is None:
            headers.pop(k)
        else:
            headers[k] = v
    assert request(web, "POST", "/message", {"text": "do it"}, headers)[0] in (403, 415)
    assert not (agent.run_dir / "inbox.jsonl").exists()


def test_a_good_action_reaches_the_inbox(page: tuple[WebPage, Agent]) -> None:
    web, agent = page
    assert request(web, "POST", "/message", {"text": "also check the tests"}, good(web))[0] == 204
    assert request(web, "POST", "/answer", {"id": "t2-0", "answer": "no", "reason": "not like this"}, good(web))[0] == 204
    assert request(web, "POST", "/stop", {}, good(web))[0] == 204
    entries = Inbox(agent.run_dir / "inbox.jsonl").read_new()
    assert [e["type"] for e in entries] == ["message", "answer", "stop"] and entries[1]["reason"] == "not like this"


def test_bad_bodies_and_methods(page: tuple[WebPage, Agent]) -> None:
    web, _ = page
    assert request(web, "POST", "/message", b"x" * 70_000, good(web))[0] == 413
    assert request(web, "POST", "/message", b"not json", good(web))[0] == 400
    assert request(web, "POST", "/answer", {"id": "t1", "answer": "maybe"}, good(web))[0] == 400
    assert request(web, "POST", "/nowhere", {}, good(web))[0] == 404
    status, headers, _ = request(web, "OPTIONS", "/message", None, good(web))
    assert status == 405 and "access-control-allow-origin" not in headers


def test_a_long_text_arrives_whole_or_is_refused_never_cut(page: tuple[WebPage, Agent]) -> None:
    web, agent = page
    message = "Change the parser. " * 300 + "Never touch the database."
    assert request(web, "POST", "/message", {"text": message}, good(web))[0] == 204
    assert request(web, "POST", "/answer", {"id": "q1", "answer": "x" * 2001}, good(web))[0] == 413
    assert request(web, "POST", "/answer", {"id": "t2-0", "answer": "no", "reason": "x" * 501}, good(web))[0] == 413
    assert [e["text"] for e in Inbox(agent.run_dir / "inbox.jsonl").read_new()] == [message]
    assert "maxlength" not in request(web, "GET", "/")[2].decode()   # there a browser cuts a pasted text without a word
    assert 'if (r.status === 413) { sent("Not sent: this text is too long.")' in request(web, "GET", "/")[2].decode()


def test_it_stops_and_the_port_closes(ws: Path) -> None:
    agent = Agent(FakeModel([ANSWER]), ws, Config())
    agent.run("q")
    web = WebPage(agent.run_dir)
    web.start()
    port = web.port
    web.stop()
    with pytest.raises(OSError):
        http.client.HTTPConnection("127.0.0.1", port, timeout=2).request("GET", "/")


def test_an_approval_answered_on_the_page_lets_the_run_go_on(ws: Path) -> None:
    box: list[WebPage] = []

    def listen(label: str, row: dict[str, Any]) -> None:
        if row.get("name") == "approval_needed":
            def later() -> None:
                time.sleep(0.1)
                request(box[0], "POST", "/answer", {"id": row["id"], "answer": "yes"}, good(box[0]))
            threading.Thread(target=later).start()

    steps: list = [calls(call("read", path="src/app.py")), calls(call("edit", path="src/app.py", old="basename", new="dirname")), "Changed src/app.py:5"]
    agent = Agent(FakeModel(steps), ws, Config(mode="code", ask=True), listeners=[listen])
    web = WebPage(agent.run_dir)
    web.start()
    box.append(web)
    try:
        assert agent.run("q").status == "done" and "dirname" in (ws / "src" / "app.py").read_text()
    finally:
        web.stop()


def test_terminal_only_hints_are_not_sent_to_the_page(ws: Path) -> None:
    import io

    from agent_harness.ui.terminal import TerminalView
    from agent_harness.ui.web import event_for
    lines: list[tuple[str, str]] = []
    view = TerminalView(io.StringIO(), color=False)
    view.sink = lambda text, style: lines.append((text, style))
    ev = event_for("", {"type": "event", "name": "approval_needed", "id": "t1-0", "kind": "edit", "shown": "-a\n+b"}, view, lines)
    texts = [t for t, _ in ev["lines"]]
    assert texts and not any("y yes" in t for t in texts)
    ev = event_for("", {"type": "event", "name": "question", "id": "q1", "question": "Which file?"}, view, lines)
    assert not any("Type your answer" in t for t, _ in ev["lines"])


def test_a_pause_on_the_page_does_not_name_the_keys_of_the_terminal() -> None:
    import io

    from agent_harness.ui.terminal import TerminalView
    from agent_harness.ui.web import event_for
    lines: list[tuple[str, str]] = []
    view = TerminalView(io.StringIO(), color=False)
    view.sink = lambda text, style: lines.append((text, style))
    assert [t for t, _ in event_for("", {"type": "event", "name": "paused"}, view, lines)["lines"]] == ["⏸  Paused."]


def test_the_page_keeps_still_and_confirms_what_was_sent(page: tuple[WebPage, Agent]) -> None:
    web, _ = page
    body = request(web, "GET", "/")[2].decode()
    assert "window.scrollTo" not in body                 # the page itself never jumps; only the steps box scrolls
    assert "#steps{" in body and "overflow-y:auto" in body
    assert 'id="sent"' in body and "Sent. The agent reads it before its next step." in body
    assert "disabled = true" in body                     # buttons wait for the answer to be taken, no double sends


def test_the_page_closes_the_talk_box_when_the_run_ends(page: tuple[WebPage, Agent]) -> None:
    web, _ = page
    body = request(web, "GET", "/")[2].decode()
    assert "The run has ended; messages can no longer reach it." in body
    assert 'busy(["send", "pause", "resume", "stop"], true)' in body
