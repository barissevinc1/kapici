# Backup, Restore and Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Save the inventory with one command, return to it with another, and write the device list as CSV or JSON.

**Architecture:** `files.py` writes a file completely or not at all. `backup.py` makes, checks and restores backups. `export.py` turns devices into CSV or JSON bytes. None of them prints or asks; `cli.py` does that.

**Tech Stack:** Python 3.12+, Typer, sqlite3, csv, json, pytest.

**Spec:** `docs/superpowers/specs/2026-12-25-backup-and-export-design.md`

## Global Constraints

- No schema change (`SCHEMA_VERSION` stays 2) and no new dependency.
- The ntfy topic and token, the scheduled-scan state and the log never enter a backup or an export. None of the new modules imports `config` or `runlog`.
- Files are written under a temporary name in the destination folder and then renamed. Mode 0600 on Linux.
- Exit codes: 0 success or "no"; 2 missing inventory, wrong argument, refused backup; 4 inventory cannot be read or written; 8 backup or export file cannot be written.
- Code, commits and CLI in English; guides in English and Turkish.
- Tests pass on Linux and Windows and never touch the real inventory (`tests/conftest.py`). Every SQLite connection is closed, because Windows cannot delete or rename an open file.
- "All checks" means `ruff format --check .`, `ruff check .`, `mypy` and `pytest`, run at the same time.
- Commits end with the `Co-Authored-By` line in use for this repository.

## Review Focus

