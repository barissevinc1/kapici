"""One scan started by the operating system's scheduler, with nobody watching.

It records how the scan ended and, when scans keep failing, sends one alert: otherwise
"no notification" would look the same as "no new device".
"""

from __future__ import annotations

import contextlib
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

import typer

from kapici import config, notify, runlog, store
from kapici.runlog import Result
from kapici.texts import t

_EXIT_RESULTS = {
    2: Result.NO_ROUTER,
    3: Result.CANNOT_SEND,
    4: Result.INVENTORY,
    5: Result.AWAY,
}


class NoHomeRecorded(Exception):
    """A scheduled scan needs a recorded home network; it never records one itself."""


def run(perform: Callable[[], int]) -> int:
    """Run `perform` (which returns the device count), record the outcome, return the exit code."""
    devices: int | None = None
    error: str | None = None
    try:
        devices = perform()
        result, code = Result.OK, 0
    except typer.Exit as exc:
        code = exc.exit_code
        result = _EXIT_RESULTS.get(code, Result.UNEXPECTED)
    except NoHomeRecorded:
        result, code = Result.NO_HOME, 2
    except sqlite3.Error:
        result, code = Result.INVENTORY, 4
    except Exception as exc:
        # Only the type: the text of an error can hold addresses.
        result, code, error = Result.UNEXPECTED, 1, type(exc).__name__

    folder = store.default_db_path().parent
    now = datetime.now(UTC)
    with contextlib.suppress(OSError):
        runlog.append_log(folder, now, result, devices=devices, error=error)
    state = runlog.after(runlog.load_state(folder), result, now)
    try:
        runlog.save_state(folder, state)
        if result is not Result.AWAY and runlog.needs_alert(state):
            # Remember it before sending: a failed save must not make the alert repeat.
            runlog.save_state(folder, replace(state, alerted=True))
            if not _send_alert(result):
                runlog.save_state(folder, state)
    except OSError:
        # Without a saved state an alert could not be remembered and would repeat every run.
        return code or 4
    return code


def alert_message(result: Result) -> notify.Message:
    return notify.Message(
        title=t("Kapici has stopped scanning"),
        body=t(runlog.EXPLANATIONS[result]) + "\n" + t("Run `kapici schedule status`."),
        tags="warning",
    )


def _send_alert(result: Result) -> bool:
    try:
        settings = config.load_notify_config()
        if settings is None:
            return False
        notify.send(settings, alert_message(result))
    except (config.ConfigError, notify.NotifyError):
        return False
    return True
