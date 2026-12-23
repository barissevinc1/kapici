# Scheduled Scans Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let Kapıcı scan by itself through the operating system's scheduler, without ever widening the home lock or failing silently.

**Architecture:** `scan --scheduled` wraps the existing scan: it demands a recorded home, records the outcome in a small state file and log, and sends one alert after three failures. `kapici schedule install|status|remove` drives one of two back ends with the same interface: a Task Scheduler XML task on Windows, a systemd service and timer on Linux.

**Tech Stack:** Python 3.12+, Typer, `subprocess`, `xml.etree.ElementTree`, `schtasks.exe`, systemd; pytest, ruff, mypy (strict).

**Spec:** `docs/superpowers/specs/2026-12-23-scheduled-scans-design.md`

## Global Constraints

- Branch `feat/schedule` from `main`. No new runtime dependencies. No database schema change.
- Manual `scan`, `home`, `devices` and `notify` behave exactly as before; their tests pass unedited.
- A scheduled scan never records a home and only scans the recorded one.
- No MAC address, IP address, topic or token in the state file, the log or the alert.
- Interval: default 15 minutes, 5 to 1440. Alert at 3 failures in a row. Run limit 10 minutes.
- Exit code 7 = schedule problem (install, remove, or unhealthy status).
- External programs are called with an argument list and a full path, never through a shell. Their human-readable output is never parsed: it is translated on a Turkish Windows.
- Tests never touch the real scheduler, except the marked CI test in Task 8.
- Files 0600, folders 0700 on Linux. Docs in English and Turkish. Checks: `ruff check .`, `ruff format --check .`, `mypy`, `pytest`.
- Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review Focus

1. **User or folder names with spaces, `&` or Turkish letters** (`C:\Users\Barış Ş & Co\kapici`): the task and the units still point at the right program. Tests in Tasks 4 and 5.
2. **Turkish Windows:** status must not depend on English `schtasks` text. Test in Task 4 (`test_query_ignores_localised_output`).
3. **Data folder cannot be written** (disk full, permissions): the run still tries to alert and exits non-zero without a traceback. Test in Task 3 (`test_unwritable_state_does_not_crash`).
4. **`schedule install` run twice, or with a new interval:** the job is replaced, not duplicated. Test in Task 7 (`test_install_twice_updates`).
5. **Clock set back, or a state file from the future:** status shows the time as it is and never crashes. Test in Task 1 (`test_future_timestamps_load`).

---

### Task 1: State file and log

**Files:** Create `src/kapici/runlog.py`, `tests/test_runlog.py`

**Interfaces — Produces:**
- `class Result(StrEnum)`: `OK, AWAY, NO_ROUTER, CANNOT_SEND, INVENTORY, NO_HOME, UNEXPECTED`
- `EXPLANATIONS: dict[Result, str]`: one fixed English sentence each, used by the log, status and alert
- `@dataclass(frozen=True) class State: last_run: datetime | None = None; last_result: Result | None = None; last_success: datetime | None = None; failures: int = 0; alerted: bool = False`
- `after(state: State, result: Result, now: datetime) -> State`: pure. OK resets `failures` and `alerted` and sets `last_success`; AWAY changes only `last_run` and `last_result`; anything else adds 1.
- `needs_alert(state: State) -> bool`: `failures >= 3 and not alerted`
- `load_state(folder: Path) -> State`, `save_state(folder: Path, state: State) -> None` (`schedule-state.json`, temporary file + `os.replace`)
- `append_log(folder: Path, now: datetime, result: Result, *, devices: int | None = None, error: str | None = None) -> None` (`schedule.log`; over 256 KB it becomes `schedule.log.1`, replacing the older one)
- `remove_files(folder: Path) -> None`: deletes exactly those files, if present

- [ ] **Step 1: Failing tests:** `test_ok_resets`, `test_away_keeps_failures`, `test_each_failure_counts` (parametrised), `test_alert_needed_at_three_until_alerted`, `test_state_roundtrip`, `test_missing_or_damaged_state_is_empty` (absent, `{`, `[]`, wrong types, unknown result), `test_future_timestamps_load`, `test_state_is_owner_only` (skipped on Windows), `test_log_line_format` (`2026-12-23 14:15 ok 12 devices`), `test_log_rotates_and_keeps_one_old_file`, `test_remove_files_leaves_inventory`
- [ ] **Step 2: Run** `pytest tests/test_runlog.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Record the outcome of scheduled scans`

