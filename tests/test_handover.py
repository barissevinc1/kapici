import os
import stat
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

if sys.platform == "win32":
    pytest.skip("Linux only", allow_module_level=True)

import pwd

from kapici import handover, store
from kapici.schedule import ScheduleError

not_root = pytest.mark.skipif(os.getuid() == 0, reason="copying to root is refused")

DB = Path(".local/share/kapici/kapici.db")
CONFIG = Path(".config/kapici/config.toml")


def make_db(home: Path) -> Path:
    path = home / DB
    conn = store.open_db(path)
    conn.execute(
        "INSERT INTO devices (mac, last_ip, first_seen, last_seen) VALUES ('m', 'i', 'f', 'l')"
    )
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def homes(tmp_path: Path) -> tuple[Path, Path]:
    root, user = tmp_path / "root", tmp_path / "user"
    root.mkdir()
    user.mkdir()
    make_db(root)
    (root / CONFIG).parent.mkdir(parents=True)
    (root / CONFIG).write_text('[notify]\ntopic = "t"\n')
    return root, user


def me(home: Path) -> Any:
    """The current user, but living in `home`."""
    entry = list(pwd.getpwuid(os.getuid()))
    entry[5] = str(home)
    return pwd.struct_passwd(entry)


@not_root
def test_needed(tmp_path: Path) -> None:
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    make_db(a)
    make_db(b)
    assert handover.needed(a, me(c)) is True
    assert handover.needed(a, me(b)) is False
    assert handover.needed(c, me(a)) is False
    assert handover.needed(c, me(tmp_path / "d")) is False


@not_root
def test_empty_inventory_of_the_user_is_replaced(homes: tuple[Path, Path]) -> None:
    # `kapici devices` without sudo creates an empty inventory.
    root, user = homes
    store.open_db(user / DB).close()
    assert handover.needed(root, me(user)) is True
    handover.copy_to_user(root, me(user))
    conn = store.open_db(user / DB)
    assert conn.execute("SELECT count(*) FROM devices").fetchone()[0] == 1
    assert (user / DB).with_name("kapici.db.empty").exists()


@not_root
def test_used_inventory_of_the_user_is_never_replaced(homes: tuple[Path, Path]) -> None:
    root, user = homes
    before = make_db(user).read_bytes()
    assert handover.needed(root, me(user)) is False
    with pytest.raises(ScheduleError):
        handover.copy_to_user(root, me(user))
    assert (user / DB).read_bytes() == before


@not_root
def test_copy_keeps_originals_and_modes(homes: tuple[Path, Path]) -> None:
    root, user = homes
    before = (root / DB).read_bytes()
    handover.copy_to_user(root, me(user))
    assert (root / DB).read_bytes() == before
    for name in (DB, CONFIG):
        assert stat.S_IMODE((user / name).stat().st_mode) == 0o600
        assert stat.S_IMODE((user / name).parent.stat().st_mode) == 0o700
    assert (user / CONFIG).read_text() == (root / CONFIG).read_text()
    conn = store.open_db(user / DB)
    assert conn.execute("SELECT mac FROM devices").fetchone()[0] == "m"


@not_root
def test_existing_config_is_kept(homes: tuple[Path, Path]) -> None:
    root, user = homes
    (user / CONFIG).parent.mkdir(parents=True)
    (user / CONFIG).write_text("mine")
    handover.copy_to_user(root, me(user))
    assert (user / CONFIG).read_text() == "mine"
    assert (user / DB).exists()


@not_root
def test_missing_config_is_fine(homes: tuple[Path, Path]) -> None:
    root, user = homes
    (root / CONFIG).unlink()
    handover.copy_to_user(root, me(user))
    assert (user / DB).exists() and not (user / CONFIG).exists()


