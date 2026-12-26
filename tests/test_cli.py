import ipaddress
import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import __version__, scanner, store
from kapici.cli import app
from kapici.network import NetworkDetectionError

runner = CliRunner()

HOME_ROUTER = scanner.Gateway(ipaddress.IPv4Address("192.168.1.1"), "00:11:22:33:44:55", "eth0")
OTHER_ROUTER = scanner.Gateway(ipaddress.IPv4Address("192.168.1.1"), "66:55:44:33:22:11", "eth0")
ONE = [scanner.Device(ipaddress.IPv4Address("192.168.1.5"), "aa:bb:cc:dd:ee:01")]


@pytest.fixture(autouse=True)
def home_router(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI tests never send the real gateway probe; they sit behind HOME_ROUTER."""
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: HOME_ROUTER)


def _must_not_scan(*args: Any, **kwargs: Any) -> None:
    raise AssertionError("scan must not run")


def test_version_prints_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_scan_refuses_public_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def must_not_scan(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("scan must not run")

    monkeypatch.setattr(scanner, "arp_scan", must_not_scan)
    result = runner.invoke(app, ["scan", "--network", "8.8.8.0/24"])
    assert result.exit_code == 2
    assert "not a private network" in result.output


def test_scan_lists_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    found = [scanner.Device(ipaddress.IPv4Address("192.168.1.5"), "aa:bb:cc:dd:ee:ff")]
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: found)
    result = runner.invoke(app, ["scan", "--network", "192.168.1.0/24"])
    assert result.exit_code == 0
    assert "192.168.1.5" in result.output
    assert "aa:bb:cc:dd:ee:ff" in result.output


def test_scan_detects_network_when_not_given(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(
        scanner,
        "detect_local_network",
        lambda: (ipaddress.IPv4Network("192.168.50.0/24"), "wlan0"),
    )
    wlan_router = scanner.Gateway(
        ipaddress.IPv4Address("192.168.50.1"), "00:11:22:33:44:55", "wlan0"
    )
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: wlan_router)

    def fake_scan(target: ipaddress.IPv4Network, **kwargs: Any) -> list[scanner.Device]:
        seen["target"], seen["iface"] = target, kwargs["iface"]
        return []

    monkeypatch.setattr(scanner, "arp_scan", fake_scan)
    result = runner.invoke(app, ["scan"])
    assert result.exit_code == 0
    assert seen == {"target": ipaddress.IPv4Network("192.168.50.0/24"), "iface": "wlan0"}


def test_scan_reports_missing_privileges(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_raw_socket(*args: Any, **kwargs: Any) -> None:
        raise scanner.ScanPermissionError("needs CAP_NET_RAW")

    monkeypatch.setattr(scanner, "arp_scan", no_raw_socket)
    result = runner.invoke(app, ["scan", "--network", "192.168.1.0/24"])
    assert result.exit_code == 3
    assert "CAP_NET_RAW" in result.output


def test_scan_saves_inventory_and_flags_new_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    first = [scanner.Device(ipaddress.IPv4Address("192.168.1.5"), "aa:bb:cc:dd:ee:01")]
    second = first + [scanner.Device(ipaddress.IPv4Address("192.168.1.6"), "aa:bb:cc:dd:ee:02")]

    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: first)
    baseline = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert baseline.exit_code == 0
    assert "First scan" in baseline.output
    assert "NEW" not in baseline.output

    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: second)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert result.exit_code == 0
    new_lines = [line for line in result.output.splitlines() if "NEW" in line]
    assert len(new_lines) == 1
    assert "aa:bb:cc:dd:ee:02" in new_lines[0]

    listing = runner.invoke(app, ["devices"])
    assert listing.exit_code == 0
    assert "aa:bb:cc:dd:ee:01" in listing.output
    assert "aa:bb:cc:dd:ee:02" in listing.output


def test_scan_no_save_leaves_inventory_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    found = [scanner.Device(ipaddress.IPv4Address("192.168.1.5"), "aa:bb:cc:dd:ee:01")]
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: found)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "--no-save"]).exit_code == 0
    assert "inventory is empty" in runner.invoke(app, ["devices"]).output


def test_unreadable_inventory_gives_clean_error(tmp_path: Path) -> None:
    bad = tmp_path / "not-a-db"
    bad.write_text("this is not sqlite")
    result = runner.invoke(app, ["devices", "--db", str(bad)])
    assert result.exit_code == 4
    assert "cannot open the inventory" in result.output


def test_scan_shows_vendor_hostname_and_random_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import enrich

    found = [
        scanner.Device(ipaddress.IPv4Address("192.168.1.2"), "b8:27:eb:12:34:56"),
        scanner.Device(ipaddress.IPv4Address("192.168.1.3"), "da:a1:19:00:00:01"),
    ]
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: found)
    monkeypatch.setattr(enrich, "_reverse_dns", lambda ip: "pi.lan" if ip.endswith(".2") else None)

    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert result.exit_code == 0
    pi_line = next(line for line in result.output.splitlines() if "b8:27:eb" in line)
    assert "Raspberry Pi" in pi_line
    assert "pi.lan" in pi_line
    phone_line = next(line for line in result.output.splitlines() if "da:a1:19" in line)
    assert "(random MAC)" in phone_line

    listing = runner.invoke(app, ["devices"])
    assert "pi.lan" in listing.output
    assert "(random MAC)" in listing.output


def test_no_resolve_sends_no_dns_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import enrich

    def must_not_resolve(ip: str) -> None:
        raise AssertionError("reverse DNS must not run with --no-resolve")

    found = [scanner.Device(ipaddress.IPv4Address("192.168.1.2"), "b8:27:eb:12:34:56")]
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: found)
    monkeypatch.setattr(enrich, "_reverse_dns", must_not_resolve)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "--no-resolve"])
    assert result.exit_code == 0


def test_first_saved_scan_records_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert result.exit_code == 0
    assert "Home network saved: 192.168.1.0/24, router 192.168.1.1 (00:11:22:33:44:55)." in (
        result.output
    )
    shown = runner.invoke(app, ["home"])
    assert shown.exit_code == 0
    assert "192.168.1.0/24" in shown.output
    assert "00:11:22:33:44:55" in shown.output


def test_scan_blocked_on_other_router(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: OTHER_ROUTER)
    monkeypatch.setattr(scanner, "arp_scan", _must_not_scan)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert result.exit_code == 5
    assert "Not on your home network" in result.output


def test_scan_blocked_on_other_network_with_explicit_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    monkeypatch.setattr(scanner, "arp_scan", _must_not_scan)
    assert runner.invoke(app, ["scan", "-n", "192.168.2.0/24"]).exit_code == 5


def test_no_save_is_locked_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: OTHER_ROUTER)
    monkeypatch.setattr(scanner, "arp_scan", _must_not_scan)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "--no-save"]).exit_code == 5


def test_no_save_does_not_create_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "--no-save"])
    assert result.exit_code == 0
    assert not store.default_db_path().exists()


def test_home_forget_then_rescan_records_new_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    forget = runner.invoke(app, ["home", "forget", "--yes"])
    assert forget.exit_code == 0
    assert "aa:bb:cc:dd:ee:01" in runner.invoke(app, ["devices"]).output
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: OTHER_ROUTER)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert result.exit_code == 0
    assert "66:55:44:33:22:11" in result.output


def test_home_forget_without_home() -> None:
    result = runner.invoke(app, ["home", "forget", "--yes"])
    assert result.exit_code == 0
    assert "No home network is recorded." in result.output


def test_home_forget_asks_for_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    runner.invoke(app, ["home", "forget"], input="n\n")
    assert "00:11:22:33:44:55" in runner.invoke(app, ["home"]).output


def test_probe_failure_is_clean_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_gateway(**kwargs: Any) -> None:
        raise NetworkDetectionError("no gateway")

    monkeypatch.setattr(scanner, "probe_gateway", no_gateway)
    monkeypatch.setattr(scanner, "arp_scan", _must_not_scan)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert result.exit_code == 2
    assert "no gateway" in result.output
    assert "Traceback" not in result.output


def test_interface_other_than_checked_one_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    # The router check ran on eth0; sweeping wlan1 could reach someone else's network.
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    monkeypatch.setattr(scanner, "arp_scan", _must_not_scan)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "-i", "wlan1"])
    assert result.exit_code == 5
    assert "wlan1" in result.output


def test_interface_matching_checked_one_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "-i", "eth0"]).exit_code == 0


def test_upgraded_install_records_home_without_new_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sqlite3

    path = store.default_db_path()
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as raw:
        raw.executescript(store._MIGRATIONS[0])
        raw.execute("PRAGMA user_version = 1")
        raw.execute(
            "INSERT INTO devices (mac, last_ip, first_seen, last_seen) VALUES (?, ?, ?, ?)",
            (
                "aa:bb:cc:dd:ee:01",
                "192.168.1.5",
                "2026-12-20T12:00:00+00:00",
                "2026-12-20T12:00:00+00:00",
            ),
        )
    raw.close()
    two = ONE + [scanner.Device(ipaddress.IPv4Address("192.168.1.6"), "aa:bb:cc:dd:ee:02")]
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: two)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert result.exit_code == 0
    assert "Home network saved" in result.output
    assert "First scan" not in result.output
    new_lines = [line for line in result.output.splitlines() if "NEW" in line]
    assert len(new_lines) == 1 and "aa:bb:cc:dd:ee:02" in new_lines[0]


@pytest.fixture
def windows_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    import scapy.interfaces

    names = {"Wi-Fi": "\\Device\\NPF_{A}", "\\Device\\NPF_{A}": "\\Device\\NPF_{A}"}

    def resolve(name: str, retry: bool = True) -> SimpleNamespace:
        if name not in names:
            raise ValueError(f"Interface '{name}' not found !")
        return SimpleNamespace(network_name=names[name])

    monkeypatch.setattr(scapy.interfaces, "resolve_iface", resolve)


def test_unknown_interface_is_refused(
    monkeypatch: pytest.MonkeyPatch, windows_adapters: None
) -> None:
    router = scanner.Gateway(ipaddress.IPv4Address("192.168.1.1"), "00:11:22:33:44:55", "Wi-Fi")
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: router)
    monkeypatch.setattr(scanner, "arp_scan", _must_not_scan)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "-i", "nope"])
    assert result.exit_code == 5


def test_friendly_name_of_checked_adapter_is_allowed(
    monkeypatch: pytest.MonkeyPatch, windows_adapters: None
) -> None:
    router = scanner.Gateway(
        ipaddress.IPv4Address("192.168.1.1"), "00:11:22:33:44:55", "\\Device\\NPF_{A}"
    )
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: router)
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "-i", "Wi-Fi"])
    assert result.exit_code == 0


def test_unencodable_output_is_replaced() -> None:
    import io

    from kapici.cli import make_output_safe

    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", newline="\n")
    make_output_safe(stream)
    stream.write("☃-tv café\n")
    stream.flush()
    assert raw.getvalue().decode("cp1252") == "?-tv café\n"


def test_non_wrapper_streams_are_left_alone() -> None:
    import io

    from kapici.cli import make_output_safe

    make_output_safe(io.StringIO())


def test_no_args_still_shows_help() -> None:
    result = runner.invoke(app, [])
    assert "Usage" in result.output


class Posts:
    """Records what would have been sent to ntfy."""

    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[tuple[str, bytes, Any]] = []
        self.fail = fail

    def __call__(self, url: str, body: bytes, headers: Any, timeout: float) -> None:
        self.calls.append((url, body, headers))
        if self.fail:
            raise self.fail


TWO = ONE + [scanner.Device(ipaddress.IPv4Address("192.168.1.6"), "aa:bb:cc:dd:ee:02")]


def _scan_twice(monkeypatch: pytest.MonkeyPatch, *extra: str) -> Any:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: TWO)
    return runner.invoke(app, ["scan", "-n", "192.168.1.0/24", *extra])


def test_scan_without_config_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    # The autouse no_real_http fixture raises if anything is sent.
    assert _scan_twice(monkeypatch).exit_code == 0


def test_baseline_scan_sends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config, notify

    config.init_notify_config()
    posts = Posts()
    monkeypatch.setattr(notify, "_http_post", posts)
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    assert posts.calls == []


def test_new_device_triggers_one_notification(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config, notify

    cfg = config.init_notify_config()
    posts = Posts()
    monkeypatch.setattr(notify, "_http_post", posts)
    result = _scan_twice(monkeypatch)
    assert result.exit_code == 0
    assert len(posts.calls) == 1
    url, body, _headers = posts.calls[0]
    assert url == f"https://ntfy.sh/{cfg.topic}"
    assert "192.168.1.6" in body.decode()
    assert "Notification sent (1 device(s))." in result.output
    assert cfg.topic not in result.output


def test_failed_notification_is_retried_next_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config, notify

    config.init_notify_config()
    monkeypatch.setattr(notify, "_http_post", Posts(fail=notify.NotifyError("timed out")))
    result = _scan_twice(monkeypatch)
    assert result.exit_code == 0
    assert "Warning: notification not sent: timed out" in result.output
    posts = Posts()
    monkeypatch.setattr(notify, "_http_post", posts)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    assert len(posts.calls) == 1
    assert "192.168.1.6" in posts.calls[0][1].decode()


def test_no_notify_flag_skips(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config

    config.init_notify_config()
    assert _scan_twice(monkeypatch, "--no-notify").exit_code == 0


def test_scan_with_broken_config_still_saves(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config

    path = config.default_config_path()
    path.parent.mkdir(parents=True)
    path.write_text("[notify\n")
    result = _scan_twice(monkeypatch)
    assert result.exit_code == 0
    assert "Warning: notification not sent" in result.output
    assert "aa:bb:cc:dd:ee:02" in runner.invoke(app, ["devices"]).output


def test_notify_init_then_test(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config, notify

    init = runner.invoke(app, ["notify", "init"])
    assert init.exit_code == 0
    cfg = config.load_notify_config()
    assert cfg is not None
    assert cfg.topic in init.output
    posts = Posts()
    monkeypatch.setattr(notify, "_http_post", posts)
    result = runner.invoke(app, ["notify", "test"])
    assert result.exit_code == 0
    assert posts.calls[0][0] == f"https://ntfy.sh/{cfg.topic}"
    assert "Test notification sent" in result.output


def test_notify_init_twice_fails_cleanly() -> None:
    assert runner.invoke(app, ["notify", "init"]).exit_code == 0
    again = runner.invoke(app, ["notify", "init"])
    assert again.exit_code == 6
    assert "already" in again.output


def test_notify_test_without_config() -> None:
    result = runner.invoke(app, ["notify", "test"])
    assert result.exit_code == 6
    assert "kapici notify init" in result.output


def test_notify_test_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config, notify

    config.init_notify_config()
    monkeypatch.setattr(notify, "_http_post", Posts(fail=notify.NotifyError("HTTP 403")))
    result = runner.invoke(app, ["notify", "test"])
    assert result.exit_code == 6
    assert "HTTP 403" in result.output


def test_token_never_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config, notify

    config.init_notify_config()
    monkeypatch.setenv("KAPICI_NTFY_TOKEN", "tk_supersecret")
    posts = Posts(fail=notify.NotifyError("HTTP 401"))
    monkeypatch.setattr(notify, "_http_post", posts)
    outputs = [_scan_twice(monkeypatch).output, runner.invoke(app, ["notify", "test"]).output]
    assert posts.calls  # the token was used
    assert all("tk_supersecret" not in out for out in outputs)


def test_database_problem_while_notifying_keeps_the_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    import sqlite3

    from kapici import config, notify

    def locked(*args: Any, **kwargs: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    config.init_notify_config()
    monkeypatch.setattr(notify, "_http_post", Posts())
    monkeypatch.setattr(store, "mark_notified", locked)
    result = _scan_twice(monkeypatch)
    assert result.exit_code == 0
    assert "database is locked" in result.output
    assert "192.168.1.6" in result.output  # the device table is still printed


def test_scan_shows_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    assert runner.invoke(app, ["name", "set", "192.168.1.5", "Salon TV"]).exit_code == 0
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    (line,) = [x for x in result.output.splitlines() if ONE[0].mac in x]
    assert line.split(ONE[0].mac)[1].split()[:2] == ["Salon", "TV"]  # before the manufacturer


def test_scan_no_save_shows_names_without_creating_an_inventory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    dry = ["scan", "-n", "192.168.1.0/24", "--no-save"]
    assert runner.invoke(app, dry).exit_code == 0
    assert not store.default_db_path().exists()
    assert runner.invoke(app, dry[:-1]).exit_code == 0
    assert runner.invoke(app, ["name", "set", "192.168.1.5", "Salon TV"]).exit_code == 0
    assert "Salon TV" in runner.invoke(app, dry).output


def test_unreadable_names_do_not_stop_a_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config, notify

    def locked(conn: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("database is locked")

    config.init_notify_config()
    posts = Posts()
    monkeypatch.setattr(notify, "_http_post", posts)
    monkeypatch.setattr(store, "get_aliases", locked)
    result = _scan_twice(monkeypatch)
    assert result.exit_code == 0
    assert len(posts.calls) == 1
    assert "Warning: could not read the device names" in result.output
    assert "aa:bb:cc:dd:ee:02" in result.output
    dry = runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "--no-save"])
    assert dry.exit_code == 0 and "aa:bb:cc:dd:ee:02" in dry.output


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
@pytest.mark.parametrize(("mode", "warns"), [(0o644, True), (0o640, True), (0o600, False)])
def test_notify_test_warns_about_a_readable_config(
    monkeypatch: pytest.MonkeyPatch, mode: int, warns: bool
) -> None:
    from kapici import config, notify

    sent = Posts()
    monkeypatch.setattr(notify, "_http_post", sent)
    topic = config.init_notify_config().topic
    path = config.default_config_path()
    path.chmod(mode)
    result = runner.invoke(app, ["notify", "test"])
    assert result.exit_code == 0
    assert len(sent.calls) == 1
    assert (f"chmod 600 {path}" in result.stderr) is warns
    assert topic not in result.stderr


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_the_warning_does_not_hide_a_failed_test(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici import config, notify

    monkeypatch.setattr(notify, "_http_post", Posts(fail=notify.NotifyError("timed out")))
    config.init_notify_config()
    config.default_config_path().chmod(0o644)
    result = runner.invoke(app, ["notify", "test"])
    assert result.exit_code == 6
    assert "timed out" in result.stderr
