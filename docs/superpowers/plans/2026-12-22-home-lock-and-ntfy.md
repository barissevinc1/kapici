# Home-network Lock and ntfy Notifications Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Lock scanning to the recorded home network, then push a notification through ntfy when a scan finds a new device.

**Architecture:** Two PRs. Part 1 adds a gateway probe (`scanner`), a pure safety check (`network`), a `home` table (schema v2, `store`) and the CLI gate. Part 2 adds a TOML config loader (`config`), a notifier built on the existing `events.notified` column (`notify`, `store`) and the CLI commands. Notification failures never fail a scan.

**Tech Stack:** Python 3.12+, Typer, Scapy, SQLite (`sqlite3`), `tomllib`, `urllib.request`, `secrets`; pytest, ruff, mypy (strict).

**Spec:** `docs/superpowers/specs/2026-12-22-home-lock-and-ntfy-design.md`

## Global Constraints

- No new runtime dependencies. HTTP goes through `urllib.request` and TOML through `tomllib`.
- CI must stay green: `ruff check .`, `ruff format --check .`, `mypy` (strict, `src`), `pytest`, on Python 3.12 and 3.13.
- Code, CLI strings and commit messages are in English. Every user-facing doc change has a Turkish counterpart (`README.tr.md`, `docs/tr/`).
- Tests never touch the real network, DNS, HTTP, `~/.local/share` or `~/.config`.
- Files Kapıcı creates holding personal data or secrets are mode 0600, and their folders 0700.
- A token is never printed, logged or put in an exception message. The topic appears only in `notify init` and `notify test` output.
- MAC addresses are compared and stored lowercase.
- Commit with the GitHub noreply email (already configured). End each commit message with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Branching: Part 1 on `feat/home-lock` from `main`. Part 2 on `feat/notify` from `main` **after** Part 1 is merged. Commit the spec and this plan on `feat/home-lock`.

## Review Focus

1. **Router MAC reported in uppercase** by Scapy or typed by hand: it must still match the stored home. Test in Task 1 (`test_check_home_ignores_mac_case`).
2. **`kapici home forget` with no home recorded:** a friendly line and exit 0, not an error. Test in Task 4 (`test_home_forget_without_home`).
3. **Self-hosted server under a sub-path or with a trailing slash** (`https://example.org/ntfy/`): the publish URL must be `https://example.org/ntfy/<topic>`. Test in Task 6 (`test_send_builds_url_without_double_slash`).
4. **Non-ASCII hostname with `detail = "full"`** (e.g. `café-tv`): the message is sent as UTF-8 in the body and never in a header. Test in Task 6 (`test_full_detail_non_ascii_hostname`).
5. **Broken config file** (invalid TOML, or `KAPICI_NTFY_TOKEN=""`): a clean one-line warning, the scan still saves and exits 0, and an empty env var counts as unset. Tests in Task 5 (`test_invalid_toml_is_config_error`, `test_empty_env_token_is_ignored`) and Task 7 (`test_scan_with_broken_config_still_saves`).

---

# Part 1: home-network lock (branch `feat/home-lock`)

### Task 1: Home identity check

**Files:**
- Modify: `src/kapici/network.py`
- Test: `tests/test_network.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class HomeIdentity: network: IPv4Network; gateway_ip: IPv4Address; gateway_mac: str`
  - `class NotHomeError(Exception)`
  - `check_home(expected: HomeIdentity | None, actual: HomeIdentity) -> None`. Returns when `expected` is None or when all three fields match (MAC compared lowercase). Otherwise raises `NotHomeError`.

- [ ] **Step 1: Write the failing tests**

```python
HOME = HomeIdentity(IPv4Network("192.168.1.0/24"), IPv4Address("192.168.1.1"), "aa:bb:cc:dd:ee:ff")


def test_check_home_passes_without_recorded_home():
    check_home(None, HOME)


def test_check_home_passes_on_match():
    check_home(HOME, HOME)


def test_check_home_ignores_mac_case():
    check_home(HOME, replace(HOME, gateway_mac="AA:BB:CC:DD:EE:FF"))


@pytest.mark.parametrize(
    "other",
    [
        replace(HOME, gateway_mac="11:22:33:44:55:66"),
        replace(HOME, gateway_ip=IPv4Address("192.168.1.254")),
        replace(HOME, network=IPv4Network("192.168.2.0/24")),
    ],
)
def test_check_home_blocks_other_networks(other):
    with pytest.raises(NotHomeError) as exc:
        check_home(HOME, other)
    msg = str(exc.value)
    assert "Not on your home network" in msg
    assert str(other.gateway_ip) in msg and other.gateway_mac.lower() in msg
    assert "kapici home forget" in msg
```

