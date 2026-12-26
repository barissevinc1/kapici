import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

if sys.platform == "win32":
    pytest.skip("systemd back end", allow_module_level=True)

from kapici import schedule_linux as linux
from kapici.schedule import Job, ScheduleError

ODD = "/home/barış ş & co/50% $HOME/bin/python"
USER = SimpleNamespace(pw_name="baris", pw_uid=1000, pw_gid=1000, pw_dir="/home/baris")


class Fake:
    def __init__(self, fail: str | None = None) -> None:
        self.calls: list[str] = []
        self.fail = fail

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        line = " ".join(args)
        self.calls.append(line)
        failed = self.fail is not None and self.fail in line
        return subprocess.CompletedProcess(args, int(failed), b"", b"no")


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Fake:
    runner = Fake()
    monkeypatch.setattr(linux, "_run", runner)
    monkeypatch.setattr(linux, "UNIT_DIR", tmp_path)
    monkeypatch.setattr(linux, "target_user", lambda: USER)
    monkeypatch.setattr(linux.os, "geteuid", lambda: 0)
    return runner


def unit() -> str:
    return linux.service_unit("/opt/k/bin/python", "baris", Path("/home/baris/data"))


def test_service_has_only_net_raw() -> None:
    lines = unit().splitlines()
    assert "AmbientCapabilities=CAP_NET_RAW" in lines
    assert "CapabilityBoundingSet=CAP_NET_RAW" in lines
    assert "NoNewPrivileges=yes" in lines
    assert "ProtectSystem=strict" in lines
    assert "StandardOutput=null" in lines and "StandardError=null" in lines
    assert 'ReadWritePaths="/home/baris/data"' in lines


def test_service_never_root() -> None:
    assert "User=baris" in unit().splitlines()
    with pytest.raises(ScheduleError):
        linux.service_unit("/p", "root", Path("/d"))


def test_units_quote_special_paths() -> None:
    text = linux.service_unit(ODD, "baris", Path("/home/a b/50%"))
    assert (
        'ExecStart="/home/barış ş & co/50%% $$HOME/bin/python" -P -m kapici scan --scheduled'
        in text
    )
    assert 'ReadWritePaths="/home/a b/50%%"' in text


def test_line_breaks_in_paths_are_refused() -> None:
    with pytest.raises(ScheduleError):
        linux.service_unit("/home/x\nUser=root/python", "baris", Path("/d"))


def test_timer_counts_from_end_of_run() -> None:
    lines = linux.timer_unit(30).splitlines()
    assert "OnUnitInactiveSec=30min" in lines
    assert "OnBootSec=2min" in lines
    assert not any(line.startswith("OnUnitActiveSec") for line in lines)


def test_install_order(fake: Fake, tmp_path: Path) -> None:
    linux.install(15)
    assert (tmp_path / linux.SERVICE).exists() and (tmp_path / linux.TIMER).exists()
    check, *rest = fake.calls
    assert check.startswith("runuser -u baris --")
    assert rest == [
        "systemctl daemon-reload",
        f"systemctl enable {linux.TIMER}",
        f"systemctl restart {linux.TIMER}",
    ]


def test_install_refuses_python_the_user_cannot_run(fake: Fake, tmp_path: Path) -> None:
    fake.fail = "runuser"
    with pytest.raises(ScheduleError, match="baris"):
        linux.install(15)
    assert list(tmp_path.iterdir()) == []


def test_failed_install_removes_new_files(fake: Fake, tmp_path: Path) -> None:
    fake.fail = "restart"
    with pytest.raises(ScheduleError):
        linux.install(15)
    assert list(tmp_path.iterdir()) == []


def test_failed_install_leaves_nothing_enabled(fake: Fake) -> None:
    fake.fail = "restart"
    with pytest.raises(ScheduleError):
        linux.install(15)
    assert fake.calls[-2:] == [
        f"systemctl disable --now {linux.TIMER}",
        "systemctl daemon-reload",
    ]


def test_failed_update_restarts_old_timer(fake: Fake) -> None:
    linux.install(15)
    fake.fail = "restart"
    with pytest.raises(ScheduleError):
        linux.install(60)
    assert fake.calls[-2:] == ["systemctl daemon-reload", f"systemctl restart {linux.TIMER}"]


def test_failed_update_restores_old_files(fake: Fake, tmp_path: Path) -> None:
    linux.install(15)
    before = (tmp_path / linux.TIMER).read_text()
    fake.fail = "restart"
    with pytest.raises(ScheduleError):
        linux.install(60)
    assert (tmp_path / linux.TIMER).read_text() == before


