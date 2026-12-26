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
from kapici.texts import t

# The name of the private copy that is checked before a restore.
CHECKED = "checked.db"
# SQLite errors that say nothing about the contents of the file.
_NOT_DAMAGE = {
    sqlite3.SQLITE_BUSY,
    sqlite3.SQLITE_LOCKED,
    sqlite3.SQLITE_PERM,
    sqlite3.SQLITE_READONLY,
    sqlite3.SQLITE_IOERR,
    sqlite3.SQLITE_CANTOPEN,
    sqlite3.SQLITE_FULL,
    sqlite3.SQLITE_NOMEM,
    sqlite3.SQLITE_INTERRUPT,
}
# Columns that must hold text, and those that may also be empty.
_TEXT = {
    "devices": (("mac", "last_ip", "first_seen", "last_seen"), ("vendor", "hostname", "alias")),
    "scans": (("started_at",), ()),
    "home": (("network", "gateway_ip", "gateway_mac", "recorded_at"), ()),
}
# What was waiting for a notification when the backup was made.
_OLD_NEWS = "UPDATE main.events SET notified = 1"
_DIRECTION_CHANGES = {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"}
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


class StrandedError(Exception):
    """The damaged inventory was moved to `kept` and could not be moved back."""

    def __init__(self, kept: Path) -> None:
        super().__init__(t("The damaged inventory is now at {path}", path=kept))
        self.kept = kept


@dataclass(frozen=True)
class Summary:
    devices: int
    last_scan: datetime | None
    home: str | None


def backups_folder(db: Path) -> Path:
    return db.parent / "backups"


def make_folder(folder: Path, *, parents: bool = False) -> None:
    try:
        folder.mkdir(mode=0o700, parents=parents, exist_ok=True)
    except FileExistsError as exc:
        # Not passed on as it is: it would read as if the backup itself existed already.
        raise NotADirectoryError(
            t("a file with the name of the folder is in the way: {path}", path=folder)
        ) from exc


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
            raise LockedError(t("database is locked"))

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


def _is_hidden(ch: str) -> bool:
    return unicodedata.category(ch) in ("Cc", "Cf")


def _is_dangerous(ch: str) -> bool:
    """Less strict, for manufacturers: a few names in the list have harmless hidden letters."""
    return unicodedata.category(ch) == "Cc" or unicodedata.bidirectional(ch) in _DIRECTION_CHANGES


def _check(conn: sqlite3.Connection) -> Summary:
    """Read everything Kapici shows or acts on; ValueError or TypeError if any of it is wrong."""
    if [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
        raise ValueError(t("the file is damaged"))
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not tables.issuperset(_TABLES):
        raise ValueError(t("a table is missing"))
    if conn.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError(t("records are missing"))
    for table, (required, optional) in _TEXT.items():
        wrong = [f"typeof({c}) != 'text'" for c in required]
        wrong += [f"typeof({c}) NOT IN ('text', 'null')" for c in optional]
        query = f"SELECT count(*) FROM {table} WHERE {' OR '.join(wrong)}"  # noqa: S608
        if conn.execute(query).fetchall()[0][0]:
            raise ValueError(t("a value in {table} is not text", table=table))

    devices = store.list_devices(conn)
    moments = []
    for d in devices:
        ipaddress.IPv4Address(d.last_ip)
        if not _MAC.fullmatch(d.mac):
            raise ValueError(t("a MAC address is not valid"))
        moments += [d.first_seen, d.last_seen]
        if any(map(_is_hidden, (d.alias or "") + (d.hostname or ""))) or any(
            map(_is_dangerous, d.vendor or "")
        ):
            raise ValueError(t("a device name contains hidden characters"))
    home = store.get_home(conn)
    if home:
        moments.append(home.recorded_at)
        if not _MAC.fullmatch(home.identity.gateway_mac):
            raise ValueError(t("the router address is not valid"))
    started = conn.execute("SELECT started_at FROM scans ORDER BY id DESC LIMIT 1").fetchall()
    last_scan = datetime.fromisoformat(started[0][0]) if started else None
    if last_scan:
        moments.append(last_scan)
    if any(moment.tzinfo is None for moment in moments):
        raise ValueError(t("a time has no time zone"))
    if any(not 1970 < moment.year < 9999 for moment in moments):
        raise ValueError(t("a time is impossible"))  # and has no local time on every system
    return Summary(len(devices), last_scan, str(home.identity.network) if home else None)


def check_open(conn: sqlite3.Connection) -> Summary:
    """Describe an open inventory; DamagedError if it is beyond use.

    A lock or a missing permission is not damage: those errors pass through.
    """
    try:
        return _check(conn)
    except (sqlite3.DatabaseError, ValueError, TypeError) as exc:
        raise _as_damage(exc) from exc


def check_current(path: Path) -> Summary:
    """The same for the inventory at `path`. A newer schema is not damage either."""
    try:
        conn = store.open_db(path)
    except sqlite3.DatabaseError as exc:
        raise _as_damage(exc) from exc
    with closing(conn):
        return check_open(conn)


def _as_damage(exc: Exception) -> Exception:
    code = getattr(exc, "sqlite_errorcode", None)
    # The low byte is the kind of error; the rest says more about it.
    return exc if code is not None and code & 0xFF in _NOT_DAMAGE else DamagedError(str(exc))


def checked_copy(source: Path, folder: Path) -> tuple[Path, Summary]:
    """Copy a backup into `folder`, check it thoroughly and upgrade it; `source` stays as it is."""
    target = folder / CHECKED
    try:
        if not source.is_file():
            raise RefusedError(t("There is no file {path}.", path=source))
        with closing(sqlite3.connect(source)) as original:
            _copy(original, target)
        with closing(sqlite3.connect(target)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA trusted_schema = OFF")
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version > store.SCHEMA_VERSION:
                raise RefusedError(
                    t("The backup was made by a newer Kapici. Upgrade Kapici first.")
                )
            # SQLite's own statistics are fine. (fetchall, because an unfinished query would keep
            # the file open.)
            found = conn.execute(
                "SELECT type, name, sql FROM sqlite_master "
                "WHERE NOT (type = 'table' AND name IN ('sqlite_stat1', 'sqlite_stat4'))"
            ).fetchall()
            if version < 1 or {tuple(row) for row in found} != store.schema_objects(version):
                raise RefusedError(t("The file is not a Kapici backup, or it was changed."))
            store.migrate(conn)
            return target, _check(conn)
    except RefusedError:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
        raise RefusedError(t("The backup cannot be used: {error}.", error=exc)) from exc


def replace_contents(conn: sqlite3.Connection, saved: Path, keep: Path) -> None:
    """Replace everything in the inventory with the checked copy `saved`, or change nothing.

    The present contents go to the new file `keep` first, under the same lock, so that no scan
    can fall in between. OSError if that file cannot be written.
    """
    conn.execute("ATTACH DATABASE ? AS saved", (str(saved),))
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            # SQLite does not copy from a connection that is writing; the lock lets others read.
            main = conn.execute("PRAGMA database_list").fetchall()[0][2]
            with closing(sqlite3.connect(main)) as reader:
                create(reader, keep)
            for table in reversed(_TABLES):
                conn.execute(f"DELETE FROM main.{table}")  # noqa: S608  (fixed names)
            for table, columns in _TABLES.items():
                conn.execute(
                    f"INSERT INTO main.{table} ({columns}) "  # noqa: S608
                    f"SELECT {columns} FROM saved.{table}"
                )
            conn.execute(_OLD_NEWS)
    finally:
        conn.execute("DETACH DATABASE saved")


def put_in_place(saved: Path, path: Path) -> None:
    """Restore where there is no inventory; FileExistsError if one has appeared meanwhile."""
    make_folder(path.parent, parents=True)
    files.write_new(path, lambda temporary: _fill(saved, temporary))


def replace_damaged(saved: Path, path: Path, keep: Path) -> None:
    """Restore over a damaged inventory, which becomes the file `keep`.

    The new inventory is written completely before the old one moves. After any error the old one
    is back in its place, or StrandedError says where it is.
    """
    ready = path.with_name(f".{path.name}.restored")
    try:
        files.replace(ready, lambda temporary: _fill(saved, temporary))
        # SQLite would apply the side files to the new inventory, so they move too.
        ends = [e for e in ("-journal", "-wal", "-shm") if path.with_name(path.name + e).exists()]
        steps = [
            (path.with_name(path.name + end), keep.with_name(keep.name + end))
            for end in (*ends, "")
        ]
        try:
            for source, target in steps:
                files.move(source, target)
            files.move(ready, path)
        except BaseException as exc:
            try:
                for source, target in reversed(steps):
                    if target.exists() and not source.exists():
                        files.move(target, source)
            except OSError:
                raise StrandedError(keep) from exc
            raise
    finally:
        files.delete(ready)


def _fill(saved: Path, target: Path) -> None:
    with closing(sqlite3.connect(saved)) as source:
        _copy(source, target)
    with closing(sqlite3.connect(target)) as conn, conn:
        conn.execute(_OLD_NEWS)
