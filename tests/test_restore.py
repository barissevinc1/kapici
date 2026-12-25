import functools
import ipaddress
import os
import re
import shutil
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import backup, files, notify, store
from kapici.cli import app
from kapici.network import HomeIdentity
from kapici.scanner import Device

runner = CliRunner()
NET = ipaddress.IPv4Network("192.168.1.0/24")
ROUTER = ipaddress.IPv4Address("192.168.1.1")
ONE, TWO = "aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"


def make(path: Path, *macs: str, name: str | None = None, home: bool = True) -> Path:
    """An inventory in which every device after the first raised a "new" event."""
    conn = store.open_db(path)
    for count in range(1, len(macs) + 1):
        found = [
            Device(ipaddress.IPv4Address(f"192.168.1.{10 + i}"), mac)
            for i, mac in enumerate(macs[:count])
        ]
        store.record_scan(conn, NET, found)
    store.set_alias(conn, macs[0], name)
    if home:
        store.set_home(conn, HomeIdentity(NET, ROUTER, ONE))
    conn.close()
    return path


def rows(path: Path, sql: str = "SELECT mac, alias FROM devices ORDER BY mac") -> list[Any]:
    conn = sqlite3.connect(path)
    try:
        return [tuple(row) for row in conn.execute(sql)]
    finally:
        conn.close()


def dump(path: Path) -> list[str]:
    """Everything except events, whose "notified" mark a restore changes on purpose."""
    conn = sqlite3.connect(path)
    try:
        return [line for line in conn.iterdump() if '"events"' not in line]
    finally:
        conn.close()


def change(path: Path, *statements: str) -> Path:
    conn = sqlite3.connect(path)
    for sql in statements:
        conn.execute(sql)
    conn.commit()
    conn.close()
    return path


def call(*args: str, answer: str | None = None) -> Any:
    return runner.invoke(app, ["restore", *args], input=answer)


def kept() -> list[Path]:
    folder = store.default_db_path().parent / "backups"
    return sorted(folder.iterdir()) if folder.exists() else []


@pytest.fixture
def live() -> Path:
    return make(store.default_db_path(), ONE, TWO, name="Yeni")


@pytest.fixture
def saved(tmp_path: Path) -> Path:
    return make(tmp_path / "saved.db", ONE, name="Eski")


# --- going back and forth ---


def test_restore_brings_back_names_and_home(live: Path, saved: Path) -> None:
    change(live, "DELETE FROM home")
    result = call(str(saved), "--yes")
    assert result.exit_code == 0, result.output
    assert rows(live) == [(ONE, "Eski")]
    assert rows(live, "SELECT network FROM home") == [("192.168.1.0/24",)]
    assert rows(live, "PRAGMA integrity_check") == [("ok",)]


def test_restore_can_be_undone(live: Path, saved: Path) -> None:
    before = dump(live)
    result = call(str(saved), "--yes")
    (copy,) = kept()
    assert "before-restore" in copy.name
    undo = re.search(r'To undo: kapici restore "(.+?)"', result.output.replace("\n", ""))
    assert undo is not None and Path(undo.group(1)) == copy
    assert call(str(copy), "--yes").exit_code == 0
    assert dump(live) == before
    assert len(kept()) == 2


def test_restore_from_odd_path(live: Path, tmp_path: Path) -> None:
    folder = tmp_path / "Barış'ın yedeği 100%"
    folder.mkdir()
    name = "ş.db" if sys.platform == "win32" else "a?b#ş.db"
    assert call(str(make(folder / name, TWO)), "--yes").exit_code == 0
    assert rows(live) == [(TWO, None)]


def test_restore_from_the_inventory_itself(live: Path) -> None:
    before = rows(live)
    assert call(str(live), "--yes").exit_code == 0
    assert rows(live) == before


def test_source_file_is_unchanged(live: Path, saved: Path) -> None:
    before = saved.read_bytes()
    assert call(str(saved), "--yes").exit_code == 0
    assert saved.read_bytes() == before
    assert [p.name for p in saved.parent.glob("saved*")] == ["saved.db"]


def test_db_option(live: Path, saved: Path, tmp_path: Path) -> None:
    other = make(tmp_path / "other" / "o.db", TWO)
    result = call(str(saved), "--yes", "--db", str(other))
    assert result.exit_code == 0
    assert rows(other) == [(ONE, "Eski")]
    assert rows(live)[0] == (ONE, "Yeni")
    assert f'--db "{other}"' in result.output.replace("\n", "")