### Task 2: `scan --scheduled`

**Files:** Modify `src/kapici/cli.py`; create `src/kapici/scheduled.py`, `tests/test_scheduled.py`

**Interfaces**
- Consumes: Task 1.
- Produces:
  - `cli._perform_scan(network, interface, timeout, allow_large, db, save, resolve, send_notifications, *, record_home: bool = True) -> int`: today's `scan` body, returning the number of devices. With `record_home=False` and no home it raises `NoHomeRecorded` **before** `probe_gateway`.
  - `scheduled.NoHomeRecorded(Exception)`
  - `scheduled.run(perform: Callable[[], int]) -> int`: calls `perform`, maps the outcome to a `Result`, updates state and log, returns the exit code. `typer.Exit` codes 2, 3, 4, 5 map to `NO_ROUTER`, `CANNOT_SEND`, `INVENTORY`, `AWAY`; `NoHomeRecorded` → `NO_HOME`, exit 2; `sqlite3.Error` → `INVENTORY`, exit 4; any other `Exception` → `UNEXPECTED`, exit 1, logging only the type name.
- `--scheduled` is `hidden=True`. It passes the recorded home network with `allow_large=True`. Combined with `--network`, `--interface`, `--no-save` or `--db` it exits 2 before doing anything, and this usage error does not touch the state.

