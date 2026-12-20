import ipaddress
import sqlite3
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kapici import store
from kapici.enrich import DeviceInfo
from kapici.scanner import Device

NET = ipaddress.IPv4Network("192.168.1.0/24")
T0 = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def dev(ip: str, mac: str) -> Device:
    return Device(ipaddress.IPv4Address(ip), mac)


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    return store.open_db(tmp_path / "inv" / "kapici.db")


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


def _new_device_event(conn: sqlite3.Connection, when: datetime) -> None:
    store.record_scan(conn, NET, [dev("192.168.1.2", "aa:00:00:00:00:01")], now=when)
    store.record_scan(
        conn,
        NET,
        [dev("192.168.1.2", "aa:00:00:00:00:01"), dev("192.168.1.9", "aa:00:00:00:00:09")],
        now=when + timedelta(minutes=5),
    )


def test_pending_events_and_mark_notified(conn: sqlite3.Connection) -> None:
    _new_device_event(conn, T0)
    now = T0 + timedelta(minutes=6)
    [pending] = store.pending_events(conn, {"new"}, now=now)
    assert (pending.type, pending.mac) == ("new", "aa:00:00:00:00:09")
    assert store.pending_events(conn, {"back"}, now=now) == []
    assert store.pending_events(conn, set(), now=now) == []
    store.mark_notified(conn, [pending.id])
    assert store.pending_events(conn, {"new"}, now=now) == []


def test_pending_events_skip_trusted_and_old(conn: sqlite3.Connection) -> None:
    _new_device_event(conn, T0)
    assert store.pending_events(conn, {"new"}, now=T0 + timedelta(days=2)) == []
    with conn:
        conn.execute("UPDATE devices SET trusted = 1 WHERE mac = 'aa:00:00:00:00:09'")
    assert store.pending_events(conn, {"new"}, now=T0 + timedelta(minutes=6)) == []
