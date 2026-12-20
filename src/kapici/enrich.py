"""Extra details about a device: vendor, hostname and whether its MAC is random.

Everything here works offline except reverse DNS, which asks the DNS server
your machine already uses (normally your router) and can be turned off.
"""

from __future__ import annotations

import socket
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass

from kapici.scanner import Device

# Reverse DNS for a whole scan must finish within this many seconds.
DEFAULT_RESOLVE_TIMEOUT = 3.0
_MAX_RESOLVERS = 16


@dataclass(frozen=True)
class DeviceInfo:
    vendor: str | None
    hostname: str | None
    random_mac: bool


def is_random_mac(mac: str) -> bool:
    """True for a locally administered unicast MAC.

    Phones and laptops use such addresses for privacy ("private Wi-Fi
    address"), so they say nothing about the maker and may change over time.
    """
    first_octet = int(mac.split(":", 1)[0], 16)
    return bool(first_octet & 0x02) and not first_octet & 0x01


def lookup_vendor(mac: str) -> str | None:
    """Manufacturer name from the OUI database bundled with Scapy (offline)."""
    if is_random_mac(mac):
        return None  # the "vendor" of a random address is meaningless
    from scapy.config import conf

    _short, long_name = conf.manufdb.lookup(mac)
    return None if long_name == mac else str(long_name)


def clean_hostname(name: str) -> str | None:
    """Keep only characters that are safe to print.

    A device chooses its own name, and a hostile one could hide terminal
    control sequences in it; those are stripped here.
    """
    cleaned = "".join(ch for ch in name if ch.isprintable() and not ch.isspace())
    return cleaned[:253] or None


def _reverse_dns(ip: str) -> str | None:
    try:
        name = socket.gethostbyaddr(ip)[0]
    except (OSError, UnicodeError):
        return None
    return clean_hostname(name)


def resolve_hostnames(
    ips: Iterable[str],
    *,
    timeout: float = DEFAULT_RESOLVE_TIMEOUT,
    resolver: Callable[[str], str | None] | None = None,
) -> dict[str, str]:
    """Reverse-DNS each address in parallel; slow or unknown ones are skipped."""
    lookup = resolver or _reverse_dns
    addresses = list(dict.fromkeys(ips))
    if not addresses:
        return {}
    pool = ThreadPoolExecutor(max_workers=min(_MAX_RESOLVERS, len(addresses)))
    try:
        futures = {pool.submit(lookup, ip): ip for ip in addresses}
        done, _pending = wait(futures, timeout=timeout)
        names = {}
        for future in done:
            name = future.result()
            if name:
                names[futures[future]] = name
        return names
    finally:
        # Do not wait for resolvers that are still stuck; their answers are dropped.
        pool.shutdown(wait=False, cancel_futures=True)


def enrich(devices: Iterable[Device], *, resolve: bool = True) -> dict[str, DeviceInfo]:
    """Details for each device, keyed by MAC address."""
    found = list(devices)
    hostnames = resolve_hostnames(str(d.ip) for d in found) if resolve else {}
    return {
        d.mac: DeviceInfo(
            vendor=lookup_vendor(d.mac),
            hostname=hostnames.get(str(d.ip)),
            random_mac=is_random_mac(d.mac),
        )
        for d in found
    }
