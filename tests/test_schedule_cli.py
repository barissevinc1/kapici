import ipaddress
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import config, runlog, schedule, store, system
from kapici.cli import app
from kapici.network import HomeIdentity
from kapici.runlog import Result, State
from kapici.schedule import Job, ScheduleError

runner = CliRunner()
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


class Backend:
    """A scheduler that only remembers."""

    def __init__(self) -> None:
        self.job: Job | None = None
        self.error: str | None = None

    def _check(self) -> None:
        if self.error:
            raise ScheduleError(self.error)

    def program(self) -> str:
        return sys.executable

    def install(self, minutes: int) -> None:
        self._check()
        self.job = Job(sys.executable, minutes)

    def query(self) -> Job | None:
        self._check()
        return self.job

    def remove(self) -> bool:
        self._check()
        had, self.job = self.job is not None, None
        return had


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> Backend:
    """The Windows flow, which has no second account, on every system."""
    fake = Backend()
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setattr(schedule, "backend", lambda: fake)
    return fake


def record_home() -> None:
    conn = store.open_db(store.default_db_path())
    network = ipaddress.IPv4Network("192.168.1.0/24")
    store.set_home(
        conn, HomeIdentity(network, ipaddress.IPv4Address("192.168.1.1"), "02:00:00:00:00:01")
    )
    conn.close()


def save(state: State) -> None:
    runlog.save_state(store.default_db_path().parent, state)


def call(*args: str) -> Any:
    return runner.invoke(app, ["schedule", *args])


def test_install_needs_home(backend: Backend) -> None:
    result = call("install")
    assert result.exit_code == 7
    assert "kapici scan" in result.output
    assert backend.job is None


def test_install_default_and_custom_interval(backend: Backend) -> None:
    record_home()
    result = call("install")
    assert result.exit_code == 0, result.output
    assert backend.job == Job(sys.executable, 15)
    assert "192.168.1.0/24" in result.output and "15 minutes" in result.output
    assert "schedule status" in result.output
    assert call("install", "--every", "60").exit_code == 0
    assert backend.job == Job(sys.executable, 60)


@pytest.mark.parametrize("minutes", ["4", "1441"])
def test_install_rejects_interval(backend: Backend, minutes: str) -> None:
    record_home()
    assert call("install", "--every", minutes).exit_code == 2
    assert backend.job is None


def test_install_says_whether_alerts_are_possible(backend: Backend) -> None:
    record_home()
    assert "Alerts: off" in call("install").output
    config.init_notify_config(config.default_config_path())
    assert "Alerts: on" in call("install").output


def test_broken_notify_settings_are_reported(backend: Backend) -> None:
    record_home()
    path = config.default_config_path()
    path.parent.mkdir(parents=True)
    path.write_text("[notify\n")
    result = call("install")
    assert result.exit_code == 0
    assert "Alerts: off" in result.output and "config" in result.output


def test_status_not_installed_exits_7(backend: Backend) -> None:
    result = call("status")
    assert result.exit_code == 7
    assert "schedule install" in result.output


def test_status_before_first_run(backend: Backend) -> None:
    backend.install(15)
    result = call("status")
    assert result.exit_code == 0
    assert "never" in result.output


def test_status_healthy_exits_0(backend: Backend) -> None:
    backend.install(30)
    save(State(last_run=NOW, last_result=Result.OK, last_success=NOW))
    result = call("status")
    assert result.exit_code == 0
    assert "every 30 minutes" in result.output
    assert runlog.EXPLANATIONS[Result.OK] in result.output


@pytest.mark.parametrize(("failures", "code"), [(2, 0), (3, 7)])
def test_status_failures(backend: Backend, failures: int, code: int) -> None:
    backend.install(15)
    save(State(last_run=NOW, last_result=Result.CANNOT_SEND, failures=failures))
    result = call("status")
    assert result.exit_code == code
    assert f"Failures in a row: {failures}" in result.output


