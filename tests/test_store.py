import ipaddress
import sqlite3
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kapici import store, system
from kapici.enrich import DeviceInfo
from kapici.network import HomeIdentity
from kapici.scanner import Device

NET = ipaddress.IPv4Network("192.168.1.0/24")
T0 = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def dev(ip: str, mac: str) -> Device:
    return Device(ipaddress.IPv4Address(ip), mac)


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    return store.open_db(tmp_path / "inv" / "kapici.db")


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file modes; Windows relies on the profile ACLs"
)
def test_database_and_folder_are_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "inv" / "kapici.db"
    store.open_db(path).close()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def test_default_path_follows_xdg(isolated_data_dir: Path) -> None:
    assert store.default_db_path() == isolated_data_dir / "kapici" / "kapici.db"


def test_first_scan_is_a_silent_baseline(conn: sqlite3.Connection) -> None:
    result = store.record_scan(conn, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=T0)
    assert result.baseline
    assert result.events == []
    assert [d.mac for d in store.list_devices(conn)] == ["aa:00:00:00:00:01"]


def test_unknown_device_after_baseline_is_new(conn: sqlite3.Connection) -> None:
    store.record_scan(conn, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=T0)
    result = store.record_scan(
        conn,
        NET,
        [dev("192.168.1.2", "aa:00:00:00:00:01"), dev("192.168.1.9", "aa:00:00:00:00:09")],
        now=T0 + timedelta(minutes=5),
    )
    assert not result.baseline
    assert result.events == [store.Event("new", "aa:00:00:00:00:09", "192.168.1.9")]
    stored = conn.execute("SELECT type, mac FROM events").fetchall()
    assert [tuple(r) for r in stored] == [("new", "aa:00:00:00:00:09")]


def test_ip_change_is_reported(conn: sqlite3.Connection) -> None:
    store.record_scan(conn, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=T0)
    result = store.record_scan(
        conn, NET, [dev("192.168.1.7", "aa:00:00:00:00:01")], now=T0 + timedelta(minutes=5)
    )
    assert result.events == [
        store.Event("ip_changed", "aa:00:00:00:00:01", "192.168.1.7", old_ip="192.168.1.2")
    ]
    assert store.list_devices(conn)[0].last_ip == "192.168.1.7"


def test_device_back_after_long_absence(conn: sqlite3.Connection) -> None:
    phone = dev("192.168.1.2", "aa:00:00:00:00:01")
    store.record_scan(conn, NET, [phone], now=T0)
    # Away for a few hours: normal, no event.
    assert store.record_scan(conn, NET, [phone], now=T0 + timedelta(hours=3)).events == []
    # Away for two days: "back".
    result = store.record_scan(conn, NET, [phone], now=T0 + timedelta(days=2))
    assert [e.type for e in result.events] == ["back"]


def test_old_sightings_are_pruned(conn: sqlite3.Connection) -> None:
    phone = dev("192.168.1.2", "aa:00:00:00:00:01")
    store.record_scan(conn, NET, [phone], now=T0)
    store.record_scan(conn, NET, [phone], now=T0 + timedelta(days=31))
    seen = [r[0] for r in conn.execute("SELECT seen_at FROM sightings")]
    assert seen == [(T0 + timedelta(days=31)).isoformat(timespec="seconds")]
    # The device itself is kept, with its original first_seen.
    assert store.list_devices(conn)[0].first_seen == T0


def test_reopening_keeps_data(tmp_path: Path) -> None:
    path = tmp_path / "kapici.db"
    with sqlite3.connect(path):
        pass
    first = store.open_db(path)
    store.record_scan(first, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=T0)
    first.close()
    again = store.open_db(path)
    assert len(store.list_devices(again)) == 1
    assert again.execute("PRAGMA user_version").fetchone()[0] == store.SCHEMA_VERSION


def test_newer_schema_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "kapici.db"
    with sqlite3.connect(path) as raw:
        raw.execute(f"PRAGMA user_version = {store.SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError, match="newer"):
        store.open_db(path)


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file modes; Windows relies on the profile ACLs"
)
def test_backup_is_a_consistent_owner_only_copy(conn: sqlite3.Connection, tmp_path: Path) -> None:
    store.record_scan(conn, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=T0)
    copy = store.backup_database(conn, tmp_path / "backups" / "copy.db")
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    restored = sqlite3.connect(copy)
    assert restored.execute("SELECT mac FROM devices").fetchone()[0] == "aa:00:00:00:00:01"


