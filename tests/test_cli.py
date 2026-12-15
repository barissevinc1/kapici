import ipaddress
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import __version__, scanner
from kapici.cli import app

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
