# Install Kapici

[Türkçe](tr/kurulum.md)

You need Windows 10/11 or Linux, and Python 3.12 or newer. Every change to Kapici is tested with Python 3.12 to 3.15. Use Kapici only on networks you own or have permission to scan; see [ethical-use.md](ethical-use.md).

Kapici goes into a folder of its own (a Python "virtual environment"), so it does not mix with other programs.

## Windows

1. Install Python and Npcap as described in steps 1 and 2 of [windows.md](windows.md).
2. Open PowerShell and check that the folder is free. The answer must be `False`:

```powershell
Test-Path "$HOME\kapici"
```

   If it is `True`, you have a folder of that name already, perhaps a copy of the source code. Use another name, such as `kapici-app`, in all commands below.

3. Install Kapici:

```powershell
py -m venv "$HOME\kapici"
~\kapici\Scripts\pip install kapici
~\kapici\Scripts\kapici version
```

The guides write only `kapici`. On Windows, type `~\kapici\Scripts\kapici` instead. Or run this once in each new PowerShell window, after which `kapici` is enough:

```powershell
~\kapici\Scripts\Activate.ps1
```

If PowerShell refuses to run scripts, keep the full path. There is no need to loosen that setting for Kapici.

## Linux

Check the Python version first. It must be 3.12 or higher; on an older system, use a newer release of your distribution:

```bash
python3 --version
```

Then install Kapici:

```bash
sudo python3 -m venv /opt/kapici
sudo /opt/kapici/bin/pip install kapici
sudo ln -s /opt/kapici/bin/kapici /usr/local/bin/kapici
sudo kapici version
```

- Debian and Ubuntu may ask for `sudo apt install python3-venv` first.
- If `sudo kapici` is not found, your system does not search `/usr/local/bin` with `sudo`. Write `sudo /opt/kapici/bin/kapici` instead.
- If `kapici` works only with `sudo`, your system creates folders that others cannot read. Run `sudo chmod -R a+rX /opt/kapici`.
- The folder belongs to root on purpose. Scans run with `sudo`; if the program were in your home folder, any other program of yours could change what runs as root.

## First scan

Be at home, on your own network. On Linux:

```bash
sudo kapici scan
```

On Windows:

```powershell
~\kapici\Scripts\kapici scan
```

The first saved scan records your home network and your devices. Check that the router address it shows is your router's. After that you can set up [notifications](notifications.md) and [scheduled scans](scheduled-scans.md).

## Update

Save the inventory first. On Windows:

```powershell
~\kapici\Scripts\kapici backup
~\kapici\Scripts\pip install --upgrade kapici
```

On Linux (use `sudo kapici backup` if your inventory belongs to root):

```bash
kapici backup
sudo /opt/kapici/bin/pip install --upgrade kapici
```

The inventory, the settings and the schedule stay. The [changelog](../CHANGELOG.md) says what is new.

If you remove or replace the Python version that Kapici was installed with, Kapici stops working. Delete the program folder as described below, install Kapici again and run `kapici schedule install` again (see the note about `--every` [below](#from-a-copy-of-the-source-code)). Your data is not in that folder.

## Remove

Turn off scheduled scans first. On Windows:

```powershell
~\kapici\Scripts\kapici schedule remove
```

On Linux:

```bash
sudo kapici schedule remove
```

**Go on only if it says that the scheduled scans were removed or are not set up.** Then delete the program. On Windows, use the folder you installed Kapici into. The command deletes it only if it is a virtual environment, so a copy of the source code is safe:

```powershell
if (Test-Path "$HOME\kapici\pyvenv.cfg") { Remove-Item -Recurse "$HOME\kapici" }
```

On Linux:

```bash
sudo rm /usr/local/bin/kapici
sudo rm -r /opt/kapici
```

Your inventory and settings are still there, in case you come back. **To delete them too**, remove these folders yourself. This deletes the device list, the names and the backups next to it, and cannot be undone:

- Windows: `%LOCALAPPDATA%\kapici` and `%APPDATA%\kapici`
- Linux: `~/.local/share/kapici` and `~/.config/kapici`; after scans with `sudo` also the same folders below `/root`; and `/var/cache/kapici`, the cache of scheduled scans

## From a copy of the source code

If you ran Kapici from a clone of the repository until now, install it as above, into a **different** folder. It finds your inventory and settings by itself. Then run `kapici schedule install` from the new place (with `sudo` on Linux): until you do, the schedule still starts the old copy. If you had chosen another interval, add it again, for example `--every 60`; without it, Kapici scans every 15 minutes.

Before you delete the old folder, run `kapici schedule status` (without `sudo`). It must not say `Warning: scans use another installation of Kapici`.
