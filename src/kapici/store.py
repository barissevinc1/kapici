"""Device inventory kept in a local SQLite database.

The database holds personal data (MAC addresses, device names), so it is
created with owner-only permissions and never leaves the machine.
"""

from __future__ import annotations

import ipaddress
import os
import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from kapici import system
from kapici.enrich import DeviceInfo
from kapici.network import HomeIdentity
from kapici.scanner import Device
from kapici.texts import t

SCHEMA_VERSION = 2

# A known device that was away longer than this raises a "back" event.
DEFAULT_BACK_AFTER = timedelta(hours=24)
# Individual sightings older than this are deleted.
DEFAULT_RETENTION = timedelta(days=30)

_SCHEMA_V1 = """
CREATE TABLE devices (
    mac         TEXT PRIMARY KEY,
    last_ip     TEXT NOT NULL,
    vendor      TEXT,
    hostname    TEXT,
    alias       TEXT,
    trusted     INTEGER NOT NULL DEFAULT 0,
    random_mac  INTEGER NOT NULL DEFAULT 0,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL
);
CREATE TABLE scans (
    id           INTEGER PRIMARY KEY,
    network      TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    device_count INTEGER NOT NULL,
    baseline     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE sightings (
    scan_id  INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    mac      TEXT NOT NULL REFERENCES devices(mac),
    ip       TEXT NOT NULL,
    seen_at  TEXT NOT NULL
);
CREATE INDEX sightings_seen_at ON sightings(seen_at);
CREATE TABLE events (
    id          INTEGER PRIMARY KEY,
    type        TEXT NOT NULL CHECK (type IN ('new', 'back', 'ip_changed')),
    mac         TEXT NOT NULL REFERENCES devices(mac),
    ip          TEXT NOT NULL,
    old_ip      TEXT,
    created_at  TEXT NOT NULL,
    notified    INTEGER NOT NULL DEFAULT 0
);
"""

# v2: the network Kapici is allowed to scan (one row at most).
_SCHEMA_V2 = """
CREATE TABLE home (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    network      TEXT NOT NULL,
    gateway_ip   TEXT NOT NULL,
    gateway_mac  TEXT NOT NULL,
    recorded_at  TEXT NOT NULL
);
"""

# Index i holds the script that upgrades the schema from version i to i + 1.
_MIGRATIONS = (_SCHEMA_V1, _SCHEMA_V2)


@dataclass(frozen=True)
class Event:
    type: str
    mac: str
    ip: str
    old_ip: str | None = None


@dataclass(frozen=True)
class ScanResult:
    scan_id: int
    baseline: bool
    events: list[Event]


@dataclass(frozen=True)
class Home:
    identity: HomeIdentity
    recorded_at: datetime


@dataclass(frozen=True)
class InventoryDevice:
    mac: str
    last_ip: str
    vendor: str | None
    hostname: str | None
    random_mac: bool
    alias: str | None
    trusted: bool
    first_seen: datetime
    last_seen: datetime


def default_db_path() -> Path:
    """Where the inventory lives by default.

    Linux: `$XDG_DATA_HOME/kapici/kapici.db`, i.e. `~/.local/share/kapici/kapici.db`.
    Windows: `%LOCALAPPDATA%\\kapici\\kapici.db`, inside the user's own profile (which only
    that user, SYSTEM and Administrators can read by default).
    """
    if system.is_windows():
        local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(local) / "kapici" / "kapici.db"
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "kapici" / "kapici.db"


def _now() -> datetime:
    return datetime.now(UTC)


