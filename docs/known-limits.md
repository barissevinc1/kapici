# Known limits

[Türkçe](tr/bilinen-sinirlar.md)

Small things that Kapici does not handle well yet, and what to do about them.

- **A name that starts with `-`** is taken for an option. Put `--` in front of the device: `kapici name set -- 192.168.1.5 "-tv"`.
- **Some combined emoji**, such as a family or a flag of a region, contain invisible characters and are refused in a name. Simple emoji work.
- **An interrupted backup**, for example by switching off the computer, can leave an empty file, and a hidden file named `.kapici-….tmp` next to it. Delete both and run `kapici backup` again: the hidden file can hold a full copy of your inventory, which is personal data. `kapici restore` refuses an empty file and changes nothing.
- **Removing the schedule while a scan is running** can bring `schedule.log` and `schedule-state.json` back when that scan ends. They do no harm; delete them if you like.
- **`sudo -E kapici language`** (Linux) can leave your config file owned by root, so that your own scans cannot read it. Leave out `-E`. To repair it, run `sudo chown -R "$USER" ~/.config/kapici`.
- **Some texts stay English** when Kapici speaks Turkish: "Usage" and messages about wrong options. Errors that come from the operating system or SQLite may be in another language.
