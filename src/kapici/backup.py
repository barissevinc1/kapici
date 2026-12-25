"""Backups of the inventory: making them, checking them and going back to them.

A backup is an ordinary inventory. Notification settings are never part of it.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from kapici import files

_BUSY = (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


class LockedError(sqlite3.OperationalError):
    """Another program kept the inventory locked."""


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
