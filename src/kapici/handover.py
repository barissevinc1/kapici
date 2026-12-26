"""Linux: copy root's inventory and settings to the user who will run scheduled scans.

Root only reads. A child process that has given up root for good does all the writing, so a
symbolic link planted in the user's home cannot turn into a write with root's rights.
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

from kapici import config, files
from kapici.schedule import ScheduleError
from kapici.texts import t

if TYPE_CHECKING:
    from pwd import struct_passwd

_DB = Path(".local/share/kapici/kapici.db")
_CONFIG = Path(".config/kapici/config.toml")


def needed(root_home: Path, user: struct_passwd) -> bool:
    """Whether root has an inventory and the user has none, or one that was never used."""
    path = Path(user.pw_dir) / _DB
    return (root_home / _DB).exists() and as_user(user, lambda: _check_unused(path))


def _check_unused(path: Path) -> None:
    """Raise if there is an inventory with something in it, or one that cannot be read."""
    if not os.path.lexists(path):
        return
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
        for table in ("devices", "home"):
            if conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]:  # noqa: S608
                raise FileExistsError(path)


def _snapshot(path: Path) -> bytes:
    """A consistent copy of the database, also while something else uses it."""
    with (
        closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(":memory:")) as copy,
    ):
        source.backup(copy)
        return copy.serialize()


def _write_new(path: Path, content: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
    except OSError:
        path.unlink()  # half an inventory would block the next attempt
        raise


def _add_notifications(path: Path, settings: bytes) -> None:
    """Add root's `[notify]` to a config without one, such as `kapici language` creates."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        new = config.with_notify_from(text, settings.decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError):
        return
    if new is not None:
        content = new.encode("utf-8")
        files.replace(Path(os.path.realpath(path)), lambda temporary: _fill(temporary, content))


def _fill(path: Path, content: bytes) -> None:
    path.write_bytes(content)


def _become(user: struct_passwd) -> None:
    if os.geteuid() != 0:
        return
    os.initgroups(user.pw_name, user.pw_gid)
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    try:
        os.setuid(0)
    except PermissionError:
        return
    raise RuntimeError("still root")


def copy_to_user(root_home: Path, user: struct_passwd) -> None:
    """Copy the inventory and the settings; what the user has set already wins. Originals stay."""
    try:
        database = _snapshot(root_home / _DB)
        settings = (root_home / _CONFIG).read_bytes() if (root_home / _CONFIG).exists() else None
    except (OSError, sqlite3.Error) as exc:
        raise ScheduleError(t("Root's inventory could not be read.")) from exc

    home = Path(user.pw_dir)

    def write() -> None:
        if settings is not None:
            if os.path.lexists(home / _CONFIG):
                _add_notifications(home / _CONFIG, settings)
            else:
                _write_new(home / _CONFIG, settings)
        path = home / _DB
        _check_unused(path)
        if os.path.lexists(path):
            os.replace(path, path.with_name(path.name + ".empty"))
        _write_new(path, database)

    if not as_user(user, write):
        raise ScheduleError(t("The inventory could not be copied to {path}.", path=home))


def as_user(user: struct_passwd, action: Callable[[], None]) -> bool:
    """Run `action` in a child process that has become `user`; False if it failed."""
    child = os.fork()
    if child == 0:
        code = 1
        try:
            os.umask(0o077)
            _become(user)
            action()
            code = 0
        finally:
            os._exit(code)
    _pid, status = os.waitpid(child, 0)
    return os.waitstatus_to_exitcode(status) == 0
