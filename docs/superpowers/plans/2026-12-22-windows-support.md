# Windows Support Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `kapici scan/devices/home` work on Windows 10/11 with Npcap, with the home-network lock intact, while Linux behaviour stays unchanged.

**Architecture:** One small platform helper decides Windows vs Linux. Paths, permission messages and Npcap detection branch on it. Scanning keeps the single Scapy code path. Interface comparison resolves names through Scapy, so `Wi-Fi` and its NPF device name count as the same adapter and unknown names are refused. CLI output never crashes on unencodable characters. CI gains a Windows runner.

**Tech Stack:** Python 3.12+, Scapy 2.8 (Npcap on Windows), Typer, pytest, ruff, mypy (strict), GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-22-windows-support-design.md`

## Global Constraints

- Branch `feat/windows`, stacked on `feat/home-lock` (PR #6). No new runtime dependencies.
- Linux behaviour is unchanged: XDG paths, 0600/0700 modes, the `sudo`/`CAP_NET_RAW` message. Existing Linux tests pass without edits, apart from skip markers.
- Platform checks go through `kapici.system.is_windows()` only, so tests can fake it.
- Tests never touch the real network, `%LOCALAPPDATA%`, `~/.local/share` or `~/.config`.
- Windows permission message, verbatim from the spec: `ARP scanning on Windows needs Npcap (https://npcap.com). Install it, then run Kapici again; if Npcap was installed in admin-only mode, use a terminal opened with "Run as administrator".`
- CI must be green on `ubuntu-latest` and `windows-latest`, Python 3.12 and 3.13.
- Docs are in English and Turkish. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Unknown name passed to `--interface` on Windows** (a typo, or an adapter that is gone): it must be refused with exit 5, never passed through to the sweep. Test in Task 3 (`test_unknown_interface_is_refused`).
2. **Npcap in admin-only mode, run without admin:** the send raises `PermissionError`/`OSError`. The user sees the Windows message, not the Linux `sudo` one. Test in Task 2 (`test_windows_permission_error_uses_windows_message`).
3. **`LOCALAPPDATA` unset** (stripped environments): fall back to `~/AppData/Local`, never crash. Test in Task 1 (`test_windows_path_without_localappdata`).
4. **`XDG_DATA_HOME` set on Windows** (Git Bash, MSYS users): `%LOCALAPPDATA%` still wins, so the inventory has one predictable home. Test in Task 1 (`test_windows_ignores_xdg`).
5. **Output redirected to a file with a cp1252 console and a hostname such as `☃-tv`:** no `UnicodeEncodeError`; the character is replaced. Test in Task 4 (`test_unencodable_output_is_replaced`).

---

### Task 1: Platform helper, data path and permission message

**Files:**
- Create: `src/kapici/system.py`
- Modify: `src/kapici/store.py`, `src/kapici/scanner.py`, `src/kapici/cli.py` (`--db` help), `tests/test_store.py`, `tests/test_scanner.py`, `tests/test_cli.py`

**Interfaces:**
- Produces:
  - `kapici.system.is_windows() -> bool` (`sys.platform == "win32"`)
  - `store.default_db_path() -> Path`. On Windows: `%LOCALAPPDATA%\kapici\kapici.db`, falling back to `Path.home() / "AppData" / "Local"`, and `XDG_DATA_HOME` is ignored. On Linux it is unchanged.
  - `scanner.permission_hint() -> str`. Linux returns the current text. Windows returns the Global Constraints text. It replaces the `_PERMISSION_HINT` constant at both raise sites.

- [ ] **Step 1: Write the failing tests** (they fake the platform with `monkeypatch.setattr(system, "is_windows", lambda: True)`):
  - `test_windows_default_path` (`LOCALAPPDATA=C:\\Users\\x\\AppData\\Local` → path ends with `kapici/kapici.db` under it)
  - `test_windows_path_without_localappdata`
  - `test_windows_ignores_xdg`
  - `test_linux_default_path_unchanged` (the existing XDG test also stays)
  - `test_windows_permission_hint_mentions_npcap` ("npcap.com" and "Run as administrator" in `permission_hint()`, "sudo" not in it)
  - `test_linux_permission_hint_unchanged` ("CAP_NET_RAW")
  - Mark `test_database_and_folder_are_owner_only`, `test_backup_is_a_consistent_owner_only_copy` and the mode assert in `test_upgrade_from_v1_keeps_inventory_and_backs_up` with `@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes; Windows relies on the profile ACLs")`. For the upgrade test, split the mode assert into its own skipped test, `test_upgrade_backup_is_owner_only`.
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_store.py tests/test_scanner.py -q`. Expected: the new tests FAIL (ImportError for `kapici.system`).
- [ ] **Step 3: Implement** the three interfaces, and update the `--db` help to `Default: ~/.local/share/kapici/kapici.db (Linux), %LOCALAPPDATA%\kapici\kapici.db (Windows).`
- [ ] **Step 4: Run** `.venv/bin/pytest -q && .venv/bin/mypy && .venv/bin/ruff check .`. Expected: PASS.
- [ ] **Step 5: Commit** the spec and plan, plus the task files: `Add Windows data path and permission message`.

### Task 2: Recognise missing Npcap

**Files:**
- Modify: `src/kapici/scanner.py`
- Test: `tests/test_scanner.py`

**Interfaces:**
- Consumes: `scanner.permission_hint()`, `system.is_windows()`
- Produces: `probe_gateway` and `arp_scan` raise `ScanPermissionError(permission_hint())` when:
  - (a) `scapy.config.conf.L2socket` is Scapy's no-pcap stand-in, checked **before** sending: `getattr(conf.L2socket, "__name__", "") == "_NotAvailableSocket"`
  - (b) the send raises `RuntimeError` whose text contains `"not available at layer 2"`
  - (c) the send raises `PermissionError` (as today)
  - (d) on Windows only, the send raises another `OSError`

  Any other `RuntimeError` propagates unchanged.

- [ ] **Step 1: Write the failing tests:**
  - `test_missing_npcap_detected_before_sending` (monkeypatch `conf.L2socket` with a class named `_NotAvailableSocket`, and `srp`/`srp1` raising AssertionError; both functions raise `ScanPermissionError`)
  - `test_layer2_runtime_error_is_permission_error`
  - `test_other_runtime_errors_propagate`
  - `test_windows_permission_error_uses_windows_message` (`is_windows` → True, `srp` raises `PermissionError`, the message contains "npcap.com")
  - `test_windows_oserror_is_permission_error`
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_scanner.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** with a shared helper `_send_guard()` (a context manager, or check plus `except` mapping) used by both functions.
- [ ] **Step 4: Run** `.venv/bin/pytest -q && .venv/bin/mypy && .venv/bin/ruff check .`. Expected: PASS.
- [ ] **Step 5: Commit:** `Explain missing Npcap instead of crashing`.

### Task 3: Interface comparison by adapter

**Files:**
- Modify: `src/kapici/scanner.py`, `src/kapici/cli.py`
- Test: `tests/test_scanner.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `scanner.same_interface(a: str, b: str) -> bool`. True if `a == b`. Otherwise it resolves both with `scapy.interfaces.resolve_iface` and compares `.network_name`. An unknown name (`ValueError`) gives False.
- The CLI check in `scan` uses `not scanner.same_interface(interface, gateway.iface)` in place of `!=`. The refusal message and exit 5 stay.

- [ ] **Step 1: Write the failing tests** (monkeypatch `scapy.interfaces.resolve_iface` with a fake map: `"Wi-Fi"` and `"\\Device\\NPF_{A}"` → network_name `"\\Device\\NPF_{A}"`, `"Ethernet"` → `"\\Device\\NPF_{B}"`, anything else → ValueError):
  - `test_same_interface_friendly_and_device_name`
  - `test_different_adapters_are_different`
  - `test_unknown_interface_is_not_same`
  - In `test_cli.py`, `test_unknown_interface_is_refused` (router on `"Wi-Fi"`, `-i nope`, exit 5, `arp_scan` not called) and `test_friendly_name_of_checked_adapter_is_allowed` (router iface `"\\Device\\NPF_{A}"`, `-i Wi-Fi`, exit 0)
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_scanner.py tests/test_cli.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.venv/bin/pytest -q && .venv/bin/mypy && .venv/bin/ruff check .`. Expected: PASS.
- [ ] **Step 5: Commit:** `Compare interfaces by adapter, refusing unknown names`.

### Task 4: Output that never crashes on encoding

**Files:**
- Modify: `src/kapici/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Produces: `cli.make_output_safe(*streams: TextIO) -> None`. For each stream that is an `io.TextIOWrapper`, it calls `reconfigure(errors="replace")`. Other streams are left alone. It is called for `sys.stdout` and `sys.stderr` in a Typer `@app.callback()` that runs before every command; `no_args_is_help` behaviour is kept.

- [ ] **Step 1: Write the failing tests:**
  - `test_unencodable_output_is_replaced` (`stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")`; `make_output_safe(stream)`; `stream.write("☃-tv café\n")` does not raise; the flushed bytes decode to `"?-tv café\n"`)
  - `test_non_wrapper_streams_are_left_alone` (an `io.StringIO` passes without error)
  - `test_no_args_still_shows_help` (`runner.invoke(app, [])` output contains "Usage")
- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_cli.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `.venv/bin/pytest -q && .venv/bin/mypy && .venv/bin/ruff check .`. Expected: PASS.
- [ ] **Step 5: Commit:** `Never crash on characters the console cannot encode`.

### Task 5: CI, packaging, docs and the ntfy plan amendment

**Files:**
- Modify: `.github/workflows/ci.yml`, `pyproject.toml`, `README.md`, `README.tr.md`, `docs/superpowers/plans/2026-12-22-home-lock-and-ntfy.md`
- Create: `docs/windows.md`, `docs/tr/windows.md`

- [ ] **Step 1: CI.** Add `os: [ubuntu-latest, windows-latest]` to the matrix, with `runs-on: ${{ matrix.os }}`. Keep the actions pinned to SHAs and keep `permissions: contents: read`. Lint, format and mypy may stay on all jobs.
- [ ] **Step 2: Packaging.** Add the classifier `Operating System :: Microsoft :: Windows`.
- [ ] **Step 3: Write `docs/windows.md`** with the spec's sections:
  - install Python 3.12+ ("Add python.exe to PATH")
  - install Npcap from npcap.com (WinPcap compatibility mode off; admin-only mode: what each choice means)
  - in PowerShell: `py -m venv .venv`, `.venv\Scripts\pip install -e .`, `.venv\Scripts\kapici scan`
  - where the data lives (`%LOCALAPPDATA%\kapici`, user-only by default)
  - testing the home lock (first scan, second scan, `kapici home`, then a phone hotspot should give exit 5)
  - scheduled scans come later

  Then write `docs/tr/windows.md` with the same content in Turkish, with language links.
- [ ] **Step 4: README (EN/TR).** List Windows as supported next to Linux, link the guide, and note that `sudo` applies to Linux.
- [ ] **Step 5: Amend the ntfy plan.** In `2026-12-22-home-lock-and-ntfy.md` Task 5, set `default_config_path()` on Windows to `%APPDATA%\kapici\config.toml`, make the loose-permission refusal POSIX-only (skipped when `system.is_windows()`), and add a test `test_windows_skips_mode_check`. In Task 8, have the guide recommend `KAPICI_NTFY_TOKEN` on Windows.
- [ ] **Step 6: Run** `.venv/bin/pytest -q && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy`, and check that the YAML parses with `.venv/bin/python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml'))"` (if PyYAML is missing, use `python -c "import json"` and skip with a note). Check that every relative link in the new docs resolves.
- [ ] **Step 7: Commit** `Run CI on Windows and document the Windows setup`. Push `feat/windows`, and confirm both OS jobs are green on GitHub before reporting.