- [ ] **Step 2: Run** `pytest tests/test_network.py -v`. Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** the interfaces in `src/kapici/network.py`. The error text comes from the spec: `Not on your home network (router {ip} / {mac}), so nothing was scanned. If your router changed, run \`kapici home forget\` and scan again.`
- [ ] **Step 4: Run** `pytest tests/test_network.py -v && mypy`. Expected: PASS.
- [ ] **Step 5: Commit.** `git checkout -b feat/home-lock`, then commit the spec, this plan and the Task 1 files: `Add home-network identity check`.

### Task 2: Gateway probe

**Files:**
- Modify: `src/kapici/scanner.py`
- Test: `tests/test_scanner.py`

**Interfaces:**
- Consumes: `network.NetworkDetectionError`
- Produces:
  - `@dataclass(frozen=True) class Gateway: ip: IPv4Address; mac: str` (mac lowercase)
  - `probe_gateway(*, timeout: float = DEFAULT_TIMEOUT) -> Gateway`. Reads the default route (`conf.route.route("0.0.0.0")`) and sends **one** ARP request to the gateway IP on that interface (`scapy.sendrecv.srp1`). Raises `NetworkDetectionError` when there is no gateway (`"0.0.0.0"`) or no answer, and `ScanPermissionError` on `PermissionError`.

- [ ] **Step 1: Write the failing tests.** Monkeypatch `scapy.config.conf.route.route` and `scapy.sendrecv.srp1`, following the `fake_srp` pattern already in the file:
  - `test_probe_gateway_returns_lowercase_mac`: route → `("eth0", "192.168.1.10", "192.168.1.1")`, reply `SimpleNamespace(hwsrc="AA:BB:CC:DD:EE:FF")`. Assert `Gateway(IPv4Address("192.168.1.1"), "aa:bb:cc:dd:ee:ff")`. The packet's `pdst` is `"192.168.1.1"` and `iface == "eth0"`.
  - `test_probe_gateway_without_default_route`: gateway `"0.0.0.0"` raises `NetworkDetectionError`, and `srp1` is never called.
  - `test_probe_gateway_no_answer`: `srp1` returns `None` and `NetworkDetectionError` is raised.
  - `test_probe_gateway_needs_privileges`: `srp1` raises `PermissionError` and `ScanPermissionError` is raised.
- [ ] **Step 2: Run** `pytest tests/test_scanner.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** `Gateway` and `probe_gateway` (lazy Scapy imports, as in `arp_scan`).
- [ ] **Step 4: Run** `pytest tests/test_scanner.py -v && mypy`. Expected: PASS.
- [ ] **Step 5: Commit:** `Probe the default gateway's MAC address`.

### Task 3: `home` table (schema v2)

**Files:**
- Modify: `src/kapici/store.py`
- Test: `tests/test_store.py`

**Interfaces:**
- Consumes: `network.HomeIdentity`
- Produces:
  - `SCHEMA_VERSION = 2`. `_MIGRATIONS` gains the v1→v2 script:
    `CREATE TABLE home (id INTEGER PRIMARY KEY CHECK (id = 1), network TEXT NOT NULL, gateway_ip TEXT NOT NULL, gateway_mac TEXT NOT NULL, recorded_at TEXT NOT NULL);`
  - `@dataclass(frozen=True) class Home: identity: HomeIdentity; recorded_at: datetime`
  - `get_home(conn) -> Home | None`
  - `set_home(conn, identity: HomeIdentity, *, now: datetime | None = None) -> Home` (replaces any existing row and stores the MAC lowercase)
  - `forget_home(conn) -> bool` (True if a row was deleted)

