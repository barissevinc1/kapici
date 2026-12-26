"""What happened in the scheduled scans: a small state file and a short log.

Both live next to the inventory but not in it, because an unreadable inventory is one of the
failures to record. Neither ever holds an address, a device name, the topic or the token.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path

from kapici import files
from kapici.texts import mark

STATE_FILE = "schedule-state.json"
LOG_FILE = "schedule.log"
MAX_LOG_BYTES = 256 * 1024
ALERT_AFTER = 3


class Result(StrEnum):
    OK = "ok"
    AWAY = "away"
    NO_ROUTER = "no_router"
    CANNOT_SEND = "cannot_send"
    INVENTORY = "inventory"
    NO_HOME = "no_home"
    UNEXPECTED = "unexpected"


# The log always holds the English text; the screen and the alert translate it.
EXPLANATIONS: Mapping[Result, str] = {
    Result.OK: mark("The scan completed."),
    Result.AWAY: mark("Not on the home network, so nothing was scanned."),
    Result.NO_ROUTER: mark("The router was not found or did not answer."),
    Result.CANNOT_SEND: mark(
        "Kapici is not able to send packets (Npcap missing, or no permission)."
    ),
    Result.INVENTORY: mark("The inventory could not be opened or written."),
    Result.NO_HOME: mark("No home network is recorded. Run a normal scan at home first."),
    Result.UNEXPECTED: mark("The scan stopped with an unexpected error."),
}


@dataclass(frozen=True)
class State:
    last_run: datetime | None = None
    last_result: Result | None = None
    last_success: datetime | None = None
    failures: int = 0
    alerted: bool = False


def after(state: State, result: Result, now: datetime) -> State:
    """The state once a run ended with `result`."""
    if result is Result.OK:
        return State(last_run=now, last_result=result, last_success=now)
    failures = state.failures if result is Result.AWAY else state.failures + 1
    return replace(state, last_run=now, last_result=result, failures=failures)


def needs_alert(state: State) -> bool:
    return state.failures >= ALERT_AFTER and not state.alerted


def is_old(state: State, minutes: int, now: datetime) -> bool:
    """Whether scans every `minutes` should have run again long ago."""
    return state.last_run is not None and now - state.last_run > timedelta(minutes=3 * minutes)


def _time(value: object) -> datetime | None:
    if value is None:
        return None
    moment = datetime.fromisoformat(str(value))
    if moment.tzinfo is None:
        raise ValueError("a time without a zone")
    moment.astimezone()  # OverflowError if it cannot be shown in local time
    return moment


def load_state(folder: Path) -> State:
    """The saved state; a missing or damaged file counts as no state."""
    try:
        data = json.loads((folder / STATE_FILE).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return State()
        failures, alerted = data.get("failures", 0), data.get("alerted", False)
        if type(failures) is not int or failures < 0 or type(alerted) is not bool:
            return State()
        result = data.get("last_result")
        return State(
            last_run=_time(data.get("last_run")),
            last_result=None if result is None else Result(result),
            last_success=_time(data.get("last_success")),
            failures=failures,
            alerted=alerted,
        )
    except (OSError, ValueError, OverflowError):
        return State()


def _owner_only(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def save_state(folder: Path, state: State) -> None:
    """Write the state in one step, so a crash never leaves half a file."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = {
        "last_run": state.last_run.isoformat() if state.last_run else None,
        "last_result": state.last_result,
        "last_success": state.last_success.isoformat() if state.last_success else None,
        "failures": state.failures,
        "alerted": state.alerted,
    }
    temporary = folder / (STATE_FILE + ".tmp")
    with open(temporary, "w", encoding="utf-8", opener=_owner_only) as fh:
        json.dump(data, fh)
    files.move(temporary, folder / STATE_FILE)


def append_log(
    folder: Path,
    now: datetime,
    result: Result,
    *,
    devices: int | None = None,
    error: str | None = None,
) -> None:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    log = folder / LOG_FILE
    if log.exists() and log.stat().st_size > MAX_LOG_BYTES:
        os.replace(log, folder / (LOG_FILE + ".1"))
    text = f"ok {devices} devices" if result is Result.OK else EXPLANATIONS[result]
    if error:
        text += f" ({error})"
    with open(log, "a", encoding="utf-8", opener=_owner_only) as fh:
        fh.write(f"{now.astimezone():%Y-%m-%d %H:%M} {text}\n")


def remove_files(folder: Path) -> None:
    for name in (STATE_FILE, STATE_FILE + ".tmp", LOG_FILE, LOG_FILE + ".1"):
        (folder / name).unlink(missing_ok=True)