def _ts(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


def open_db(path: Path) -> sqlite3.Connection:
    """Open (and create or upgrade) the inventory database at `path`."""
    if path.is_dir():
        raise IsADirectoryError(t("it is a folder, not a file"))
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        # Create the file owner-only before SQLite writes anything into it.
        path.touch(mode=0o600)

    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA user_version").fetchone()  # fails if this is no database
        os.chmod(path, 0o600)  # only now: `path` can be a mistyped name of another file
        migrate(conn, path)
    except BaseException:
        conn.close()  # Windows cannot move or delete a file that is still open
        raise
    return conn


def backup_database(conn: sqlite3.Connection, dest: Path) -> Path:
    """Write a consistent copy of the database to `dest` (owner-only)."""
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest.touch(mode=0o600)
    target = sqlite3.connect(dest)
    try:
        conn.backup(target)
    finally:
        target.close()
    os.chmod(dest, 0o600)
    return dest


def migrate(conn: sqlite3.Connection, path: Path | None = None) -> None:
    """Bring the schema up to SCHEMA_VERSION, backing up existing data first."""
    current = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if current > SCHEMA_VERSION:
        raise RuntimeError(
            t(
                "Database schema v{found} is newer than this Kapici (v{known}). "
                "Upgrade Kapici or restore a backup.",
                found=current,
                known=SCHEMA_VERSION,
            )
        )
    if current == SCHEMA_VERSION:
        return
    if current > 0 and path is not None:
        stamp = _now().strftime("%Y%m%dT%H%M%SZ")
        backup_database(conn, path.with_name(f"{path.name}.v{current}-{stamp}.bak"))
    for version in range(current, SCHEMA_VERSION):
        # One transaction per step: a failed upgrade leaves the old schema intact.
        try:
            conn.executescript(
                f"BEGIN;\n{_MIGRATIONS[version]}\nPRAGMA user_version = {version + 1};\nCOMMIT;"
            )
        except sqlite3.Error:
            conn.rollback()
            raise


def schema_objects(version: int) -> set[tuple[str, str, str | None]]:
    """Type, name and SQL of everything Kapici creates up to schema `version`."""
    with closing(sqlite3.connect(":memory:")) as conn:
        for script in _MIGRATIONS[:version]:
            conn.executescript(script)
        return set(conn.execute("SELECT type, name, sql FROM sqlite_master"))


def record_scan(
    conn: sqlite3.Connection,
    network: ipaddress.IPv4Network,
    devices: Iterable[Device],
    *,
    now: datetime | None = None,
    back_after: timedelta = DEFAULT_BACK_AFTER,
    retention: timedelta = DEFAULT_RETENTION,
    info: Mapping[str, DeviceInfo] | None = None,
) -> ScanResult:
    """Store one scan and return what changed since the previous ones.

    `info` holds optional details (vendor, hostname, random MAC) per MAC address.
    The first scan that finds devices is a baseline: they are learned without raising
    "new" events, so a fresh install does not flood you with alerts.
    """
    moment = now or _now()
    stamp = _ts(moment)
    found = list(devices)
    events: list[Event] = []

    with conn:
        # Until a device is known, every scan builds the starting inventory.
        baseline = conn.execute("SELECT 1 FROM devices LIMIT 1").fetchone() is None
        scan_id = conn.execute(
            "INSERT INTO scans (network, started_at, device_count, baseline) VALUES (?, ?, ?, ?)",
            (str(network), stamp, len(found), int(baseline)),
        ).lastrowid
        if scan_id is None:  # pragma: no cover - SQLite always returns a rowid here
            raise RuntimeError(t("Could not record the scan."))

        for device in found:
            ip = str(device.ip)
            details = (info or {}).get(device.mac)
            vendor = details.vendor if details else None
            hostname = details.hostname if details else None
            random_mac = int(details.random_mac) if details else 0
            row = conn.execute(
                "SELECT last_ip, last_seen FROM devices WHERE mac = ?", (device.mac,)
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO devices (mac, last_ip, vendor, hostname, random_mac, "
                    "first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (device.mac, ip, vendor, hostname, random_mac, stamp, stamp),
                )
                if not baseline:
                    events.append(Event("new", device.mac, ip))
            else:
                if moment - _parse_ts(row["last_seen"]) > back_after:
                    events.append(Event("back", device.mac, ip))
                if row["last_ip"] != ip:
                    events.append(Event("ip_changed", device.mac, ip, old_ip=row["last_ip"]))
                # Keep earlier details when this scan could not find them.
                conn.execute(
                    "UPDATE devices SET last_ip = ?, last_seen = ?, "
                    "vendor = COALESCE(?, vendor), hostname = COALESCE(?, hostname), "
                    "random_mac = CASE WHEN ? THEN ? ELSE random_mac END WHERE mac = ?",
                    (ip, stamp, vendor, hostname, details is not None, random_mac, device.mac),
                )
            conn.execute(
                "INSERT INTO sightings (scan_id, mac, ip, seen_at) VALUES (?, ?, ?, ?)",
                (scan_id, device.mac, ip, stamp),
            )

        conn.executemany(
            "INSERT INTO events (type, mac, ip, old_ip, created_at) VALUES (?, ?, ?, ?, ?)",
            [(e.type, e.mac, e.ip, e.old_ip, stamp) for e in events],
        )
        conn.execute("DELETE FROM sightings WHERE seen_at < ?", (_ts(moment - retention),))

    return ScanResult(scan_id=scan_id, baseline=baseline, events=events)


def list_devices(conn: sqlite3.Connection) -> list[InventoryDevice]:
    """All known devices, most recently seen first."""
    rows = conn.execute(
        "SELECT mac, last_ip, vendor, hostname, random_mac, alias, trusted, "
        "first_seen, last_seen FROM devices "
        "ORDER BY last_seen DESC, mac"
    ).fetchall()
    return [
        InventoryDevice(
            mac=row["mac"],
            last_ip=row["last_ip"],
            vendor=row["vendor"],
            hostname=row["hostname"],
            random_mac=bool(row["random_mac"]),
            alias=row["alias"],
            trusted=bool(row["trusted"]),
            first_seen=_parse_ts(row["first_seen"]),
            last_seen=_parse_ts(row["last_seen"]),
        )
        for row in rows
    ]


def set_alias(conn: sqlite3.Connection, mac: str, alias: str | None) -> None:
    """Name a known device; None removes its name."""
    with conn:
        conn.execute("UPDATE devices SET alias = ? WHERE mac = ?", (alias, mac))


def get_aliases(conn: sqlite3.Connection) -> dict[str, str]:
    """The names of the named devices, by MAC address."""
    rows = conn.execute("SELECT mac, alias FROM devices WHERE alias IS NOT NULL").fetchall()
    return {row["mac"]: row["alias"] for row in rows}


def get_home(conn: sqlite3.Connection) -> Home | None:
    """The recorded home network, or None before the first saved scan."""
    row = conn.execute(
        "SELECT network, gateway_ip, gateway_mac, recorded_at FROM home WHERE id = 1"
    ).fetchone()
    if row is None:
        return None
    identity = HomeIdentity(
        network=ipaddress.IPv4Network(row["network"]),
        gateway_ip=ipaddress.IPv4Address(row["gateway_ip"]),
        gateway_mac=row["gateway_mac"],
    )
    return Home(identity=identity, recorded_at=_parse_ts(row["recorded_at"]))


def set_home(
    conn: sqlite3.Connection, identity: HomeIdentity, *, now: datetime | None = None
) -> Home:
    """Record `identity` as the home network, replacing any earlier one."""
    moment = now or _now()
    stored = HomeIdentity(identity.network, identity.gateway_ip, identity.gateway_mac.lower())
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO home (id, network, gateway_ip, gateway_mac, recorded_at) "
            "VALUES (1, ?, ?, ?, ?)",
            (str(stored.network), str(stored.gateway_ip), stored.gateway_mac, _ts(moment)),
        )
    return Home(identity=stored, recorded_at=moment)


def forget_home(conn: sqlite3.Connection) -> bool:
    """Clear the recorded home network. The inventory is kept."""
    with conn:
        return conn.execute("DELETE FROM home").rowcount > 0


@dataclass(frozen=True)
class PendingEvent:
    """An event not yet notified, with the device details a message needs."""

    id: int
    type: str
    mac: str
    ip: str
    old_ip: str | None
    vendor: str | None
    hostname: str | None
    random_mac: bool
    alias: str | None = None


def pending_events(conn: sqlite3.Connection) -> list[PendingEvent]:
    """Events still waiting for a notification, oldest first."""
    rows = conn.execute(
        "SELECT e.id, e.type, e.mac, e.ip, e.old_ip, d.vendor, d.hostname, d.random_mac, "
        "d.alias FROM events e JOIN devices d ON d.mac = e.mac WHERE e.notified = 0 ORDER BY e.id"
    ).fetchall()
    return [
        PendingEvent(
            id=row["id"],
            type=row["type"],
            mac=row["mac"],
            ip=row["ip"],
            old_ip=row["old_ip"],
            vendor=row["vendor"],
            hostname=row["hostname"],
            random_mac=bool(row["random_mac"]),
            alias=row["alias"],
        )
        for row in rows
    ]


def mark_notified(conn: sqlite3.Connection, ids: Iterable[int]) -> None:
    with conn:
        conn.executemany("UPDATE events SET notified = 1 WHERE id = ?", [(i,) for i in ids])
