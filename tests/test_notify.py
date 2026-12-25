import http.client
import http.server
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping
from dataclasses import replace
from email.header import decode_header
from typing import Any

import pytest

from kapici import notify, store
from kapici.config import NotifyConfig
from kapici.notify import _http_post as real_http_post  # bound before the autouse fixture

CFG = NotifyConfig(
    server="https://ntfy.sh",
    topic="kapici-test",
    token=None,
    detail="minimal",
    events=frozenset({"new"}),
    allow_http=False,
)


def ev(
    n: int = 23,
    type: str = "new",
    vendor: str | None = "Apple",
    hostname: str | None = "iphone.lan",
    random_mac: bool = False,
    old_ip: str | None = None,
) -> store.PendingEvent:
    return store.PendingEvent(
        id=n,
        type=type,
        mac=f"aa:bb:cc:dd:ee:{n:02x}",
        ip=f"192.168.1.{n}",
        old_ip=old_ip,
        vendor=vendor,
        hostname=hostname,
        random_mac=random_mac,
    )


class Recorder:
    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[tuple[str, bytes, Mapping[str, str], float]] = []
        self.fail = fail

    def __call__(self, url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> None:
        self.calls.append((url, body, headers, timeout))
        if self.fail:
            raise self.fail


def test_minimal_message_hides_hostname_and_mac() -> None:
    msg = notify.build_message([ev()], "minimal")
    assert msg.title == "New device on your network"
    assert "192.168.1.23 Apple" in msg.body
    assert "iphone.lan" not in msg.body
    assert "aa:bb:cc" not in msg.body


def test_full_message_has_all_details() -> None:
    msg = notify.build_message([ev()], "full")
    assert msg.body == "192.168.1.23 Apple iphone.lan aa:bb:cc:dd:ee:17"


def test_random_mac_label() -> None:
    msg = notify.build_message([ev(vendor=None, random_mac=True)], "minimal")
    assert msg.body == "192.168.1.23 (random MAC)"


def test_missing_vendor_leaves_ip_only() -> None:
    assert notify.build_message([ev(vendor=None)], "minimal").body == "192.168.1.23"


def test_ip_changed_line_and_title() -> None:
    msg = notify.build_message([ev(type="ip_changed", old_ip="192.168.1.9")], "minimal")
    assert msg.title == "IP changed"
    assert msg.body == "192.168.1.23 Apple (was 192.168.1.9)"


def test_back_title() -> None:
    assert notify.build_message([ev(type="back")], "minimal").title == "Device back"


def test_mixed_title() -> None:
    msg = notify.build_message([ev(1), ev(2, type="back")], "minimal")
    assert msg.title == "Network changes"


def test_plural_title() -> None:
    msg = notify.build_message([ev(1), ev(2)], "minimal")
    assert msg.title == "New devices on your network"


def test_message_caps_at_ten() -> None:
    msg = notify.build_message([ev(n) for n in range(1, 13)], "minimal")
    lines = msg.body.splitlines()
    assert len(lines) == 11
    assert lines[-1] == "and 2 more"


def test_send_builds_url_without_double_slash() -> None:
    rec = Recorder()
    cfg = NotifyConfig("https://example.org/ntfy", "t", None, "minimal", frozenset({"new"}), False)
    notify.send(cfg, notify.Message("T", "B", "bell"), sender=rec)
    assert rec.calls[0][0] == "https://example.org/ntfy/t"
    assert rec.calls[0][3] == 10.0


def test_send_sets_bearer_only_with_token() -> None:
    rec = Recorder()
    notify.send(CFG, notify.Message("T", "B", "bell"), sender=rec)
    assert "Authorization" not in rec.calls[0][2]
    with_token = NotifyConfig(
        CFG.server, CFG.topic, "tk_secret", CFG.detail, CFG.events, CFG.allow_http
    )
    notify.send(with_token, notify.Message("T", "B", "bell"), sender=rec)
    assert rec.calls[1][2]["Authorization"] == "Bearer tk_secret"


def test_full_detail_non_ascii_hostname() -> None:
    rec = Recorder()
    msg = notify.build_message([ev(hostname="café-tv")], "full")
    notify.send(CFG, msg, sender=rec)
    _url, body, headers, _timeout = rec.calls[0]
    assert "café-tv" in body.decode("utf-8")
    assert all(value.isascii() for value in headers.values())


@pytest.fixture
def conn(tmp_path: Any) -> Any:
    import ipaddress

    from kapici.scanner import Device

    db = store.open_db(tmp_path / "kapici.db")
    net = ipaddress.IPv4Network("192.168.1.0/24")
    a = Device(ipaddress.IPv4Address("192.168.1.2"), "aa:00:00:00:00:01")
    b = Device(ipaddress.IPv4Address("192.168.1.3"), "aa:00:00:00:00:02")
    store.record_scan(db, net, [a])  # baseline
    store.record_scan(db, net, [a, b])  # b is new
    db.execute(
        "INSERT INTO events (type, mac, ip, created_at) VALUES ('back', ?, ?, ?)",
        ("aa:00:00:00:00:01", "192.168.1.2", "2026-12-22T00:00:00+00:00"),
    )
    db.commit()
    return db


def test_notify_pending_sends_once_and_marks_all(conn: Any) -> None:
    rec = Recorder()
    assert notify.notify_pending(conn, CFG, sender=rec) == 1
    assert len(rec.calls) == 1
    body = rec.calls[0][1].decode()
    assert "192.168.1.3" in body and "192.168.1.2" not in body
    assert store.pending_events(conn) == []


def test_notify_pending_nothing_kept_sends_nothing_but_marks(conn: Any) -> None:
    rec = Recorder()
    only_ip = NotifyConfig(CFG.server, CFG.topic, None, "minimal", frozenset({"ip_changed"}), False)
    assert notify.notify_pending(conn, only_ip, sender=rec) == 0
    assert rec.calls == []
    assert store.pending_events(conn) == []


def test_notify_pending_failure_keeps_events(conn: Any) -> None:
    rec = Recorder(fail=notify.NotifyError("HTTP 500"))
    with pytest.raises(notify.NotifyError):
        notify.notify_pending(conn, CFG, sender=rec)
    assert len(store.pending_events(conn)) == 2


def test_http_errors_hide_token(monkeypatch: pytest.MonkeyPatch) -> None:
    class Failing:
        def open(self, request: urllib.request.Request, timeout: float) -> None:
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(notify, "_OPENER", Failing())
    with pytest.raises(notify.NotifyError) as exc:
        real_http_post(
            "https://ntfy.sh/kapici-test", b"x", {"Authorization": "Bearer tk_secret"}, 10.0
        )
    assert "401" in str(exc.value)
    assert "tk_secret" not in str(exc.value)
    assert "kapici-test" not in str(exc.value)


def test_timeouts_are_notify_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    class Slow:
        def open(self, request: urllib.request.Request, timeout: float) -> None:
            raise TimeoutError("timed out")

    monkeypatch.setattr(notify, "_OPENER", Slow())
    with pytest.raises(notify.NotifyError, match="timed out"):
        real_http_post("https://ntfy.sh/t", b"x", {}, 10.0)


def test_redirects_are_not_followed() -> None:
    # Following a redirect would resend the token, possibly to another host or over http.
    handler = notify._NoRedirect()
    request = urllib.request.Request("https://ntfy.sh/t", data=b"x", method="POST")
    assert handler.redirect_request(request, None, 302, "Found", {}, "http://evil/") is None


@pytest.mark.parametrize(
    "error",
    [
        http.client.BadStatusLine("garbage"),
        http.client.InvalidURL("/kapici-test bad"),
        ValueError("Invalid header value b'Bearer tk_secret'"),
        UnicodeError("label empty or too long"),
    ],
)
def test_unexpected_http_problems_are_clean_errors(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    class Failing:
        def open(self, request: urllib.request.Request, timeout: float) -> None:
            raise error

    monkeypatch.setattr(notify, "_OPENER", Failing())
    with pytest.raises(notify.NotifyError) as exc:
        real_http_post("https://ntfy.sh/kapici-test", b"x", {}, 10.0)
    assert "tk_secret" not in str(exc.value)
    assert "kapici-test" not in str(exc.value)
    assert exc.value.__suppress_context__  # the original text stays out of tracebacks


def test_full_message_starts_with_the_name() -> None:
    msg = notify.build_message([replace(ev(type="back"), alias="Salon TV")], "full")
    assert msg.body == "Salon TV 192.168.1.23 Apple iphone.lan aa:bb:cc:dd:ee:17"


@pytest.mark.parametrize("kind", ["new", "back", "ip_changed"])
def test_minimal_message_never_has_the_name(kind: str) -> None:
    named = notify.build_message([replace(ev(type=kind), alias="Salon TV")], "minimal")
    assert named == notify.build_message([ev(type=kind)], "minimal")


@pytest.fixture
def received(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, list[tuple[str, bytes]]]]:
    """A local server: its address, and the raw Title header and body of every request."""
    requests: list[tuple[str, bytes]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append((self.headers["Title"], body))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    monkeypatch.setattr(notify, "_http_post", real_http_post)
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        notify, "_OPENER", urllib.request.build_opener(urllib.request.ProxyHandler({}))
    )
    with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}", requests
        server.shutdown()
        thread.join()


