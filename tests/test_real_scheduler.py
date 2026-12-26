"""Checks against the machine's own scheduler: `pytest -m real_scheduler`, normally only in CI."""

import getpass
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from kapici import schedule_linux, schedule_windows
from kapici.schedule import Job

pytestmark = pytest.mark.real_scheduler


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Task Scheduler")
def test_windows_task_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    name = f"Kapici CI {uuid.uuid4()}"
    monkeypatch.setattr(schedule_windows, "task_name", lambda user: name)
    assert schedule_windows.query() is None
    try:
        schedule_windows.install(1440)
        assert schedule_windows.query() == Job(str(schedule_windows.program()), 1440, True)
        done = schedule_windows._run(["/Change", "/TN", name, "/DISABLE"])
        assert done.returncode == 0, done.stderr
        assert schedule_windows.query() == Job(str(schedule_windows.program()), 1440, False)
        schedule_windows.install(15)  # replaces the task and turns it on
        assert schedule_windows.query() == Job(str(schedule_windows.program()), 15, True)
    finally:
        removed = schedule_windows.remove()
    assert removed is True
    assert schedule_windows.query() is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Task Scheduler")
def test_windows_task_with_turkish_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    name = f"Kapici CI {uuid.uuid4()}"
    program = tmp_path / "Barış Ş & Co" / "pythonw.exe"
    program.parent.mkdir()
    program.touch()
    monkeypatch.setattr(schedule_windows, "task_name", lambda user: name)
    monkeypatch.setattr(schedule_windows, "program", lambda: program)
    try:
        schedule_windows.install(1440)
        assert schedule_windows.query() == Job(str(program), 1440, True)
    finally:
        schedule_windows.remove()


@pytest.mark.skipif(sys.platform == "win32", reason="systemd")
def test_units_pass_systemd_verify(tmp_path: Path) -> None:
    folder = tmp_path / "a folder with 100% ş"
    folder.mkdir()
    service = tmp_path / schedule_linux.SERVICE
    service.write_text(
        schedule_linux.service_unit(schedule_linux.program(), getpass.getuser(), folder),
        encoding="utf-8",
    )
    timer = tmp_path / schedule_linux.TIMER
    timer.write_text(schedule_linux.timer_unit(15), encoding="utf-8")
    done = subprocess.run(  # noqa: S603
        ["systemd-analyze", "verify", str(service), str(timer)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "kapici-scan" not in done.stderr, done.stderr
