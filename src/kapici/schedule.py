"""Setting up scheduled scans with the operating system's own scheduler."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from types import ModuleType

from kapici import system
from kapici.texts import t

# Where to find system programs: never through a PATH that someone else may have set.
SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"


class ScheduleError(Exception):
    """The schedule could not be installed, read or removed."""


@dataclass(frozen=True)
class Job:
    """An installed schedule: which Python runs Kapici, how often, and whether it is turned on."""

    program: str
    minutes: int
    enabled: bool | None = None  # None: the system gave no clear answer


def backend() -> ModuleType:
    """The module for this system, with `program`, `install`, `query` and `remove`."""
    if system.is_windows():
        from kapici import schedule_windows

        return schedule_windows
    if shutil.which("systemctl", path=SYSTEM_PATH) is None:
        raise ScheduleError(t("Scheduled scans need systemd (or Windows)."))
    from kapici import schedule_linux

    return schedule_linux
