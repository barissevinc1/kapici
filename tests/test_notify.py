from datetime import UTC, datetime

import pytest

from kapici import notify
from kapici.store import PendingEvent

from .conftest import FakeNtfy


def event(type_: str = "new", **kw: object) -> PendingEvent:
    base: dict[str, object] = {
        "id": 1,
        "type": type_,
        "mac": "b8:27:eb:12:34:56",
        "ip": "192.168.1.2",
        "old_ip": None,
        "created_at": datetime(2026, 12, 20, tzinfo=UTC),
        "vendor": "Raspberry Pi Foundation",
        "hostname": None,
        "alias": None,
        "random_mac": False,
    }
    base.update(kw)
    return PendingEvent(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "url",
    [
        "https://ntfy.sh/my-secret-topic",
        "http://192.168.1.10:8080/kapici",
        "http://localhost/kapici",
    ],
)
def test_valid_urls(url: str) -> None:
    assert notify.validate_url(url) == url


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("http://ntfy.sh/topic", "https"),  # plain http over the internet
        ("https://ntfy.sh/", "topic"),
        ("https://user:pass@ntfy.sh/topic", "TOKEN"),
        ("ftp://ntfy.sh/topic", "https://"),
        ("not a url", "https://"),
    ],
)
def test_unsafe_urls_are_refused(url: str, reason: str) -> None:
    with pytest.raises(notify.NotifyError, match=reason):
        notify.validate_url(url)


def test_config_comes_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    assert notify.NtfyConfig.from_env() is None
    monkeypatch.setenv("KAPICI_NTFY_URL", "https://ntfy.sh/topic")
    monkeypatch.setenv("KAPICI_NTFY_TOKEN", "tk_secret")
    assert notify.NtfyConfig.from_env() == notify.NtfyConfig("https://ntfy.sh/topic", "tk_secret")


def test_message_for_one_new_device() -> None:
    title, body, priority = notify.build_message([event()])
    assert title == "Kapici: 1 new device"
    assert body == "Raspberry Pi Foundation (b8:27:eb:12:34:56) at 192.168.1.2"
    assert priority == "high"


def test_message_prefers_alias_and_mentions_random_mac() -> None:
    _, body, _ = notify.build_message(
        [
            event(alias="Salon TV"),
            event(id=2, mac="da:a1:19:00:00:01", vendor=None, random_mac=True),
        ]
    )
    lines = body.splitlines()
    assert lines[0].startswith("Salon TV")
    assert lines[1].startswith("device with a random MAC")


def test_message_for_mixed_events_and_long_lists() -> None:
    events = [event(id=i) for i in range(12)] + [
        event("ip_changed", id=99, ip="192.168.1.9", old_ip="192.168.1.2")
    ]
    title, body, priority = notify.build_message(events)
    assert title == "Kapici: 13 network changes"
    assert body.splitlines()[0].startswith("New: ")
    assert "and 3 more" in body
    assert priority == "high"
    title, _, priority = notify.build_message([events[-1]])
    assert title == "Kapici: 1 IP address changed"
    assert priority == "default"


def test_send_posts_to_ntfy_with_token(fake_ntfy: FakeNtfy) -> None:
    notify.send(notify.NtfyConfig(fake_ntfy.url, "tk_secret"), "Kapıcı: test", "Merhaba ağ", "high")
    [request] = fake_ntfy.requests
    headers = request["headers"]
    assert isinstance(headers, dict)
    assert request["path"] == "/kapici-test"
    assert request["body"] == "Merhaba ağ"
    assert headers["Authorization"] == "Bearer tk_secret"
    assert headers["Priority"] == "high"
    assert headers["Title"] == "Kap?c?: test"  # headers stay ASCII


def test_send_without_token_sends_no_authorization(fake_ntfy: FakeNtfy) -> None:
    notify.send(notify.NtfyConfig(fake_ntfy.url), "t", "b")
    headers = fake_ntfy.requests[0]["headers"]
    assert isinstance(headers, dict)
    assert "Authorization" not in headers


def test_send_reports_rejected_token(fake_ntfy: FakeNtfy) -> None:
    fake_ntfy.status = 403
    with pytest.raises(notify.NotifyError, match="access token"):
        notify.send(notify.NtfyConfig(fake_ntfy.url, "wrong"), "t", "b")


def test_send_reports_unreachable_server() -> None:
    with pytest.raises(notify.NotifyError, match="could not reach"):
        notify.send(notify.NtfyConfig("http://127.0.0.1:9/kapici"), "t", "b")
