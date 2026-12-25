"""Safety boundary for what Kapici is allowed to scan.

Kapici only scans private home networks. Every target goes through
`validate_target` before a single packet is sent.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from dataclasses import dataclass

from kapici.texts import mark, t

# RFC 1918 private ranges. `ipaddress.is_private` is deliberately not used:
# it also accepts loopback, link-local, CGNAT-adjacent and documentation ranges.
PRIVATE_RANGES = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
)

# A home network is rarely bigger than a /24 (254 hosts).
DEFAULT_MIN_PREFIX = 24
# Even with --allow-large, never sweep more than a /16 (65 534 hosts).
HARD_MIN_PREFIX = 16

# A route as Scapy reports it: (network, netmask, gateway, iface, source ip, metric),
# with network and netmask as 32-bit integers.
Route = tuple[int, int, str, str, str, int]


class UnsafeTargetError(ValueError):
    """The requested target is outside what Kapici is allowed to scan."""


class NetworkDetectionError(RuntimeError):
    """The local network could not be determined automatically."""


class NotHomeError(Exception):
    """The machine is not on the network recorded as home."""


@dataclass(frozen=True)
class HomeIdentity:
    """What makes a network "home": the scanned network plus its router's IP and MAC.

    The network alone is not enough: most home and café routers use 192.168.1.0/24.
    """

    network: ipaddress.IPv4Network
    gateway_ip: ipaddress.IPv4Address
    gateway_mac: str


def check_home(expected: HomeIdentity | None, actual: HomeIdentity) -> None:
    """Raise NotHomeError unless `actual` is the recorded home (or none is recorded yet)."""
    if expected is None:
        return
    if (
        actual.network == expected.network
        and actual.gateway_ip == expected.gateway_ip
        and actual.gateway_mac.lower() == expected.gateway_mac.lower()
    ):
        return
    raise NotHomeError(
        t(
            "Not on your home network (router {ip} / {mac}), "
            "so nothing was scanned. If your router changed, run `kapici home forget` "
            "and scan again.",
            ip=actual.gateway_ip,
            mac=actual.gateway_mac.lower(),
        )
    )


def validate_target(cidr: str, *, allow_large: bool = False) -> ipaddress.IPv4Network:
    """Parse `cidr` and make sure it is a private IPv4 network of a safe size."""
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError as exc:
        raise UnsafeTargetError(t("Not a valid network: {cidr}", cidr=repr(cidr))) from exc

    if not isinstance(network, ipaddress.IPv4Network):
        raise UnsafeTargetError(t("Only IPv4 networks are supported."))

    if not any(network.subnet_of(private) for private in PRIVATE_RANGES):
        raise UnsafeTargetError(
            t(
                "{network} is not a private network (10/8, 172.16/12, 192.168/16). "
                "Kapici only scans networks you own.",
                network=network,
            )
        )

    min_prefix = HARD_MIN_PREFIX if allow_large else DEFAULT_MIN_PREFIX
    if network.prefixlen < min_prefix:
        text = (
            mark("{network} is too large (smaller than /{prefix}).")
            if allow_large
            else mark(
                "{network} is too large (smaller than /{prefix}). "
                "Use --allow-large if this really is your network."
            )
        )
        raise UnsafeTargetError(t(text, network=network, prefix=min_prefix))

    return network


def pick_local_network(
    routes: Iterable[Route], iface: str, source_ip: str
) -> ipaddress.IPv4Network:
    """Find the subnet that `source_ip` lives in on `iface` from a routing table."""
    address = ipaddress.IPv4Address(source_ip)
    candidates: list[ipaddress.IPv4Network] = []
    for net, mask, _gateway, route_iface, _src, _metric in routes:
        if route_iface != iface or mask in (0, 0xFFFFFFFF):
            continue  # default route or a single-host route
        network = ipaddress.IPv4Network(
            (ipaddress.IPv4Address(net), str(ipaddress.IPv4Address(mask))), strict=False
        )
        if address in network:
            candidates.append(network)

    if not candidates:
        raise NetworkDetectionError(
            t(
                "Could not find the local network of {iface} ({source_ip}). "
                "Pass it explicitly, e.g. --network 192.168.1.0/24.",
                iface=iface,
                source_ip=source_ip,
            )
        )
    # The most specific route is the real LAN.
    return max(candidates, key=lambda n: n.prefixlen)
