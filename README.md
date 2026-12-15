# Kapici

**English** | [Türkçe](README.tr.md)

Kapici (from Turkish *kapıcı*, "doorkeeper") scans **your own** home network on a schedule, keeps an inventory of the devices it sees, and alerts you when a device it has never seen before joins.

> **Status:** early development (v0.0.1). It does not scan yet.

## Use it only on your own network

Kapici is meant only for networks you own or have explicit permission to scan. Scanning other people's networks without permission is illegal in many countries. The tool enforces this boundary in code:

- Only private IP ranges (RFC 1918: 10/8, 172.16/12, 192.168/16) are scanned.
- Only ARP is used: no port scanning, no traffic sniffing, no interfering with devices.
- Data stays on your machine. There is no telemetry.

See [docs/ethical-use.md](docs/ethical-use.md).

## Planned features (v0.1)

- ARP scan of the local subnet
- Device inventory (MAC, IP, vendor, first/last seen) in SQLite
- Notification via ntfy when a new device joins
- Friendly names for known devices
- CSV/JSON export and backups
- English and Turkish user interface

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
mypy
```

Contributions are welcome in English or Turkish. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
