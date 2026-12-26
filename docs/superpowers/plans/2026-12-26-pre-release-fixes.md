# Fixes Before v0.1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the nine findings of earlier reviews that users can run into, and document the others.

**Architecture:** Small changes in the modules that own each behaviour. The scheduler back ends report whether the schedule is turned on; `cli.py` words it. No new module.

**Tech Stack:** Python 3.12+, Typer, SQLite, Windows Task Scheduler, systemd, pytest.

**Spec:** `docs/superpowers/specs/2026-12-26-pre-release-fixes-design.md`

## Global Constraints

- No schema change and no new dependency. Installed schedules keep working without a new install.
- Every new text goes through `t(...)` and gets its Turkish in `turkish.py`; the tests enforce it.
- Exit codes: 2 wrong argument or existing file, 4 inventory cannot be opened, 7 schedule not healthy, 8 file cannot be written.
- Each fix starts with a test that fails. Tests change permissions only below their own `tmp_path`, restore them in `finally`, and never give `--db` a relative or real folder.
- Tests pass on Linux and Windows; permission tests are skipped on Windows and for root.
- "All checks" means `ruff format --check .`, `ruff check .`, `mypy` and `pytest`, run at the same time.
- Commits end with the `Co-Authored-By` line in use for this repository.

## Review Focus

1. **A healthy schedule reported as turned off**, for example by a system that words or orders its answer differently: only a clear "no" counts. Tests in Task 1.
2. **A laptop that slept for a week:** a note, not an error; exit 0. Test in Task 1.
3. **A device name or file name with `*`, `%` or `$` on Windows**, also in a path given to `export` and `backup`. Test in Task 3.
4. **A folder that refuses new files while the target exists:** a quick error, and the old file intact. Test in Task 3.
5. **An installed schedule or config from before this change:** read as before. Tests in Tasks 1 and 4.

---

### Task 1: An honest `schedule status`

**Files:** Modify `src/kapici/schedule.py`, `schedule_windows.py`, `schedule_linux.py`, `cli.py`, `turkish.py`, `runlog.py`; test `tests/test_schedule_windows.py`, `test_schedule_linux.py`, `test_schedule_cli.py`, `test_runlog.py`

**Interfaces — Produces:**
- `schedule.Job.enabled: bool | None = None`: None means that the system gave no clear answer.
- `runlog.is_old(state: State, minutes: int, now: datetime) -> bool`: `last_run` is more than `3 * minutes` ago. False without a last run or with one in the future.

Decisions:
- Windows: False if `Settings/Enabled` or `TimeTrigger/Enabled` in the task's XML is `false`; a missing element means true, which is the default of Task Scheduler.
- Linux: `systemctl is-enabled` and `is-active` for the timer, through `_run`, without root. False for `disabled`, `masked`, `inactive` or `failed`; True for `enabled` with `active`; None for anything else or if `_run` fails.
- Turned off: `Warning: scheduled scans are turned off, so nothing is scanned. Run `kapici schedule install` to turn them on.`, exit 7, and no note about an old run.
- Old run, below `Last run`: `Note: that is longer ago than expected. This is normal if the computer was off or asleep.` The exit code does not change.
- `load_state` also treats `OverflowError` as a damaged file; `_time` calls `astimezone()` once to find such times.

