"""Setting up scheduled scans with the operating system's own scheduler."""

from __future__ import annotations

from dataclasses import dataclass


class ScheduleError(Exception):
    """The schedule could not be installed, read or removed."""


@dataclass(frozen=True)
class Job:
    """An installed schedule: which Python runs Kapici, and how often."""

    program: str
    minutes: int
