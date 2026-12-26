import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from kapici import schedule_windows as win
from kapici.schedule import Job, ScheduleError
from kapici.schedule_windows import _run as real_run  # conftest replaces the attribute

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
ODD = r"C:\Users\Barış Ş & Co\kapici\.venv\Scripts\pythonw.exe"
USER = r"PC\Barış Ş & Co"


def text(xml: str, path: str) -> str | None:
    found = ET.fromstring(xml).find(path, NS)  # noqa: S314
    assert found is not None, path
    return found.text


class Fake:
    """Stands in for schtasks.exe."""

    def __init__(self, codes: dict[str, int] | None = None, output: bytes = b"") -> None:
        self.calls: list[list[str]] = []
        self.codes = codes or {}
        self.output = output
        self.xml = ""
        self.file: Path | None = None

    def __call__(self, args: list[str]) -> subprocess.CompletedProcess[bytes]:
        self.calls.append(args)
        if "/XML" in args and args[0] == "/Create":
            self.file = Path(args[args.index("/XML") + 1])
            self.xml = self.file.read_text(encoding="utf-16")
        return subprocess.CompletedProcess(args, self.codes.get(args[0], 0), self.output, b"")


@pytest.fixture
def ready(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    program = tmp_path / "Scripts" / "pythonw.exe"
    program.parent.mkdir()
    program.touch()
    monkeypatch.setattr(win.sys, "prefix", str(tmp_path))
    monkeypatch.setenv("USERDOMAIN", "PC")
    monkeypatch.setenv("USERNAME", "baris")
    return program


def use(monkeypatch: pytest.MonkeyPatch, fake: Fake) -> Fake:
    monkeypatch.setattr(win, "_run", fake)
    return fake


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("t:Principals/t:Principal/t:LogonType", "InteractiveToken"),
        ("t:Principals/t:Principal/t:RunLevel", "LeastPrivilege"),
        ("t:Settings/t:MultipleInstancesPolicy", "IgnoreNew"),
        ("t:Settings/t:DisallowStartIfOnBatteries", "false"),
        ("t:Settings/t:StopIfGoingOnBatteries", "false"),
        ("t:Settings/t:StartWhenAvailable", "true"),
        ("t:Settings/t:ExecutionTimeLimit", "PT10M"),
        ("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval", "PT15M"),
        ("t:Actions/t:Exec/t:Arguments", "-P -m kapici scan --scheduled"),
        ("t:Actions/t:Exec/t:Command", ODD),
        ("t:Principals/t:Principal/t:UserId", USER),
    ],
)
def test_xml_settings(path: str, value: str) -> None:
    assert text(win.task_xml(ODD, USER, 15), path) == value


def test_repetition_has_no_end() -> None:
    assert "<Duration>" not in win.task_xml(ODD, USER, 15)


def test_task_name_is_per_user_and_valid() -> None:
    assert win.task_name(r"PC\baris") != win.task_name(r"PC\ayse")
    assert not set('/:*?"<>|\\') & set(win.task_name(r"PC\baris"))


