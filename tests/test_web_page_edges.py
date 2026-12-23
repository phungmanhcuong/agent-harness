"""Edge cases of the local web page, found in review round 3."""

from __future__ import annotations

import http.client
import json
import select
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_harness.ui.web import MAX_CONNECTIONS, WebPage


@pytest.fixture
def live(tmp_path: Path) -> Iterator[WebPage]:
    """A page for a run that has started and not ended, so event streams stay open."""
    run_dir = tmp_path / ".harness" / "runs" / "r1"
    run_dir.mkdir(parents=True)
    (run_dir / "transcript.jsonl").write_text(json.dumps({"type": "start", "mode": "code", "task": "t", "config": {}}) + "\n")
    web = WebPage(run_dir)
    web.start()
    yield web
    web.stop()


def raw(web: WebPage, data: bytes, wait: float = 2.0) -> bytes:
    s = socket.create_connection(("127.0.0.1", web.port), timeout=wait)
    s.sendall(data)
    chunks = []
    try:
        while True:
            c = s.recv(65536)
            if not c:
                break
            chunks.append(c)
    except TimeoutError:
        pass
    s.close()
    return b"".join(chunks)


def wait_for(check: object, seconds: float = 3.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():  # type: ignore[operator]
            return True
        time.sleep(0.05)
    return False


def test_a_negative_body_length_is_refused(live: WebPage) -> None:
    head = (f"POST /message HTTP/1.1\r\nHost: 127.0.0.1:{live.port}\r\nX-Harness-Key: {live.key}\r\n"
            f"Origin: http://127.0.0.1:{live.port}\r\nContent-Type: application/json\r\nContent-Length: -1\r\n\r\n").encode()
    assert raw(live, head + b'{"text": "hi"}').startswith(b"HTTP/1.1 400")


def test_a_closed_page_frees_its_place_without_waiting_for_an_event(live: WebPage) -> None:
    socks = []
    for _ in range(3):
        s = socket.create_connection(("127.0.0.1", live.port), timeout=2)
        s.sendall(f"GET /events HTTP/1.1\r\nHost: 127.0.0.1:{live.port}\r\nX-Harness-Key: {live.key}\r\n\r\n".encode())
        s.recv(4096)
        socks.append(s)
    assert wait_for(lambda: live.streams == 3)
    for s in socks:
        s.close()
    assert wait_for(lambda: live.streams == 0), f"{live.streams} streams still counted"


def test_only_so_many_connections_are_served_at_once(live: WebPage) -> None:
    socks = [socket.create_connection(("127.0.0.1", live.port), timeout=2) for _ in range(MAX_CONNECTIONS + 8)]
    ended = time.monotonic() + 20                      # a busy machine needs a moment to get to the last ones
    closed: list[socket.socket] = []
    while len(closed) < 8 and time.monotonic() < ended:
        closed += [s for s in select.select([s for s in socks if s not in closed], [], [], 0.2)[0]]   # nothing is sent: readable means closed
    for s in socks:
        s.close()
    assert len(closed) == 8
    status, _, _ = _get(live, "/")                     # once they are gone, the page works again
    assert status == 200


def _get(web: WebPage, path: str) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", web.port, timeout=5)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{web.port}"})
    r = conn.getresponse()
    out = (r.status, dict(r.getheaders()), r.read())
    conn.close()
    return out


def test_stop_before_start_returns(tmp_path: Path) -> None:
    web = WebPage(tmp_path)
    t = threading.Thread(target=web.stop, daemon=True)
    t.start()
    t.join(2)
    assert not t.is_alive()


def test_a_strange_key_header_is_refused_without_a_traceback(live: WebPage, capfd: pytest.CaptureFixture[str]) -> None:
    out = raw(live, f"GET /events HTTP/1.1\r\nHost: 127.0.0.1:{live.port}\r\n".encode() + b"X-Harness-Key: \xff\xfe\r\n\r\n")
    assert out.startswith(b"HTTP/1.1 403")
    assert "Traceback" not in capfd.readouterr().err


