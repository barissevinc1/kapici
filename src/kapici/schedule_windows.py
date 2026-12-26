"""Scheduled scans through the Windows Task Scheduler.

The task runs as the signed-in user with ordinary rights: no password is stored and nothing is
elevated. Only the task's own XML is read back, never schtasks' messages, which are translated.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from kapici.schedule import Job, ScheduleError
from kapici.texts import t

ARGUMENTS = "-P -m kapici scan --scheduled"
_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
# HRESULTs for "file not found" and "path not found".
_NOT_FOUND = {0x80070002, 0x80070003}
_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def task_xml(program: str, user: str, minutes: int) -> str:
    # The defaults would skip runs on battery. A trigger with a past start and endless
    # repetition needs no administrator rights, unlike a sign-in trigger.
    # The path is also kept in ASCII, because schtasks prints the task in a code page that
    # may not have every letter of it.
    note = escape(json.dumps(program))
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Kapici: scans your own home network for new devices.</Description>
    <Documentation>{note}</Documentation>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition>
        <Interval>PT{minutes}M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT10M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(program)}</Command>
      <Arguments>{ARGUMENTS}</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def _user() -> str:
    domain, name = os.environ.get("USERDOMAIN"), os.environ.get("USERNAME")
    if not name:
        raise ScheduleError(t("Windows did not report the current user name."))
    return f"{domain}\\{name}" if domain else name


def task_name(user: str) -> str:
    return "Kapici scan (" + re.sub(r'[\\/:*?"<>|]', "-", user) + ")"


def program() -> Path:
    """The windowless Python of the environment Kapici runs in."""
    path = Path(sys.prefix) / "Scripts" / "pythonw.exe"
    if not path.exists():
        path = Path(sys.prefix) / "pythonw.exe"  # Kapici installed without a virtual environment
    if not path.exists():
        raise ScheduleError(t("pythonw.exe was not found in {prefix}.", prefix=sys.prefix))
    return path


def _schtasks() -> str:
    # Ask Windows for its system folder: PATH and environment variables can be changed.
    windll: Any = getattr(ctypes, "windll")  # noqa: B009  (exists on Windows only)
    buffer = ctypes.create_unicode_buffer(260)
    windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    return str(Path(buffer.value) / "schtasks.exe")


def _console_encoding() -> str:
    windll: Any = getattr(ctypes, "windll", None)
    return f"cp{windll.kernel32.GetOEMCP()}" if windll else "utf-8"


def _run(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(  # noqa: S603  (fixed program, no shell)
            [_schtasks(), *args],
            capture_output=True,
            timeout=30,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ScheduleError(
            t("Task Scheduler could not be called ({error}).", error=type(exc).__name__)
        ) from exc


def _message(result: subprocess.CompletedProcess[bytes]) -> str:
    return result.stderr.decode(_console_encoding(), "replace").strip()


def install(minutes: int) -> None:
    """Create or replace the task, then start it once."""
    user = _user()
    xml = task_xml(str(program()), user, minutes)
    handle, name = tempfile.mkstemp(prefix="kapici-", suffix=".xml")
    path = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-16") as fh:
            fh.write(xml)
        created = _run(["/Create", "/TN", task_name(user), "/XML", str(path), "/F"])
    finally:
        path.unlink(missing_ok=True)
    if created.returncode != 0:
        raise ScheduleError(
            t("Windows refused to create the task. {reason}", reason=_message(created))
        )
    started = _run(["/Run", "/TN", task_name(user)])
    if started.returncode != 0:
        raise ScheduleError(
            t("The task was created but did not start. {reason}", reason=_message(started))
        )


def _decode(output: bytes) -> str:
    if output.startswith((b"\xff\xfe", b"\xfe\xff")):
        return output.decode("utf-16", "replace")
    return output.decode(_console_encoding(), "replace")


def _minutes(duration: str) -> int:
    match = _DURATION.fullmatch(duration)
    if match is None:
        raise ValueError(duration)
    days, hours, minutes, _seconds = (int(part or 0) for part in match.groups())
    return days * 1440 + hours * 60 + minutes


def _task() -> bytes | None:
    """The installed task as XML; None only if Windows says that there is no such task."""
    result = _run(["/Query", "/TN", task_name(_user()), "/XML", "/HRESULT"])
    if result.returncode & 0xFFFFFFFF in _NOT_FOUND:
        return None
    if result.returncode != 0:
        raise ScheduleError(
            t("Windows could not look up the task. {reason}", reason=_message(result))
        )
    return result.stdout


def query() -> Job | None:
    output = _task()
    if output is None:
        return None
    text = _decode(output)
    try:
        # The XML names an encoding that the output does not have, so drop that line.
        root = ET.fromstring(re.sub(r"^\s*<\?xml.*?\?>", "", text, count=1))  # noqa: S314
        command = json.loads(root.findtext("t:RegistrationInfo/t:Documentation", "", _NS))
        interval = root.findtext("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval", None, _NS)
        if not isinstance(command, str) or interval is None:
            raise ValueError("incomplete task")
        switches = ("t:Settings/t:Enabled", "t:Triggers/t:TimeTrigger/t:Enabled")
        # An element that is missing means true.
        enabled = all(root.findtext(s, "true", _NS).strip().lower() != "false" for s in switches)
        return Job(program=command, minutes=_minutes(interval), enabled=enabled)
    except (ET.ParseError, ValueError) as exc:
        raise ScheduleError(
            t("The Kapici task exists but could not be read. Run `kapici schedule install` again.")
        ) from exc


def remove() -> bool:
    name = task_name(_user())
    if _task() is None:
        return False
    result = _run(["/Delete", "/TN", name, "/F"])
    if result.returncode != 0:
        raise ScheduleError(
            t("Windows refused to remove the task. {reason}", reason=_message(result))
        )
    return True