def test_turkish_title_reaches_the_server(
    received: tuple[str, list[tuple[str, bytes]]], turkish: None
) -> None:
    address, requests = received
    notify.send(replace(CFG, server=address), notify.build_message([ev(), ev()], "minimal"))
    ((title, body),) = requests
    assert title.isascii()
    ((raw, charset),) = decode_header(title)
    assert isinstance(raw, bytes)
    assert raw.decode(str(charset)) == "Ağınızda yeni cihazlar"
    assert body.decode("utf-8") == "192.168.1.23 Apple\n192.168.1.23 Apple"


def test_ascii_title_is_sent_as_before(received: tuple[str, list[tuple[str, bytes]]]) -> None:
    address, requests = received
    notify.send(replace(CFG, server=address), notify.build_message([ev()], "minimal"))
    assert requests[0][0] == "New device on your network"


def test_long_title_stays_on_one_line() -> None:
    encoded = notify._header("ğüşiöç " * 60)
    assert "\n" not in encoded
    assert encoded.isascii()


def test_turkish_messages(turkish: None) -> None:
    assert notify.build_message([ev()], "minimal").title == "Ağınızda yeni cihaz"
    changed = notify.build_message([replace(ev(type="ip_changed"), old_ip="192.168.1.9")], "full")
    assert changed.title == "IP adresi değişti"
    assert changed.body.endswith("(önceki: 192.168.1.9)")
    many = notify.build_message([ev(), ev(type="back"), *[ev()] * 11], "minimal")
    assert many.title == "Ağınızda değişiklikler"
    assert many.body.endswith("\nve 3 tane daha")
