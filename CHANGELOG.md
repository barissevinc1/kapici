# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- `kapici schedule status` says when the schedule is turned off (exit code 7) and when the last run is older than expected.
- A data folder that cannot be read, or a file named `backups` in it, ends in a clear message instead of a Python traceback or "already exists".
- On Windows, `*`, `?`, `~`, `$X` and `%X%` in device names stay as typed (`~` and variables still work in paths); redirected output shows `...` instead of `?` for `…`; and Kapici no longer hangs when a folder refuses new files.
- The ntfy topic is hidden like the token if the settings end up in an error report. `kapici notify test` warns if other users can read the config file (Linux).
- `--db` with the path of a folder, or of a file that is no inventory, no longer changes the permissions of that folder or file. On Linux a folder could not be opened any more afterwards.

### Added
- Turkish interface: messages, help, questions and notifications. **On a Turkish system Kapici now speaks Turkish; `kapici language en` goes back to English.** `KAPICI_LANG` sets the language of a single run.
- `kapici backup` saves the inventory, also while a scan is running. `kapici restore` checks a backup, saves the current inventory and goes back. Notification settings are not part of a backup.
- `kapici export` writes the device list as CSV or JSON. Text that a spreadsheet would run as a formula is neutralised in CSV.
- Device names: `kapici name set` and `kapici name remove`. Shown by `kapici scan` and `kapici devices`, and in notifications only with `detail = "full"`.
- Scheduled scans: `kapici schedule install`, `status` and `remove`, through Windows Task Scheduler or a systemd timer. They run without administrator or root rights, scan only the recorded home network, and never record a new one.
- One push notification when three scheduled scans in a row have failed.
- Push notifications through ntfy for new devices: `kapici notify init` and `kapici notify test`.
- Windows 10/11 support, through Npcap.
- Home-network lock: Kapici scans only the network recorded by the first saved scan. `kapici home` shows it and `kapici home forget` clears it.
- Device details: manufacturer from Scapy's offline OUI database, hostname via reverse DNS (`--no-resolve` to turn off, 3-second limit per scan) and a flag for random (locally administered) MAC addresses. Shown by `kapici scan` and `kapici devices`, and stored in the inventory.
- Hostnames are cleaned of control characters before they are printed or stored.
- Device inventory in SQLite (`~/.local/share/kapici/kapici.db`, owner-only permissions) with schema versioning and an automatic backup before schema upgrades.
- `kapici scan` saves each scan and marks devices as NEW, BACK or IP CHANGED; the first scan that finds devices is a silent baseline. `--no-save` skips recording.
- `kapici devices` lists every known device.
- Sightings older than 30 days are deleted.
- `kapici scan`: ARP scan of the local network, with automatic network detection.
- Safety boundary: only private (RFC 1918) IPv4 networks, at most /24 unless `--allow-large` (hard limit /16).
- Output redirected to a file or another program on Windows uses the encoding of the console, so that PowerShell shows letters such as `ş` correctly.
- Project skeleton: package layout, `kapici version` command, tests, CI.
- Documentation in English and Turkish.
- Dev container for GitHub Codespaces (Python 3.12, ruff, mypy, pytest).