- [ ] **Step 1: Write the failing tests**
  - `test_home_roundtrip`: `get_home` is None, then `set_home(conn, ID, now=T0)` and `get_home(conn) == Home(ID, T0)`.
  - `test_set_home_replaces_and_lowercases`: set twice, the second time with an uppercase MAC. One row remains, holding the second identity with a lowercase MAC.
  - `test_forget_home`: returns True, then `get_home` is None. A second call returns False. Devices are untouched.
  - `test_upgrade_from_v1_keeps_inventory_and_backs_up`: build a v1 database by running `_MIGRATIONS[0]` and `PRAGMA user_version = 1` on a raw `sqlite3` connection, then insert a device. `open_db` on it gives `user_version == 2`, keeps the device, `get_home` is None, and exactly one `kapici.db.v1-*.bak` exists with mode 0600.
  - Update `test_newer_schema_is_refused` if it hard-codes version 2.
- [ ] **Step 2: Run** `pytest tests/test_store.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces.
- [ ] **Step 4: Run** `pytest && mypy`. Expected: PASS.
- [ ] **Step 5: Commit:** `Store the home network (schema v2)`.

### Task 4: CLI gate and `kapici home` commands

**Files:**
- Modify: `src/kapici/cli.py`, `tests/conftest.py`, `docs/ethical-use.md`, `docs/tr/etik-kullanim.md`, `README.md`, `README.tr.md`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `scanner.probe_gateway`, `network.check_home`/`HomeIdentity`/`NotHomeError`, `store.get_home`/`set_home`/`forget_home`
- Produces: exit code `5` = not on the home network. Commands `kapici home` (show) and `kapici home forget [--yes]`.

Scan order: validate target → `probe_gateway` (same `try` as detection; `NetworkDetectionError` → exit 2, `ScanPermissionError` → exit 3) → read home → `check_home` (`NotHomeError` → message on stderr, exit 5, `arp_scan` never called) → scan → save. With `--save` and no home recorded, call `set_home` and print the spec's two lines: `Home network saved: {network}, router {ip} ({mac}).` / `Kapici will only scan this network from now on.` With `--no-save`, read the home only if the database file already exists. Never create the database.

- [ ] **Step 1: Write the failing tests.** In `conftest.py` add an autouse fixture that monkeypatches `scanner.probe_gateway` to return `Gateway(IPv4Address("192.168.1.1"), "00:11:22:33:44:55")`, so existing CLI tests keep passing. New tests in `tests/test_cli.py`:
  - `test_first_saved_scan_records_home`: the output contains `Home network saved: 192.168.1.0/24, router 192.168.1.1 (00:11:22:33:44:55).` and `kapici home` shows the same network and router.
  - `test_scan_blocked_on_other_router`: scan once, then patch the probe to return MAC `66:55:44:33:22:11`, with an `arp_scan` that raises AssertionError. Expect exit 5 and `Not on your home network`.
  - `test_scan_blocked_on_other_network_with_explicit_network`: home is `192.168.1.0/24`. `scan -n 192.168.2.0/24` exits 5.
  - `test_no_save_is_locked_too`: after home is recorded, `--no-save` on another router exits 5.
  - `test_no_save_does_not_create_database`: with no database, `scan --no-save` exits 0 and the database file does not exist.
  - `test_home_forget_then_rescan_records_new_home`: `home forget --yes` exits 0, devices are still listed, and the next scan on the new router records it.
  - `test_home_forget_without_home`: exits 0 with `No home network is recorded.`
  - `test_home_forget_asks_for_confirmation`: `home forget` with input `n\n` keeps the home.
  - `test_probe_failure_is_clean_error`: the probe raises `NetworkDetectionError("no gateway")`. Expect exit 2 and the message, without a traceback.
- [ ] **Step 2: Run** `pytest tests/test_cli.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the gate and a Typer sub-app `home` (`invoke_without_command=True` callback shows; `forget` uses `typer.confirm` unless `--yes`).
- [ ] **Step 4: Docs.** Add one paragraph on the lock (what home is, `kapici home forget`) to `docs/ethical-use.md` and `docs/tr/etik-kullanim.md`. Add a feature bullet to `README.md` and `README.tr.md`.
- [ ] **Step 5: Run** `ruff check . && ruff format --check . && mypy && pytest`. Expected: all pass.
- [ ] **Step 6: Commit** `Lock scans to the recorded home network`, push `feat/home-lock` and open the PR. The PR description must include the rollback note: "schema v2; to roll back, restore `kapici.db.v1-*.bak`".

