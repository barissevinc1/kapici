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
  - **Off:** Kapici works from a normal terminal. Scheduled scans need this.

## 3. Install Kapici

Open PowerShell in the folder where you cloned the repository:

```powershell
py -m venv .venv
.venv\Scripts\pip install -e .
.venv\Scripts\kapici scan
```

If Kapici says it needs Npcap, check step 2. If you chose admin-only mode, open PowerShell with **Run as administrator** and run the command again.

## If your security software reacts

Antivirus and endpoint-protection software (Kaspersky, for example) may flag Kapici the first time it runs. Two things are behind this, and neither means Kapici is malware:

- **An unknown program.** `kapici.exe` in `.venv\Scripts` is a small launcher that pip creates while installing. It is unsigned and unique to your computer, so reputation services have never seen it. Kaspersky, for example, puts it in a "Low Restricted" group with the reason "trust group cannot be determined". `python.exe` itself is signed by the Python Software Foundation and is normally trusted.
- **Network scanning.** Kapici sends an ARP request to every address on your network, a few milliseconds apart. Some products recognise this pattern as a network scan.

What we recommend:

- If Kapici still works, leave the restriction in place. Kapici does not need the rights it takes away, and it keeps protecting you from other unknown programs. Do not move `kapici.exe` to a trusted group.
- You can run Kapici through the signed Python instead of the launcher. It does exactly the same thing: `.venv\Scripts\python.exe -m kapici scan`.
- If you must add an exception, keep it narrow: only `.venv\Scripts\python.exe` of this folder, and only for the detection you saw. Never exclude Python as a whole or an entire folder, because that hides every Python script from your security software.
- Before allowing anything, read the detection name. An informational "restricted group" or "network scan" event is what is described above. Anything else (a named threat in a file you did not expect) deserves a closer look before you allow it.

## Where your data lives

The inventory is stored in `%LOCALAPPDATA%\kapici\kapici.db`. This folder is inside your user profile: by default only you, SYSTEM and Administrators can read it. On Linux Kapici also sets owner-only file permissions; on Windows it relies on these profile permissions instead.

## Check the home-network lock

1. At home, run `.venv\Scripts\kapici scan`. It should print `Home network saved: …, router …`. Check that the router address is your router's.
2. Run it again: it should scan without warnings.
3. `.venv\Scripts\kapici home` shows the recorded home network.
4. Connect the laptop to your phone's hotspot and scan again. Kapici should stop with `Not on your home network` and list nothing.

If you paste output anywhere, hide the MAC addresses first: they count as personal data.

## Scheduled scans

After your first scan at home, run this in a normal PowerShell:

```powershell
.venv\Scripts\kapici schedule install
```

Kapici then scans every 15 minutes while you are signed in, without opening a window. This needs Npcap **without** the "Administrators only" restriction (step 2). See [scheduled-scans.md](scheduled-scans.md).
