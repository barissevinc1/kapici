"""Folders and files that are in the way, or that Kapici may not open."""

import ipaddress
import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from kapici import runlog, scanner, store
from kapici.cli import app
from kapici.network import HomeIdentity
from kapici.runlog import Result

runner = CliRunner()
ROUTER = scanner.Gateway(ipaddress.IPv4Address("192.168.1.1"), "00:11:22:33:44:55", "eth0")
POSIX_USER = pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX modes and no root"
)


@pytest.fixture
def inventory(monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: ROUTER)
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: [])
    path = store.default_db_path()
    conn = store.open_db(path)
    network = ipaddress.IPv4Network("192.168.1.0/24")
    store.set_home(conn, HomeIdentity(network, ROUTER.ip, ROUTER.mac))
    conn.close()
    return path


@pytest.fixture
def locked(inventory: Path) -> Iterator[Path]:
    """The data folder of this test, closed for everyone."""
    inventory.parent.chmod(0o000)
    try:
        yield inventory
    finally:
        inventory.parent.chmod(0o700)


@POSIX_USER
@pytest.mark.parametrize(
    "args",
    [
        ["devices"],
        ["home"],
        ["home", "forget", "--yes"],
        ["schedule", "check"],
        ["backup"],
        ["scan", "-n", "192.168.1.0/24", "--no-save"],
    ],
)
def test_unreadable_data_folder(locked: Path, args: list[str]) -> None:
    result = runner.invoke(app, args)
    assert isinstance(result.exception, SystemExit)
    assert result.exit_code == 4
    assert "cannot open the inventory" in result.output


@POSIX_USER
def test_scheduled_scan_with_an_unreadable_inventory(
    locked: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results: list[Result] = []
    monkeypatch.setattr(runlog, "append_log", lambda f, n, result, **kw: results.append(result))
    assert runner.invoke(app, ["scan", "--scheduled"]).exit_code == 4
    assert results == [Result.INVENTORY]


def test_backups_is_a_file(inventory: Path, tmp_path: Path) -> None:
    saved = tmp_path / "saved.db"
    assert runner.invoke(app, ["backup", str(saved)]).exit_code == 0
    in_the_way = inventory.parent / "backups"
    in_the_way.write_text("mine")
    before = inventory.read_bytes()
    for args in (["backup"], ["restore", "--yes", str(saved)]):
        result = runner.invoke(app, args)
        assert result.exit_code == 8, result.output
        assert "is in the way" in " ".join(result.output.split())
        assert "already exists" not in result.output
    assert in_the_way.read_text() == "mine"
    assert inventory.read_bytes() == before


def test_an_existing_backup_file_is_still_exit_2(inventory: Path, tmp_path: Path) -> None:
    saved = tmp_path / "saved.db"
    assert runner.invoke(app, ["backup", str(saved)]).exit_code == 0
    result = runner.invoke(app, ["backup", str(saved)])
    assert result.exit_code == 2
    assert "already exists" in result.output


def test_a_file_in_the_way_of_the_data_folder(inventory: Path, tmp_path: Path) -> None:
    saved = tmp_path / "saved.db"
    assert runner.invoke(app, ["backup", str(saved)]).exit_code == 0
    (tmp_path / "f").write_text("mine")
    args = ["restore", "--yes", str(saved), "--db", str(tmp_path / "f" / "x.db")]
    result = runner.invoke(app, args)
    assert result.exit_code == 8, result.output
    assert "is in the way" in " ".join(result.output.split())
    assert (tmp_path / "f").read_text() == "mine"
