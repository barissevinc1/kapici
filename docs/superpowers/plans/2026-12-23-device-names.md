# Device Names Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the owner name known devices and see those names in the lists.

**Architecture:** A new module `names.py` decides whether a name is usable and which device was meant; it does no printing. `store.py` gets the two small queries. `cli.py` gets a `name` command group and shows names in `scan`. `notify.py` adds the name to detailed messages only.

**Tech Stack:** Python 3.12+, Typer, sqlite3, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-device-names-design.md`

## Global Constraints

- No schema change: `SCHEMA_VERSION` stays 2, and names live in the existing `devices.alias` column.
- No new dependency.
- A name never changes which events are raised, and never appears in the scheduled-scan log, its state file, the "scanning has stopped" alert, or a `minimal` notification.
- When a device is not certain, nothing is changed.
- Code, commits and CLI in English; guides in English and Turkish.
- Tests pass on Linux and Windows, and never touch the real inventory, network or scheduler (`tests/conftest.py` sees to that).
- "All checks" means `ruff format --check .`, `ruff check .`, `mypy` and `pytest`, run at the same time.
- Commits end with the `Co-Authored-By` line in use for this repository.

## Review Focus

1. **Turkish I:** a device named `IŞIK` is found by `ışık`, and `İpad` by `ipad`. Python's own case folding does not do this. Test in Task 1.
2. **A last known IP address shared by two devices**, one of them long gone: nothing is changed and both are listed. Tests in Tasks 1 and 2.
3. **A name copied from a chat or web page**, with an invisible character or a no-break space: refused with a reason, not stored. Test in Task 1.
4. **A name that is the same as another device's hostname:** only names are matched, never hostnames, which a device chooses for itself. Test in Task 1.
5. **Output redirected to a file on Windows**, whose code page lacks a letter of the name: no crash. Test in Task 2.

---

### Task 1: Names and device lookup

**Files:** Create `src/kapici/names.py`, `tests/test_names.py`; modify `src/kapici/store.py`

**Interfaces — Produces:**
- `names.UnusableNameError(ValueError)`: the message is a full sentence for the user.
- `names.clean_name(text: str) -> str`: trims both ends, normalises to NFC, checks, returns the name.
- `names.find_devices(devices: Sequence[InventoryDevice], wanted: str) -> list[InventoryDevice]`: every match; empty if none.
- `names.MAX_LENGTH = 40`
- `store.set_alias(conn: sqlite3.Connection, mac: str, alias: str | None) -> None`: one bound `UPDATE` in a transaction; `None` clears it.

Decisions:
- `clean_name` refuses: empty after trimming; more than 40 characters; any character for which `str.isprintable()` is false; anything `ipaddress.ip_address` accepts; anything that reads as a MAC address.
- A MAC address is six two-digit hex groups joined by `:` or by `-`. It is compared in lower case with `:`.
- `find_devices` decides the kind of `wanted` in this order: MAC address, IP address (against `last_ip`), name. It never falls back from one kind to the next.
- Names are compared by a key: NFC, then `İ`, `I` and `ı` all become `i`, then `casefold()`. Treating these letters alike can only cause an extra match, and several matches change nothing.

- [ ] **Step 1: Failing tests**
  - `test_name_is_trimmed_and_kept`: `"  Barış'ın telefonu "` → `"Barış'ın telefonu"`; `"TV 📺"` unchanged
  - `test_name_length`: 40 characters accepted, 41 refused
  - `test_unusable_names` (parametrised): `""`, `"   "`, `"a\nb"`, `"a\x1b[31mb"`, `"a\u200bb"`, `"a\u00a0b"`, `"a\u202eb"`, `"192.168.1.5"`, `"fe80::1"`, `"AA-BB-CC-DD-EE-01"`, `"aa:bb:cc:dd:ee:01"`
  - `test_find_by_mac` (parametrised): `aa:bb:cc:dd:ee:01`, `AA:BB:CC:DD:EE:01`, `AA-BB-CC-DD-EE-01`
  - `test_find_by_ip_returns_every_device_with_it`
  - `test_find_by_name_ignores_case` (parametrised): `IŞIK`/`ışık`, `İpad`/`ipad`, `Televizyon`/`TELEVİZYON`
  - `test_find_by_decomposed_name`: stored as NFC, looked up as NFD
  - `test_hostname_is_not_a_name`
  - `test_set_alias_changes_one_device_only`: every other column and row is as before; `None` clears it
- [ ] **Step 2: Run** `pytest tests/test_names.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Add device names and device lookup`

### Task 2: `kapici name set` and `kapici name remove`

**Files:** Modify `src/kapici/cli.py`; create `tests/test_name_cli.py`

**Interfaces — Consumes:** Task 1, `store.list_devices`, `cli._open_store`, `cli._describe`, `cli._local`. **Produces:** the command group `name` with `set DEVICE NAME [--db PATH]` and `remove DEVICE [--db PATH]`.

Decisions:
- The name is checked before the inventory is opened.
- A missing inventory is not created: `Error: there is no inventory yet. Run \`kapici scan\` first.`, exit 2.
- No match, several matches or an unusable name: message on stderr, exit 2. An inventory that cannot be opened: exit 4, as everywhere.
- Several matches: one line per device with MAC address, IP address, description and last-seen time, then a request to use the MAC address.
- `set` prints `Named: <name>` and one line describing the device in the same form, plus `Previous name: <old>` if there was a different one.
- `remove` prints `Name removed: <old>` and the device line. Without a name: `This device has no name.`, exit 0.

