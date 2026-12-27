# Kapici

**English** | [Türkçe](https://github.com/barissevinc1/kapici/blob/main/README.tr.md)

Kapici (from Turkish *kapıcı*, "doorkeeper") scans **your own** home network on a schedule, keeps an inventory of the devices it sees, and alerts you when a device it has never seen before joins.

## Install

Kapici runs on Windows 10/11 and Linux, with Python 3.12 or newer. On Windows it also needs Npcap.

```bash
# Linux
sudo python3 -m venv /opt/kapici
sudo /opt/kapici/bin/pip install kapici
sudo ln -s /opt/kapici/bin/kapici /usr/local/bin/kapici
```

For Windows, and for updating and removing Kapici, follow [docs/install.md](https://github.com/barissevinc1/kapici/blob/main/docs/install.md).

## Features

- Finds the devices on your network with ARP, and remembers them in a local inventory: MAC and IP address, manufacturer, hostname, first and last seen
- Tells you on your phone when a new device joins ([notifications](https://github.com/barissevinc1/kapici/blob/main/docs/notifications.md) through ntfy)
- Scans by itself while your computer is on ([scheduled scans](https://github.com/barissevinc1/kapici/blob/main/docs/scheduled-scans.md))
- Scans only your home network, even if you take your laptop elsewhere
- Names for the devices you know, [backups and CSV/JSON export](https://github.com/barissevinc1/kapici/blob/main/docs/backups.md)
- Speaks English and Turkish

## Use it only on your own network

Kapici is meant only for networks you own or have explicit permission to scan. Scanning other people's networks without permission is illegal in many countries. The tool enforces this boundary in code:

- Only private IP ranges (RFC 1918: 10/8, 172.16/12, 192.168/16) are scanned.
- Only ARP is used: no port scanning, no traffic sniffing, no interfering with devices.
- Data stays on your machine, unless you turn on notifications: those send the IP address and manufacturer of new devices to the ntfy server you choose. There is no telemetry.

See [docs/ethical-use.md](https://github.com/barissevinc1/kapici/blob/main/docs/ethical-use.md).

## Usage

The `sudo` below is for Linux. On Windows, leave it out and write `~\kapici\Scripts\kapici` instead of `kapici`; see [docs/windows.md](https://github.com/barissevinc1/kapici/blob/main/docs/windows.md).

```bash
# Detect the local network automatically and scan it
sudo kapici scan

# Or name the network yourself
sudo kapici scan --network 192.168.1.0/24
```

ARP scanning needs raw socket access, so `kapici scan` runs with `sudo`. Scheduled scans do not run as root: their systemd service has only the `CAP_NET_RAW` capability. Avoid running `setcap` on your system-wide Python: that would give every Python script on the machine raw socket access.

Each scan is saved to a local inventory (`~/.local/share/kapici/kapici.db`, readable only by you; with `sudo` it lives in root's home). The first scan that finds devices becomes your starting inventory and raises no alerts. After that, `kapici scan` marks devices as `NEW`, `BACK` (away for more than 24 hours) or `IP CHANGED`. Use `--no-save` to scan without recording anything, and `kapici devices` to list everything Kapici has seen. Individual sightings are deleted after 30 days.

For each device Kapici also shows the manufacturer (from the offline OUI database that ships with Scapy) and the hostname (reverse DNS, asked of the DNS server your computer already uses; turn it off with `--no-resolve`). Phones and laptops often use a random "private" MAC address: these are marked `(random MAC)`, and such a device may show up as `NEW` again when its address changes.

Give your devices names, so that you recognise them in the lists:

```bash
kapici name set 192.168.1.23 "Living room TV"
kapici name remove "Living room TV"
```

You can pick a device by IP address, MAC address or its current name. If more than one matches, Kapici changes nothing and lists them. When a phone shows up as `NEW` because its random address changed, give the new entry the same name. A name never silences an alert. On Linux, use `sudo` here if you scan with `sudo`; if you use scheduled scans, use your own account.

Kapici refuses public networks and anything larger than a /24 (use `--allow-large` for up to a /16).

Kapici is also locked to your home network. The first saved scan records the network and your router's IP and MAC address. After that, Kapici scans nothing when it is on a different network (a café, an office): it stops with a message and exit code 5. This matters on a laptop, where a scheduled scan would otherwise sweep whatever network you are on. `kapici home` shows the recorded home network. If you replace your router, run `kapici home forget` and scan again; your device inventory is kept.

To get a push notification on your phone when a new device joins, run `kapici notify init` and follow [docs/notifications.md](https://github.com/barissevinc1/kapici/blob/main/docs/notifications.md).

To scan every 15 minutes without thinking about it, run `kapici schedule install` (with `sudo` on Linux) after your first scan. See [docs/scheduled-scans.md](https://github.com/barissevinc1/kapici/blob/main/docs/scheduled-scans.md).

Save the inventory with `kapici backup`, go back with `kapici restore FILE`, and write the device list to a spreadsheet file with `kapici export devices.csv`. See [docs/backups.md](https://github.com/barissevinc1/kapici/blob/main/docs/backups.md).

Small things that do not work well yet are listed in [docs/known-limits.md](https://github.com/barissevinc1/kapici/blob/main/docs/known-limits.md).

### Language

Kapici speaks English or Turkish, following the language of your system. To choose one yourself, run `kapici language en` or `kapici language tr`; `kapici language auto` follows the system again. The choice also applies to notifications and scheduled scans. On Linux, commands with `sudo` have their own setting: `sudo kapici language en`.

For a single run, set the environment variable `KAPICI_LANG` to `en` or `tr`. A few messages come from the Typer library, Windows or SQLite and are not translated. The log of the scheduled scans is always in English.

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

Contributions are welcome in English or Turkish. See [CONTRIBUTING.md](https://github.com/barissevinc1/kapici/blob/main/CONTRIBUTING.md).

## License

[MIT](https://github.com/barissevinc1/kapici/blob/main/LICENSE)
