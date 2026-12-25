# Turkish Interface Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Everything Kapici says is available in Turkish, in the language of the system or the one the owner chose.

**Architecture:** `texts.py` looks a text up and knows the current language; `turkish.py` holds the English → Turkish pairs. `language.py` decides which language applies. `cli.py` asks it once, at import, because Typer builds the help texts then. Code keeps its English texts in place, wrapped in `t(...)`.

**Tech Stack:** Python 3.12+, Typer, tomllib, email.header, pytest.

**Spec:** `docs/superpowers/specs/2026-12-25-turkish-interface-design.md`

## Global Constraints

- No schema change, no new dependency, no build step.
- The same in both languages: commands, options, metavars (`FILE`, `DEVICE`), exit codes, config keys, CSV and JSON, file names, `schedule.log`, `schedule-state.json`, unit files, the Windows task, and the comments that `notify init` writes.
- English output does not change. Existing English assertions stay as they are.
- A problem with the language setting never stops a command, except `kapici language` itself.
- Turkish: "siz", plain and short, "Kapıcı" with ı, the terms of the Turkish guides (*envanter*, *ev ağı*, *modem*, *yedek*, *topic*; a device name is *ad*). No suffix on a value. Commands in backticks are unchanged.
- Safety messages say exactly what the English says ("Nothing was changed" stays a promise).
- Tests pass on Linux and Windows and never read the real config, language or scheduler of the machine.
- "All checks" means `ruff format --check .`, `ruff check .`, `mypy` and `pytest`, run at the same time.
- Commits end with the `Co-Authored-By` line in use for this repository.

## Review Focus

1. **Answers in capitals:** Python turns `HAYIR` into `hayir`, not `hayır`. Both count as no; anything unknown asks again. Test in Task 3.
2. **Output sent to a file or another program on Windows:** Python writes the ANSI code page, while PowerShell and `type` expect the console's, so `ş` and `ı` come out wrong; on a non-Turkish Windows, `--help` can even crash. Test in Task 3.
3. **A config with comments, a `[notify]` section, CRLF line ends, a byte order mark, or a symbolic link in its place:** everything but the language line survives. Tests in Task 2.
4. **A broken config:** every other command still runs, and `kapici language` leaves the file alone. Tests in Tasks 1 and 2.
5. **A value that contains braces** (a device named `{x}`): printed as it is, no crash. Test in Task 1.

---

### Task 1: Looking up texts and choosing the language

**Files:** Create `src/kapici/texts.py`, `src/kapici/turkish.py`, `src/kapici/language.py`, `tests/test_texts.py`, `tests/test_language.py`; modify `tests/conftest.py`

**Interfaces — Produces:**
- `texts.t(text: str, /, **values: object) -> str`: the text in the current language, then `str.format(**values)`.
- `texts.mark(text: str) -> str`: returns `text`; marks a constant that is passed to `t` later.
- `texts.use(language: Language) -> None`, `texts.current() -> Language`; `Language = Literal["tr", "en"]`, `"en"` until `use` is called.
- `turkish.TURKISH: dict[str, str]`, with a comment per module.
- `language.from_env(env: Mapping[str, str]) -> Language | None`, `language.from_config(path: Path | None = None) -> Language | None`, `language.from_system(env: Mapping[str, str]) -> Language`
- `language.detect() -> tuple[Language, str]`: the language and its source, `"env"`, `"config"` or `"system"`.

Decisions:
- `texts` imports only `turkish`, so every module can use it. `language` imports `config`; nothing but `cli` and `schedule_linux` imports `language`.
- `t` falls back to the English text. The completeness test makes sure that this never happens in a release.
- Env and config values are stripped and lowercased; anything but `tr` and `en` is no answer. `from_config` treats `ConfigError`, `OSError` and `RuntimeError` (no home folder) as no answer.
- Windows: `GetUserDefaultUILanguage() & 0x3FF == 0x1F`, reached through `getattr(ctypes, "windll")` as elsewhere for mypy. Any failure means English.
- Linux: the first of `LC_ALL`, `LC_MESSAGES`, `LANG` that is not empty; Turkish if it is `tr` or starts with `tr_` or `tr.`.
- `conftest.py` sets `os.environ["KAPICI_LANG"] = "en"` before it imports anything from `kapici`. An autouse fixture restores that and `texts.use("en")` for each test, and a `turkish` fixture calls `texts.use("tr")`.