def test_empty_first_scan_does_not_end_the_baseline(conn: sqlite3.Connection) -> None:
    # e.g. the first run happened with the Wi-Fi off
    assert store.record_scan(conn, NET, [], now=T0).baseline
    result = store.record_scan(
        conn, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=T0 + timedelta(minutes=5)
    )
    assert result.baseline
    assert result.events == []


def test_details_are_stored_and_kept_when_missing_later(conn: sqlite3.Connection) -> None:
    pi = dev("192.168.1.2", "b8:27:eb:12:34:56")
    store.record_scan(
        conn,
        NET,
        [pi],
        now=T0,
        info={pi.mac: DeviceInfo("Raspberry Pi Foundation", "pi.lan", False)},
    )
    # Next scan: DNS did not answer, so no hostname this time.
    store.record_scan(
        conn,
        NET,
        [pi],
        now=T0 + timedelta(minutes=5),
        info={pi.mac: DeviceInfo("Raspberry Pi Foundation", None, False)},
    )
    saved = store.list_devices(conn)[0]
    assert (saved.vendor, saved.hostname, saved.random_mac) == (
        "Raspberry Pi Foundation",
        "pi.lan",
        False,
    )


def test_random_mac_flag_is_stored(conn: sqlite3.Connection) -> None:
    phone = dev("192.168.1.3", "da:a1:19:00:00:01")
    store.record_scan(conn, NET, [phone], now=T0, info={phone.mac: DeviceInfo(None, None, True)})
    assert store.list_devices(conn)[0].random_mac


HOME_ID = HomeIdentity(
    ipaddress.IPv4Network("192.168.1.0/24"),
    ipaddress.IPv4Address("192.168.1.1"),
    "aa:bb:cc:dd:ee:ff",
)


def test_home_roundtrip(conn: sqlite3.Connection) -> None:
    assert store.get_home(conn) is None
    store.set_home(conn, HOME_ID, now=T0)
    assert store.get_home(conn) == store.Home(HOME_ID, T0)


def test_set_home_replaces_and_lowercases(conn: sqlite3.Connection) -> None:
    store.set_home(conn, HOME_ID, now=T0)
    other = HomeIdentity(
        ipaddress.IPv4Network("10.0.0.0/24"), ipaddress.IPv4Address("10.0.0.1"), "11:22:33:AA:BB:CC"
    )
    store.set_home(conn, other, now=T0)
    assert conn.execute("SELECT COUNT(*) FROM home").fetchone()[0] == 1
    home = store.get_home(conn)
    assert home is not None
    assert home.identity == HomeIdentity(other.network, other.gateway_ip, "11:22:33:aa:bb:cc")


def test_forget_home(conn: sqlite3.Connection) -> None:
    store.record_scan(conn, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=T0)
    store.set_home(conn, HOME_ID, now=T0)
    assert store.forget_home(conn) is True
    assert store.get_home(conn) is None
    assert store.forget_home(conn) is False
    assert len(store.list_devices(conn)) == 1


def test_upgrade_from_v1_keeps_inventory_and_backs_up(tmp_path: Path) -> None:
    path = tmp_path / "kapici.db"
    with sqlite3.connect(path) as raw:
        raw.executescript(store._MIGRATIONS[0])
        raw.execute("PRAGMA user_version = 1")
        raw.execute(
            "INSERT INTO devices (mac, last_ip, first_seen, last_seen) VALUES (?, ?, ?, ?)",
            ("aa:00:00:00:00:01", "192.168.1.2", T0.isoformat(), T0.isoformat()),
        )
    raw.close()
    upgraded = store.open_db(path)
    assert upgraded.execute("PRAGMA user_version").fetchone()[0] == 2
    assert len(store.list_devices(upgraded)) == 1
    assert store.get_home(upgraded) is None
    backups = list(tmp_path.glob("kapici.db.v1-*.bak"))
    assert len(backups) == 1


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file modes; Windows relies on the profile ACLs"
)
def test_upgrade_backup_is_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "kapici.db"
    with sqlite3.connect(path) as raw:
        raw.executescript(store._MIGRATIONS[0])
        raw.execute("PRAGMA user_version = 1")
    raw.close()
    store.open_db(path).close()
    (backup,) = tmp_path.glob("kapici.db.v1-*.bak")
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600


