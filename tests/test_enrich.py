import ipaddress
import time

import pytest

from kapici import enrich
from kapici.scanner import Device


@pytest.mark.parametrize(
    ("mac", "expected"),
    [
        ("b8:27:eb:12:34:56", False),  # globally unique (Raspberry Pi)
        ("da:a1:19:00:00:01", True),  # locally administered: random
        ("02:00:00:00:00:01", True),
        ("03:00:00:00:00:01", False),  # multicast, not a device address
    ],
)
def test_is_random_mac(mac: str, expected: bool) -> None:
    assert enrich.is_random_mac(mac) is expected


def test_vendor_from_bundled_database() -> None:
    assert enrich.lookup_vendor("b8:27:eb:12:34:56") == "Raspberry Pi Foundation"


def test_no_vendor_for_random_or_unknown_mac(monkeypatch: pytest.MonkeyPatch) -> None:
    assert enrich.lookup_vendor("da:a1:19:00:00:01") is None
    from scapy.config import conf

    # Scapy returns the MAC itself when the OUI is not in its database.
    monkeypatch.setattr(conf.manufdb, "lookup", lambda mac: (mac, mac))
    assert enrich.lookup_vendor("00:11:22:33:44:55") is None


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("printer.lan", "printer.lan"),
        ("evil\x1b]0;pwned\x07.lan", "evil]0;pwned.lan"),
        ("has space\n", "hasspace"),
        ("", None),
        ("\x1b\x07", None),
    ],
)
def test_clean_hostname_strips_control_characters(raw: str, clean: str | None) -> None:
    assert enrich.clean_hostname(raw) == clean


def test_resolve_hostnames_skips_unknown_and_slow() -> None:
    def resolver(ip: str) -> str | None:
        if ip == "192.168.1.3":
            time.sleep(2)  # too slow: dropped
            return "slow.lan"
        return {"192.168.1.2": "printer.lan"}.get(ip)

    started = time.monotonic()
    names = enrich.resolve_hostnames(
        ["192.168.1.2", "192.168.1.3", "192.168.1.4"], timeout=0.3, resolver=resolver
    )
    assert names == {"192.168.1.2": "printer.lan"}
    assert time.monotonic() - started < 1.5


def test_enrich_combines_details(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(enrich, "_reverse_dns", lambda ip: "pi.lan")
    pi = Device(ipaddress.IPv4Address("192.168.1.2"), "b8:27:eb:12:34:56")
    phone = Device(ipaddress.IPv4Address("192.168.1.3"), "da:a1:19:00:00:01")
    info = enrich.enrich([pi, phone])
    assert info[pi.mac] == enrich.DeviceInfo("Raspberry Pi Foundation", "pi.lan", False)
    assert info[phone.mac] == enrich.DeviceInfo(None, "pi.lan", True)
    assert enrich.enrich([pi], resolve=False)[pi.mac].hostname is None
