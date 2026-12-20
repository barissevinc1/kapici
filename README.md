# Kapici

**English** | [Türkçe](README.tr.md)

Kapici (from Turkish *kapıcı*, "doorkeeper") scans **your own** home network on a schedule, keeps an inventory of the devices it sees, and alerts you when a device it has never seen before joins.

> **Status:** early development. `kapici scan` lists the devices on your network and records them in an inventory; new devices can be pushed to your phone via ntfy.

## Use it only on your own network

Kapici is meant only for networks you own or have explicit permission to scan. Scanning other people's networks without permission is illegal in many countries. The tool enforces this boundary in code:

- Only private IP ranges (RFC 1918: 10/8, 172.16/12, 192.168/16) are scanned.
- Only ARP is used: no port scanning, no traffic sniffing, no interfering with devices.
- Data stays on your machine. There is no telemetry.

See [docs/ethical-use.md](docs/ethical-use.md).

## Usage

```bash
# Detect the local network automatically and scan it
sudo kapici scan

# Or name the network yourself
sudo kapici scan --network 192.168.1.0/24
```

ARP scanning needs raw socket access, so for now `kapici scan` runs with `sudo`. A setup that runs without root, with only the `CAP_NET_RAW` capability, will come with the systemd service (planned for week 7). Avoid running `setcap` on your system-wide Python: that would give every Python script on the machine raw socket access.

Each scan is saved to a local inventory (`~/.local/share/kapici/kapici.db`, readable only by you; with `sudo` it lives in root's home). The first scan that finds devices becomes your starting inventory and raises no alerts. After that, `kapici scan` marks devices as `NEW`, `BACK` (away for more than 24 hours) or `IP CHANGED`. Use `--no-save` to scan without recording anything, and `kapici devices` to list everything Kapici has seen. Individual sightings are deleted after 30 days.

For each device Kapici also shows the manufacturer (from the offline OUI database that ships with Scapy) and the hostname (reverse DNS, asked of the DNS server your computer already uses; turn it off with `--no-resolve`). Phones and laptops often use a random "private" MAC address: these are marked `(random MAC)`, and such a device may show up as `NEW` again when its address changes.

Kapici refuses public networks and anything larger than a /24 (use `--allow-large` for up to a /16).

### Notifications

Kapici can push a notification to your phone through [ntfy](https://ntfy.sh) when a new device joins. Settings come from environment variables only (never from command-line options, which other users on the machine can see). Type them with `read -rs` so they stay out of your shell history and off the screen:

```bash
read -rs KAPICI_NTFY_URL && export KAPICI_NTFY_URL       # e.g. https://ntfy.sh/a-long-random-topic
read -rs KAPICI_NTFY_TOKEN && export KAPICI_NTFY_TOKEN   # only if your ntfy server needs a token
sudo --preserve-env=KAPICI_NTFY_URL,KAPICI_NTFY_TOKEN kapici notify-test
sudo --preserve-env=KAPICI_NTFY_URL,KAPICI_NTFY_TOKEN kapici scan
```

- On the public ntfy.sh server anyone who knows the topic name can read it, so use a long random name, or better, your own ntfy server with an access token.
- `https` is required, except for an ntfy server on your own network.
- Only `new` devices are reported by default; use `--notify-on new,back,ip_changed` for more, or `--notify-on ""` for none. Trusted devices are never reported.
- Each event is sent once. If sending fails, the scan still succeeds and the event is retried on the next scan for up to 24 hours.
- `sudo` drops environment variables, hence `--preserve-env`. A configuration file will replace this later.

## Planned features (v0.1)

- ARP scan of the local subnet
- Device inventory (MAC, IP, vendor, first/last seen) in SQLite
- Notification via ntfy when a new device joins
- Friendly names for known devices
- CSV/JSON export and backups
- English and Turkish user interface

## Development

### In GitHub Codespaces

Open the repository on GitHub and choose **Code → Codespaces → Create codespace on main**. The container installs Python 3.12 and the development tools by itself. When it is ready, run `pytest`, `ruff check .` and `mypy` in the terminal.

A codespace runs in the cloud, not on your home network, so it cannot scan your devices. Run real scans on your own machine. Stop the codespace when you are done so it does not use your free quota.

### On your own machine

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