def test_install_replaces_and_starts(ready: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = use(monkeypatch, Fake())
    win.install(30)
    assert [c[0] for c in fake.calls] == ["/Create", "/Run"]
    assert "/F" in fake.calls[0]
    assert not {"/RU", "/RP", "/RL"} & set(fake.calls[0])
    assert text(fake.xml, "t:Actions/t:Exec/t:Command") == str(ready)
    assert fake.file is not None and not fake.file.exists()


def test_install_failure_is_schedule_error(ready: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = use(monkeypatch, Fake({"/Create": 1}))
    with pytest.raises(ScheduleError):
        win.install(15)
    assert [c[0] for c in fake.calls] == ["/Create"]
    assert fake.file is not None and not fake.file.exists()


def test_missing_pythonw(ready: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ready.unlink()
    use(monkeypatch, Fake())
    with pytest.raises(ScheduleError, match="pythonw"):
        win.install(15)


@pytest.mark.parametrize("encoding", ["utf-8", "cp857", "cp1254", "utf-16"])
def test_query_ignores_localised_output(
    ready: Path, monkeypatch: pytest.MonkeyPatch, encoding: str
) -> None:
    # schtasks declares UTF-16 but writes in the console's code page.
    program = r"C:\Users\Barış & Co\pythonw.exe"
    output = ("\r\n" + win.task_xml(program, USER, 90)).encode(encoding)
    monkeypatch.setattr(win, "_console_encoding", lambda: encoding)
    use(monkeypatch, Fake(output=output))
    assert win.query() == Job(program=program, minutes=90, enabled=True)


@pytest.mark.parametrize(
    ("value", "minutes"), [("PT15M", 15), ("PT1H", 60), ("PT1H30M", 90), ("P1D", 1440)]
)
def test_query_reads_normalised_intervals(
    ready: Path, monkeypatch: pytest.MonkeyPatch, value: str, minutes: int
) -> None:
    # Windows may hand back PT60M as PT1H.
    xml = win.task_xml("p.exe", USER, 15).replace("PT15M", value)
    use(monkeypatch, Fake(output=xml.encode("ascii", "replace")))
    job = win.query()
    assert job is not None and job.minutes == minutes


def test_query_reads_program_the_code_page_cannot_show(
    ready: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = win.task_xml(ODD, USER, 15).encode("cp437", "replace")
    use(monkeypatch, Fake(output=output))
    monkeypatch.setattr(win, "_console_encoding", lambda: "cp437")
    assert win.query() == Job(program=ODD, minutes=15, enabled=True)


@pytest.mark.parametrize("code", [1, 0x80070005, -2147024891])
def test_query_errors_are_not_mistaken_for_absence(
    ready: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    fake = use(monkeypatch, Fake({"/Query": code}))
    with pytest.raises(ScheduleError):
        win.query()
    with pytest.raises(ScheduleError):
        win.remove()
    assert all(c[0] == "/Query" for c in fake.calls)


@pytest.mark.parametrize("code", [0x80070002, -2147024894])
def test_query_not_installed(ready: Path, monkeypatch: pytest.MonkeyPatch, code: int) -> None:
    use(monkeypatch, Fake({"/Query": code}, "HATA: Sistem belirtilen dosyayı bulamıyor.".encode()))
    assert win.query() is None


def test_query_with_unreadable_task(ready: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, Fake(output=b"<Task>"))
    with pytest.raises(ScheduleError):
        win.query()


def test_remove(ready: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = use(monkeypatch, Fake(output=win.task_xml("p.exe", "u", 15).encode()))
    assert win.remove() is True
    assert fake.calls[-1][0] == "/Delete" and "/F" in fake.calls[-1]


def test_remove_when_absent_returns_false(ready: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = use(monkeypatch, Fake({"/Query": 0x80070002}))
    assert win.remove() is False
    assert all(c[0] != "/Delete" for c in fake.calls)


def test_run_problems_are_schedule_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise FileNotFoundError("schtasks.exe")

    monkeypatch.setattr(win, "_schtasks", lambda: "schtasks.exe")
    monkeypatch.setattr(win.subprocess, "run", broken)
    with pytest.raises(ScheduleError):
        real_run(["/Query"])


def _enabled(ready: Path, monkeypatch: pytest.MonkeyPatch, xml: str) -> bool | None:
    use(monkeypatch, Fake(output=xml.encode("utf-16")))
    job = win.query()
    assert job is not None
    return job.enabled


def test_query_tells_whether_the_task_is_enabled(
    ready: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xml = win.task_xml(ODD, USER, 15)
    on = "<Enabled>true</Enabled>"
    first, second = xml.index(on), xml.rindex(on)
    assert first < xml.index("</Triggers>") < second
    trigger = xml[:first] + "<Enabled>false</Enabled>" + xml[first + len(on) :]
    task = xml[:second] + "<Enabled>false</Enabled>" + xml[second + len(on) :]
    assert _enabled(ready, monkeypatch, xml) is True
    assert _enabled(ready, monkeypatch, trigger) is False
    assert _enabled(ready, monkeypatch, task) is False
    assert _enabled(ready, monkeypatch, xml.replace(on, "")) is True  # the default of Windows
