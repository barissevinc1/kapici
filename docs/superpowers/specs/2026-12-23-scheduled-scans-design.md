# Scheduled scans: design

Date: 2026-12-23 · Status: approach approved in conversation, document awaiting approval · Roadmap: week 7

## Intent

Kapıcı should scan by itself while the computer is on, so the owner hears about a new device
without remembering to run anything. The owner's computer is a Windows desktop that is not always
on. Linux stays supported for other users and a possible Raspberry Pi.

Nobody watches a scheduled scan. That makes two things matter more than in a manual scan: it must
never widen what Kapıcı is allowed to scan, and it must not fail silently, because "no
notification" would then be read as "no new device".

## Goals

- `kapici schedule install | status | remove` on Windows 10/11 and on Linux with systemd.
- A scan every 15 minutes by default; `--every MINUTES` accepts 5 to 1440.
- Least privilege. Windows: the user's own account, no administrator rights, no stored password.
  Linux: the user's own account plus `CAP_NET_RAW` only, never root.
- No window appears on Windows.
- After 3 failed scans in a row, one push notification says that scanning has stopped.
- Removing the schedule leaves the inventory, the home network and the settings untouched.

## Non-goals

- Scanning while the computer is off or, on Windows, while the user is signed out.
- A long-running Kapıcı process.
- Linux without systemd, and macOS.
- An alert for "not at home for a long time" (see Known limits).

## Anti-goals

- A scheduled scan records a new home network, or sweeps any network but the recorded one.
- Repeated failure alerts, or an alert because a laptop is away from home.
- Root runs code, or writes files, that an ordinary user controls.
- MAC addresses, IP addresses, the ntfy topic or the token end up in the log.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A** | **The operating system's scheduler, set up by a Kapıcı command** | Nothing runs between scans and the system handles restarts and overlap. Two small platform back ends. **Chosen.** |
| B | A permanent `kapici watch` process | One code path, but it needs its own autostart, and a crash goes unnoticed. |
| C | Documentation only | No code, but easy to set up wrongly or with too many rights. |

## The scheduled scan

The scheduler runs `scan --scheduled`. The option is hidden from `--help` and differs from a
manual scan as follows:

- **It needs a recorded home network and never records one.** Today the first saved scan without a
  recorded home makes the current network home, so after `kapici home forget` a scheduled scan
  could silently adopt someone else's network. With `--scheduled` and no home, it stops before
  sending anything.
- **It scans the recorded home network**, not whatever is detected. A home up to /16, once accepted
  with `--allow-large`, keeps working. The router check runs first, as always.
- `--scheduled` cannot be combined with `--network`, `--interface`, `--no-save` or `--db`.
- It works without a console (`sys.stdout` and `sys.stderr` are `None` under `pythonw.exe`).
- It updates the state file and writes one log line, whatever happens, including on an unexpected
  exception.

**Results**

| Result | Existing exit code | Failure count |
|---|---|---|
| Scan completed | 0 | reset to 0 |
| Not on the home network | 5 | unchanged |
| No router or no answer from it | 2 | +1 |
| Packets cannot be sent (Npcap missing, no rights) | 3 | +1 |
| Inventory cannot be opened or written | 4 | +1 |
| No home network recorded | 2 | +1 |
| Unexpected error | 1 | +1 |

A failed new-device notification does not make the scan a failure. It is retried as today.

## State and log

Two files next to the inventory (0600 on Linux, profile permissions on Windows):

- `schedule-state.json`: last run, last result, last successful scan, failures in a row, and
  whether the alert was sent. It is written to a temporary file and then renamed. A missing or
  damaged file counts as empty state. It is not in the database, because an unreadable database is
  one of the failures it must record. So the schema does not change.
- `schedule.log`: one line per run with time, result and device count, for example
  `2026-12-23 14:15 ok 12 devices`. Failures use a fixed text per result; an unexpected error adds
  only its type name. At most about 256 KB, plus one older file.

## The "scanning has stopped" alert

- Sent when the failure count reaches 3 and no alert has been sent since the last successful scan.
- Uses the existing ntfy settings, whatever `events` contains. Without a `[notify]` section
  nothing is sent, and `schedule status` and `schedule install` say so.
- Title `Kapici has stopped scanning`. The body is the fixed text for the last result plus "Run
  `kapici schedule status`." No addresses or device names, at either detail level.
- Marked as sent only when ntfy accepted it. Otherwise the next failed run tries again, which also
  covers a failure caused by having no network.
- The next successful scan clears the failure count and the mark. There is no "working again"
  message.

## Commands

