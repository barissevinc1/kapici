import json
import os
import stat
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from kapici import files, runlog
from kapici.runlog import Result, State

T0 = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
FAILURES = [
    Result.NO_ROUTER,
    Result.CANNOT_SEND,
    Result.INVENTORY,
    Result.NO_HOME,
    Result.UNEXPECTED,
]


def test_ok_resets() -> None:
    state = runlog.after(State(failures=4, alerted=True), Result.OK, T0)
    assert state == State(T0, Result.OK, T0, 0, False)


def test_away_keeps_failures() -> None:
    before = State(T0, Result.NO_ROUTER, T0, 2, False)
    later = T0 + timedelta(minutes=15)
    assert runlog.after(before, Result.AWAY, later) == State(later, Result.AWAY, T0, 2, False)


@pytest.mark.parametrize("result", FAILURES)
def test_each_failure_counts(result: Result) -> None:
    state = runlog.after(State(last_success=T0, failures=1), result, T0)
    assert (state.failures, state.last_result, state.last_success) == (2, result, T0)


def test_state_file_held_for_a_moment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real, tries = os.replace, []

    def held(source: Path, target: Path) -> None:
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("held by a virus scanner")
        real(source, target)

    monkeypatch.setattr(files.os, "replace", held)
    monkeypatch.setattr(files.time, "sleep", lambda seconds: None)
    runlog.save_state(tmp_path, State(failures=2))
    assert runlog.load_state(tmp_path).failures == 2


def test_alert_needed_at_three_until_alerted() -> None:
    assert not runlog.needs_alert(State(failures=2))
    assert runlog.needs_alert(State(failures=3))
    assert runlog.needs_alert(State(failures=4))
    assert not runlog.needs_alert(State(failures=4, alerted=True))


def test_every_result_is_explained() -> None:
    assert set(runlog.EXPLANATIONS) == set(Result)


def test_state_roundtrip(tmp_path: Path) -> None:
    state = State(T0, Result.CANNOT_SEND, T0 - timedelta(hours=1), 3, True)
    runlog.save_state(tmp_path / "new", state)
    assert runlog.load_state(tmp_path / "new") == state


@pytest.mark.parametrize(
    "text",
    [
        None,
        "{",
        "[]",
        '{"failures": "many"}',
        '{"failures": -1}',
        '{"failures": true}',
        '{"last_result": "exploded"}',
        '{"last_run": "yesterday"}',
        '{"last_run": "2026-12-23T12:00:00"}',
        '{"alerted": 1}',
        "\xff",
    ],
)
def test_missing_or_damaged_state_is_empty(tmp_path: Path, text: str | None) -> None:
    if text is not None:
        (tmp_path / runlog.STATE_FILE).write_text(text, encoding="latin-1")
    assert runlog.load_state(tmp_path) == State()


def test_future_timestamps_load(tmp_path: Path) -> None:
    future = datetime(2099, 1, 1, tzinfo=UTC)
    runlog.save_state(tmp_path, State(last_run=future, last_success=future))
    assert runlog.load_state(tmp_path).last_run == future


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_files_are_owner_only(tmp_path: Path) -> None:
    folder = tmp_path / "new"
    runlog.save_state(folder, State())
    runlog.append_log(folder, T0, Result.OK, devices=1)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    for name in (runlog.STATE_FILE, runlog.LOG_FILE):
        assert stat.S_IMODE((folder / name).stat().st_mode) == 0o600


def test_log_line_format(tmp_path: Path) -> None:
    runlog.append_log(tmp_path, T0, Result.OK, devices=12)
    runlog.append_log(tmp_path, T0, Result.UNEXPECTED, error="KeyError")
    ok, bad = (tmp_path / runlog.LOG_FILE).read_text().splitlines()
    assert ok == f"{T0.astimezone():%Y-%m-%d %H:%M} ok 12 devices"
    assert bad.endswith(f"{runlog.EXPLANATIONS[Result.UNEXPECTED]} (KeyError)")


def test_log_rotates_and_keeps_one_old_file(tmp_path: Path) -> None:
    log = tmp_path / runlog.LOG_FILE
    old = tmp_path / (runlog.LOG_FILE + ".1")
    old.write_text("oldest\n")
    log.write_text("x" * (runlog.MAX_LOG_BYTES + 1))
    runlog.append_log(tmp_path, T0, Result.OK, devices=1)
    assert len(log.read_text().splitlines()) == 1
    assert old.read_text().startswith("xxx")
    assert len(list(tmp_path.iterdir())) == 2


def test_remove_files_leaves_inventory(tmp_path: Path) -> None:
    (tmp_path / "kapici.db").write_text("keep")
    runlog.save_state(tmp_path, State())
    runlog.append_log(tmp_path, T0, Result.OK, devices=1)
    (tmp_path / (runlog.LOG_FILE + ".1")).write_text("old")
    runlog.remove_files(tmp_path)
    runlog.remove_files(tmp_path)  # nothing left: still fine
    assert [p.name for p in tmp_path.iterdir()] == ["kapici.db"]


def test_state_is_plain_json(tmp_path: Path) -> None:
    runlog.save_state(tmp_path, State(failures=1))
    assert json.loads((tmp_path / runlog.STATE_FILE).read_text())["failures"] == 1


def test_is_old() -> None:
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)

    def old(minutes_ago: int) -> bool:
        return runlog.is_old(State(last_run=now - timedelta(minutes=minutes_ago)), 15, now)

    assert [old(m) for m in (-600, 0, 45, 46)] == [False, False, False, True]
    assert not runlog.is_old(State(), 15, now)
