# Backup, restore and export: design

Date: 2026-12-25 · Status: design approved in conversation, document awaiting approval

## Intent

Before anything risky, the owner should be able to save the inventory with one command and return to
it with another. Until now that meant copying the folder by hand, which can catch the database in the
middle of a scan. The owner should also be able to open the device list in a spreadsheet.

## Goals

- `kapici backup`, `kapici restore FILE` and `kapici export FILE`, on Windows and Linux.
- A backup is consistent even while a scan is running.
- A restore can itself be undone.
- Files that Kapıcı writes hold no secrets, and say that they hold personal data.

## Non-goals

- Automatic backups, deleting old ones, and uploading them anywhere.
- Encrypting backups.
- Importing CSV or JSON, or merging two inventories.
- Exporting scan history or events.

## Anti-goals

- A restore loses the inventory that was there before.
- Half a file is left where a good one is expected, or a file is overwritten without asking.
- The ntfy topic or token ends up in a backup or an export.
- Opening an export in a spreadsheet runs something that a device on the network wrote.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A** | **Separate commands on top of SQLite's own backup function** | Safe during a scan; the function is already used before upgrades. **Chosen.** |
| B | Document how to copy the folder | No code, but a copy taken during a scan can be damaged, and restoring by hand is easy to get wrong. |
| C | A backup with every scan | No effort for the owner, but it needs rules for how many to keep. Can be added on top of A later. |

## `kapici backup [DEST] [--db PATH]`

- Without DEST: `backups/kapici-YYYY-MM-DD-HHMMSS.db` (local time) next to the inventory. DEST may be
  an existing folder, which gets a file of that name, or a new file name.
- An existing file is never overwritten.
- It contains devices, names, sightings, scans, events and the home network. It does not contain
  `config.toml`, the scheduled-scan state or the log. The output says that notification settings
  are not included.
- It is written under a temporary name in the same folder and then renamed, with owner-only
  permissions on Linux.
- The output shows the full path and the number of devices.

## `kapici restore FILE [--yes] [--db PATH]`

1. **Check the file** without changing it, working on a private copy. It must be a sound SQLite
   database, have a schema version this Kapıcı knows, and contain exactly the tables and indexes
   Kapıcı creates. Anything else, such as an extra trigger or view, is refused. A backup from an
   older version is upgraded in the copy.
2. **Show and ask:** device count, last scan and home network, for the current inventory and for the
   backup. `--yes` skips the question.
3. **Save the current inventory** as `backups/kapici-before-restore-….db`. If that fails, stop. If
   the current inventory cannot be read, its file is moved there unchanged, because a damaged
   inventory is a main reason to restore. If there is none, this step is skipped.
4. **Replace the contents** in one transaction through SQLite, not by swapping files, because
   Windows refuses to replace a file that another program has open. Waiting for a running scan has a
   time limit; after that nothing is changed and the command says so.
5. **Print** how to undo it: `kapici restore` with the file from step 3.

Consequences, which the output or the guide mentions:

- Notifications that were waiting in the backup are marked as handled, so old news is not sent again.
- Devices first seen after the backup was made show up as `NEW` at the next scan, and are notified.
- The home network comes from the backup. Kapıcı's checks (private ranges only, the router must
  match) apply to it as always.

## `kapici export FILE [--separator CHAR] [--yes] [--db PATH]`

- The format follows the extension, `.csv` or `.json`. Any other is refused.
- One entry per device: name, IP address, MAC address, manufacturer, hostname, random MAC, first
  seen, last seen.
- **CSV:** UTF-8 with a byte order mark, so that Excel shows Turkish letters. The separator is `,` by
  default; `;` and tab are accepted, because Excel in Turkish expects `;`. Times are local.
- **JSON:** `{"exported_at": …, "devices": […]}`, UTF-8, with times in ISO 8601 including the offset.
  `--separator` is refused here.
- **Formulas.** A device chooses its own hostname, so it could send `=HYPERLINK(…)`. In CSV, a text
  value that starts with `=`, `+`, `-`, `@`, tab or carriage return gets a leading `'`. JSON keeps
  the value as it is.
- An existing file is overwritten only after a question, or with `--yes`. It is written under a
  temporary name first, with owner-only permissions on Linux.
- The output says that the file holds personal data.

## Exit codes

0 on success, also when the owner answers "no"; 2 for a missing inventory, a wrong argument or a
backup that is refused; 4 when the inventory cannot be read or written; 8 when the backup or export
file cannot be written.

## Safety and rollback

- Files outside the user's profile, for example on a USB stick, get the permissions of that place.
  The guide says so and advises against shared or synchronised folders.
- The owner runs Kapıcı from the repository folder, so an export could land there and be committed
  by accident. `.gitignore` gets `/*.csv` and `/*.json`, and the examples in the guides write to the
  home folder.
- No schema change and no new dependency.
- Rollback: revert the merge commit. Backups are ordinary inventories that older versions can open
  with `--db`.

## Docs (EN + TR)

A new guide, `docs/backups.md` and `docs/tr/yedekleme.md`: the three commands, what is not included,
moving to another computer, a backup on the same disk not helping when that disk fails, Excel's
separator, and `sudo` on Linux. Also the README pages, the ethical-use guides and the changelog.

## Testing

- **Backup:** consistent during an open write transaction; default name, folder and file as
  destination; never overwrites; nothing left behind when writing fails; no topic or token in it.
- **Restore:** round trip including names and home; saved copy of the old inventory, and undoing with
  it; "no" changes nothing; damaged, foreign, newer, older and tampered files; damaged or missing
  current inventory; a locked inventory gives up in time and changes nothing; no old notifications.
- **Export:** both formats, both separators, Turkish letters, formulas in hostname and name, values
  containing separators and quotes, overwriting only after "yes".
- **By the owner on Windows, before merging:** back up, rename a device, restore, see the old name,
  undo; open a CSV in Excel; a scheduled scan still works afterwards.

## Left to the builder

- Module layout, exact wording, and the time limit for waiting. Python's `Connection.backup` retries
  a locked database without a limit of its own, so the limit has to be added.
