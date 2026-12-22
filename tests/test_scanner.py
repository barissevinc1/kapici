import ipaddress
from types import SimpleNamespace
from typing import Any

import pytest
import scapy.sendrecv

from kapici import scanner, system

NET = ipaddress.IPv4Network("192.168.1.0/24")


class _WorkingSocket:
    """Stands in for a layer-2 socket that a pcap provider makes available."""


@pytest.fixture(autouse=True)
def linux_with_raw_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests run as on Linux with packet access, whatever the CI machine is.

    A Windows runner has no Npcap, so Scapy's real layer-2 socket is its "not available"
    stand-in. Tests that cover Windows or a missing Npcap override these two settings.
    """
    from scapy.config import conf

    monkeypatch.setattr(system, "is_windows", lambda: False)
    monkeypatch.setattr(conf, "L2socket", _WorkingSocket)


def _reply(ip: str, mac: str) -> tuple[None, SimpleNamespace]:
    return (None, SimpleNamespace(psrc=ip, hwsrc=mac))


def test_arp_scan_returns_sorted_unique_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, Any] = {}

    def fake_srp(packet: Any, **kwargs: Any) -> tuple[list[Any], list[Any]]:
        calls.update(kwargs)
        answered = [
            _reply("192.168.1.20", "AA:BB:CC:00:00:02"),
            _reply("192.168.1.3", "aa:bb:cc:00:00:01"),
            _reply("192.168.1.20", "aa:bb:cc:00:00:02"),  # duplicate answer
            _reply("10.0.0.9", "aa:bb:cc:00:00:09"),  # outside the target: ignored
        ]
        return answered, []

    monkeypatch.setattr(scapy.sendrecv, "srp", fake_srp)
    devices = scanner.arp_scan(NET, iface="eth0", timeout=1)

    assert [str(d.ip) for d in devices] == ["192.168.1.3", "192.168.1.20"]
    assert devices[1].mac == "aa:bb:cc:00:00:02"
    assert calls["iface"] == "eth0"
    assert calls["inter"] > 0  # never flood the network


def test_arp_scan_explains_missing_privileges(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_srp(packet: Any, **kwargs: Any) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(scapy.sendrecv, "srp", fake_srp)
    with pytest.raises(scanner.ScanPermissionError, match="CAP_NET_RAW"):
        scanner.arp_scan(NET)


def test_detect_local_network_reads_real_routing_table() -> None:
    # Uses the real Scapy routing table: it must either find a network or fail
    # with a clear NetworkDetectionError, never crash.
    from kapici.network import NetworkDetectionError

    try:
        network, iface = scanner.detect_local_network()
    except NetworkDetectionError:
        return
    assert isinstance(network, ipaddress.IPv4Network)
    assert iface


GW_ROUTE = ("eth0", "192.168.1.10", "192.168.1.1")


@pytest.fixture
def fake_route(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    import scapy.route  # noqa: F401  (populates conf.route)
    from scapy.config import conf

    state: dict[str, Any] = {"route": GW_ROUTE}
    monkeypatch.setattr(conf.route, "route", lambda dst, **kw: state["route"])
    return state


def test_probe_gateway_returns_lowercase_mac(
    monkeypatch: pytest.MonkeyPatch, fake_route: dict[str, Any]
) -> None:
    seen: dict[str, Any] = {}

    def fake_srp1(packet: Any, **kwargs: Any) -> Any:
        seen["pdst"] = packet.pdst
        seen.update(kwargs)
        return SimpleNamespace(hwsrc="AA:BB:CC:DD:EE:FF")

    monkeypatch.setattr(scapy.sendrecv, "srp1", fake_srp1)
    gateway = scanner.probe_gateway(timeout=1)
    assert gateway == scanner.Gateway(
        ipaddress.IPv4Address("192.168.1.1"), "aa:bb:cc:dd:ee:ff", "eth0"
    )
    assert seen["pdst"] == "192.168.1.1"
    assert seen["iface"] == "eth0"


def test_probe_gateway_without_default_route(
    monkeypatch: pytest.MonkeyPatch, fake_route: dict[str, Any]
) -> None:
    from kapici.network import NetworkDetectionError

    def must_not_send(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no packet without a gateway")

    fake_route["route"] = ("lo", "0.0.0.0", "0.0.0.0")
    monkeypatch.setattr(scapy.sendrecv, "srp1", must_not_send)
    with pytest.raises(NetworkDetectionError):
        scanner.probe_gateway()


def test_probe_gateway_no_answer(
    monkeypatch: pytest.MonkeyPatch, fake_route: dict[str, Any]
) -> None:
    from kapici.network import NetworkDetectionError

    monkeypatch.setattr(scapy.sendrecv, "srp1", lambda *a, **k: None)
    with pytest.raises(NetworkDetectionError):
        scanner.probe_gateway()


def test_probe_gateway_needs_privileges(
    monkeypatch: pytest.MonkeyPatch, fake_route: dict[str, Any]
) -> None:
    def fake_srp1(*args: Any, **kwargs: Any) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(scapy.sendrecv, "srp1", fake_srp1)
    with pytest.raises(scanner.ScanPermissionError):
        scanner.probe_gateway()


def test_windows_permission_hint_mentions_npcap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: True)
    hint = scanner.permission_hint()
    assert "npcap.com" in hint
    assert "Run as administrator" in hint
    assert "sudo" not in hint


def test_linux_permission_hint_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: False)
    assert "CAP_NET_RAW" in scanner.permission_hint()


class _NotAvailableSocket:
    """Stands in for Scapy's layer-2 socket when no pcap provider (Npcap) is installed."""