def test_status_shows_last_success_when_away(backend: Backend) -> None:
    backend.install(15)
    before = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
    save(State(last_run=NOW, last_result=Result.AWAY, last_success=before))
    result = call("status")
    assert result.exit_code == 0
    assert "Last successful scan: 2026-11-02" in result.output


def test_status_warns_when_program_moved(backend: Backend, tmp_path: Path) -> None:
    other = tmp_path / "python"
    other.touch()
    backend.job = Job(str(other), 15)
    moved = call("status")
    assert moved.exit_code == 0 and str(other) in moved.output
    other.unlink()
    gone = call("status")
    assert gone.exit_code == 7 and "no longer exists" in gone.output


def test_status_shows_waiting_notifications(backend: Backend) -> None:
    backend.install(15)
    config.init_notify_config(config.default_config_path())
    conn = store.open_db(store.default_db_path())
    with conn:
        conn.execute(
            "INSERT INTO devices (mac, last_ip, first_seen, last_seen) VALUES ('m','i','f','l')"
        )
        conn.execute("INSERT INTO events (type, mac, ip, created_at) VALUES ('new', 'm', 'i', 'f')")
    conn.close()
    assert "1 notification(s) waiting" in call("status").output


def test_status_with_broken_inventory_is_complete(backend: Backend) -> None:
    backend.install(15)
    config.init_notify_config(config.default_config_path())
    store.default_db_path().parent.mkdir(parents=True)
    store.default_db_path().write_bytes(b"not a database" * 100)
    result = call("status")
    assert result.exit_code == 7
    assert "Log: " in result.output


def test_remove_keeps_inventory_and_config(backend: Backend) -> None:
    record_home()
    config.init_notify_config(config.default_config_path())
    backend.install(15)
    save(State(last_run=NOW))
    folder = store.default_db_path().parent
    result = call("remove")
    assert result.exit_code == 0 and backend.job is None
    assert not (folder / runlog.STATE_FILE).exists()
    assert store.default_db_path().exists() and config.default_config_path().exists()


def test_remove_when_absent_exits_0(backend: Backend) -> None:
    result = call("remove")
    assert result.exit_code == 0
    assert "not set up" in result.output


@pytest.mark.parametrize("command", ["install", "status", "remove"])
def test_backend_error_exits_7_without_traceback(backend: Backend, command: str) -> None:
    record_home()
    backend.error = "the scheduler said no"
    result = call(command)
    assert result.exit_code == 7
    assert "Error: the scheduler said no" in result.output
    assert isinstance(result.exception, SystemExit)


@pytest.mark.skipif(sys.platform == "win32", reason="Linux message")
def test_check_names_the_inventory_that_lacks_a_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: False)
    path = store.default_db_path()
    conn = store.open_db(path)
    with conn:
        conn.execute(
            "INSERT INTO devices (mac, last_ip, first_seen, last_seen) VALUES "
            "('m', '192.168.1.5', '2026-12-01T00:00:00+00:00', '2026-12-01T00:00:00+00:00')"
        )
    conn.close()
    result = call("check")
    assert result.exit_code == 7
    assert f"sudo kapici scan --db {path}" in result.output.replace("\n", "")


def test_check_is_hidden() -> None:
    lines = call("--help").output
    assert "install" in lines and "check" not in lines


def test_backend_needs_systemd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: False)
    monkeypatch.setattr(schedule.shutil, "which", lambda *a, **k: None)
    with pytest.raises(ScheduleError, match="systemd"):
        schedule.backend()


# --- Linux: root sets up a job for another account ---

if sys.platform != "win32":
    from kapici import handover, schedule_linux

    linux_only = pytest.mark.skipif(False, reason="")
else:
    linux_only = pytest.mark.skip(reason="Linux flow")