def test_install_without_sudo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(linux.os, "geteuid", lambda: 1000)
    with pytest.raises(ScheduleError, match="sudo"):
        linux.target_user()


@pytest.mark.parametrize("uid", [None, "0", "abc", "4123456"])
def test_install_from_root_login(monkeypatch: pytest.MonkeyPatch, uid: str | None) -> None:
    monkeypatch.setattr(linux.os, "geteuid", lambda: 0)
    monkeypatch.delenv("SUDO_UID", raising=False)
    if uid is not None:
        monkeypatch.setenv("SUDO_UID", uid)
    with pytest.raises(ScheduleError, match="normal account"):
        linux.target_user()


def test_query_roundtrip(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    assert linux.query() is None
    monkeypatch.setattr(linux, "program", lambda: ODD)
    linux.install(45)
    assert linux.query() == Job(program=ODD, minutes=45)


def test_query_with_unreadable_unit(fake: Fake, tmp_path: Path) -> None:
    (tmp_path / linux.SERVICE).write_text("[Service]\n")
    (tmp_path / linux.TIMER).write_text("[Timer]\n")
    with pytest.raises(ScheduleError):
        linux.query()


def test_remove(fake: Fake, tmp_path: Path) -> None:
    linux.install(15)
    assert linux.remove() is True
    assert list(tmp_path.iterdir()) == []
    assert fake.calls[-2:] == [
        f"systemctl disable --now {linux.TIMER}",
        "systemctl daemon-reload",
    ]


def test_remove_when_absent_returns_false(fake: Fake) -> None:
    assert linux.remove() is False
    assert fake.calls == []


def test_remove_needs_root(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> None:
    linux.install(15)
    monkeypatch.setattr(linux.os, "geteuid", lambda: 1000)
    with pytest.raises(ScheduleError, match="sudo"):
        linux.remove()


@pytest.fixture
def lang(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("tr_TR.UTF-8", "tr_TR.UTF-8"),
        ("en_US.UTF-8", "C.UTF-8"),
        ("tr_TR\nExecStart=/bin/x", "tr_TR.UTF-8"),
        ("xx\nExecStart=/bin/x", "C.UTF-8"),
    ],
)
def test_unit_and_checks_get_the_language(
    lang: pytest.MonkeyPatch, fake: Fake, value: str, expected: str
) -> None:
    lang.setenv("LANG", value)
    assert [line for line in unit().splitlines() if "LANG" in line] == [
        f"Environment=LANG={expected}"
    ]
    assert unit().count("ExecStart=") == 1
    linux.run_as(USER, ["version"])  # type: ignore[arg-type]
    assert f" LANG={expected} " in fake.calls[-1]


def test_the_service_does_not_override_a_choice(lang: pytest.MonkeyPatch) -> None:
    # KAPICI_LANG would win over `kapici language`, so it never goes into the unit.
    lang.setenv("KAPICI_LANG", "tr")
    assert "KAPICI" not in unit()
    assert "Environment=LANG=C.UTF-8" in unit().splitlines()


def test_unit_without_a_language_is_still_read(lang: pytest.MonkeyPatch, fake: Fake) -> None:
    linux.install(15)
    path = linux.UNIT_DIR / linux.SERVICE
    old = [line for line in path.read_text(encoding="utf-8").splitlines() if "LANG" not in line]
    path.write_text("\n".join(old), encoding="utf-8")
    assert linux.query() == Job(linux.program(), 15)


@pytest.mark.parametrize(
    ("enabled", "active", "expected"),
    [
        ("enabled", "active", True),
        ("disabled", "active", False),
        ("masked", "inactive", False),
        ("enabled", "inactive", False),
        ("enabled", "failed", False),
        ("enabled", "activating", None),
        ("", "", None),
        ("static", "active", None),
        ("enabled", None, None),
        (None, None, None),
    ],
)
def test_timer_state(
    fake: Fake,
    monkeypatch: pytest.MonkeyPatch,
    enabled: str | None,
    active: str | None,
    expected: bool | None,
) -> None:
    linux.install(15)

    def answer(args: list[str]) -> subprocess.CompletedProcess[bytes]:
        word = {"is-enabled": enabled, "is-active": active}[args[1]]
        assert args[0] == "systemctl" and args[2] == linux.TIMER
        if word is None:
            raise ScheduleError("systemctl could not be run")
        return subprocess.CompletedProcess(args, 0, f"{word}\n".encode(), b"")

    monkeypatch.setattr(linux, "_run", answer)
    job = linux.query()
    assert job is not None
    assert job.enabled is expected
