import functools
import ipaddress
import os
import re
import sqlite3
import sys
from collections.abc import Callable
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


@pytest.mark.parametrize("damage", [not_sqlite, broken_pages, BAD["bad date"]])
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
    assert before in [path.read_bytes() for path in kept()]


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


def test_failure_after_moving_puts_the_file_back(
    live: Path, saved: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    not_sqlite(live)
    before = live.read_bytes()

    def fail(*_: Any) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(backup, "replace_contents", fail)
    assert call(str(saved), "--yes").exit_code == 4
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
