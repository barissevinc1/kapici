# Turkish interface: design

Date: 2026-12-25 · Status: design approved in conversation, document awaiting approval

## Intent

Someone who does not read English should be able to set up Kapıcı, understand what it says and act on
its alerts. The guides already exist in Turkish; the program itself speaks only English.

## Goals

- Everything Kapıcı itself says is available in Turkish: messages, help, errors, questions, table
  headings, status labels and phone notifications.
- Kapıcı follows the language of the system, and the owner can choose another one.
- Scheduled scans notify in the same language, although nobody is signed in to a terminal.
- A missing or broken translation is caught by a test, not by a user.

## Non-goals

- Languages other than English and Turkish.
- Translating command and option names, or messages written by Windows, SQLite or Typer. Typer's
  headings (Usage, Options, Commands) are translated where it offers a setting for them.
- A different date format.

## Anti-goals

- Anything that scripts or guides rely on changes with the language: commands, options, exit codes,
  config keys, CSV columns, JSON keys, values such as `yes` and `no` in CSV, file names.
- A translation says something else than the original, above all in a safety message.
- A problem with the language setting stops a scan.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A** | **One Python file that maps each English text to its Turkish one** | No new dependency or build step, easy to review and test. Enough for two languages. **Chosen.** |
| B | gettext with `.po` and `.mo` files | The usual tool for many languages and outside translators, but it adds a compile step and binary files. |
| C | Both texts at every place in the code | No lookup, but the code becomes hard to read, and a missing text is hard to notice. |

## Choosing the language

The first of these that gives an answer wins:

1. The environment variable `KAPICI_LANG`: `tr` or `en`. Meant for bug reports and scripts.
2. `language = "tr"` or `"en"` at the top of `config.toml`.
3. The system: on Windows the display language of the user; on Linux `LC_ALL`, `LC_MESSAGES`, then
   `LANG`. Turkish gives Turkish, everything else English.

An unknown value counts as no answer. So does a config file that cannot be read: commands that need
that file report the problem as they do today.

**`kapici language tr | en | auto`** writes or removes the line in `config.toml` and confirms in the
new language. Without an argument it shows the language in use and where it comes from. Comments and
other settings in the file stay as they are, and the file is replaced in one step. A file that is not
valid TOML is not touched (exit 2); one that cannot be written gives exit 8.

**After an update**, a Turkish system shows Turkish without being asked. This was decided on purpose.
The changelog says how to go back.

## Scheduled scans

- **Windows:** the task runs as the signed-in user, so all three steps work as in a terminal.
- **Linux:** a systemd service does not reliably get the user's `LANG`. `schedule install` writes the
  language of the installing terminal into the unit as `LANG`, step 3, so that a later
  `kapici language` still wins. The checks that install runs as that user get the same value.

## What changes with the language

- **Questions.** Turkish shows `[e/H]` and accepts `e`, `evet`, `h` and `hayır`, and also `y` and
  `n`. English stays as it is.
- **Notifications.** Title and body, including "scanning has stopped". HTTP headers cannot carry
  letters such as `ş` directly: Python refuses to send them. A title with such letters is encoded as
  RFC 2047, which ntfy supports since server version 2.4.0 (April 2023). The guide mentions that for
  people with their own older server. ASCII titles are sent as today.
- **Lists.** Headings and labels: `NEW` → `YENİ`, `BACK` → `DÖNDÜ`, `IP CHANGED` → `IP DEĞİŞTİ`.
  Columns stay aligned.

**What stays English:** `schedule.log` and `schedule-state.json`, because they are read when something
is reported; comments that `notify init` writes into the config; unit files and the Windows task.

## Writing the Turkish

- Plain and short, addressing the reader as "siz", with the same terms as the Turkish guides:
  *envanter*, *ev ağı*, *modem*, *takma ad*, *yedek*.
- Values are placed so that they need no suffix ("… dosyasına yazıldı: {path}"), because the right
  suffix depends on the value.
- Commands stay in backticks, unchanged.
- The owner reads the whole list of translations before the merge.

## Rollback

Revert the merge commit. An older version ignores the `language` line. There is no database change
and no new dependency.

## Docs (EN + TR)

- A "Language" section in the README pages; `KAPICI_LANG=en` in the bug report advice.
- The Turkish guides show Turkish output where they quote it; the English ones stay.
- The notification guides: the older-server note. The changelog: the change on Turkish systems.

## Testing

- **Completeness:** every text in the code that is marked for translation has a Turkish one, with the
  same placeholders and the same commands in backticks; no translation is left over; no message
  reaches the user unmarked.
- **Choosing:** each step and their order, unknown values, a broken config, both systems.
- **`kapici language`:** new file, existing file with comments and sections, replacing, removing,
  broken file, a file that cannot be written.
- **Same in both languages:** exit codes, CSV, JSON, log and state file.
- **Questions:** every accepted answer; an unknown answer asks again and never counts as yes.
- **Notifications:** Turkish title and body as they are sent; ASCII titles unchanged.
- **Linux units** contain the language, and nothing else from the environment.
- **By the owner on Windows, before merging:** Turkish without any setting; help, scan, lists and a
  question; a Turkish notification on the phone, also from a scheduled scan; `kapici language en`
  and back; output redirected to a file.

## Left to the builder

- How texts are marked and looked up, and the wording, within the rules above.