- [ ] **Step 1: Failing tests**
  - `test_texts.py`: `test_english_by_default`, `test_turkish_when_chosen`, `test_values_with_braces_stay_as_they_are`, and the completeness checks, which collect the first argument of every `t(` and `mark(` call in `src/kapici` with `ast`: `test_every_text_is_a_plain_string` (no f-string; a variable only where it was marked), `test_every_text_has_a_translation`, `test_no_translation_is_left_over`, `test_placeholders_match` (`string.Formatter().parse`), `test_commands_in_backticks_match`.
  - `test_language.py`: `test_order` (env, config, system), `test_unknown_values_are_no_answer`, `test_broken_config_is_no_answer`, `test_linux_variables` (parametrised: `tr_TR.UTF-8`, `tr`, `en_US.UTF-8`, `C.UTF-8`, empty, `LC_ALL` before `LANG`, `trv_TW`), `test_windows_display_language` (a fake `windll`: `0x041F`, `0x0409`, an error).
- [ ] **Step 2: Run** `pytest tests/test_texts.py tests/test_language.py -q`. Expected: FAIL (modules missing).
- [ ] **Step 3: Implement.** `turkish.py` holds only the texts used so far.
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Choose a language and look up texts`

### Task 2: `kapici language`

**Files:** Modify `src/kapici/config.py`, `src/kapici/cli.py`; test `tests/test_config.py`, `tests/test_language.py`

**Interfaces**
- Consumes: Task 1, `files.replace`.
- Produces: `config.set_language(value: str | None, path: Path | None = None) -> None`; None removes the line. Raises `ConfigError` for a file that is not valid TOML, and `OSError` if it cannot be read or written.

Decisions:
- Only lines before the first table header are candidates. A new line goes to the top of the file, which is always top level.
- Before writing, the new text is parsed and compared with the old data plus the change. If they differ (a multi-line string that looks like the line, for example), raise `ConfigError` and ask the owner to edit the file. This is the guard for every odd file.
- CRLF, a byte order mark and a comment after the value are kept. A symbolic link is followed. Nothing is written if nothing changes, and `auto` never creates a file.
- `cli.py` calls `texts.use(language.detect()[0])` directly after its imports, before the first help text.
- The command takes an optional `tr`, `en` or `auto` (a `StrEnum`, so a wrong value is Typer's usual exit 2).
- Output without an argument: `Language: English (from the system).`, with `(from KAPICI_LANG)` or `(chosen with \`kapici language\`)` as the other sources. After a change the same line in the new language. If `KAPICI_LANG` is set, one more line says that it wins for now.
- `ConfigError` → exit 2, `OSError` → exit 8.

- [ ] **Step 1: Failing tests**
  - `set_language`: `test_creates_the_file` (0600 on Linux), `test_replaces_only_the_value`, `test_removes_the_line`, `test_keeps_notify_section_and_comments` (byte for byte apart from the line), `test_keeps_crlf_and_byte_order_mark`, `test_follows_a_symbolic_link` (skipped on Windows), `test_language_key_inside_a_section_is_not_touched`, `test_lookalike_in_a_multiline_string_is_refused`, `test_broken_file_is_not_touched`, `test_auto_without_a_file_creates_none`.
  - command: `test_shows_language_and_source` (three sources), `test_confirms_in_the_new_language`, `test_auto_returns_to_the_system_language`, `test_says_when_the_variable_wins`, `test_exit_codes` (wrong value 2, broken file 2, cannot write 8), `test_other_commands_run_with_a_broken_config` (`devices`).
- [ ] **Step 2: Run** both files. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Add kapici language`

### Task 3: The command line in Turkish

**Files:** Modify `src/kapici/cli.py`, `src/kapici/turkish.py`; create `tests/test_turkish_cli.py`; modify `tests/test_texts.py`

**Interfaces**
- Consumes: Tasks 1 and 2.
- Produces: `cli._confirm(question: str, *, default: bool = False) -> bool`; `cli._translate_typer() -> None`; the leak test, which later tasks extend by module.

Decisions:
- Every command, option and argument gets its help through `t(...)`; command docstrings become `help=t("...")` with the same English text.
- Sentences are never built from parts. `_file_not_written(exc, message)` receives a whole marked text with `{error}`, one each for backup, export, copy before a restore, and inventory. The same for `problem` in `export`, `_summary_text` and `_alerts_text`.
- `EVENT_LABELS` keeps its English values, marked; `t` is applied when a line is printed. Column widths stay 16, 18, 11 and 17.
- `_confirm` in English is `typer.confirm`, unchanged. In Turkish it shows `[e/H]` or `[E/h]` and accepts `e`, `evet`, `y`, `yes` / `h`, `hayır`, `hayir`, `n`, `no` in any case. Enter gives the default. Anything else prints an error and asks again. End of input aborts with exit 1, as today.
- `_translate_typer` sets the texts that `typer.rich_utils` keeps as module constants (panel titles, default, required, "Try … for help", "Aborted."), each only if it exists. "Usage", "Show this message and exit", the completion options and messages about wrong options have no such setting and stay English.
- The root Typer app gets a `TyperGroup` subclass whose `main` calls `make_output_safe` first, so help and usage errors are covered too. The entry point stays `kapici.cli:app`, so nobody has to reinstall.
- `make_output_safe` on Windows: a stream that is not a console gets the encoding of the console (`GetConsoleOutputCP`), unless that is 0 or unknown to Python, or `PYTHONIOENCODING` or `PYTHONUTF8` is set. Files that Kapici writes itself are not affected.

- [ ] **Step 1: Failing tests**
  - `test_texts.py`: `test_no_unmarked_text[cli]`: every string or f-string in the module with two or more words that is not a docstring, SQL or an argument of `t` or `mark` must be on a short list of exceptions in the test, each with its reason.
  - `test_turkish_cli.py`: `test_help_is_turkish` (a subprocess with `KAPICI_LANG=tr` walks the command tree; every help text except Typer's own is a value of `TURKISH`), `test_scan_and_devices_in_turkish` (headings `DURUM`, `CİHAZ`, `SON IP`, `İLK GÖRÜLME`, `SON GÖRÜLME`; labels `YENİ`, `DÖNDÜ`, `IP DEĞİŞTİ`; columns start where the headings do), `test_answers` (parametrised, with `HAYIR`, `Hayır`, `EVET`, `y`, Enter), `test_unknown_answer_asks_again_and_changes_nothing`, `test_end_of_input_changes_nothing`, `test_exit_codes_are_the_same` (one failing case per code, in both languages), `test_export_is_the_same_in_both_languages` (CSV and JSON bytes with a fixed time), `test_redirected_output_uses_the_console_encoding` (fake code page 857), `test_help_to_a_narrow_encoding_does_not_crash` (subprocess, `KAPICI_LANG=tr`, `PYTHONIOENCODING=cp1252`).
- [ ] **Step 2: Run** both files. Expected: FAIL.
- [ ] **Step 3: Implement**, command group by command group, running `pytest tests/test_cli.py tests/test_restore.py tests/test_schedule_cli.py -q` in between: the English must not move.
- [ ] **Step 4: Break it on purpose:** remove one translation, one placeholder and one `t(`; each time a test fails. Undo.
- [ ] **Step 5: Run** all checks. Expected: PASS.
- [ ] **Step 6: Commit:** `Speak Turkish on the command line`

### Task 4: Errors from the other modules

**Files:** Modify `backup.py`, `config.py`, `handover.py`, `names.py`, `network.py`, `scanner.py`, `schedule.py`, `schedule_linux.py`, `schedule_windows.py`, `store.py`, `turkish.py` in `src/kapici/`; test `tests/test_texts.py`, `tests/test_turkish_cli.py`

**Interfaces — Consumes:** `t`, the leak test.

Decisions:
- `t(...)` where the exception is raised. Values stay values: paths, addresses, and the text of Windows, SQLite and the TOML parser.
- Errors that are only caught inside a module stay English and go on the exception list (`incomplete task`, `still root`, `a time without a zone`, `not available at layer 2`, `database is locked`).
- `network.py` builds its "too large" message with an optional hint: two whole texts instead.
- The topic and token stay out of the translated messages as well.

- [ ] **Step 1: Failing tests:** `test_no_unmarked_text` for each of these modules; `test_errors_in_turkish` (one per module through the CLI, no English left in the output); `test_turkish_config_errors_hide_topic_and_token`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Translate the errors`

### Task 5: Notifications and scheduled scans

**Files:** Modify `src/kapici/notify.py`, `src/kapici/runlog.py`, `src/kapici/scheduled.py`, `src/kapici/cli.py`, `src/kapici/turkish.py`; test `tests/test_notify.py`, `tests/test_scheduled.py`, `tests/test_runlog.py`, `tests/test_texts.py`

**Interfaces — Produces:** `notify._header(text: str) -> str`: ASCII as it is; otherwise `Header(text, "utf-8", maxlinelen=10**6).encode()`, one line without a line break.

Decisions:
- `EXPLANATIONS` stays English and is marked. `append_log` writes it as it is; `schedule status` and `alert_message` use `t`.
- `Message.title` holds the readable title; only `send` encodes it.
- The body stays UTF-8.

- [ ] **Step 1: Failing tests:** `test_turkish_title_reaches_the_server` (a server on 127.0.0.1 with the real `_http_post`; the received header decodes to the title), `test_ascii_title_is_sent_as_before`, `test_turkish_message` (one, several and mixed events; `and 3 more`; the old address), `test_alert_in_turkish`, `test_log_and_state_are_the_same_in_both_languages`, `test_status_in_turkish`, and `test_no_unmarked_text` for all modules, by listing the folder so that a new module is included by itself.
- [ ] **Step 2: Run** them. Expected: FAIL, the first with `UnicodeEncodeError`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Send notifications in Turkish`

### Task 6: The language of the Linux service

**Files:** Modify `src/kapici/schedule_linux.py`; test `tests/test_schedule_linux.py`

**Interfaces**
- Consumes: `language.from_system`.
- Produces: `schedule_linux._locale() -> str`: `tr_TR.UTF-8` or `C.UTF-8`. `service_unit(program, user, data_folder, locale)`.

Decisions:
- One of two fixed values, never text from the environment. The unit gets `Environment=LANG=<value>`; `run_as` passes the same value.
- It is the system language, not `KAPICI_LANG` or root's config, so that the user's own choice keeps winning.
- A system without the Turkish locale is fine: Python then falls back to UTF-8 (tried with `env -i`).
- Existing units keep working without the line; installing again adds it.

- [ ] **Step 1: Failing tests:** `test_unit_contains_the_language` (both), `test_unit_takes_nothing_else_from_the_environment` (`LANG="tr_TR\nExecStart=/bin/x"` gives one of the two values), `test_run_as_uses_the_same_language`, `test_old_unit_without_language_is_still_read`.
- [ ] **Step 2: Run** `pytest tests/test_schedule_linux.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all checks. Expected: PASS.
- [ ] **Step 5: Commit:** `Give the scheduled service a language`

### Task 7: Documentation

**Files:** Modify `README.md`, `README.tr.md`, `CHANGELOG.md`, `docs/notifications.md`, `docs/tr/bildirimler.md`, the other guides in `docs/tr/` where they quote output, `.github/ISSUE_TEMPLATE/bug_report.md`

- [ ] **Step 1: README, both languages:** a "Language" section (`kapici language tr | en | auto`, the system language by default, `KAPICI_LANG`), and the feature moved to ready. On Linux, commands with `sudo` use root's own setting: `sudo kapici language tr`.
- [ ] **Step 2: Notification guides:** your own ntfy server must be 2.4.0 or newer for Turkish titles.
- [ ] **Step 3: Turkish guides:** quoted output becomes the real Turkish output, copied from runs. `grep -nE 'NEW|BACK|IP CHANGED|Error|Warning' README.tr.md docs/tr/*.md` finds what is left.
- [ ] **Step 4: Bug report template:** ask for output made with `KAPICI_LANG=en` (PowerShell: `$env:KAPICI_LANG = "en"`).
- [ ] **Step 5: Changelog:** the feature; "On a Turkish system Kapici now speaks Turkish. `kapici language en` goes back."; redirected output on Windows uses the console's encoding.
- [ ] **Step 6: Run** all checks, then commit: `Document the interface language`

## After the tasks

- [ ] Run `kapici --help`, `kapici schedule --help`, `kapici devices` and a restore question in both languages, and read the output as a user.
- [ ] Read `turkish.py` from top to bottom next to the English, looking for meaning, "siz", terms and suffixes on values.
- [ ] One review of the whole branch by a fresh reviewer; fix its findings test-first.
- [ ] Push, open a draft pull request, wait for all four CI jobs.
- [ ] The owner reads `turkish.py` and runs the Windows steps: Turkish without any setting; help, scan, lists and a question answered with `h`; a notification with a Turkish title, also from a scheduled scan; `kapici language en` and `auto`; `kapici devices > liste.txt` opened in Notepad.
- [ ] Merge only after the owner says so. Rollback: revert the merge commit; an older version ignores the `language` line.
