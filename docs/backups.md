# Backups and exports

[Türkçe](tr/yedekleme.md)

On Windows, write `.venv\Scripts\kapici` instead of `kapici` in the commands below, unless the virtual environment is active. On Linux, use `sudo` if you scan with `sudo`; if you use scheduled scans, use your own account. Files written with `sudo` belong to root.

## Make a backup

```bash
kapici backup
```

This saves your devices, their names, the scan history and the home network to the `backups` folder next to the inventory, and prints the full path. It is safe while a scan is running. An existing file is never overwritten, and old backups are never deleted.

A backup on the same disk does not help when that disk fails. Now and then, save one somewhere else, by naming a folder that exists or a new file:

```powershell
# Windows: E: is a USB drive
kapici backup E:\
```

```bash
# Linux
kapici backup /media/usb
```

**Not included:** your notification settings, because the ntfy topic and token are secrets, and the log and state of scheduled scans.

**Backups are not encrypted.** Anyone who can read the file sees your devices and their MAC addresses. A USB drive usually has no protection of its own, and a synchronised folder (OneDrive, Dropbox) sends the file to that service.

## Go back to a backup

```bash
kapici restore FILE
```

Kapici checks the file, shows your current inventory and the backup side by side, and asks before it changes anything. It saves the current inventory first and ends with the command that undoes the restore. A damaged or foreign file is refused. If a scan is running, Kapici waits a few seconds and then gives up without changing anything.

If your current inventory is damaged, Kapici keeps it as a file in the `backups` folder and puts the backup in its place.

Afterwards:

- Devices first seen after the backup was made show up as `NEW` again, and are notified.
- Notifications that were waiting when the backup was made are not sent.
- The home network is the one from the backup. If you have replaced your router since, run `kapici home forget` and scan at home.

## Move to another computer

1. On the old computer, run `kapici backup` with a USB drive as the destination.
2. Install Kapici on the new one and run `kapici restore FILE`.
3. Set up notifications again with `kapici notify init`. It makes a new topic, so subscribe to it in the ntfy app.
4. If you want scheduled scans, run `kapici schedule install`.

## Export the device list

```powershell
# Windows
kapici export "$HOME\devices.csv"
```

```bash
# Linux
kapici export ~/devices.csv
```

The extension decides the format: `.csv` or `.json`. Kapici asks before it overwrites a file.

- **Excel shows everything in one column?** Excel expects a semicolon in some languages, Turkish and German among them. Add `--separator ";"`.
- **A `'` in front of a value?** A device chooses its own hostname, and could choose one that a spreadsheet runs as a formula. In CSV files Kapici puts a `'` in front of such text. JSON files hold the text unchanged.
- An export cannot be restored. Use `kapici backup` for that.

An export holds personal data. Remove MAC addresses and names before you share it, and delete it when you no longer need it.
