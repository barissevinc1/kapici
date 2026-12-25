import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from kapici import files

Writer = Callable[[Path, Callable[[Path], None]], None]


def good(path: Path) -> None:
    path.write_bytes(b"new")


def full_disk(path: Path) -> None:
    path.write_bytes(b"ha")
    raise OSError(28, "No space left on device")


def test_write_new(tmp_path: Path) -> None:
    files.write_new(tmp_path / "a", good)
    assert [p.name for p in tmp_path.iterdir()] == ["a"]
    assert (tmp_path / "a").read_bytes() == b"new"


def test_write_new_refuses_existing(tmp_path: Path) -> None:
    (tmp_path / "a").write_bytes(b"old")
    with pytest.raises(FileExistsError):
        files.write_new(tmp_path / "a", good)
    assert [p.read_bytes() for p in tmp_path.iterdir()] == [b"old"]


@pytest.mark.parametrize("writer", [files.write_new, files.replace])
def test_failed_write_leaves_nothing(tmp_path: Path, writer: Writer) -> None:
    with pytest.raises(OSError, match="No space"):
        writer(tmp_path / "a", full_disk)
    assert list(tmp_path.iterdir()) == []


def test_failed_replace_keeps_the_old_file(tmp_path: Path) -> None:
    (tmp_path / "a").write_bytes(b"old")
    with pytest.raises(OSError, match="No space"):
        files.replace(tmp_path / "a", full_disk)
    assert [p.read_bytes() for p in tmp_path.iterdir()] == [b"old"]


def test_replace_overwrites(tmp_path: Path) -> None:
    (tmp_path / "a").write_bytes(b"old")
    files.replace(tmp_path / "a", good)
    assert [p.read_bytes() for p in tmp_path.iterdir()] == [b"new"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
@pytest.mark.parametrize("writer", [files.write_new, files.replace])
def test_files_are_owner_only(tmp_path: Path, writer: Writer) -> None:
    seen: list[int] = []

    def fill(path: Path) -> None:
        seen.append(stat.S_IMODE(path.stat().st_mode))
        good(path)

    writer(tmp_path / "a", fill)
    assert [*seen, stat.S_IMODE((tmp_path / "a").stat().st_mode)] == [0o600, 0o600]


@pytest.mark.parametrize("writer", [files.write_new, files.replace])
def test_missing_folder_is_an_error(tmp_path: Path, writer: Writer) -> None:
    with pytest.raises(FileNotFoundError):
        writer(tmp_path / "missing" / "a", good)
    assert not (tmp_path / "missing").exists()


def test_move_waits_for_a_virus_scanner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real, tries = os.replace, []

    def held(source: Path, target: Path) -> None:
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("held")
        real(source, target)

    monkeypatch.setattr(files.os, "replace", held)
    monkeypatch.setattr(files.time, "sleep", lambda seconds: None)
    files.write_new(tmp_path / "a", good)
    assert (tmp_path / "a").read_bytes() == b"new"
