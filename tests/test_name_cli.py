import io
import ipaddress
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import store
from kapici.cli import app
from kapici.enrich import DeviceInfo
from kapici.scanner import Device

runner = CliRunner()
NET = ipaddress.IPv4Network("192.168.1.0/24")
ONE, TWO = "aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02"
T0 = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def seen(mac: str, ip: str, day: int = 0, path: Path | None = None) -> None:
    conn = store.open_db(path or store.default_db_path())
    found = Device(ipaddress.IPv4Address(ip), mac)
    details = {mac: DeviceInfo("Philips", None, False)}
    store.record_scan(conn, NET, [found], now=T0 + timedelta(days=day), info=details)
    conn.close()


def aliases(path: Path | None = None) -> dict[str, str | None]:
    conn = store.open_db(path or store.default_db_path())
    found = {d.mac: d.alias for d in store.list_devices(conn)}
    conn.close()
    return found


def call(*args: str) -> Any:
    return runner.invoke(app, ["name", *args])


@pytest.fixture
def two() -> None:
    seen(ONE, "192.168.1.5")
    seen(TWO, "192.168.1.6")


def test_set_by_ip_shows_which_device(two: None) -> None:
    result = call("set", "192.168.1.5", "Barış'ın telefonu")
    assert result.exit_code == 0, result.output
    assert aliases() == {ONE: "Barış'ın telefonu", TWO: None}
    for part in ("Named: Barış'ın telefonu", ONE, "192.168.1.5", "Philips", "2026-12-20"):
        assert part in result.output
    assert "Previous name" not in result.output
    assert "Barış'ın telefonu" in runner.invoke(app, ["devices"]).output


def test_set_replaces_and_shows_previous_name(two: None) -> None:
    call("set", ONE, "TV")
    result = call("set", "tv", "Salon")
    assert "Previous name: TV" in result.output
    assert aliases()[ONE] == "Salon"
    assert "Previous name" not in call("set", ONE, "Salon").output


def test_same_name_for_two_devices(two: None) -> None:
    assert call("set", ONE, "Telefon").exit_code == 0
    assert call("set", TWO, "Telefon").exit_code == 0
    assert aliases() == {ONE: "Telefon", TWO: "Telefon"}


def test_shared_ip_changes_nothing() -> None:
    seen(ONE, "192.168.1.5")
    seen(TWO, "192.168.1.5", day=3)
    result = call("set", "192.168.1.5", "TV")
    assert result.exit_code == 2
    assert ONE in result.output and TWO in result.output and "MAC address" in result.output
    assert aliases() == {ONE: None, TWO: None}


def test_no_match_exits_2(two: None) -> None:
    result = call("set", "192.168.1.99", "TV")
    assert result.exit_code == 2
    assert "kapici devices" in result.output


def test_unusable_name_changes_nothing(two: None) -> None:
    result = call("set", ONE, "a\u200bb")
    assert result.exit_code == 2
    assert "invisible" in result.output
    assert aliases()[ONE] is None


@pytest.mark.parametrize("args", [("set", ONE, "TV"), ("remove", ONE)])
def test_missing_inventory_is_not_created(args: tuple[str, ...]) -> None:
    result = call(*args)
    assert result.exit_code == 2
    assert "kapici scan" in result.output
    assert not store.default_db_path().exists()


def test_broken_inventory_exits_4() -> None:
    path = store.default_db_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a database" * 100)
    assert call("set", ONE, "TV").exit_code == 4


def test_remove_by_name(two: None) -> None:
    call("set", ONE, "TV")
    result = call("remove", "tv")
    assert result.exit_code == 0
    assert "Name removed: TV" in result.output and ONE in result.output
    assert aliases()[ONE] is None


def test_remove_shared_name_changes_nothing(two: None) -> None:
    call("set", ONE, "Telefon")
    call("set", TWO, "Telefon")
    assert call("remove", "Telefon").exit_code == 2
    assert aliases() == {ONE: "Telefon", TWO: "Telefon"}


def test_remove_without_name_exits_0(two: None) -> None:
    result = call("remove", ONE)
    assert result.exit_code == 0
    assert "has no name" in result.output


def test_name_db_option(tmp_path: Path) -> None:
    other = tmp_path / "other.db"
    seen(ONE, "192.168.1.5", path=other)
    assert call("set", ONE, "TV", "--db", str(other)).exit_code == 0
    assert aliases(other) == {ONE: "TV"}
    assert not store.default_db_path().exists()


def test_name_output_in_a_poor_code_page(two: None, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp437", newline="\n")
    monkeypatch.setattr("sys.stdout", stream)
    with pytest.raises(SystemExit) as exc:
        app(["name", "set", ONE, "Işık"])
    assert exc.value.code in (0, None)
    stream.flush()
    assert b"Named: I??k" in raw.getvalue()


@pytest.mark.parametrize("args", [("set", ONE, "TV"), ("remove", ONE)])
@pytest.mark.parametrize("broken", ["list_devices", "set_alias"])
def test_inventory_trouble_after_opening_exits_4(
    two: None, monkeypatch: pytest.MonkeyPatch, args: tuple[str, ...], broken: str
) -> None:
    call("set", ONE, "Eski")

    def locked(*_: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, broken, locked)
    result = call(*args)
    assert result.exit_code == 4
    assert "database is locked" in result.output
    assert "Named" not in result.output and "removed" not in result.output


def test_damaged_pages_exit_4(two: None) -> None:
    path = store.default_db_path()
    content = path.read_bytes()
    path.write_bytes(content[:4096] + b"\xff" * (len(content) - 4096))
    result = call("set", ONE, "TV")
    assert result.exit_code == 4
    assert "Error:" in result.output


def test_folder_without_permission_exits_4(monkeypatch: pytest.MonkeyPatch) -> None:
    real = Path.stat

    def refuse(self: Path, **kwargs: Any) -> os.stat_result:
        if self != store.default_db_path():
            return real(self, **kwargs)
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "stat", refuse)
    result = call("set", ONE, "TV")
    assert result.exit_code == 4
    assert "Error:" in result.output