- [ ] **Step 1: Failing tests:** `test_set_by_ip_shows_which_device` (output holds the MAC address, manufacturer and last-seen time), `test_set_replaces_and_shows_previous_name`, `test_same_name_for_two_devices`, `test_shared_ip_changes_nothing` (exit 2, both MAC addresses listed, no name stored), `test_no_match_exits_2` (mentions `kapici devices`), `test_unusable_name_changes_nothing`, `test_missing_inventory_is_not_created`, `test_broken_inventory_exits_4`, `test_remove_by_name`, `test_remove_shared_name_changes_nothing`, `test_remove_without_name_exits_0`, `test_name_db_option`, `test_name_output_in_a_poor_code_page` (a `TextIOWrapper` with `cp437`, through `make_output_safe`)
- [ ] **Step 2: Run** `pytest tests/test_name_cli.py -q`. Expected: FAIL (no such command).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Add kapici name commands`

### Task 3: Show names in scans and detailed notifications

**Files:** Modify `src/kapici/cli.py`, `src/kapici/store.py`, `src/kapici/notify.py`; test in `tests/test_cli.py`, `tests/test_notify.py`, `tests/test_scheduled.py`, `tests/test_store.py`

**Interfaces — Consumes:** `store.set_alias`. **Produces:** `store.get_aliases(conn) -> dict[str, str]` (MAC address to name, named devices only); `PendingEvent.alias: str | None = None` as the last field.

Decisions:
- `scan` puts the name first in the DEVICE column, then manufacturer and hostname as today. `devices` already does this.
- With `--no-save`, names are read only if the inventory exists; it is not created.
- `notify._line` puts the name first in the line only for `detail == "full"`.

- [ ] **Step 1: Failing tests**
  - `tests/test_cli.py`: `test_scan_shows_names`, `test_scan_no_save_shows_names_without_creating_an_inventory`
  - `tests/test_store.py`: `test_name_survives_later_scans`, `test_named_device_raises_the_same_events` (`back` and `ip_changed`, compared with an unnamed device)
  - `tests/test_notify.py`: `test_full_message_starts_with_the_name`, `test_minimal_message_never_has_the_name` (all three event types)
  - `tests/test_scheduled.py`: `test_log_state_and_alert_have_no_names`

  `test_name_survives_later_scans`, `test_named_device_raises_the_same_events`, `test_minimal_message_never_has_the_name` and `test_log_state_and_alert_have_no_names` guard behaviour that exists today. They may pass at once. Show that each can fail by breaking the code briefly, then undo that.
- [ ] **Step 2: Run** those four files. Expected: the other three tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS, with no existing test edited.
- [ ] **Step 5: Commit:** `Show device names in scans and detailed notifications`

### Task 4: Docs and draft PR

**Files:** Modify `README.md`, `README.tr.md`, `docs/notifications.md`, `docs/tr/bildirimler.md`, `docs/ethical-use.md`, `docs/tr/etik-kullanim.md`, `CHANGELOG.md`

- [ ] **Step 1: README pages.** A paragraph with both commands: pick by IP address, MAC address or name; what to do when a phone's random address changes; on Linux, use `sudo` if you scan with `sudo`, and your own account if you use scheduled scans. Mark the feature as available in the v0.1 list.
- [ ] **Step 2: Notification guides.** `"full"` adds name, hostname and MAC address. `"minimal"` never sends names.
- [ ] **Step 3: Ethical-use guides.** A name such as a person's makes the inventory more personal: tell that person, and hide names in screenshots.
- [ ] **Step 4: Changelog entry.**
- [ ] **Step 5: Run** all checks, and check every relative link. Expected: PASS.
- [ ] **Step 6: Commit** `Document device names`. List open PRs and remote branches, push `feat/device-names`, open a draft PR with the rollback note ("revert the merge commit; names stay in the database"), and confirm that all four CI jobs are green.

## After Task 4

One independent review of the whole branch; Critical and Important findings are fixed with a failing test first. Then the owner's Windows test from the spec. The inventory is copied before the test. Merge only after that test and the owner's go-ahead.