- [ ] **Step 1: Failing tests:** `test_disabled_task`, `test_disabled_trigger`, `test_task_without_enabled_elements` (Windows XML); `test_timer_state` (parametrised over the answers above, plus empty and an error); `test_status_turned_off` (exit 7, no note), `test_status_unknown_says_nothing`, `test_status_old_run` (exit 0), `test_status_recent_run_has_no_note`; `test_is_old` (fresh, old, future, never); `test_impossible_time_is_no_state` (`9999-12-31T23:59:59-12:00`).
- [ ] **Step 2: Run** the four test files. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Tell when scheduled scans are turned off or late`

### Task 2: Clear errors for folders

**Files:** Modify `src/kapici/cli.py`, `backup.py`, `turkish.py`; test `tests/test_cli.py`, `test_backup.py`, `test_restore.py`, `test_scheduled.py`

**Interfaces — Produces:**
- `cli._inventory_exists(path: Path) -> bool`: an `OSError` ends in "cannot open the inventory", exit 4. Replaces every bare `exists()` on the inventory in `cli.py`.
- `backup.make_folder(folder: Path) -> None`: creates it with 0700; if a file has the name, raises `NotADirectoryError` with `a file with the name of the folder is in the way: {path}`.

Decisions:
- `schedule status` keeps printing its other lines when the inventory cannot be opened, and exits with 7, as it does for a broken one.
- A scheduled scan ends in `typer.Exit(4)`, which `scheduled.py` already records as an inventory problem.

- [ ] **Step 1: Failing tests:** `test_unreadable_data_folder` (`devices`, `home`, `home forget --yes`, `schedule check`, `scan --no-save`: exit 4, no traceback), `test_scheduled_scan_with_unreadable_inventory` (result INVENTORY), `test_backups_is_a_file` (`backup` and `restore`: exit 8, the file and the inventory unchanged), `test_existing_backup_file_is_still_exit_2`.
- [ ] **Step 2: Run** them. Expected: FAIL, except the last, which guards today's behaviour.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `End folder problems with a clear message`

### Task 3: Windows: arguments, output and temporary files

**Files:** Modify `src/kapici/cli.py`, `files.py`; test `tests/test_cli.py`, `test_turkish_cli.py`, `test_files.py`

**Interfaces — Produces:** `cli._plain(error: UnicodeError) -> tuple[str, int]`, registered with `codecs.register_error("kapici", ...)`; `make_output_safe` uses `errors="kapici"`.

Decisions:
- `_plain` maps `…` to `...`, `‘ ’` to `'`, `“ ”` to `"`, `– —` to `-`; any other character becomes one `?`.
- `_Kapici.main` passes `windows_expand_args=False`.
- `files.replace` names its temporary file `.kapici-<16 hex digits>.tmp` and opens it with `O_CREAT | O_EXCL | O_WRONLY`, mode 0600. An `OSError` goes straight to the caller. `tempfile` is no longer used in `files.py`.

- [ ] **Step 1: Failing tests:** `test_missing_characters_become_plain_text` (cp857 and cp437; `ş` stays in cp857), `test_other_characters_become_question_marks`, `test_arguments_are_not_expanded` (the keyword reaches Typer; and, on Windows only, a subprocess in a folder with files: `name set 192.168.1.5 "TV *"` and `"%PATH%"` store the name as typed), `test_refused_temporary_file_fails_at_once` (`os.open` raises `PermissionError`: one attempt, old file intact), `test_temporary_file_is_new_and_owner_only`.
- [ ] **Step 2: Run** the three files. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Keep names and output intact on Windows`

### Task 4: The topic

**Files:** Modify `src/kapici/config.py`, `cli.py`, `turkish.py`; test `tests/test_config.py`, `test_cli.py`

**Interfaces — Produces:** `config.others_can_read(path: Path) -> bool`: False on Windows, and if the file cannot be examined. The existing check for a token uses it too.

Decisions:
- `NotifyConfig.topic` gets `field(repr=False)`.
- `notify test`, before sending: `Warning: other users can read {path}, and with it your topic. Run `chmod 600 {path}`.` on stderr. The exit code depends only on the sending.

- [ ] **Step 1: Failing tests:** `test_topic_is_not_in_the_repr`, `test_notify_test_warns_about_a_readable_config` (0644 warns and still sends; 0600 does not warn), `test_warning_never_shows_the_topic`.
- [ ] **Step 2: Run** both files. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Treat the topic as a secret`

### Task 5: Documentation

**Files:** Create `docs/known-limits.md`, `docs/tr/bilinen-sinirlar.md`; modify `README.md`, `README.tr.md`, `docs/scheduled-scans.md`, `docs/tr/zamanlanmis-tarama.md`, `docs/notifications.md`, `docs/tr/bildirimler.md`, `CHANGELOG.md`

- [ ] **Step 1: Known limits** in both languages, with the points of the spec, linked from both README pages.
- [ ] **Step 2: Scheduled scans:** what "turned off" and the note about an old run mean.
- [ ] **Step 3: Notifications:** `$env:KAPICI_NTFY_TOKEN = "..."` holds for one window only. For scheduled scans, set the variable for the user account in the Windows dialog "Edit environment variables for your account", so that the token does not end up in the PowerShell history; then sign out and in again.
- [ ] **Step 4: Changelog,** under "Fixed".
- [ ] **Step 5: Run** all checks and every command quoted in the new page, then commit: `Document the known limits`

## After the tasks

- [ ] One review of the whole branch by a fresh reviewer; fix its findings test-first.
- [ ] Push, open a draft pull request, wait for all four CI jobs. They include real Windows runs of Task 3.
- [ ] The owner's Windows steps: disable the task in Task Scheduler, `schedule status`, `schedule install`, `status` again; a name with `*`, then the old name back; the device list redirected to a file; `notify test`.
- [ ] Merge only after the owner says so. Rollback: revert the merge commit.