def test_linux_default_path_unchanged(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: False)
    assert store.default_db_path() == isolated_data_dir / "kapici" / "kapici.db"


def test_windows_default_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert store.default_db_path() == tmp_path / "Local" / "kapici" / "kapici.db"


def test_windows_path_without_localappdata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert store.default_db_path() == Path.home() / "AppData" / "Local" / "kapici" / "kapici.db"


def test_windows_ignores_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert store.default_db_path().is_relative_to(tmp_path / "Local")


def test_pending_events_and_mark_notified(conn: sqlite3.Connection) -> None:
    store.record_scan(conn, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=T0)
    info = {"aa:00:00:00:00:02": DeviceInfo(vendor="Apple", hostname="phone.lan", random_mac=False)}
    store.record_scan(
        conn,
        NET,
        [dev("192.168.1.2", "aa:00:00:00:00:01"), dev("192.168.1.3", "aa:00:00:00:00:02")],
        now=T0 + timedelta(minutes=5),
        info=info,
    )
    (pending,) = store.pending_events(conn)
    assert (pending.type, pending.mac, pending.ip) == ("new", "aa:00:00:00:00:02", "192.168.1.3")
    assert (pending.vendor, pending.hostname, pending.random_mac) == ("Apple", "phone.lan", False)
    store.mark_notified(conn, [pending.id])
    assert store.pending_events(conn) == []


def test_name_survives_later_scans(conn: sqlite3.Connection) -> None:
    mac = "aa:00:00:00:00:01"
    store.record_scan(conn, NET, [dev("192.168.1.2", mac)], now=T0)
    store.set_alias(conn, mac, "TV")
    info = {mac: DeviceInfo("Philips", "tv.lan", False)}
    store.record_scan(conn, NET, [dev("192.168.1.3", mac)], now=T0 + timedelta(days=3), info=info)
    assert store.get_aliases(conn) == {mac: "TV"}


def test_named_device_raises_the_same_events(conn: sqlite3.Connection) -> None:
    named, plain = "aa:00:00:00:00:01", "aa:00:00:00:00:02"
    store.record_scan(conn, NET, [dev("192.168.1.2", named), dev("192.168.1.3", plain)], now=T0)
    store.set_alias(conn, named, "TV")
    moved = [dev("192.168.1.4", named), dev("192.168.1.5", plain)]
    store.record_scan(conn, NET, moved, now=T0 + timedelta(days=3))
    waiting = store.pending_events(conn)
    kinds = {mac: [e.type for e in waiting if e.mac == mac] for mac in (named, plain)}
    assert kinds == {named: ["back", "ip_changed"], plain: ["back", "ip_changed"]}
    assert {e.mac: e.alias for e in waiting} == {named: "TV", plain: None}


def test_a_folder_is_refused_and_left_alone(tmp_path: Path) -> None:
    folder = tmp_path / "photos"
    folder.mkdir(mode=0o755)
    (folder / "a.jpg").write_bytes(b"x")
    before = folder.stat().st_mode
    try:
        with pytest.raises(IsADirectoryError, match="folder"):
            store.open_db(folder)
        assert folder.stat().st_mode == before
    finally:
        folder.chmod(0o755)
    assert [p.name for p in folder.iterdir()] == ["a.jpg"]


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file modes; Windows relies on the profile ACLs"
)
def test_a_file_that_is_no_database_keeps_its_mode(tmp_path: Path) -> None:
    other = tmp_path / "notes.txt"
    other.write_text("not a database, " * 100)
    other.chmod(0o644)
    with pytest.raises(sqlite3.DatabaseError):
        store.open_db(other)
    assert stat.S_IMODE(other.stat().st_mode) == 0o644


@pytest.mark.skipif(
    sys.platform == "win32", reason="POSIX file modes; Windows relies on the profile ACLs"
)
def test_a_readable_inventory_becomes_owner_only(tmp_path: Path) -> None:
    path = tmp_path / "kapici.db"
    store.open_db(path).close()
    path.chmod(0o644)
    store.open_db(path).close()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
