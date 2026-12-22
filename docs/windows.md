# Kapici on Windows

[Türkçe](tr/windows.md)

Kapici runs on Windows 10 and 11. It sends ARP requests through **Npcap**, the packet driver that Nmap and Wireshark also use. Npcap's licence does not let Kapici ship it, so you install it yourself.

## 1. Install Python

Install Python 3.12 or newer from [python.org](https://www.python.org/downloads/windows/). On the first screen of the installer, tick **Add python.exe to PATH**.

## 2. Install Npcap

Download the installer from [npcap.com](https://npcap.com/#download) and run it.

- Turn **off** "Install Npcap in WinPcap API-compatible Mode".
- "Restrict Npcap driver's access to Administrators only" is your choice:
  - **On:** only a terminal opened with **Run as administrator** can send packets. Safer, because other programs running as you cannot use the driver either.
  - **Off:** Kapici works from a normal terminal.

## 3. Install Kapici

Open PowerShell in the folder where you cloned the repository:

```powershell
py -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\kapici scan
```

If Kapici says it needs Npcap, check step 2. If you chose admin-only mode, open PowerShell with **Run as administrator** and run the command again.

## Where your data lives

The inventory is stored in `%LOCALAPPDATA%\kapici\kapici.db`. This folder is inside your user profile: by default only you, SYSTEM and Administrators can read it. On Linux Kapici also sets owner-only file permissions; on Windows it relies on these profile permissions instead.

## Check the home-network lock

1. At home, run `.venv\Scripts\kapici scan`. It should print `Home network saved: …, router …`. Check that the router address is your router's.
2. Run it again: it should scan without warnings.
3. `.venv\Scripts\kapici home` shows the recorded home network.
4. Connect the laptop to your phone's hotspot and scan again. Kapici should stop with `Not on your home network` and list nothing.

If you paste output anywhere, hide the MAC addresses first: they count as personal data.

## Scheduled scans

Scheduled scans (Windows Task Scheduler) come in a later version. For now, run `kapici scan` yourself.
