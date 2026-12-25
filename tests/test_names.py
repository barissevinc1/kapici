import sqlite3
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

import pytest

from kapici import names, store
from kapici.store import InventoryDevice

MAC = "aa:bb:cc:dd:ee:01"
T0 = datetime(2026, 12, 1, tzinfo=UTC)


def device(
    mac: str = MAC, ip: str = "192.168.1.5", alias: str | None = None, hostname: str | None = None
) -> InventoryDevice:
    return InventoryDevice(mac, ip, None, hostname, False, alias, False, T0, T0)


@pytest.mark.parametrize(
    ("text", "name"),
    [("  Barış'ın telefonu ", "Barış'ın telefonu"), ("TV 📺", "TV 📺"), ("a" * 40, "a" * 40)],
)
def test_name_is_trimmed_and_kept(text: str, name: str) -> None:
    assert names.clean_name(text) == name


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "a" * 41,
        "a\nb",
        "a\x1b[31mb",
        "a\u200bb",
        "a\u00a0b",
        "a\u202eb",
        "192.168.1.5",
        "fe80::1",
        "AA-BB-CC-DD-EE-01",
        MAC,
    ],
)
def test_unusable_names(text: str) -> None:
    with pytest.raises(names.UnusableNameError):
        names.clean_name(text)


@pytest.mark.parametrize("wanted", [MAC, MAC.upper(), MAC.upper().replace(":", "-"), f" {MAC} "])
def test_find_by_mac(wanted: str) -> None:
    other = device("aa:bb:cc:dd:ee:02")
    assert names.find_devices([other, device()], wanted) == [device()]


def test_find_by_ip_returns_every_device_with_it() -> None:
    both = [device(), device("aa:bb:cc:dd:ee:02")]
    other = device("aa:bb:cc:dd:ee:03", "192.168.1.50")
    assert names.find_devices([*both, other], "192.168.1.5") == both


@pytest.mark.parametrize(
    ("alias", "wanted"),
    [("IŞIK", "ışık"), ("İpad", "ipad"), ("Televizyon", "TELEVİZYON"), ("Oda", " oda ")],
)
def test_find_by_name_ignores_case(alias: str, wanted: str) -> None:
    named = device(alias=alias)
    assert names.find_devices([device("aa:bb:cc:dd:ee:02"), named], wanted) == [named]


def test_find_by_decomposed_name() -> None:
    named = device(alias=names.clean_name("Işık çöp"))
    assert names.find_devices([named], unicodedata.normalize("NFD", "Işık çöp")) == [named]
    assert names.clean_name(unicodedata.normalize("NFD", "çöp")) == "çöp"


def test_hostname_is_not_a_name() -> None:
    assert names.find_devices([device(hostname="tv")], "tv") == []


def test_nothing_matches_nothing() -> None:
    assert names.find_devices([device()], "") == []


def test_set_alias_changes_one_device_only(tmp_path: Path) -> None:
    conn = store.open_db(tmp_path / "k.db")
    with conn:
        for mac in (MAC, "aa:bb:cc:dd:ee:02"):
            conn.execute(
                "INSERT INTO devices (mac, last_ip, first_seen, last_seen) "
                "VALUES (?, 'i', 'f', 'l')",
                (mac,),
            )

    def rows() -> list[dict[str, object]]:
        found: list[sqlite3.Row] = conn.execute("SELECT * FROM devices ORDER BY mac").fetchall()
        return [dict(row) for row in found]

    before = rows()
    store.set_alias(conn, MAC, "TV")
    assert rows() == [{**before[0], "alias": "TV"}, before[1]]
    store.set_alias(conn, MAC, None)
    assert rows() == before
