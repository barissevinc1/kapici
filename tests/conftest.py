import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from kapici import enrich


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from the real inventory in the user's home."""
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    return data


@pytest.fixture(autouse=True)
def no_real_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never send reverse DNS queries; they pass their own resolver when needed."""
    monkeypatch.setattr(enrich, "_reverse_dns", lambda ip: None)


@pytest.fixture(autouse=True)
def no_ntfy_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's real ntfy settings must never be used by the tests."""
    monkeypatch.delenv("KAPICI_NTFY_URL", raising=False)
    monkeypatch.delenv("KAPICI_NTFY_TOKEN", raising=False)


class FakeNtfy:
    """A tiny local HTTP server that records what Kapici posts to it."""

    def __init__(self) -> None:
        self.requests: list[dict[str, object]] = []
        self.status = 200
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                fake.requests.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": self.rfile.read(length).decode("utf-8"),
                    }
                )
                self.send_response(fake.status)
                self.end_headers()

            def log_message(self, *args: object) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/kapici-test"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_ntfy() -> Iterator[FakeNtfy]:
    server = FakeNtfy()
    yield server
    server.close()
