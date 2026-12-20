# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Push notifications through ntfy for new devices (`--notify-on` for `back` and `ip_changed`). URL and token are read only from `KAPICI_NTFY_URL` / `KAPICI_NTFY_TOKEN`; `https` is required except for a server on your own network. Each event is sent once, failures are retried on the next scan for up to 24 hours, and trusted devices are never reported.
- `kapici notify-test` sends a test notification.
- Device details: manufacturer from Scapy's offline OUI database, hostname via reverse DNS (`--no-resolve` to turn off, 3-second limit per scan) and a flag for random (locally administered) MAC addresses. Shown by `kapici scan` and `kapici devices`, and stored in the inventory.
- Hostnames are cleaned of control characters before they are printed or stored.
- Device inventory in SQLite (`~/.local/share/kapici/kapici.db`, owner-only permissions) with schema versioning and an automatic backup before schema upgrades.
- `kapici scan` saves each scan and marks devices as NEW, BACK or IP CHANGED; the first scan that finds devices is a silent baseline. `--no-save` skips recording.
- `kapici devices` lists every known device.
- Sightings older than 30 days are deleted.
- `kapici scan`: ARP scan of the local network, with automatic network detection.
- Safety boundary: only private (RFC 1918) IPv4 networks, at most /24 unless `--allow-large` (hard limit /16).
- Project skeleton: package layout, `kapici version` command, tests, CI.
- Documentation in English and Turkish.
- Dev container for GitHub Codespaces (Python 3.12, ruff, mypy, pytest).
