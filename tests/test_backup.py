import ipaddress
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import backup, config, store
from kapici.cli import app
from kapici.network import HomeIdentity
from kapici.scanner import Device

runner = CliRunner()
NET = ipaddress.IPv4Network("192.168.1.0/24")
ONE = "aa:bb:cc:dd:ee:01"


@pytest.fixture
def inventory() -> Path:
    path = store.default_db_path()
    conn = store.open_db(path)
    store.record_scan(conn, NET, [Device(ipaddress.IPv4Address("192.168.1.5"), ONE)])
    store.set_home(conn, HomeIdentity(NET, ipaddress.IPv4Address("192.168.1.1"), ONE))
    store.set_alias(conn, ONE, "Salon")
    conn.close()
    return path


def call(*args: str) -> Any:
    return runner.invoke(app, ["backup", *args])


def names_in(path: Path) -> list[str | None]:
    conn = sqlite3.connect(path)
    try:
        return [row[0] for row in conn.execute("SELECT alias FROM devices")]
    finally:
        conn.close()


def test_default_name() -> None:
    now = datetime(2026, 12, 25, 14, 30, 12).astimezone()
    assert backup.default_name(now) == "kapici-2026-12-25-143012.db"
    assert backup.default_name(now, "before-restore") == (
        "kapici-before-restore-2026-12-25-143012.db"
    )


def test_backup_default_place(inventory: Path) -> None:
    result = call()
    assert result.exit_code == 0, result.output
    (made,) = (inventory.parent / "backups").iterdir()
    assert names_in(made) == ["Salon"]
    output = result.output.replace("\n", "")
    assert str(made) in output and "1 device(s)" in output
    assert "Notification settings are not included" in output


def test_two_backups_in_one_second(inventory: Path) -> None:
    assert [call().exit_code for _ in range(3)] == [0, 0, 0]
    assert len(list((inventory.parent / "backups").iterdir())) == 3


def test_backup_to_folder_and_to_file(inventory: Path, tmp_path: Path) -> None:
    folder = tmp_path / "Barış'ın yedeği"
    folder.mkdir()
    assert call(str(folder)).exit_code == 0
    (made,) = folder.iterdir()
    assert made.name.startswith("kapici-")
    assert call(str(folder / "elle.db")).exit_code == 0
    assert names_in(folder / "elle.db") == ["Salon"]


def test_backup_never_overwrites(inventory: Path, tmp_path: Path) -> None:
    (tmp_path / "x.db").write_bytes(b"old")
    result = call(str(tmp_path / "x.db"))
    assert result.exit_code == 2
    assert (tmp_path / "x.db").read_bytes() == b"old"


def test_backup_during_open_write_transaction(inventory: Path, tmp_path: Path) -> None:
    other = sqlite3.connect(inventory)
    other.execute("UPDATE devices SET alias = 'half done'")
    try:
        assert call(str(tmp_path / "x.db")).exit_code == 0
    finally:
        other.rollback()
        other.close()
    assert names_in(tmp_path / "x.db") == ["Salon"]


def test_locked_inventory_ends_instead_of_waiting_forever(inventory: Path, tmp_path: Path) -> None:
    conn = store.open_db(inventory)
    conn.execute("PRAGMA busy_timeout = 50")
    other = sqlite3.connect(inventory)
    other.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            backup.create(conn, tmp_path / "x.db")
    finally:
        other.rollback()
        other.close()
        conn.close()
    assert not (tmp_path / "x.db").exists()


def test_backup_missing_inventory_exits_2(tmp_path: Path) -> None:
    assert call(str(tmp_path / "x.db")).exit_code == 2
    assert not store.default_db_path().parent.exists()


def test_backup_unwritable_destination_exits_8(inventory: Path, tmp_path: Path) -> None:
    result = call(str(tmp_path / "missing" / "x.db"))
    assert result.exit_code == 8
    assert "Error:" in result.output


def test_backup_has_no_topic_or_token(
    inventory: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("KAPICI_NTFY_TOKEN", "tk_secret")
    topic = config.init_notify_config(config.default_config_path()).topic
    assert call(str(tmp_path / "x.db")).exit_code == 0
    content = (tmp_path / "x.db").read_bytes()
    assert topic.encode() not in content and b"tk_secret" not in content


def test_backup_opens_with_db_option(inventory: Path, tmp_path: Path) -> None:
    assert call(str(tmp_path / "x.db")).exit_code == 0
    assert "Salon" in runner.invoke(app, ["devices", "--db", str(tmp_path / "x.db")]).output


def test_damaged_inventory_is_not_reported_as_saved(inventory: Path, tmp_path: Path) -> None:
    conn = sqlite3.connect(inventory)
    root = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'sightings'").fetchone()[0]
    size = conn.execute("PRAGMA page_size").fetchone()[0]
    conn.close()
    content = bytearray(inventory.read_bytes())
    content[(root - 1) * size : root * size] = b"\xff" * size
    inventory.write_bytes(content)
    result = call(str(tmp_path / "x.db"))
    assert result.exit_code == 4
    assert "damaged" in result.output
    assert not (tmp_path / "x.db").exists()
