from __future__ import annotations

import http.server
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_harness import Agent, Config, FakeModel
from agent_harness.tools import Context
from agent_harness.workspace import Workspace


@pytest.fixture(autouse=True)
def _lessons_in_a_temporary_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lessons are kept outside the project, in HARNESS_HOME; tests must never touch the real one."""
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "harness-home"))


@pytest.fixture(autouse=True)
def _no_wait_between_tries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agent_harness.loop.RETRY_WAIT", 0.0)


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("import os\n\n\ndef parse_config(path):\n    return os.path.basename(path)\n")
    (root / "README.md").write_text("# Demo\n\nparse_config reads a path.\n")
    return root


@pytest.fixture
def ctx(ws: Path) -> Context:
    return Context(Workspace.make(ws, (ws,)))


@pytest.fixture
def ro(ws: Path) -> Context:
    return Context(Workspace.make(ws, ()))


def agent(ws: Path, steps: list, mode: str = "explore", **cfg: object) -> tuple[Agent, FakeModel]:
    model = FakeModel(steps)
    return Agent(model, ws, Config(mode=mode, **cfg)), model  # type: ignore[arg-type]


PAGES: dict[str, tuple[int, str, str | bytes, dict[str, str]]] = {}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        code, kind, body, headers = PAGES.get(self.path.split("?")[0], (404, "text/plain", "not found", {}))
        self.send_response(code)
        self.send_header("Content-Type", kind)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body.encode() if isinstance(body, str) else body)

    def log_message(self, *a: object) -> None:
        pass


@pytest.fixture
def site() -> Iterator[str]:
    """A local web server. Pages are set through conftest.PAGES[path] = (status, type, body, headers)."""
    PAGES.clear()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(5)
