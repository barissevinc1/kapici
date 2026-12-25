"""ARP discovery of devices on the local network.

Scapy is imported lazily so the rest of Kapici (and its tests) work without
raw-socket privileges.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from kapici import system
from kapici.network import NetworkDetectionError, pick_local_network
from kapici.texts import t

DEFAULT_TIMEOUT = 2.0
# Pause between ARP requests, so a scan never floods the network.
DEFAULT_INTER = 0.005


def permission_hint() -> str:
    """What to do when packets cannot be sent, for this platform."""
    if system.is_windows():
        return t(
            "ARP scanning on Windows needs Npcap (https://npcap.com). Install it, then run "
            "Kapici again; if Npcap was installed in admin-only mode, use a terminal opened "
            'with "Run as administrator".'
        )
    return t(
        "ARP scanning needs raw socket access. Run with sudo, or grant only "
        "CAP_NET_RAW to the Python interpreter (see docs)."
    )


class ScanPermissionError(PermissionError):
    """Raw sockets are not allowed for this user, or Npcap is missing on Windows."""


@contextmanager
def _send_guard() -> Iterator[None]:
    """Turn "cannot send packets here" into ScanPermissionError with advice for this platform."""
    from scapy.config import conf

    # Without a pcap provider (Npcap on Windows) Scapy installs a stand-in layer-2 socket.
    if getattr(conf.L2socket, "__name__", "") == "_NotAvailableSocket":
        raise ScanPermissionError(permission_hint())
    try:
        yield
    except PermissionError as exc:
        raise ScanPermissionError(permission_hint()) from exc
    except RuntimeError as exc:
        if "not available at layer 2" in str(exc):
            raise ScanPermissionError(permission_hint()) from exc
        raise
    except OSError as exc:
        # Npcap in admin-only mode fails to open the adapter with a plain OSError.
        if system.is_windows():
            # Could also be an adapter that just went away, so keep the real reason visible.
            raise ScanPermissionError(
                t("{hint} (Npcap said: {error})", hint=permission_hint(), error=exc)
            ) from exc
        raise


@dataclass(frozen=True, order=True)
class Device:
    ip: ipaddress.IPv4Address
    mac: str


@dataclass(frozen=True)
class Gateway:
    ip: ipaddress.IPv4Address
    mac: str
    iface: str  # the interface the router answered on


def same_interface(a: str, b: str) -> bool:
    """Whether two interface names mean the same adapter.

    On Windows one adapter has several names (e.g. "Wi-Fi" and "\\Device\\NPF_{...}").
    An unknown name never matches, so a typo can never slip past the home check.
    """
    if a == b:
        return True
    from scapy.interfaces import resolve_iface

    try:
        return bool(resolve_iface(a).network_name == resolve_iface(b).network_name)
    except ValueError:
        return False


def probe_gateway(*, timeout: float = DEFAULT_TIMEOUT) -> Gateway:
    """Find the default gateway and ask its MAC address with a single ARP request.

    This is the same request the operating system sends on any network; it is not a sweep.
    """
    import scapy.route  # noqa: F401  (populates conf.route)
    from scapy.config import conf
    from scapy.layers.l2 import ARP, Ether
    from scapy.sendrecv import srp1

    # "0.0.0.0" asks for the default route here; nothing is bound to it.
    iface, _source_ip, gateway_ip = conf.route.route("0.0.0.0")  # noqa: S104
    if not gateway_ip or gateway_ip == "0.0.0.0":  # noqa: S104
        raise NetworkDetectionError(t("No default gateway found, so the home network is unknown."))

    packet = Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=str(gateway_ip))
    with _send_guard():
        reply = srp1(packet, iface=str(iface), timeout=timeout, verbose=False)
    if reply is None:
        raise NetworkDetectionError(t("The router at {ip} did not answer.", ip=gateway_ip))
    return Gateway(
        ip=ipaddress.IPv4Address(gateway_ip), mac=str(reply.hwsrc).lower(), iface=str(iface)
    )


def detect_local_network() -> tuple[ipaddress.IPv4Network, str]:
    """Return the local network and interface used for the default route."""
    import scapy.route  # noqa: F401  (populates conf.route)
    from scapy.config import conf

    # "0.0.0.0" asks for the default route here; nothing is bound to it.
    iface, source_ip, _gateway = conf.route.route("0.0.0.0")  # noqa: S104
    network = pick_local_network(conf.route.routes, str(iface), source_ip)
    return network, str(iface)


def arp_scan(
    network: ipaddress.IPv4Network,
    *,
    iface: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    inter: float = DEFAULT_INTER,
) -> list[Device]:
    """Send one ARP request per address in `network` and collect the answers.

    `network` must already have passed `kapici.network.validate_target`.
    """
    from scapy.layers.l2 import ARP, Ether
    from scapy.sendrecv import srp

    packet = Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=str(network))
    with _send_guard():
        answered, _unanswered = srp(
            packet, iface=iface, timeout=timeout, inter=inter, verbose=False
        )

    devices = {
        Device(ip=ipaddress.IPv4Address(reply.psrc), mac=str(reply.hwsrc).lower())
        for _sent, reply in answered
        if ipaddress.IPv4Address(reply.psrc) in network
    }
    return sorted(devices)