# --- asking ---


def test_no_changes_nothing(live: Path, saved: Path) -> None:
    before = live.read_bytes()
    result = call(str(saved), answer="n\n")
    assert result.exit_code == 0
    assert "Nothing changed" in result.output
    assert live.read_bytes() == before and kept() == []


def test_question_shows_both_inventories(live: Path, saved: Path) -> None:
    result = call(str(saved), answer="n\n")
    assert "2 device(s)" in result.output and "1 device(s)" in result.output
    assert result.output.count("192.168.1.0/24") == 2


# --- files that are refused ---


def not_sqlite(path: Path) -> None:
    path.write_bytes(b"hello " * 1000)


def cut_in_half(path: Path) -> None:
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])


def empty_file(path: Path) -> None:
    path.write_bytes(b"")


def sql(*statements: str) -> Callable[[Path], None]:
    return lambda path: void(change(path, *statements))


def void(_: object) -> None:
    return None


def other_program(path: Path) -> None:
    path.unlink()
    change(path, "CREATE TABLE notes (text)", "PRAGMA user_version = 2")


BAD: dict[str, Callable[[Path], None]] = {
    "not sqlite": not_sqlite,
    "cut in half": cut_in_half,
    "empty file": empty_file,
    "missing": Path.unlink,
    "newer": sql("PRAGMA user_version = 99"),
    "version 0": sql("PRAGMA user_version = 0"),
    "trigger": sql("CREATE TRIGGER t AFTER INSERT ON scans BEGIN DELETE FROM home; END"),
    "view": sql("CREATE VIEW v AS SELECT 1"),
    "missing table": sql("DROP TABLE home"),
    "other program": other_program,
    "bad date": sql("UPDATE devices SET last_seen = 'yesterday'"),
    "date without zone": sql("UPDATE devices SET last_seen = '2026-12-01T00:00:00'"),
    "date as number": sql("UPDATE devices SET first_seen = x'00'"),
    "bad ip": sql("UPDATE devices SET last_ip = 'here'"),
    "bad mac": sql("PRAGMA foreign_keys = OFF", "UPDATE home SET gateway_mac = 'x'"),
    "bad home": sql("UPDATE home SET network = 'everywhere'"),
    "terminal codes": sql("UPDATE devices SET hostname = 'a' || char(27) || '[2J'"),
    "ip as bytes": sql("UPDATE devices SET last_ip = x'c0a80105'"),
    "router as bytes": sql("UPDATE home SET gateway_ip = x'c0a80101'"),
    "end of time": sql("UPDATE devices SET last_seen = '9999-12-31T23:59:59+00:00'"),
    "start of time": sql("UPDATE devices SET last_seen = '0001-01-01T00:00:00+00:00'"),
    "scan at the end of time": sql("UPDATE scans SET started_at = '9999-12-31T23:59:59+00:00'"),
    "hidden direction": sql("UPDATE devices SET alias = 'a' || char(8238) || 'b'"),
    "disguised view": sql("CREATE VIEW sqliteXstat1 AS SELECT 1"),
    "dangling": sql("UPDATE sightings SET mac = 'nobody'"),
}


@pytest.mark.parametrize("damage", BAD.values(), ids=BAD.keys())
def test_refused_backups(live: Path, saved: Path, damage: Callable[[Path], None]) -> None:
    before = live.read_bytes()
    damage(saved)
    result = call(str(saved), "--yes")
    assert result.exit_code == 2, result.output
    assert "Error:" in result.output
    assert live.read_bytes() == before and kept() == []


def open_files(folder: Path) -> list[str]:
    links = [os.readlink(f"/proc/self/fd/{n}") for n in os.listdir("/proc/self/fd") if fd_ok(n)]
    return [link for link in links if link.startswith(str(folder))]


def fd_ok(number: str) -> bool:
    return os.path.lexists(f"/proc/self/fd/{number}")


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc")
@pytest.mark.parametrize("damage", BAD.values(), ids=BAD.keys())
def test_no_file_stays_open_after_an_error(
    live: Path, saved: Path, tmp_path: Path, damage: Callable[[Path], None]
) -> None:
    # Windows cannot delete or move an open file. The error, which is still being handled when
    # that happens, can hold on to one.
    damage(saved)
    with pytest.raises(backup.RefusedError) as refused:
        backup.checked_copy(saved, tmp_path)
    assert open_files(tmp_path) == [], refused
    if saved.exists():
        try:
            backup.check_current(saved)
        except Exception as error:
            assert open_files(tmp_path) == [], error