**`kapici schedule install [--every MINUTES]`** refuses if no home network is recorded and tells
the user to run a scan first. It shows the home network and the interval, installs the job (or
updates an existing one), starts one run at once, and points to `schedule status`.

**`kapici schedule status`** shows whether the job is installed, its interval, the last run and its
result, the last successful scan, failures in a row, and whether alerts are possible. Exit code 0
when installed and the failure count is below 3, otherwise 7.

**`kapici schedule remove`** removes the job, the state file and the log. If nothing is installed
it says so and exits 0.

Exit code 7 also covers a failed install or removal.

## Windows

- A Task Scheduler task per user, registered from an XML definition with `schtasks.exe`, called by
  its full path in the system folder and without a shell.
- Runs as the current user with an interactive token and least privilege: no password is stored and
  no elevation is requested. It runs while the user is signed in, also when the screen is locked.
- Program: `pythonw.exe` of the environment Kapıcı is installed in, with `-P -m kapici scan
  --scheduled`. `pythonw.exe` opens no window. `-P` keeps the working directory off Python's import
  path, so a file planted there cannot be loaded.
- A time trigger with endless repetition. A sign-in trigger is avoided because creating one may
  need administrator rights.
- Set explicitly, because the defaults do not fit: start and continue on battery, start as soon as
  possible after a missed time, do not start a second instance, stop a run after 10 minutes.
- If Npcap was installed in admin-only mode, scans fail with exit code 3. The guide explains that
  the answer is to reinstall Npcap without that restriction, not to run the task elevated.

## Linux

- `/etc/systemd/system/kapici-scan.service` (oneshot) and `kapici-scan.timer`. Installing and
  removing need `sudo`. `status` does not.
- The service runs with `User=` set to the user who called `sudo`. It refuses to install for root.
  `AmbientCapabilities=` and `CapabilityBoundingSet=` hold only `CAP_NET_RAW`, with
  `NoNewPrivileges=yes`, a read-only file system except for Kapıcı's data folder, and a 10 minute
  limit.
- The Python environment must be readable by that user; otherwise the install is refused.
- **Moving from `sudo kapici scan`.** Today that inventory and its settings live in root's home,
  where the service cannot read them. If root has an inventory and the user has none, install asks
  whether to copy inventory and settings to the user. The originals stay as the backup. If the user
  already has an inventory, it is kept and nothing is copied.
- Root never writes into the user's home. The copy is written by a process that has already switched
  to that user, so a planted symbolic link cannot redirect a root write.
- Afterwards, `sudo kapici scan` would still use root's copy. The guide says to start a scan by hand
  with `sudo systemctl start kapici-scan.service` instead.

## Known limits (documented for users)

- Being away from home is not a failure. As a result, a **replaced router** also stops scans without
  an alert until `kapici home forget` and a new scan. `schedule status` shows how old the last
  successful scan is.
- A VPN that takes over the default route makes scans stop as "not at home" or "no answer".
- Moving or deleting the Python environment breaks the job so early that Kapıcı cannot send an
  alert. `schedule status` compares the installed path with the current one and says so.

## Rollback

`kapici schedule remove`, then revert the merge commit. There is no schema change. Run `remove`
first: older code does not know `--scheduled`, so a leftover job would fail every 15 minutes
(harmless, but noisy). Without the command, the task can be deleted in Task Scheduler, or the two
unit files with `systemctl disable --now kapici-scan.timer`.

## Docs (EN + TR)

`docs/scheduled-scans.md` and `docs/tr/zamanlanmis-tarama.md`; the README pages; the "Scheduled
scans" section of the Windows guide; and a line in the ethical-use guide.

## Testing

- **Unit, on both systems:** never records a home; scans only the recorded network; each row of the
  results table; the alert at exactly 3, not at 4, again after a recovery, retried when ntfy fails,
  never when away; damaged state file; log content and size; running without a console; generated
  task XML and unit files, including paths with spaces and non-ASCII characters. Tests never touch
  the real scheduler.
- **CI:** on the Windows runner, register, query and delete a real task. On the Linux runner, check
  the units with `systemd-analyze verify`. The Windows runner has administrator rights, so it does
  not prove that installing works without them.
- **By the owner on Windows, before merging:** install in a normal PowerShell, no window appears,
  status after two runs, a new device triggers a notification, three failures trigger exactly one
  alert, and remove.
- **Not tested on real hardware:** the Linux service. The docs and the PR say so.

## Left to the builder

- Module layout, help texts, the task name, and the exact timer directives.
- How to detect the job's installed path and interval on each system.
