import ipaddress
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import __version__, scanner
from kapici.cli import app

from .conftest import FakeNtfy

runner = CliRunner()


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


def _scans_with_a_new_device() -> list[list[scanner.Device]]:
    known = [scanner.Device(ipaddress.IPv4Address("192.168.1.5"), "aa:bb:cc:dd:ee:01")]
    stranger = scanner.Device(ipaddress.IPv4Address("192.168.1.66"), "aa:bb:cc:dd:ee:66")
    return [known, [*known, stranger], [*known, stranger]]


def test_scan_notifies_new_devices_once(
    monkeypatch: pytest.MonkeyPatch, fake_ntfy: FakeNtfy
) -> None:
    monkeypatch.setenv("KAPICI_NTFY_URL", fake_ntfy.url)
    for found in _scans_with_a_new_device():
        monkeypatch.setattr(scanner, "arp_scan", lambda *a, _f=found, **k: _f)
        assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    # Baseline: nothing. Second scan: one notification. Third scan: no repeat.
    assert len(fake_ntfy.requests) == 1
    assert "aa:bb:cc:dd:ee:66" in str(fake_ntfy.requests[0]["body"])


def test_failed_notification_is_retried(
    monkeypatch: pytest.MonkeyPatch, fake_ntfy: FakeNtfy
) -> None:
    monkeypatch.setenv("KAPICI_NTFY_URL", fake_ntfy.url)
    scans = _scans_with_a_new_device()
    fake_ntfy.status = 500
    for found in scans[:2]:
        monkeypatch.setattr(scanner, "arp_scan", lambda *a, _f=found, **k: _f)
        result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
        assert result.exit_code == 0  # a failed notification does not fail the scan
    assert "will retry" in result.output
    fake_ntfy.status = 200
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: scans[2])
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    assert len(fake_ntfy.requests) == 2  # the failed try, then the successful retry


def test_bad_notify_settings_stop_before_scanning(monkeypatch: pytest.MonkeyPatch) -> None:
    def must_not_scan(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("scan must not run")

    monkeypatch.setattr(scanner, "arp_scan", must_not_scan)
    bad_event = runner.invoke(app, ["scan", "-n", "192.168.1.0/24", "--notify-on", "nwe"])
    assert bad_event.exit_code == 2
    assert "unknown event" in bad_event.output
    monkeypatch.setenv("KAPICI_NTFY_URL", "http://ntfy.sh/topic")
    insecure = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert insecure.exit_code == 2
    assert "https" in insecure.output


def test_notify_test_command(monkeypatch: pytest.MonkeyPatch, fake_ntfy: FakeNtfy) -> None:
    assert runner.invoke(app, ["notify-test"]).exit_code == 2  # not configured
    monkeypatch.setenv("KAPICI_NTFY_URL", fake_ntfy.url)
    ok = runner.invoke(app, ["notify-test"])
    assert ok.exit_code == 0
    assert len(fake_ntfy.requests) == 1
    fake_ntfy.status = 401
    assert runner.invoke(app, ["notify-test"]).exit_code == 5