def test_hidden_letters_in_a_manufacturer_are_fine(live: Path, saved: Path) -> None:
    # A few names in the manufacturer list have them.
    change(saved, "UPDATE devices SET vendor = char(8203) || 'ASUNG' || char(8206)")
    assert call(str(saved), "--yes").exit_code == 0


def test_older_backup_is_upgraded(live: Path, saved: Path) -> None:
    change(saved, "DROP TABLE home", "PRAGMA user_version = 1")
    before = saved.read_bytes()
    assert call(str(saved), "--yes").exit_code == 0
    assert rows(live) == [(ONE, "Eski")]
    assert rows(live, "SELECT * FROM home") == []
    assert saved.read_bytes() == before


# --- the current inventory ---


def test_missing_inventory_is_created(saved: Path) -> None:
    result = call(str(saved), "--yes")
    assert result.exit_code == 0, result.output
    assert rows(store.default_db_path()) == [(ONE, "Eski")]
    assert kept() == [] and "To undo" not in result.output


def broken_pages(path: Path) -> None:
    content = path.read_bytes()
    path.write_bytes(content[:4096] + b"\xff" * (len(content) - 4096))


DAMAGE: dict[str, Callable[[Path], None]] = {
    "not sqlite": not_sqlite,
    "broken pages": broken_pages,
    "bad date": BAD["bad date"],
    "no home table": BAD["missing table"],
    "no events table": sql("DROP TABLE events"),
    "version reset": BAD["version 0"],
    "not text": sql("UPDATE devices SET hostname = CAST(x'ff80' AS TEXT)"),
}


@pytest.fixture(autouse=True)
def far_from_utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """East of Greenwich, where the last moment of year 9999 has no local time."""
    if sys.platform == "win32":
        yield
        return
    monkeypatch.setenv("TZ", "Europe/Istanbul")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE.keys())
def test_damaged_inventory_is_moved_aside(
    live: Path, saved: Path, damage: Callable[[Path], None]
) -> None:
    damage(live)
    before = live.read_bytes()
    journal = live.with_name(live.name + "-journal")
    journal.write_bytes(b"left over")
    result = call(str(saved), "--yes")
    assert result.exit_code == 0, result.output
    assert rows(live) == [(ONE, "Eski")]
    assert not journal.exists()  # SQLite would apply it to the new inventory
    assert any(live_content(path, before) for path in kept())


def live_content(path: Path, before: bytes) -> bool:
    return path.suffix == ".db" and path.read_bytes() == before


