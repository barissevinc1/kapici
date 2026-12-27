# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - unreleased

The first release, for Windows 10/11 (through Npcap) and Linux.

### Added

**Scanning**
- `kapici scan` finds the devices on your own network with ARP. The network is detected automatically.
- Safety boundary: only private (RFC 1918) IPv4 networks, at most /24 unless `--allow-large` (hard limit /16).
- Home-network lock: Kapici scans only the network recorded by the first saved scan. `kapici home` shows it and `kapici home forget` clears it.
- Device details: manufacturer from Scapy's offline OUI database, hostname via reverse DNS (`--no-resolve` to turn off, 3-second limit per scan) and a flag for random (locally administered) MAC addresses.

**Inventory**
- Each scan is saved in a local SQLite inventory that only your account can read. Devices are marked as NEW, BACK or IP CHANGED; the first scan that finds devices raises no alerts. `--no-save` skips recording. Individual sightings are deleted after 30 days.
- `kapici devices` lists every known device. `kapici name set` and `kapici name remove` give devices names.
- `kapici backup` saves the inventory, also while a scan is running. `kapici restore` checks a backup, saves the current inventory and goes back. Notification settings are not part of a backup.
- `kapici export` writes the device list as CSV or JSON. Text that a spreadsheet would run as a formula is neutralised in CSV.

**Scheduled scans and notifications**
- `kapici schedule install`, `status` and `remove`, through Windows Task Scheduler or a systemd timer. Scheduled scans run without administrator or root rights, scan only the recorded home network, and never record a new one.
- Push notifications through ntfy for new devices: `kapici notify init` and `kapici notify test`. One more notification comes when three scheduled scans in a row have failed.

**Language**
- Messages, help, questions and notifications in English and Turkish, following the language of the system. `kapici language` chooses one, and `KAPICI_LANG` sets it for a single run.
- Documentation in both languages.