---

# Part 2: ntfy notifications (branch `feat/notify`, after Part 1 is merged)

### Task 5: Config loader

**Files:**
- Create: `src/kapici/config.py`, `tests/test_config.py`
- Modify: `tests/conftest.py`

**Interfaces:**
- Produces:
  - `default_config_path() -> Path`: `$XDG_CONFIG_HOME/kapici/config.toml`, default `~/.config/kapici/config.toml`. On Windows (`system.is_windows()`): `%APPDATA%\kapici\config.toml`, falling back to `~/AppData/Roaming` (amended for Windows support).
  - `class ConfigError(ValueError)`
  - `@dataclass(frozen=True) class NotifyConfig: server: str; topic: str; token: str | None; detail: Literal["minimal", "full"]; events: frozenset[str]; allow_http: bool`. `server` has no trailing slash. `__repr__` must not show the token (`field(repr=False)`).
  - `load_notify_config(path: Path | None = None, env: Mapping[str, str] | None = None) -> NotifyConfig | None`. Returns None if the file or the `[notify]` section is missing. `env` defaults to `os.environ`.
  - `generate_topic() -> str`: `"kapici-"` + 24 chars, each `secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789")`
  - `init_notify_config(path: Path | None = None) -> NotifyConfig`. Creates the file at 0600 (folder 0700), or appends a `[notify]` section to an existing file, with `server = "https://ntfy.sh"`, a generated topic, `detail = "minimal"`, `events = ["new"]` and a commented-out `# token = "tk_..."`. Raises `ConfigError` if `[notify]` already exists.

Validation (each raises `ConfigError` with a one-line message):
- invalid TOML
- missing `topic`, or a topic not matching `^[-_A-Za-z0-9]{1,64}$`
- `server` scheme not `https`, unless `allow_http = true` and there is no token from either source
- `detail` not in {minimal, full}; `events` not a list of {new, back, ip_changed}
- a token in the file while the file mode has any `0o077` bit (the message names `chmod 600 <path>`). POSIX only: skipped when `system.is_windows()`, where file modes mean nothing (amended for Windows support).

`KAPICI_NTFY_TOKEN` overrides the file token. An empty value counts as unset.

- [ ] **Step 1: Write the failing tests.** Add autouse fixtures in `conftest.py` that set `XDG_CONFIG_HOME` to `tmp_path / "config"` and delete `KAPICI_NTFY_TOKEN`. Tests:
  - `test_missing_file_or_section_means_off`
  - `test_defaults` (server `https://ntfy.sh`, detail minimal, events `{"new"}`, token None)
  - `test_trailing_slash_is_stripped`
  - `test_http_refused` / `test_http_allowed_with_flag` / `test_http_never_with_token` (token from file or env)
  - `test_bad_topic`, `test_bad_detail`, `test_bad_event`
  - `test_token_in_loose_file_refused` (mode 0644, message contains `chmod 600`)
  - `test_env_token_overrides`, `test_empty_env_token_is_ignored`
  - `test_invalid_toml_is_config_error`
  - `test_token_not_in_repr_or_errors` (`"tk_secret" not in repr(cfg)`, and not in any ConfigError message)
  - `test_init_creates_owner_only_file_with_random_topic` (mode 0600, topic matches `^kapici-[a-z0-9]{24}$`, two inits on fresh paths give different topics, and the result loads)
  - `test_init_appends_to_existing_file` / `test_init_refuses_existing_section`
  - `test_windows_skips_mode_check` (fake `is_windows` → True: a token in a 0644 file loads) and `test_windows_config_path` (`APPDATA` set → path under it)
