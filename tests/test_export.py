import csv
import io
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import export, files, store
from kapici.cli import app
from kapici.store import InventoryDevice

runner = CliRunner()
T0 = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
COLUMNS = ["name", "ip", "mac", "vendor", "hostname", "random_mac", "first_seen", "last_seen"]


def device(
    alias: str | None = None, hostname: str | None = None, vendor: str | None = None
) -> InventoryDevice:
    return InventoryDevice(
        "aa:bb:cc:dd:ee:01", "192.168.1.5", vendor, hostname, True, alias, False, T0, T0
    )


def read(content: bytes, separator: str = ",") -> list[list[str]]:
    text = content.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=separator))


@pytest.fixture
def inventory() -> None:
    conn = store.open_db(store.default_db_path())
    with conn:
        conn.execute(
            "INSERT INTO devices (mac, last_ip, alias, first_seen, last_seen) VALUES "
            "('aa:bb:cc:dd:ee:01', '192.168.1.5', 'Işık', ?, ?)",
            (T0.isoformat(), T0.isoformat()),
        )
    conn.close()


def call(*args: str, answer: str | None = None) -> Any:
    return runner.invoke(app, ["export", *args], input=answer)


def test_csv_columns_and_values() -> None:
    header, row = read(export.to_csv([device("TV", "tv.lan")]))
    assert header == COLUMNS
    local = T0.astimezone().strftime("%Y-%m-%d %H:%M")
    assert row == ["TV", "192.168.1.5", "aa:bb:cc:dd:ee:01", "", "tv.lan", "yes", local, local]


@pytest.mark.parametrize("separator", [",", ";", "\t"])
def test_csv_separators(separator: str) -> None:
    odd = 'a,b;c"d\te\nf'
    _header, row = read(export.to_csv([device(vendor=odd)], separator), separator)
    assert len(row) == len(COLUMNS) and row[3] == odd


def test_csv_turkish_letters_have_a_byte_order_mark() -> None:
    content = export.to_csv([device("Işık")])
    assert content.startswith(b"\xef\xbb\xbf")
    assert "Işık".encode() in content


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_csv_formulas_are_neutralised(start: str) -> None:
    bad = start + 'HYPERLINK("http://x")'
    _header, row = read(export.to_csv([device(bad, bad, bad)]))
    assert [row[0], row[3], row[4]] == ["'" + bad] * 3


@pytest.mark.parametrize("written", [",", ";", "\t"])
@pytest.mark.parametrize("opened", [",", ";", "\t"])
@pytest.mark.parametrize("text", ["a{}=1+1{}b", 'a{}"=1+1"', "a{}@x", "a\n=1+1", "{}=1"])
def test_formulas_stay_text_with_another_separator(written: str, opened: str, text: str) -> None:
    bad = text.replace("{}", opened)
    content = export.to_csv([device(bad, bad, bad)], written).decode("utf-8-sig")
    for line in content.splitlines():
        for cell in line.split(opened):
            assert not cell.lstrip('"').startswith(("=", "+", "-", "@"))


def test_json_content() -> None:
    data = json.loads(export.to_json([device("Işık", "=1+1")], T0))
    assert data["exported_at"] == "2026-12-20T12:00:00+00:00"
    assert list(data["devices"][0]) == COLUMNS
    assert data["devices"][0] == {
        "name": "Işık",
        "ip": "192.168.1.5",
        "mac": "aa:bb:cc:dd:ee:01",
        "vendor": None,
        "hostname": "=1+1",
        "random_mac": True,
        "first_seen": "2026-12-20T12:00:00+00:00",
        "last_seen": "2026-12-20T12:00:00+00:00",
    }
    assert "Işık".encode() in export.to_json([device("Işık")], T0)


@pytest.mark.parametrize("name", ["liste.csv", "liste.JSON"])
def test_export_to_odd_path(inventory: None, tmp_path: Path, name: str) -> None:
    folder = tmp_path / "Barış'ın listesi"
    folder.mkdir()
    result = call(str(folder / name))
    assert result.exit_code == 0, result.output
    assert "Işık".encode() in (folder / name).read_bytes()
    assert "1 device(s)" in result.output and "personal data" in result.output


@pytest.mark.parametrize("args", [("--separator", ";"), ("--separator", "tab")])
def test_separator_option(inventory: None, tmp_path: Path, args: tuple[str, ...]) -> None:
    assert call(str(tmp_path / "x.csv"), *args).exit_code == 0
    sign = "\t" if args[1] == "tab" else ";"
    assert read((tmp_path / "x.csv").read_bytes(), sign)[0] == COLUMNS


@pytest.mark.parametrize(
    "args", [("x.xlsx",), ("x",), ("x.csv", "--separator", "|"), ("x.json", "--separator", ";")]
)
def test_wrong_arguments_exit_2(inventory: None, tmp_path: Path, args: tuple[str, ...]) -> None:
    result = call(str(tmp_path / args[0]), *args[1:])
    assert result.exit_code == 2
    assert "Error:" in result.output
    assert not (tmp_path / args[0]).exists()


def test_overwrite_only_after_yes(inventory: None, tmp_path: Path) -> None:
    path = tmp_path / "x.csv"
    path.write_bytes(b"old")
    assert call(str(path), answer="n\n").exit_code == 0
    assert path.read_bytes() == b"old"
    assert call(str(path), answer="y\n").exit_code == 0
    assert path.read_bytes() != b"old"
    path.write_bytes(b"old")
    assert call(str(path), "--yes").exit_code == 0
    assert path.read_bytes() != b"old"


def test_failed_overwrite_keeps_old_export(
    inventory: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    path = tmp_path / "x.csv"
    path.write_bytes(b"old")
    monkeypatch.setattr(files, "move", full)
    assert call(str(path), "--yes").exit_code == 8
    assert [p.name for p in tmp_path.glob("*x.csv*")] == ["x.csv"]
    assert path.read_bytes() == b"old"


def test_export_to_missing_folder_exits_8(inventory: None, tmp_path: Path) -> None:
    assert call(str(tmp_path / "missing" / "x.csv")).exit_code == 8


def test_export_missing_inventory_exits_2(tmp_path: Path) -> None:
    assert call(str(tmp_path / "x.csv")).exit_code == 2
    assert not (tmp_path / "x.csv").exists()
