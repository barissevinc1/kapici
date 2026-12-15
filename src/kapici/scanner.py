"""ARP discovery of devices on the local network.

Scapy is imported lazily so the rest of Kapici (and its tests) work without
raw-socket privileges.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from kapici.network import pick_local_network

DEFAULT_TIMEOUT = 2.0
# Pause between ARP requests, so a scan never floods the network.
DEFAULT_INTER = 0.005


class ScanPermissionError(PermissionError):
    """Raw sockets are not allowed for this user."""


@dataclass(frozen=True, order=True)
class Device:
    ip: ipaddress.IPv4Address
    mac: str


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
    try:
        answered, _unanswered = srp(
            packet, iface=iface, timeout=timeout, inter=inter, verbose=False
        )
    except PermissionError as exc:
        raise ScanPermissionError(
            "ARP scanning needs raw socket access. Run with sudo, or grant only "
            "CAP_NET_RAW to the Python interpreter (see docs)."
        ) from exc

    devices = {
        Device(ip=ipaddress.IPv4Address(reply.psrc), mac=str(reply.hwsrc).lower())
        for _sent, reply in answered
        if ipaddress.IPv4Address(reply.psrc) in network
    }
    return sorted(devices)