def test_the_page_script_handles_failures_and_new_cards_safely(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert '$("reason").value = ""' in body                                      # a reason is for one approval only
    assert "if (!ok && openApproval === card) busy(" in body                     # a failed send gives the buttons back
    assert "try { handle(JSON.parse(one)); } catch" in body                      # one bad row does not stop the page
    assert "setTimeout(() => { if (openApproval === row) busy(" in body and "800" in body   # a new card waits before it can be approved
    assert "if (ok) { $(\"message\").value = \"\"; sent(" in body                # the message stays in the box if sending failed


# -- review round 4 -------------------------------------------------------------------------------------


def _ask(web: WebPage, method: str, host: str) -> tuple[int, dict[str, str]]:
    conn = http.client.HTTPConnection("127.0.0.1", web.port, timeout=5)
    conn.request(method, "/", headers={"Host": host})
    r = conn.getresponse()
    r.read()
    out = (r.status, {k.lower(): v for k, v in r.getheaders()})
    conn.close()
    return out


@pytest.mark.parametrize("method", ["HEAD", "PUT", "DELETE", "PATCH"])
def test_every_method_gets_the_host_check_and_the_strict_headers(live: WebPage, method: str) -> None:
    status, headers = _ask(live, method, "evil.example")
    assert status == 403 and "content-security-policy" in headers and headers.get("x-content-type-options") == "nosniff"
    status, headers = _ask(live, method, f"127.0.0.1:{live.port}")
    assert status in (405, 501) and "content-security-policy" in headers


def test_the_page_script_keeps_cards_and_state_to_the_main_agent(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert "if (!ok && openApproval === card) busy(" in body          # a late failure does not unlock a newer card
    assert "if (row.label) return;" in body                          # a sub-agent's rows are lines only, never page state


# -- review round 5 -------------------------------------------------------------------------------------


def test_a_page_that_sends_an_extra_byte_and_closes_frees_its_place(live: WebPage) -> None:
    s = socket.create_connection(("127.0.0.1", live.port), timeout=2)
    s.sendall(f"GET /events HTTP/1.1\r\nHost: 127.0.0.1:{live.port}\r\nX-Harness-Key: {live.key}\r\n\r\n".encode())
    s.recv(4096)
    assert wait_for(lambda: live.streams == 1)
    s.sendall(b"X")                                   # after the reply began: the server never reads it
    s.close()
    assert wait_for(lambda: live.streams == 0), f"{live.streams} streams still counted"


def test_a_broken_request_line_gets_a_proper_reply_that_echoes_nothing(live: WebPage) -> None:
    out = raw(live, b"<script>x</script>\r\n\r\n")
    assert out.startswith(b"HTTP/1.1 400") and b"<script>" not in out



def test_the_approval_text_is_shown_strictly_left_to_right(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    # Right-to-left letters cannot move parts of a command around: every character shows in the order it runs.
    assert "#approval-shown{unicode-bidi:bidi-override;direction:ltr}" in body


# -- review round 7 -----------------------------------------------------------------------------------------


def test_a_two_word_request_line_gets_a_proper_reply(live: WebPage) -> None:
    assert raw(live, b"GET /\r\n\r\n").startswith(b"HTTP/1.1 4")


def test_an_open_page_stays_counted_where_select_poll_does_not_exist(live: WebPage, monkeypatch: pytest.MonkeyPatch) -> None:
    import select
    monkeypatch.delattr(select, "poll", raising=False)                # as on Windows
    s = socket.create_connection(("127.0.0.1", live.port), timeout=2)
    s.sendall(f"GET /events HTTP/1.1\r\nHost: 127.0.0.1:{live.port}\r\nX-Harness-Key: {live.key}\r\n\r\n".encode())
    s.recv(4096)
    time.sleep(1.5)
    still = live.streams
    s.close()
    assert still == 1


# -- what a person noticed when using the page ----------------------------------------------------------------


def test_the_page_opens_again_when_a_run_is_resumed(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert 'if (row.name === "resumed") {' in body
    then = body.split('if (row.name === "resumed") {')[1].split("\n  }")[0]
    assert 'busy(["send", "pause", "resume", "stop", "message"], false)' in then and 'setStatus("working")' in then
    assert "openApproval = openQuestion = null" in then                            # a card from before the cut is not left open


def test_the_whole_answer_is_shown_when_the_run_ends(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert 'id="result-text"' in body and 'text($("result-text"), row.answer)' in body   # the steps show only its first 160 characters


def test_the_page_says_when_the_harness_is_gone(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert 'if (!over) { setStatus("not connected"); line(' in body                 # not "working" for ever
    assert "listen().catch(lost);" in body and "\n  lost();\n" in body              # when the stream breaks, and when it just ends


def test_pause_and_stop_show_at_once_that_they_were_received(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert '$("pause").onclick = () => wish("/pause", "pausing…");' in body and '$("stop").onclick = () => wish("/stop", "stopping…");' in body
    assert 'if (await post(path)) { sent("Received. It takes effect after the step in progress.");' in body


def test_enter_sends_the_answer_to_the_agents_question(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert '$("answer").onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) $("send-answer").click(); };' in body


def test_the_button_for_all_edits_says_that_it_covers_new_files(live: WebPage) -> None:
    assert '"Yes to all edits and new files in this run"' in _get(live, "/")[2].decode()   # as the terminal does


def test_a_long_task_or_address_does_not_push_the_cards_away(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert "-webkit-line-clamp:3;overflow:hidden}" in body.split("#task{")[1].split("\n")[0]      # three lines of the task, the rest as its title
    assert "#task,#plan,#question-text{overflow-wrap:anywhere}" in body                          # a long word breaks: the page is never wider than the window


def test_the_page_can_be_used_by_keyboard_and_with_a_screen_reader(live: WebPage) -> None:
    body = _get(live, "/")[2].decode()
    assert "button:disabled{opacity:.5;cursor:default}" in body                                  # a button that is off looks off
    assert '<h2 id="approval-title" aria-live="assertive">' in body and '<p id="question-text" aria-live="assertive">' in body   # a new card is read out
    assert all(f'aria-label="{name}"' in body for name in ("Reason for no", "Your answer", "Message to the agent", "Steps"))
    assert '<div id="steps" tabindex="0"' in body                                                # the arrow keys can scroll it