- [ ] **Step 1: Failing tests:** `test_scheduled_never_records_home` (no home: exit 2, neither `probe_gateway` nor `arp_scan` called, still no home), `test_scheduled_scans_recorded_network` (home `192.168.1.0/24`, detection patched to another network, `arp_scan` receives the home), `test_scheduled_large_home`, `test_results_and_exit_codes` (parametrised over the spec's table), `test_unexpected_error_logs_type_only` (message contains a MAC; the log does not), `test_scheduled_conflicts` (parametrised), `test_scheduled_without_console` (`sys.stdout`/`sys.stderr` None), `test_scheduled_hidden_from_help`, `test_manual_scan_leaves_state_alone`
- [ ] **Step 2: Run** `pytest tests/test_scheduled.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Move the body without changing it, then add the parameter.
- [ ] **Step 4: Run** all checks. Expected: PASS, with `tests/test_cli.py` unedited.
- [ ] **Step 5: Commit:** `Add scheduled scan mode that never adopts a new network`

### Task 3: "Scanning has stopped" alert

**Files:** Modify `src/kapici/scheduled.py`; test `tests/test_scheduled.py`

**Interfaces — Consumes:** `runlog.needs_alert`, `config.load_notify_config`, `notify.send`, `notify.Message`. **Produces:** `scheduled.alert_message(result: Result) -> notify.Message`, title `Kapici has stopped scanning`, body `{EXPLANATIONS[result]}\nRun \`kapici schedule status\`.`, tags `warning`.

- [ ] **Step 1: Failing tests:** `test_alert_on_third_failure_only` (5 failures: exactly 1 post), `test_alert_again_after_recovery`, `test_alert_retried_until_accepted` (post fails at 3, succeeds at 4, none at 5), `test_no_alert_when_away`, `test_away_between_failures_still_alerts`, `test_no_alert_without_config`, `test_alert_ignores_events_setting` (`events = ["back"]`), `test_alert_has_no_device_details` (also with `detail = "full"`), `test_unwritable_state_does_not_crash`, `test_broken_config_does_not_crash`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Save the state again with `alerted=True` only after `send` returns.
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Alert once when scheduled scans keep failing`

### Task 4: Windows back end

**Files:** Create `src/kapici/schedule_windows.py`, `tests/test_schedule_windows.py`

**Interfaces — Produces** (the same four names exist in Task 5):
- `class ScheduleError(Exception)` in a new `src/kapici/schedule.py`, with `@dataclass(frozen=True) class Job: program: str; minutes: int`
- `install(minutes: int) -> None`, `query() -> Job | None`, `remove() -> bool`
- `task_xml(program: Path, user: str, minutes: int) -> str`, `task_name(user: str) -> str`
- `_run(args: list[str]) -> subprocess.CompletedProcess[bytes]`, the only place that starts a process

Decisions:
- `schtasks.exe` is located through the Win32 system folder, not `PATH`. User is `USERDOMAIN\USERNAME`.
- `/Create /TN … /XML <temp file> /F` with a UTF-16 file that is deleted afterwards; then `/Run`. `/Delete /F` to remove. `/Query /TN … /XML` to query: exit code non-zero means not installed; interval and program are read from the XML.
- XML: `InteractiveToken`, `LeastPrivilege`, `MultipleInstancesPolicy` `IgnoreNew`, `DisallowStartIfOnBatteries` and `StopIfGoingOnBatteries` `false`, `StartWhenAvailable` `true`, `ExecutionTimeLimit` `PT10M`, one `TimeTrigger` with a past start and `Repetition/Interval` `PT{n}M` without a duration, arguments `-P -m kapici scan --scheduled`.
- Program: `Path(sys.prefix) / "Scripts" / "pythonw.exe"`; `ScheduleError` if it does not exist.

- [ ] **Step 1: Failing tests** (all run on Linux too, with `_run` faked): `test_xml_settings` (each value above, read back with ElementTree), `test_xml_escapes_special_paths` (Review Focus 1), `test_no_password_or_elevation`, `test_install_replaces_and_starts`, `test_install_failure_is_schedule_error`, `test_query_reads_program_and_interval`, `test_query_ignores_localised_output`, `test_query_not_installed`, `test_remove_when_absent_returns_false`, `test_temp_file_is_deleted` (also on failure), `test_missing_pythonw`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Add Windows Task Scheduler back end`

### Task 5: Linux back end

**Files:** Create `src/kapici/schedule_linux.py`, `tests/test_schedule_linux.py`

**Interfaces — Consumes:** `schedule.ScheduleError`, `schedule.Job`. **Produces:** `install(minutes: int) -> None`, `query() -> Job | None`, `remove() -> bool`, `service_unit(program: Path, user: str, data_folder: Path) -> str`, `timer_unit(minutes: int) -> str`, `target_user() -> pwd.struct_passwd`, `_run(args)`, `UNIT_DIR = Path("/etc/systemd/system")`.

Decisions:
- `target_user()` reads `SUDO_UID`. Not root, no `SUDO_UID`, or uid 0 → `ScheduleError` saying to use `sudo kapici schedule install` from a normal account.
- Service: `Type=oneshot`, `User=`, `ExecStart=` with systemd quoting (spaces, `%` and `$` escaped) and `-P -m kapici scan --scheduled`, `AmbientCapabilities=CAP_NET_RAW`, `CapabilityBoundingSet=CAP_NET_RAW`, `NoNewPrivileges=yes`, `ProtectSystem=strict`, `ReadWritePaths=<data folder>`, `PrivateTmp=yes`, `CacheDirectory=kapici` with `XDG_CACHE_HOME` pointing at it (Scapy writes a cache), `TimeoutStartSec=10min`.
- Timer: `OnBootSec=2min` and `OnUnitInactiveSec={n}min`. A oneshot service never becomes "active", so the interval counts from the end of the last run. `OnBootSec` in the past starts the first run on install.
- Install: check that the target user can read and execute the program (as that user), write both files 0644, `daemon-reload`, `enable --now kapici-scan.timer`. An update also restarts the timer. Remove: `disable --now`, delete both files, `daemon-reload`.
- `query()` reads the unit files, so it needs no root.

- [ ] **Step 1: Failing tests** (`UNIT_DIR` in `tmp_path`, `_run` faked; module skipped on Windows because of `pwd`): `test_service_has_only_net_raw`, `test_service_never_root`, `test_units_quote_special_paths` (Review Focus 1, plus `%` and `$`), `test_timer_counts_from_end_of_run`, `test_install_order`, `test_install_without_sudo`, `test_install_from_root_login`, `test_failed_install_removes_new_files`, `test_query_roundtrip`, `test_remove_when_absent_returns_false`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks, plus `systemd-analyze verify` on generated units if it is available. Expected: PASS.
- [ ] **Step 5: Commit:** `Add systemd back end that runs without root`

### Task 6: Move root's inventory to the user (Linux)

**Files:** Create `src/kapici/handover.py`, `tests/test_handover.py`

**Interfaces — Produces:** `needed(root_home: Path, user_home: Path) -> bool` (root has an inventory, the user has none); `copy_to_user(root_home: Path, user: pwd.struct_passwd) -> None`.

Decision: root reads a consistent copy (SQLite backup API) and `config.toml` into memory. A forked child calls `os.initgroups`, `os.setgid`, `os.setuid`, confirms it cannot become root again, and only then creates folders (0700) and files (0600, `O_EXCL | O_NOFOLLOW`). The originals are not changed. An existing user `config.toml` is kept.

- [ ] **Step 1: Failing tests:** `test_needed` (four combinations), `test_copy_keeps_originals_and_modes`, `test_existing_config_is_kept`, `test_symlink_is_not_followed`, `test_child_failure_is_schedule_error`, and `test_child_runs_as_target_user` (skipped unless root)
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks; run the root-only test once with `sudo` if the container allows it. Expected: PASS.
- [ ] **Step 5: Commit:** `Hand root's inventory over to the user safely`

### Task 7: `kapici schedule` commands

**Files:** Modify `src/kapici/cli.py`, `src/kapici/schedule.py`, `tests/conftest.py`; create `tests/test_schedule_cli.py`

**Interfaces — Consumes:** Tasks 1, 4, 5, 6. **Produces:** `schedule.backend() -> ModuleType` (Windows or Linux by `system.is_windows()`; on Linux without `systemctl`, `ScheduleError`), and the commands `install [--every]`, `status`, `remove`.

Order in `install`: on Linux check root and target user → offer the handover (declined: continue) → read the home of the account that will run the job; none → exit 7 with "Run `kapici scan` at home first" → show network and interval → `install` → say whether alerts are possible → point to `schedule status`.

- [ ] **Step 1: Failing tests** (autouse fixture replaces both back ends' `_run` with one that raises): `test_install_needs_home`, `test_install_default_and_custom_interval`, `test_install_rejects_interval` (4, 1441), `test_install_twice_updates`, `test_install_says_when_alerts_are_off`, `test_status_healthy_exits_0`, `test_status_not_installed_exits_7`, `test_status_three_failures_exits_7`, `test_status_warns_when_program_moved`, `test_status_shows_last_success_when_away`, `test_remove_keeps_inventory_and_config`, `test_remove_when_absent_exits_0`, `test_backend_error_exits_7_without_traceback`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Add kapici schedule commands`

### Task 8: Real-scheduler CI checks and docs

**Files:** Modify `.github/workflows/ci.yml`, `pyproject.toml` (marker `real_scheduler`, deselected by default), `README.md`, `README.tr.md`, `docs/windows.md`, `docs/tr/windows.md`, `docs/ethical-use.md`, `docs/tr/etik-kullanim.md`, `CHANGELOG.md`; create `docs/scheduled-scans.md`, `docs/tr/zamanlanmis-tarama.md`, `tests/test_real_scheduler.py`

- [ ] **Step 1: CI test.** Windows: register the task under a unique name with an interval of 1440, query it, assert program and interval, delete it in `finally`. Linux: `systemd-analyze verify` on the generated units. Run it as its own CI step: `pytest -m real_scheduler`.
- [ ] **Step 2: Guides (EN, TR):** install, status, remove; what the alert means and that it needs `kapici notify init`; every "Known limits" item from the spec; Npcap admin-only mode; on Linux, the handover and `sudo systemctl start kapici-scan.service`; that the Linux service has not been tried on real hardware; removing the job by hand.
- [ ] **Step 3: Other pages.** README status and usage; replace "Scheduled scans" in the Windows guides; a line in the ethical-use guides. Bring the changelog up to date, including the home lock, Windows support and ntfy, which it is missing.
- [ ] **Step 4: Run** all checks and check every relative link. Expected: PASS.
- [ ] **Step 5: Commit** `Document scheduled scans and check them on real schedulers`, push `feat/schedule`, open a draft PR with the rollback note ("run `kapici schedule remove` first, then revert"), and confirm all four CI jobs are green.

## After Task 8

One independent review of the whole branch, fixes with tests, then the owner's Windows test from the spec. Merge only after that test and the owner's go-ahead.
