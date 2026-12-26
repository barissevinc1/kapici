# Fixes before v0.1: design

Date: 2026-12-26 · Status: design approved in conversation, document awaiting approval

## Intent

The reviews of the v0.1 features left a list of small findings. Before strangers install Kapici, fix
the ones a user can run into, and write down the rest honestly.

## Goals

- `schedule status` never looks healthy when no scan can run.
- A problem with a file or folder ends in a clear message and the documented exit code.
- What the owner types, and what Kapici prints, arrives unchanged on Windows.
- The ntfy topic is protected like the token.

## Non-goals

- New features, a schema change, or a new dependency.
- Rare cases whose fix is riskier than the problem (see "Left as they are").

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A** | **Fix what users can meet in one pull request, document the rest** | One test round for the owner. **Chosen.** |
| B | Fix everything | More code for cases nobody may ever see, some of it running as root. |
| C | Only document | Quick, but a disabled schedule that looks healthy defeats the purpose of Kapici. |

## The fixes

**1. Disabled schedule.** `schedule status` says that scheduled scans are turned off, tells how to
turn them on (`kapici schedule install`) and exits with 7. Windows: the task or its trigger is
disabled in the task's XML. Linux: the timer is not enabled or not active, asked without root. If
the system gives no clear answer, status says nothing about it rather than guess.

**2. Old last run.** If the last run is more than three intervals ago, status adds a note: this is
normal if the computer was off or asleep, otherwise look at the scheduler. The exit code does not
change. Without any run so far, or with a disabled schedule, there is no such note. A last run in the
future (the clock was changed) gives no note either.

**3. Unreadable data folder.** Every command that looks for the inventory reports "cannot open the
inventory" and exits with 4. A scheduled scan records it as an inventory problem instead of an
unexpected error.

**4. Impossible time in the state file.** A time that cannot be shown in local time makes the state
file count as damaged, which means no state, as for other damage today.

**5. `backups` is a file.** `backup` and `restore` say that the folder cannot be created because a
file has its name, and exit with 8. Nothing is changed or overwritten. "Already exists", exit 2,
remains for a backup file that exists.

**6. Redirected output on Windows.** Characters the console encoding lacks are written as the nearest
plain text: `…` as `...`, curly quotes and dashes as straight ones. Everything else becomes `?`, as
today. Output that can hold the character does not change.

**7. Arguments on Windows.** Typer expands `*`, `?`, `~`, `$X` and `%X%` in arguments. Kapici turns
that off, because a device name must stay as typed. The Windows shells leave `~` and variables to
the program, though, so on Windows Kapici expands them itself in paths: `--db` and the files of
`backup`, `restore` and `export`. A path that exists as typed is used as it is. (The first version
of this design left paths out; `--db "%LOCALAPPDATA%\..."` would have started an empty inventory.)

**8. No endless wait for a temporary file.** Python's `tempfile` retries almost forever on Windows
when a folder refuses new files, for example because of ransomware protection. `files.replace`
creates its own temporary file: a random name, owner-only, never an existing file or link, and an
error at once if the folder refuses it. The short patience for virus scanners when renaming stays.

**9. The topic.** It is left out of the text form of the settings object, like the token. On Linux,
`notify test` warns if other users can read the config file, and gives the `chmod 600` command. It
still sends the test. A token in such a file is refused, as today.

All new texts exist in English and Turkish.

## Documented instead

A new page "Known limits", in English and Turkish, linked from the README pages:

- A name that starts with `-` needs `--`: `kapici name set -- 192.168.1.5 "-tv"`.
- Some combined emoji are refused as part of a name.
- A backup that is interrupted can leave an empty file.
- Removing the schedule during a scan can bring the log and state files back.
- `sudo -E kapici language` can leave the config file owned by root.
- Some texts of Typer, Windows and SQLite stay English.

The notification guides explain that a token set only in one PowerShell window is not seen by
scheduled scans, and how to set it for the user account.

## Left as they are

- The first saved scan records the home network even if it finds no device. It says so, and
  `kapici home forget` undoes it.
- `$` in the path of the program on Linux; only one of the two unit files left over; a damaged
  inventory behind a symbolic link (the restore works, the link becomes a file).
- Names made only of letters that look blank.

## Rollback

Revert the merge commit. Data, settings and installed schedules are not changed.

## Testing

- Each fix starts with a test that fails today. Fixes 6 to 8 also run on the Windows CI jobs, where
  Typer really expands arguments.
- Status: enabled, disabled task, disabled trigger, inactive timer, no answer; last run fresh, old,
  in the future, never.
- Tests change permissions only inside their own temporary folder.
- **By the owner on Windows, before merging:** disable the task in Task Scheduler and run `status`,
  then `install` and `status` again; give a device a name with `*`, then the old name back; the
  device list redirected to a file; `notify test`.