1. **A scheduled scan is writing during a restore:** wait up to 5 seconds, then stop with nothing changed. Test in Task 3.
2. **Paths with spaces, an apostrophe or Turkish letters** (`D:\Barış'ın yedeği\`): all three commands work. Tests in Tasks 2, 3 and 4.
3. **A backup that is valid SQLite but holds impossible values** (a date or address that does not parse): refused before anything changes, instead of breaking `kapici devices` afterwards. Test in Task 3.
4. **The destination disk is full or disappears halfway:** exit 8, no half file, and an existing export is still intact. Tests in Tasks 1 and 4.
5. **The backup being restored is the current inventory file itself, or lies in `backups/`:** it works, and the file is not changed. Test in Task 3.

---

### Task 1: Writing files safely, and `.gitignore`

**Files:** Create `src/kapici/files.py`, `tests/test_files.py`; modify `.gitignore`

**Interfaces — Produces:**
- `files.write_new(path: Path, fill: Callable[[Path], None]) -> None`: `fill` writes to a temporary file; the result then gets its name. Raises `FileExistsError` if `path` exists.
- `files.replace(path: Path, fill: Callable[[Path], None]) -> None`: the same, but overwrites.

Decisions:
- The temporary file comes from `tempfile.mkstemp` in the destination folder (0600 from the start) and is deleted on any exception.
- `write_new` creates the final name with `O_CREAT | O_EXCL` first, so that two runs cannot both win, and removes that empty file again if `fill` fails. Then `os.replace`.
- The destination folder must exist. Only the default `backups` folder is created (0700), by Task 2.
- `.gitignore`: `/*.csv` and `/*.json` in the "Real network data" section. The only tracked JSON file, `.devcontainer/devcontainer.json`, is not in the root and stays tracked.

- [ ] **Step 1: Failing tests:** `test_write_new_refuses_existing` (content unchanged), `test_failed_write_leaves_nothing` (both functions; the folder listing is as before), `test_failed_replace_keeps_the_old_file`, `test_replace_overwrites`, `test_files_are_owner_only` (skipped on Windows), `test_missing_folder_is_an_error`
- [ ] **Step 2: Run** `pytest tests/test_files.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement.** Check `.gitignore` with `git check-ignore cihazlar.csv devices.json`; both are printed.
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Write files completely or not at all`

### Task 2: `kapici backup`

**Files:** Create `src/kapici/backup.py`, `tests/test_backup.py`; modify `src/kapici/cli.py`

**Interfaces**
- Consumes: Task 1, `cli._open_existing_store`.
- Produces:
  - `backup.default_name(now: datetime, label: str = "") -> str`: `kapici-2026-12-25-143012.db`; with label `before-restore`, `kapici-before-restore-2026-12-25-143012.db`. Local time.
  - `backup.create(conn: sqlite3.Connection, path: Path) -> None`: uses `Connection.backup`, through `files.write_new`.
  - `backup.backups_folder(db: Path) -> Path`: `db.parent / "backups"`.
  - The command `backup [DEST] [--db PATH]`.

Decisions:
- DEST that is an existing folder gets the default name; any other DEST is the file name.
- Output: `Backup written to <full path> (<n> device(s)).`, then `It holds personal data. Notification settings are not included.`
- `FileExistsError` → exit 2; any other `OSError`, or `sqlite3.Error` from the destination → exit 8.

- [ ] **Step 1: Failing tests:** `test_backup_default_place_and_name`, `test_backup_to_folder_and_to_file` (folder name `Barış'ın yedeği`), `test_backup_never_overwrites`, `test_backup_during_open_write_transaction` (holds the last committed state), `test_backup_missing_inventory_exits_2`, `test_backup_unwritable_destination_exits_8`, `test_backup_has_no_topic_or_token` (search the bytes), `test_backup_opens_with_db_option` (`kapici devices --db`)
- [ ] **Step 2: Run** `pytest tests/test_backup.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Add kapici backup`

### Task 3: `kapici restore`

**Files:** Modify `src/kapici/backup.py`, `src/kapici/store.py`, `src/kapici/cli.py`; create `tests/test_restore.py`

**Interfaces**
- Consumes: Tasks 1 and 2.
- Produces:
  - `store.schema_objects(version: int) -> set[tuple[str, str, str | None]]`: type, name and SQL of everything Kapıcı creates up to that version, read from an in-memory database built with `_MIGRATIONS`.
  - `backup.RefusedError(ValueError)`: the message says why, in one sentence.
  - `@dataclass(frozen=True) class Summary: devices: int; last_scan: datetime | None; home: str | None`
  - `backup.summarize(conn) -> Summary`
  - `backup.checked_copy(source: Path, folder: Path) -> Path`: a checked and upgraded private copy in `folder`.
  - `backup.replace_contents(conn: sqlite3.Connection, saved: Path) -> None`
  - The command `restore FILE [--yes] [--db PATH]`.

Decisions:
- `checked_copy` opens the source with `mode=ro` and `PRAGMA trusted_schema = OFF`, and copies it with `Connection.backup`. On the copy, in this order: `PRAGMA integrity_check`; `user_version` from 1 to `SCHEMA_VERSION`; `sqlite_master` equal to `store.schema_objects(version)`; `store.migrate(conn)`; `PRAGMA foreign_key_check`; then `store.list_devices`, `store.get_home` and `summarize` must work. `sqlite3.Error` and `ValueError` become `RefusedError`.
- The copy lives in a `tempfile.TemporaryDirectory`, which is deleted at the end.
- `replace_contents` attaches the copy and works in one `BEGIN IMMEDIATE` transaction: empty the five tables, children first; insert from the copy, parents first, with column names written out; set `notified = 1` on all events. Then detach, also after an error. This was tried on 2026-12-25: with another process holding the lock it stops after SQLite's normal 5 seconds with nothing changed, and paths with an apostrophe and `ş` work.
- The saved copy of the current inventory is made after the question and before `replace_contents`.
- If the current inventory cannot be opened or summarised because it is damaged (`sqlite3.DatabaseError` that is not an `OperationalError`), its file is renamed to `backups/kapici-before-restore-….db` and a new inventory is created. A lock, a missing permission or a newer schema is not damage: stop with exit 4.
- After an error in `replace_contents`, the output says that nothing was changed, exit 4.
- The undo line is `To undo: kapici restore "<path>"`, with `--db` if it was used.

- [ ] **Step 1: Failing tests**
  - Round trip: `test_restore_brings_back_names_and_home`, `test_restore_can_be_undone`, `test_restore_from_odd_path`, `test_restore_from_the_inventory_itself`, `test_source_file_is_unchanged` (bytes)
  - Asking: `test_no_changes_nothing`, `test_question_shows_both_inventories`, `test_yes_skips_the_question`
  - Refused, nothing changed, exit 2 (parametrised): `test_refused_backups`: not SQLite, cut in half, an empty file, newer version, version 0, extra trigger, extra view, missing table, another program's database, a date that does not parse, a home network that does not parse
  - `test_older_backup_is_upgraded` (version 1)
  - Current inventory: `test_missing_inventory_is_created`, `test_damaged_inventory_is_moved_aside` (bytes kept), `test_locked_inventory_changes_nothing` (timeout patched to be short; exit 4), `test_failed_safety_copy_stops` (exit 8)
  - `test_waiting_events_are_not_sent_again`, `test_later_devices_are_new_again`
- [ ] **Step 2: Run** `pytest tests/test_restore.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Add kapici restore`

### Task 4: `kapici export`

**Files:** Create `src/kapici/export.py`, `tests/test_export.py`; modify `src/kapici/cli.py`

**Interfaces**
- Consumes: `files.write_new`, `files.replace`, `store.list_devices`.
- Produces:
  - `export.to_csv(devices: Sequence[InventoryDevice], separator: str = ",") -> bytes`
  - `export.to_json(devices: Sequence[InventoryDevice], now: datetime) -> bytes`
  - The command `export FILE [--separator CHAR] [--yes] [--db PATH]`.

Decisions:
- Columns and JSON keys, in this order: `name`, `ip`, `mac`, `vendor`, `hostname`, `random_mac`, `first_seen`, `last_seen`.
- CSV: `utf-8-sig`, `csv.writer` with `\r\n`, empty for a missing value, `yes`/`no` for `random_mac`, local time as `YYYY-MM-DD HH:MM`. Every text value that starts with `=`, `+`, `-`, `@`, tab or carriage return gets a leading `'`.
- JSON: `ensure_ascii=False`, indented by 2, `null` for a missing value, ISO 8601 UTC times with offset.
- The extension is compared in lower case. `--separator` accepts `,`, `;`, a real tab and the word `tab`.
- The overwrite question comes before the inventory is read; "no" ends with exit 0 and nothing written.
- Output: `<n> device(s) written to <full path>.`, then `The file holds personal data: hide MAC addresses and names before you share it.`

- [ ] **Step 1: Failing tests:** `test_csv_columns_and_values`, `test_csv_separators` (read back with `csv.reader`; values with `,`, `;`, `"` and a line break survive), `test_csv_turkish_letters_have_a_byte_order_mark`, `test_csv_formulas_are_neutralised` (parametrised over the six characters; hostname, name and vendor), `test_json_content`, `test_json_keeps_formula_text`, `test_unknown_extension_exits_2`, `test_separator_rules` (bad character; with JSON), `test_overwrite_only_after_yes`, `test_failed_overwrite_keeps_old_export` (exit 8), `test_export_to_odd_path`, `test_export_missing_inventory_exits_2`, `test_export_says_personal_data`
- [ ] **Step 2: Run** `pytest tests/test_export.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Add kapici export`

### Task 5: Docs and draft PR

**Files:** Create `docs/backups.md`, `docs/tr/yedekleme.md`; modify `README.md`, `README.tr.md`, `docs/ethical-use.md`, `docs/tr/etik-kullanim.md`, `CHANGELOG.md`

- [ ] **Step 1: Guides (EN, TR):** the three commands with Windows and Linux examples that write to the home folder; what a backup leaves out, and that `kapici notify init` creates a new topic on another computer; undoing a restore; devices that show up as `NEW` again; backups are not encrypted, and what that means for USB sticks and synchronised folders; the same disk; `--separator ";"` for Excel in Turkish; formulas; `sudo` on Linux, where files then belong to root.
- [ ] **Step 2: Other pages.** README usage and the v0.1 list; a line in the ethical-use guides about backups and exports; the changelog.
- [ ] **Step 3: Run** all checks, and check every relative link. Expected: PASS.
- [ ] **Step 4: Commit** `Document backups and exports`. List open PRs and remote branches, push `feat/backup-export`, open a draft PR with the rollback note, and confirm that all four CI jobs are green.

## After Task 5

One independent review of the whole branch; Critical and Important findings are fixed with a failing test first. Then the owner's Windows test from the spec, after copying the inventory folder by hand once more, because the new restore is what is being tested. Merge only after that test and the owner's go-ahead.
