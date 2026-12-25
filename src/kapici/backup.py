"""Backups of the inventory: making them, checking them and going back to them.

A backup is an ordinary inventory. Notification settings are never part of it.
"""

from __future__ import annotations

import ipaddress
import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from kapici import files, store

_MAC = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
# Every table with its columns, parents first.
_TABLES = {
    "devices": "mac, last_ip, vendor, hostname, alias, trusted, random_mac, first_seen, last_seen",
    "scans": "id, network, started_at, device_count, baseline",
    "sightings": "scan_id, mac, ip, seen_at",
    "events": "id, type, mac, ip, old_ip, created_at, notified",
    "home": "id, network, gateway_ip, gateway_mac, recorded_at",
}
_BUSY = (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


class LockedError(sqlite3.OperationalError):
    """Another program kept the inventory locked."""


class RefusedError(ValueError):
    """The file cannot be restored; the message says why."""


class DamagedError(Exception):
    """The current inventory is there but cannot be used."""


@dataclass(frozen=True)
class Summary:
    devices: int
    last_scan: datetime | None
    home: str | None


def backups_folder(db: Path) -> Path:
    return db.parent / "backups"


def default_name(now: datetime, label: str = "") -> str:
    return "-".join(part for part in ("kapici", label, f"{now:%Y-%m-%d-%H%M%S}") if part) + ".db"


def free_path(folder: Path, now: datetime, label: str = "") -> Path:
    """A default name in `folder` that is not taken yet."""
    first = path = folder / default_name(now, label)
    number = 2
    while path.exists():
        path = first.with_stem(f"{first.stem}-{number}")
        number += 1
    return path


def _copy(source: sqlite3.Connection, target: Path) -> None:
    def progress(status: int, remaining: int, total: int) -> None:
        # Connection.backup would try again forever; SQLite has waited its normal time by now.
        if status in _BUSY:
            raise LockedError("database is locked")

    with closing(sqlite3.connect(target)) as copy:
        source.backup(copy, progress=progress)


def create(conn: sqlite3.Connection, path: Path) -> None:
    """Write a consistent copy to a new file; OSError if that file cannot be written."""

    def fill(temporary: Path) -> None:
        try:
            _copy(conn, temporary)
        except LockedError:
            raise
        except sqlite3.Error as exc:
            raise OSError(str(exc)) from exc

    files.write_new(path, fill)


def _check(conn: sqlite3.Connection) -> Summary:
    """Read everything Kapici shows or acts on; ValueError or TypeError if any of it is wrong."""
    if [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
        raise ValueError("the file is damaged")
    if conn.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("records are missing")
    devices = store.list_devices(conn)
    moments = []
    for d in devices:
        ipaddress.IPv4Address(d.last_ip)
        if not _MAC.fullmatch(d.mac):
            raise ValueError("a MAC address is not valid")
        moments += [d.first_seen, d.last_seen]
        for text in (d.alias, d.hostname, d.vendor):
            if text and any(unicodedata.category(ch) == "Cc" for ch in text):
                raise ValueError("a device name contains control characters")
    home = store.get_home(conn)
    if home:
        moments.append(home.recorded_at)
        if not _MAC.fullmatch(home.identity.gateway_mac):
            raise ValueError("the router address is not valid")
    started = conn.execute("SELECT started_at FROM scans ORDER BY id DESC LIMIT 1").fetchone()
    last_scan = datetime.fromisoformat(started[0]) if started else None
    if last_scan:
        moments.append(last_scan)
    if any(moment.tzinfo is None for moment in moments):
        raise ValueError("a time has no time zone")
    return Summary(len(devices), last_scan, str(home.identity.network) if home else None)


def check_current(path: Path) -> Summary:
    """Describe the inventory at `path`; DamagedError if it is beyond use.

    A lock, a missing permission or a newer schema is not damage: those errors pass through.
    """
    try:
        with closing(store.open_db(path)) as conn:
            return _check(conn)
    except sqlite3.OperationalError:
        raise
    except (sqlite3.DatabaseError, ValueError, TypeError) as exc:
        raise DamagedError(str(exc)) from exc


def checked_copy(source: Path, folder: Path) -> tuple[Path, Summary]:
    """Copy a backup into `folder`, check it thoroughly and upgrade it; `source` stays as it is."""
    target = folder / "checked.db"
    try:
        if not source.is_file():
            raise RefusedError(f"There is no file {source}.")
        with closing(sqlite3.connect(source)) as original:
            _copy(original, target)
        with closing(sqlite3.connect(target)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA trusted_schema = OFF")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version > store.SCHEMA_VERSION:
                raise RefusedError("The backup was made by a newer Kapici. Upgrade Kapici first.")
            found = conn.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_stat%'"
            ).fetchall()  # an unfinished query would keep the file open
            if version < 1 or {tuple(row) for row in found} != store.schema_objects(version):
                raise RefusedError("The file is not a Kapici backup, or it was changed.")
            store.migrate(conn)
            return target, _check(conn)
    except RefusedError:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
        raise RefusedError(f"The backup cannot be used: {exc}.") from exc


def replace_contents(conn: sqlite3.Connection, saved: Path, keep: Path | None) -> None:
    """Replace everything in the inventory with the checked copy `saved`, or change nothing.

    The present contents go to the new file `keep` first, under the same lock, so that no scan
    can fall in between. OSError if that file cannot be written.
    """
    conn.execute("ATTACH DATABASE ? AS saved", (str(saved),))
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if keep is not None:
                # SQLite does not copy from a connection that is writing; the lock lets others read.
                main = conn.execute("PRAGMA database_list").fetchone()[2]
                with closing(sqlite3.connect(main)) as reader:
                    create(reader, keep)
            for table in reversed(_TABLES):
                conn.execute(f"DELETE FROM main.{table}")  # noqa: S608  (fixed names)
            for table, columns in _TABLES.items():
                conn.execute(
                    f"INSERT INTO main.{table} ({columns}) "  # noqa: S608
                    f"SELECT {columns} FROM saved.{table}"
                )
            # What was waiting back then is old news.
            conn.execute("UPDATE main.events SET notified = 1")
    finally:
        conn.execute("DETACH DATABASE saved")


def move_aside(path: Path, target: Path) -> None:
    """Move a damaged inventory away, with the side files SQLite would apply to the next one."""
    files.move(path, target)
    for suffix in ("-journal", "-wal", "-shm"):
        side = path.with_name(path.name + suffix)
        if side.exists():
            files.move(side, target.with_name(target.name + suffix))