- [ ] **Step 2: Run** `pytest tests/test_config.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `src/kapici/config.py`.
- [ ] **Step 4: Run** `pytest && mypy && ruff check .`. Expected: PASS.
- [ ] **Step 5: Commit.** `git checkout -b feat/notify` from the updated `main`, then commit: `Add notification config file`.

### Task 6: Notifier

**Files:**
- Create: `src/kapici/notify.py`, `tests/test_notify.py`
- Modify: `src/kapici/store.py`, `tests/test_store.py`, `tests/conftest.py`

**Interfaces:**
- Consumes: `config.NotifyConfig`
- Produces, in `store`:
  - `@dataclass(frozen=True) class PendingEvent: id: int; type: str; mac: str; ip: str; old_ip: str | None; vendor: str | None; hostname: str | None; random_mac: bool`
  - `pending_events(conn) -> list[PendingEvent]`: `notified = 0`, joined with `devices`, ordered by `id`
  - `mark_notified(conn, ids: Iterable[int]) -> None`
- Produces, in `notify`:
  - `class NotifyError(Exception)`
  - `Sender = Callable[[str, bytes, Mapping[str, str], float], None]` (url, body, headers, timeout)
  - `@dataclass(frozen=True) class Message: title: str; body: str; tags: str`
  - `build_message(events: Sequence[PendingEvent], detail: Literal["minimal", "full"]) -> Message`
  - `send(config: NotifyConfig, message: Message, *, sender: Sender | None = None) -> None`: POST to `f"{config.server}/{config.topic}"` with headers `Title`, `Tags` and, when there is a token, `Authorization: Bearer …`. The body is the message body as UTF-8. Timeout `10.0`. The default sender `_http_post` uses `urllib.request.urlopen` and turns `HTTPError`/`URLError`/`TimeoutError`/`OSError` into `NotifyError("HTTP 403")`, `NotifyError("timed out")` and similar, never including headers or the URL path.
  - `notify_pending(conn, config: NotifyConfig, *, sender: Sender | None = None) -> int`: take `pending_events`, keep those whose type is in `config.events`, and send one message if any were kept. On success, `mark_notified` **all** taken ids and return the count sent. On `NotifyError`, mark nothing and re-raise.

Message rules (copy fixed by the spec):
- Titles: all `new` → `New device on your network` (plural `New devices on your network` for more than one); all `back` → `Device back`; all `ip_changed` → `IP changed`; mixed → `Network changes`.
- One body line per event: minimal `"{ip} {maker}"`, full `"{ip} {maker} {hostname} {mac}"`. Empty parts are dropped. `maker` = `(random MAC)` if random, else the vendor. `ip_changed` lines end with ` (was {old_ip})`.
- At most 10 lines, then `and {n} more`.
- Tags: the builder's choice (e.g. `new` → `rotating_light`).

- [ ] **Step 1: Write the failing tests.** Add an autouse fixture in `conftest.py` that monkeypatches `notify._http_post` to raise AssertionError ("no real HTTP in tests"). Tests use a recording fake sender.
  - store: `test_pending_events_and_mark_notified` (records a baseline and then a scan with a new device; one pending event has vendor/hostname joined; after `mark_notified` none are pending)
  - `test_minimal_message_hides_hostname_and_mac` (`"192.168.1.23 Apple"` in the body; the hostname and MAC are absent)
  - `test_full_message_has_all_details`
  - `test_random_mac_label`
  - `test_ip_changed_line_and_title`, `test_mixed_title`, `test_plural_title`
  - `test_message_caps_at_ten` (12 events: 10 lines + `and 2 more`)
  - `test_send_builds_url_without_double_slash` (server `https://example.org/ntfy`, topic `t` → url `https://example.org/ntfy/t`)
  - `test_send_sets_bearer_only_with_token`
  - `test_full_detail_non_ascii_hostname` (hostname `café-tv`: the body bytes decode as UTF-8 to a string containing `café-tv`; every header value is ASCII)
  - `test_notify_pending_sends_once_and_marks_all` (events new+back, config events `{"new"}`: one send containing only the new device, then both marked)
  - `test_notify_pending_nothing_kept_sends_nothing_but_marks`
  - `test_notify_pending_failure_keeps_events` (the sender raises `NotifyError`, which propagates; the events are still pending)
  - `test_http_errors_hide_token` (monkeypatch `urllib.request.urlopen` to raise `HTTPError(..., 401, ...)` and call `_http_post` through the original function: the `NotifyError` text contains `401` and not the token)
- [ ] **Step 2: Run** `pytest tests/test_notify.py tests/test_store.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the store additions and `src/kapici/notify.py`. `urlopen` gets a `# noqa: S310` comment saying why: the scheme was checked in `config`.
- [ ] **Step 4: Run** `pytest && mypy && ruff check .`. Expected: PASS.
- [ ] **Step 5: Commit:** `Send pending events to ntfy`.

### Task 7: CLI: `scan --notify`, `notify init`, `notify test`

