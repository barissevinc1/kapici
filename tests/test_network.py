import ipaddress

import pytest

from kapici.network import (
    NetworkDetectionError,
    UnsafeTargetError,
    pick_local_network,
    validate_target,
)


@pytest.mark.parametrize(
    "cidr", ["192.168.1.0/24", "10.0.0.0/24", "172.16.5.0/24", "192.168.1.7/24", "192.168.1.0/28"]
)
def test_private_networks_are_allowed(cidr: str) -> None:
    assert validate_target(cidr).subnet_of(ipaddress.IPv4Network("0.0.0.0/0"))


@pytest.mark.parametrize(
    "cidr",
    [
        "8.8.8.0/24",  # public
        "100.64.0.0/24",  # carrier-grade NAT
        "127.0.0.0/24",  # loopback
        "169.254.0.0/24",  # link-local
        "172.32.0.0/24",  # just outside 172.16/12
        "fd00::/64",  # IPv6
        "not-a-network",
    ],
)
def test_non_private_targets_are_rejected(cidr: str) -> None:
    with pytest.raises(UnsafeTargetError):
        validate_target(cidr)


def test_large_network_needs_explicit_opt_in() -> None:
    with pytest.raises(UnsafeTargetError, match="--allow-large"):
        validate_target("10.0.0.0/16")
    assert validate_target("10.0.0.0/16", allow_large=True).prefixlen == 16


def test_never_larger_than_slash_16() -> None:
    with pytest.raises(UnsafeTargetError):
        validate_target("10.0.0.0/8", allow_large=True)


def _ip(s: str) -> int:
    return int(ipaddress.IPv4Address(s))


ROUTES = [
    (0, 0, "192.168.1.1", "wlan0", "192.168.1.23", 600),  # default route
    (_ip("192.168.1.0"), _ip("255.255.255.0"), "0.0.0.0", "wlan0", "192.168.1.23", 600),
    (_ip("192.168.1.23"), _ip("255.255.255.255"), "0.0.0.0", "wlan0", "192.168.1.23", 0),
    (_ip("172.17.0.0"), _ip("255.255.0.0"), "0.0.0.0", "docker0", "172.17.0.1", 0),
]


def test_pick_local_network_uses_interface_subnet() -> None:
    assert pick_local_network(ROUTES, "wlan0", "192.168.1.23") == ipaddress.IPv4Network(
        "192.168.1.0/24"
    )


def test_pick_local_network_fails_clearly() -> None:
    with pytest.raises(NetworkDetectionError, match="--network"):
        pick_local_network(ROUTES, "eth0", "10.0.0.5")