@pytest.fixture
def linux(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SimpleNamespace:
    user = SimpleNamespace(pw_name="baris", pw_uid=1000, pw_gid=1000, pw_dir=str(tmp_path / "u"))
    seen = SimpleNamespace(user=user, as_user=[], copied=[], installed=[], code=0, order=[])
    monkeypatch.setattr(system, "is_windows", lambda: False)
    monkeypatch.setattr(schedule, "backend", lambda: schedule_linux)
    monkeypatch.setattr(schedule_linux, "target_user", lambda: user)
    monkeypatch.setattr(schedule_linux.os, "geteuid", lambda: 0)

    def run_as(who: Any, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        seen.order.append("check")
        seen.as_user.append((who.pw_name, args))
        out = b"Home network: 192.168.1.0/24\nAlerts: on\n" if seen.code == 0 else b""
        return subprocess.CompletedProcess(args, seen.code, out, b"Error: from the child\n")

    monkeypatch.setattr(schedule_linux, "run_as", run_as)
    monkeypatch.setattr(schedule_linux, "install", seen.installed.append)
    monkeypatch.setattr(handover, "needed", lambda root, home: True)

    def copy(root: Path, who: Any) -> None:
        seen.order.append("copy")
        seen.copied.append(who.pw_name)

    monkeypatch.setattr(handover, "copy_to_user", copy)
    return seen


@linux_only
def test_linux_install_offers_copy_then_checks_as_user(linux: SimpleNamespace) -> None:
    result = runner.invoke(app, ["schedule", "install"], input="y\n")
    assert result.exit_code == 0, result.output
    assert linux.order == ["copy", "check"]
    assert linux.as_user == [("baris", ["schedule", "check"])]
    assert linux.installed == [15]
    assert "Home network: 192.168.1.0/24" in result.output


@linux_only
def test_linux_install_copy_declined(linux: SimpleNamespace) -> None:
    linux.code = 7
    result = runner.invoke(app, ["schedule", "install"], input="n\n")
    assert result.exit_code == 7
    assert linux.copied == [] and linux.installed == []
    assert "from the child" in result.output


@linux_only
def test_linux_install_python_unusable_for_user(linux: SimpleNamespace) -> None:
    linux.code = 126
    result = runner.invoke(app, ["schedule", "install"], input="y\n")
    assert result.exit_code == 7
    assert "cannot run Kapici" in result.output and linux.installed == []


@linux_only
def test_linux_status_refuses_root(linux: SimpleNamespace) -> None:
    result = call("status")
    assert result.exit_code == 7 and "without sudo" in result.output


@linux_only
def test_linux_remove_deletes_state_as_the_user(
    linux: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = Path(linux.user.pw_dir) / ".local/share/kapici"
    runlog.save_state(folder, State(last_run=NOW))
    became: list[str] = []
    monkeypatch.setattr(handover, "_become", lambda who: became.append(who.pw_name))
    monkeypatch.setattr(handover.os, "fork", lambda: 0)

    class Exited(Exception):
        pass

    def leave(code: int) -> None:
        raise Exited(code)

    monkeypatch.setattr(handover.os, "_exit", leave)
    with pytest.raises(Exited) as caught:
        handover.as_user(linux.user, lambda: runlog.remove_files(folder))
    assert caught.value.args == (0,) and became == ["baris"]
    assert not (folder / runlog.STATE_FILE).exists()

    used: list[str] = []
    monkeypatch.setattr(schedule_linux, "installed_user", lambda: linux.user)
    monkeypatch.setattr(schedule_linux, "remove", lambda: True)
    monkeypatch.setattr(handover, "as_user", lambda who, action: used.append(who.pw_name) or True)
    assert call("remove").exit_code == 0
    assert used == ["baris"]


@linux_only
def test_as_user_reports_failure() -> None:
    def fail() -> None:
        raise OSError

    if os.getuid() == 0:
        pytest.skip("needs a normal user")
    import pwd

    me = pwd.getpwuid(os.getuid())
    assert handover.as_user(me, fail) is False
    assert handover.as_user(me, lambda: None) is True


@linux_only
def test_run_as_uses_a_clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from kapici.schedule_linux import run_as

    calls: list[list[str]] = []

    def fake(args: list[str]) -> subprocess.CompletedProcess[bytes]:
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(schedule_linux, "_run", fake)
    user = SimpleNamespace(pw_name="baris", pw_dir="/home/baris")
    run_as(user, ["version"])
    line = calls[0]
    assert line[:6] == ["runuser", "-u", "baris", "--", "/usr/bin/env", "-i"]
    assert "HOME=/home/baris" in line
    assert line[-4:] == ["-P", "-m", "kapici", "version"]


@linux_only
def test_installed_user_comes_from_the_unit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import pwd

    monkeypatch.setattr(schedule_linux, "UNIT_DIR", tmp_path)
    assert schedule_linux.installed_user() is None
    (tmp_path / schedule_linux.SERVICE).write_text("[Service]\nUser=daemon\n")
    assert schedule_linux.installed_user() == pwd.getpwnam("daemon")
    (tmp_path / schedule_linux.SERVICE).write_text("[Service]\nUser=no-such-user\n")
    assert schedule_linux.installed_user() is None


def test_status_in_turkish(backend: Backend, turkish: None) -> None:
    backend.job = Job(sys.executable, 15)
    folder = store.default_db_path().parent
    runlog.save_state(folder, State(last_run=NOW, last_result=Result.NO_ROUTER, failures=3))
    result = runner.invoke(app, ["schedule", "status"])
    assert result.exit_code == 7
    assert "15 dakikada bir" in result.output
    assert "Modem bulunamadı veya yanıt vermedi." in result.output
    assert "Son başarılı tarama: yok" in result.output
    assert "Art arda başarısızlık: 3" in result.output


def _status(
    backend: Backend, enabled: bool | None, last_run: datetime | None, failures: int = 0
) -> Any:
    backend.job = Job(sys.executable, 15, enabled)
    save(State(last_run=last_run, last_result=Result.OK, last_success=last_run, failures=failures))
    return call("status")


def test_status_turned_off(backend: Backend) -> None:
    result = _status(backend, False, NOW)
    assert result.exit_code == 7
    assert "turned off" in result.output
    assert "nothing is scanned" not in result.output  # a disabled timer can still be active
    assert "`kapici schedule install`" in result.output
    assert "longer ago" not in result.output


def test_status_without_a_clear_answer_says_nothing(backend: Backend) -> None:
    result = _status(backend, None, datetime.now(UTC))
    assert result.exit_code == 0
    assert "turned off" not in result.output


def test_status_with_an_old_run(backend: Backend) -> None:
    result = _status(backend, True, datetime.now(UTC) - timedelta(days=7))
    assert result.exit_code == 0  # the computer may have been off
    assert "longer ago than expected" in result.output
    assert "`kapici schedule install`" in result.output


@pytest.mark.parametrize("ago", [timedelta(minutes=40), timedelta(hours=-3), None])
def test_status_without_an_old_run(backend: Backend, ago: timedelta | None) -> None:
    result = _status(backend, True, None if ago is None else datetime.now(UTC) - ago)
    assert result.exit_code == 0
    assert "longer ago" not in result.output


def test_status_survives_an_impossible_time(backend: Backend) -> None:
    backend.install(15)
    save(State(failures=1))
    path = store.default_db_path().parent / runlog.STATE_FILE
    path.write_text('{"last_run": "9999-12-31T23:59:59-12:00", "failures": 1, "alerted": false}')
    result = call("status")
    assert result.exit_code == 0
    assert "Last run: never" in result.output


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX modes and no root"
)
def test_status_with_an_unreadable_folder_is_complete(
    backend: Backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_home()
    config.init_notify_config()
    backend.install(15)
    folder = store.default_db_path().parent
    folder.chmod(0o000)
    try:
        result = call("status")
    finally:
        folder.chmod(0o700)
    assert result.exit_code == 7
    assert "cannot open the inventory" in result.output
    assert "Log: " in result.output