**Files:**
- Modify: `src/kapici/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `config.load_notify_config`/`init_notify_config`/`ConfigError`/`default_config_path`, `notify.notify_pending`/`send`/`Message`/`NotifyError`
- Produces: `scan --notify/--no-notify` (default on), `kapici notify init`, `kapici notify test`, exit code `6` = the notification test failed or nothing is configured.

Behaviour:
- `scan`: after a saved scan, when `--notify` is on, load the config. None → do nothing. `ConfigError` or `NotifyError` → one stderr line `Warning: notification not sent: {reason}` and exit 0. On success with n > 0 → stderr `Notification sent ({n} device(s)).` No notification with `--no-save`.
- `notify init`: prints the config path, the server, the topic, how to subscribe in the ntfy app ("add subscription → server, topic"), and that the topic must be kept private. `ConfigError` → exit 6.
- `notify test`: sends `Message("Kapici test", "If you can read this, Kapici notifications work.", "white_check_mark")`. Prints `Test notification sent to {server}/{topic}.` or `Error: {reason}` with exit 6. With no config: `Error: notifications are not set up. Run \`kapici notify init\`.` and exit 6.

- [ ] **Step 1: Write the failing tests.** Monkeypatch `notify._http_post` with a recorder per test:
  - `test_scan_without_config_sends_nothing` (the autouse fixture would raise if anything was sent)
  - `test_baseline_scan_sends_nothing` (config present)
  - `test_new_device_triggers_one_notification` (baseline, then a new device: one POST with `192.168.1.6` in the body, and `Notification sent (1 device(s)).` in the output)
  - `test_failed_notification_is_retried_next_scan` (the first post raises `NotifyError`: exit 0 with `Warning: notification not sent`; the next scan with no new devices sends the pending event)
  - `test_no_notify_flag_skips`
  - `test_scan_with_broken_config_still_saves` (invalid TOML: exit 0, warning shown, device in `kapici devices`)
  - `test_notify_init_then_test` (init exits 0 and prints the topic; test posts to `https://ntfy.sh/<topic>` and exits 0)
  - `test_notify_test_without_config` (exit 6, mentions `kapici notify init`)
  - `test_notify_test_failure` (the sender raises `NotifyError("HTTP 403")`: exit 6 with `HTTP 403`)
  - `test_token_never_printed` (token from env: run scan + test and assert the token is not in any output)
- [ ] **Step 2: Run** `pytest tests/test_cli.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** in `cli.py` (Typer sub-app `notify`).
- [ ] **Step 4: Run** `ruff check . && ruff format --check . && mypy && pytest`. Expected: all pass.
- [ ] **Step 5: Commit:** `Add notify commands and notify after scans`.

### Task 8: Notification docs (EN + TR)

**Files:**
- Create: `docs/notifications.md`, `docs/tr/bildirimler.md`
- Modify: `README.md`, `README.tr.md`

- [ ] **Step 1: Write `docs/notifications.md`** with these sections: quick start with ntfy.sh (`kapici notify init`, subscribe in the app, `kapici notify test`); why the topic is a secret, and that anyone who knows it can read the messages; `detail` and `events` options, with the warning that BACK is noisy when the scanning machine is often off; using a token through `KAPICI_NTFY_TOKEN` (recommended on Windows, where Kapici cannot check the config file's permissions); moving to a paid ntfy.sh plan or a self-hosted server (`auth-default-access: deny-all`, a write-only user and `ntfy token add` for Kapıcı, Tailscale instead of opening ports, iOS `upstream-base-url: "https://ntfy.sh"`, which forwards only a message id and a topic hash); turning notifications off (remove `[notify]` or `--no-notify`).
- [ ] **Step 2: Write `docs/tr/bildirimler.md`**, the same content in Turkish, with language links between the two, as in `docs/ethical-use.md`.
- [ ] **Step 3: Update `README.md` / `README.tr.md`.** Mark the ntfy feature as available and link the guide.
- [ ] **Step 4: Run** `pytest && ruff check .` (sanity). Check every relative link in the new docs resolves (`ls` each target).
- [ ] **Step 5: Commit** `Document ntfy notifications`, push `feat/notify` and open the PR. The PR description must include the rollback note: "no schema change; remove `[notify]` or revert the merge commit".