def test_damaged_inventory_stays_when_a_side_file_is_held(
    live: Path, saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def damaged(path: Path) -> None:
        raise backup.DamagedError("file is not a database")

    not_sqlite(live)
    monkeypatch.setattr(backup, "check_current", damaged)  # SQLite itself would tidy up `sides`
    sides = [live.with_name(live.name + end) for end in ("-journal", "-wal", "-shm")]
    for side in sides:
        side.write_bytes(b"x")
    real = files.move

    def held(source: Path, target: Path) -> None:
        if source.name.endswith("-shm"):
            raise PermissionError(13, "held by a virus scanner")
        real(source, target)

    before = live.read_bytes()
    monkeypatch.setattr(files, "move", held)
    result = call(str(saved), "--yes")
    assert result.exit_code == 8
    assert live.read_bytes() == before and all(side.exists() for side in sides)
    assert kept() == []


@pytest.mark.parametrize("error", [OSError(5, "I/O error"), KeyboardInterrupt()])
def test_damaged_inventory_goes_back_when_the_last_step_fails(
    live: Path, saved: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    not_sqlite(live)
    before = live.read_bytes()
    real = files.move

    def fail(source: Path, target: Path) -> None:
        if target == live and "before-restore" not in source.name:
            raise error
        real(source, target)

    monkeypatch.setattr(files, "move", fail)
    assert call(str(saved), "--yes").exit_code != 0
    assert live.read_bytes() == before and kept() == []
    assert [p.name for p in live.parent.iterdir() if p.is_file()] == [live.name]


def test_message_names_the_file_when_it_cannot_go_back(
    live: Path, saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    not_sqlite(live)
    real = files.move

    def fail(source: Path, target: Path) -> None:
        if target == live:
            raise PermissionError(13, "held")
        real(source, target)

    monkeypatch.setattr(files, "move", fail)
    result = call(str(saved), "--yes")
    (aside,) = kept()
    assert result.exit_code == 8
    assert str(aside) in result.output.replace("\n", "")
    assert "Nothing was changed" not in result.output


def test_inventory_made_during_the_question_is_not_lost(
    saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = store.default_db_path()

    def answer(*_: Any, **__: Any) -> bool:
        make(live, TWO, name="Meanwhile")
        return True

    monkeypatch.setattr("typer.confirm", answer)
    assert call(str(saved)).exit_code == 2
    assert rows(live) == [(TWO, "Meanwhile")]


@pytest.mark.parametrize("version", [None, 99])
def test_held_temporary_copy_does_not_hide_the_result(
    live: Path, saved: Path, monkeypatch: pytest.MonkeyPatch, version: int | None
) -> None:
    if version:
        change(saved, f"PRAGMA user_version = {version}")
    real = os.unlink

    def held(path: Any, *args: Any, **kwargs: Any) -> None:
        if "checked" in str(path):
            raise PermissionError(13, "held by a virus scanner")
        real(path, *args, **kwargs)

    monkeypatch.setattr(files.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(os, "unlink", held)
    result = call(str(saved), "--yes")
    monkeypatch.undo()
    assert result.exit_code == (2 if version else 0), result.output
    assert ("To undo:" in result.output) is (version is None)
    output = result.output.replace("\n", "")
    assert "temporary copy" in output
    left = re.search(r"Delete (\S+) yourself", output)
    assert left is not None
    shutil.rmtree(left.group(1))


@pytest.fixture
def impatient(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sqlite3, "connect", functools.partial(sqlite3.connect, timeout=0.05))


@pytest.mark.parametrize("lock", ["BEGIN IMMEDIATE", "BEGIN EXCLUSIVE"])
def test_locked_inventory_changes_nothing(
    live: Path, saved: Path, impatient: None, lock: str
) -> None:
    before = live.read_bytes()
    other = sqlite3.connect(live)
    other.execute(lock)
    try:
        result = call(str(saved), "--yes")
    finally:
        other.rollback()
        other.close()
    assert result.exit_code == 4
    assert "nothing was changed" in result.output.lower()
    assert live.read_bytes() == before and kept() == []


def test_newer_inventory_is_not_damage(live: Path, saved: Path) -> None:
    change(live, "PRAGMA user_version = 99")
    before = live.read_bytes()
    assert call(str(saved), "--yes").exit_code == 4
    assert live.read_bytes() == before and kept() == []


def test_failed_safety_copy_stops(live: Path, saved: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    before = live.read_bytes()
    monkeypatch.setattr(files, "write_new", full)
    result = call(str(saved), "--yes")
    assert result.exit_code == 8
    assert "nothing was changed" in result.output.lower()
    assert live.read_bytes() == before


def test_scan_during_the_restore_is_in_the_safety_copy(
    live: Path, saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The copy is made under the same lock as the change, so no scan can fall in between.
    real = backup.create

    def create(conn: sqlite3.Connection, path: Path) -> None:
        other = sqlite3.connect(live, timeout=0.05)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            other.execute("UPDATE devices SET alias = 'late'")
        other.close()
        real(conn, path)

    monkeypatch.setattr(backup, "create", create)
    assert call(str(saved), "--yes").exit_code == 0


# --- afterwards ---


def test_waiting_events_are_not_sent_again(live: Path, tmp_path: Path) -> None:
    old = make(tmp_path / "old.db", ONE, TWO)
    assert rows(old, "SELECT count(*) FROM events WHERE notified = 0") == [(1,)]
    assert call(str(old), "--yes").exit_code == 0
    conn = store.open_db(live)
    assert store.pending_events(conn) == []
    conn.close()


def test_later_devices_are_new_again(live: Path, saved: Path) -> None:
    assert call(str(saved), "--yes").exit_code == 0
    conn = store.open_db(live)
    late = Device(ipaddress.IPv4Address("192.168.1.11"), TWO)
    assert [e.type for e in store.record_scan(conn, NET, [late]).events] == ["new"]
    assert notify.build_message(store.pending_events(conn), "minimal").body.startswith("192.168.1.")
    conn.close()