def _must_not_send(*args: Any, **kwargs: Any) -> None:
    raise AssertionError("nothing may be sent without Npcap")


def test_missing_npcap_detected_before_sending(
    monkeypatch: pytest.MonkeyPatch, fake_route: dict[str, Any]
) -> None:
    from scapy.config import conf

    monkeypatch.setattr(conf, "L2socket", _NotAvailableSocket)
    monkeypatch.setattr(scapy.sendrecv, "srp", _must_not_send)
    monkeypatch.setattr(scapy.sendrecv, "srp1", _must_not_send)
    with pytest.raises(scanner.ScanPermissionError):
        scanner.arp_scan(NET)
    with pytest.raises(scanner.ScanPermissionError):
        scanner.probe_gateway()


def test_layer2_runtime_error_is_permission_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_srp(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("Sniffing and sending packets is not available at layer 2: ...")

    monkeypatch.setattr(scapy.sendrecv, "srp", fake_srp)
    with pytest.raises(scanner.ScanPermissionError):
        scanner.arp_scan(NET)


def test_other_runtime_errors_propagate(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_srp(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("something else broke")

    monkeypatch.setattr(scapy.sendrecv, "srp", fake_srp)
    with pytest.raises(RuntimeError, match="something else"):
        scanner.arp_scan(NET)


def test_windows_permission_error_uses_windows_message(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_srp(*args: Any, **kwargs: Any) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setattr(scapy.sendrecv, "srp", fake_srp)
    with pytest.raises(scanner.ScanPermissionError, match="npcap.com"):
        scanner.arp_scan(NET)


def test_windows_oserror_is_permission_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_srp(*args: Any, **kwargs: Any) -> None:
        raise OSError(22, "Error opening adapter")

    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setattr(scapy.sendrecv, "srp", fake_srp)
    with pytest.raises(scanner.ScanPermissionError, match="npcap.com"):
        scanner.arp_scan(NET)


def test_linux_oserror_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_srp(*args: Any, **kwargs: Any) -> None:
        raise OSError(19, "No such device")

    monkeypatch.setattr(system, "is_windows", lambda: False)
    monkeypatch.setattr(scapy.sendrecv, "srp", fake_srp)
    with pytest.raises(OSError, match="No such device"):
        scanner.arp_scan(NET)


ADAPTERS = {
    "Wi-Fi": "\\Device\\NPF_{A}",
    "\\Device\\NPF_{A}": "\\Device\\NPF_{A}",
    "Ethernet": "\\Device\\NPF_{B}",
}


@pytest.fixture
def fake_adapters(monkeypatch: pytest.MonkeyPatch) -> None:
    import scapy.interfaces

    def resolve(name: str, retry: bool = True) -> SimpleNamespace:
        if name not in ADAPTERS:
            raise ValueError(f"Interface '{name}' not found !")
        return SimpleNamespace(network_name=ADAPTERS[name])

    monkeypatch.setattr(scapy.interfaces, "resolve_iface", resolve)


def test_same_interface_friendly_and_device_name(fake_adapters: None) -> None:
    assert scanner.same_interface("Wi-Fi", "\\Device\\NPF_{A}")


def test_different_adapters_are_different(fake_adapters: None) -> None:
    assert not scanner.same_interface("Wi-Fi", "Ethernet")


def test_unknown_interface_is_not_same(fake_adapters: None) -> None:
    assert not scanner.same_interface("nope", "Wi-Fi")


def test_windows_oserror_keeps_original_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    # Wi-Fi dropping mid-scan is not an Npcap problem; the real reason must stay visible.
    def fake_srp(*args: Any, **kwargs: Any) -> None:
        raise OSError(22, "Error opening adapter: the device is not ready")

    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setattr(scapy.sendrecv, "srp", fake_srp)
    with pytest.raises(scanner.ScanPermissionError, match="device is not ready"):
        scanner.arp_scan(NET)
