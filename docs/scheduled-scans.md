# Scheduled scans

[Türkçe](tr/zamanlanmis-tarama.md)

Kapici can scan by itself while your computer is on. It uses the scheduler your system already has: Task Scheduler on Windows, systemd on Linux. Nothing of Kapici stays running between scans.

## Set it up

1. Run a normal scan at home first, so that Kapici knows your home network. Scheduled scans only ever scan that network, and never record a new one.
2. If you want notifications, run `kapici notify init` (see [notifications.md](notifications.md)).
3. Install the schedule:

```powershell
# Windows, in a normal PowerShell (not as administrator)
.venv\Scripts\kapici schedule install
```

```bash
# Linux, from your own account
sudo .venv/bin/kapici schedule install
```

Kapici scans every 15 minutes. Choose another interval, from 5 to 1440 minutes, with `--every`: `kapici schedule install --every 60`. Run the command again at any time to change it.

## Check it

`kapici schedule status` (without `sudo`) shows the interval, the last run, the last successful scan, and whether alerts are possible. The exit code is 0 when all is well and 7 when the schedule is missing, turned off, cannot start, or has failed three times in a row.

- **"Scheduled scans are turned off"**: someone disabled the task or timer, or a program did. `kapici schedule install` (with `sudo` on Linux) turns it on again.
- **"Longer ago than expected"**: the last run is more than three intervals ago. That is normal after the computer was off or asleep. If it was on all the time, run `kapici schedule install` again.

A short log is kept next to the inventory, in `schedule.log`. It holds times, results and device counts, but no addresses.

## When scans keep failing

After three failed scans in a row, Kapici sends one notification: "Kapici has stopped scanning". The next one comes only if scans work again and then fail again. This needs notifications to be set up; without them, only `kapici schedule status` tells you.

Common causes:

- **Kapici is not able to send packets (Windows).** Npcap is missing, or was installed for administrators only. Reinstall Npcap without that restriction. Do not run the scheduled task as administrator instead.
- **The router did not answer.** The network was down, or a VPN has taken over the connection.

## What you should know

- Scans run only while the computer is on. On Windows you must also be signed in; a locked screen is fine.
- Being away from home is not a failure, so there is no alert for it. **If you replace your router**, Kapici also thinks it is away: run `kapici home forget` and then a normal scan. `kapici schedule status` shows how old the last successful scan is.
- A VPN that takes over your connection makes scans stop with "not on the home network" or "the router did not answer".
- If you move or delete the folder Kapici is installed in, scans can no longer start, and Kapici cannot send an alert about it. `kapici schedule status`, run from the new place, tells you. Run `kapici schedule install` again after moving.

## Linux details

The service runs as the account you used `sudo` from, never as root. It has one extra right, `CAP_NET_RAW`, and can write only to Kapici's own data folder and a cache.

- `sudo kapici scan` keeps its inventory in root's home, where the service cannot read it. If your own account has no inventory yet, or an empty one, `schedule install` offers to copy root's inventory and notification settings to you. Root's copy stays as a backup.
- After that, `sudo kapici scan` would still use root's copy. To start a scan by hand, use `sudo systemctl start kapici-scan.service` instead, and `kapici devices` to see the result.
- After `kapici home forget`, or if you replaced your router, record the new home in your own inventory: `sudo kapici scan --db ~/.local/share/kapici/kapici.db`.
- The service does not see environment variables such as `KAPICI_NTFY_TOKEN` or a custom `XDG_DATA_HOME`. Put the token in the config file.
- The Linux service has not been tried on real hardware yet. Reports are welcome.

## Remove it

`kapici schedule remove` (with `sudo` on Linux) removes the schedule, its log and its state. The inventory, the home network and your settings stay.

If Kapici itself is already gone, remove the schedule by hand:

- Windows: open Task Scheduler and delete the task whose name starts with "Kapici scan".
- Linux:

```bash
sudo systemctl disable --now kapici-scan.timer
sudo rm /etc/systemd/system/kapici-scan.service /etc/systemd/system/kapici-scan.timer
sudo systemctl daemon-reload
```