def test_symlink_is_not_followed(homes: tuple[Path, Path], tmp_path: Path) -> None:
    root, user = homes
    victim = tmp_path / "victim"
    (user / DB).parent.mkdir(parents=True)
    (user / DB).symlink_to(victim)
    with pytest.raises(ScheduleError):
        handover.copy_to_user(root, me(user))
    assert not victim.exists()


def test_child_failure_is_schedule_error(homes: tuple[Path, Path]) -> None:
    root, user = homes
    (user / ".local").write_text("a file where a folder should be")
    with pytest.raises(ScheduleError):
        handover.copy_to_user(root, me(user))


@not_root
def test_half_written_copy_is_removed(
    homes: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, user = homes
    (root / CONFIG).unlink()  # so that the inventory itself is the write that fails
    real = os.fdopen

    def full_disk(fd: int, mode: str) -> Any:
        fh = real(fd, mode)
        fh.write(b"half")
        fh.close()
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(handover.os, "fdopen", full_disk)
    with pytest.raises(ScheduleError):
        handover.copy_to_user(root, me(user))
    assert handover.needed(root, me(user)) is True


@pytest.mark.skipif(os.getuid() == 0 or not hasattr(os, "fork"), reason="needs a normal user")
def test_root_is_refused_as_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handover.os, "geteuid", lambda: 0)
    for name in ("initgroups", "setgid", "setuid"):
        monkeypatch.setattr(handover.os, name, lambda *_: None)
    with pytest.raises(RuntimeError):
        handover._become(pwd.getpwnam("root"))


@pytest.mark.skipif(os.getuid() != 0, reason="needs root to switch users")
def test_child_runs_as_target_user(homes: tuple[Path, Path]) -> None:
    root, user = homes
    nobody = pwd.getpwnam("nobody")
    for folder in [user, *list(user.parents)[:3]]:
        os.chmod(folder, 0o755)  # noqa: S103
    os.chown(user, nobody.pw_uid, nobody.pw_gid)
    entry = list(nobody)
    entry[5] = str(user)
    handover.copy_to_user(root, pwd.struct_passwd(entry))
    for path in (user / DB, user / CONFIG, (user / DB).parent):
        assert path.stat().st_uid == nobody.pw_uid


@not_root
@pytest.mark.parametrize("mine", ['language = "tr"\n', '# benim\nlanguage = "tr"', ""])
def test_notifications_are_added_to_a_config_without_them(
    homes: tuple[Path, Path], mine: str
) -> None:
    # `kapici language tr` creates such a file before the first `schedule install`.
    root, user = homes
    (root / CONFIG).write_text('language = "en"\n[notify]\ntopic = "t"  # secret\n[other]\nx = 1\n')
    (user / CONFIG).parent.mkdir(parents=True)
    (user / CONFIG).write_text(mine)
    handover.copy_to_user(root, me(user))
    text = (user / CONFIG).read_text()
    assert text.startswith(mine)
    expected = {**tomllib.loads(mine), "notify": {"topic": "t"}}
    assert tomllib.loads(text) == expected
    assert "# secret" in text
    assert stat.S_IMODE((user / CONFIG).stat().st_mode) == 0o600


@not_root
@pytest.mark.parametrize(
    ("mine", "roots"),
    [
        ('[notify]\ntopic = "mine"\n', '[notify]\ntopic = "t"\n'),
        ('language = "tr"\n', 'language = "en"\n'),
        ('language = "tr"\n', "[notify"),
        ('language = "tr"\n', 'notify = {topic = "t"}\n'),
        ('language = "tr"\n', '[notify]\ntopic = """\n[x]\n"""\n'),
    ],
)
def test_config_that_cannot_be_combined_is_kept(
    homes: tuple[Path, Path], mine: str, roots: str
) -> None:
    root, user = homes
    (root / CONFIG).write_text(roots)
    (user / CONFIG).parent.mkdir(parents=True)
    (user / CONFIG).write_text(mine)
    handover.copy_to_user(root, me(user))
    assert (user / CONFIG).read_text() == mine
    assert (user / DB).exists()
