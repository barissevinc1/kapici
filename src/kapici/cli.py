"""Command line interface.

Every text for the user goes through `t` (see texts.py). Typer builds the help when this module is
imported, so the language is chosen here, before the first help text.
"""

from __future__ import annotations

import codecs
import contextlib
import ctypes
import io
import os
import shlex
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, NoReturn, TextIO

import typer
from typer import rich_utils
from typer.core import TyperGroup

from kapici import (
    __version__,
    backup,
    config,
    enrich,
    export,
    files,
    handover,
    language,
    names,
    notify,
    runlog,
    scanner,
    schedule,
    scheduled,
    store,
    system,
    texts,
)
from kapici.network import (
    HomeIdentity,
    NetworkDetectionError,
    NotHomeError,
    UnsafeTargetError,
    check_home,
    validate_target,
)
from kapici.texts import mark, t

texts.use(language.detect()[0])


def _expand_path(value: Path | None) -> Path | None:
    """Expand ~ and variables in a path on Windows, where the shell leaves them to the program.

    Without this, --db "%LOCALAPPDATA%\\..." would quietly start a second, empty inventory.
    """
    if value is None or not system.is_windows() or os.path.lexists(value):
        return value
    return Path(os.path.expandvars(os.path.expanduser(value)))


DbOption = Annotated[
    Path | None,
    typer.Option(
        "--db",
        callback=_expand_path,
        help=(
            t(
                "Inventory database. Default: ~/.local/share/kapici/kapici.db (Linux), "
                "%LOCALAPPDATA%\\kapici\\kapici.db (Windows)."
            )
        ),
    ),
]

EVENT_LABELS = {"new": mark("NEW"), "back": mark("BACK"), "ip_changed": mark("IP CHANGED")}


def _local(moment: datetime) -> str:
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def _fit(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def _describe(vendor: str | None, hostname: str | None, random_mac: bool) -> str:
    maker = t("(random MAC)") if random_mac else (vendor or "")
    return " ".join(part for part in (_fit(maker, 24), hostname or "") if part)


def _console_code_page() -> int:
    windll: Any = getattr(ctypes, "windll", None)
    return int(windll.kernel32.GetConsoleOutputCP()) if windll else 0


def _redirected_encoding() -> str | None:
    """What a program that reads our output on Windows expects: the encoding of its console.

    Python would use the ANSI code page, and PowerShell would then show `ş` as another letter.
    """
    if not system.is_windows() or {"PYTHONUTF8", "PYTHONIOENCODING"} & os.environ.keys():
        return None
    page = _console_code_page()
    if not page:  # no console
        return None
    try:
        return codecs.lookup(f"cp{page}").name
    except LookupError:  # one that Python does not know
        return None


_PLAIN = {"…": "...", "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"}


def _plain(error: UnicodeError) -> tuple[str, int]:
    """For characters the output cannot hold: the nearest plain text, or a question mark."""
    if not isinstance(error, UnicodeEncodeError):
        raise error
    missing = error.object[error.start : error.end]
    return "".join(_PLAIN.get(character, "?") for character in missing), error.end


codecs.register_error("kapici", _plain)


def make_output_safe(*streams: TextIO) -> None:
    """Replace characters a stream cannot encode instead of crashing.

    A Windows console redirected to a file uses a legacy code page; a device name with,
    say, an emoji would otherwise raise UnicodeEncodeError in the middle of a scan.
    """
    for stream in streams:
        if isinstance(stream, io.TextIOWrapper):
            encoding = None
            if stream in (sys.__stdout__, sys.__stderr__) and not stream.isatty():
                encoding = _redirected_encoding()
            stream.reconfigure(encoding=encoding, errors="kapici")


# Help texts that Typer adds to the options by itself.
TYPER_OPTIONS = (
    mark("Show this message and exit."),
    mark("Install completion for the current shell."),
    mark("Show completion for the current shell, to copy it or customize the installation."),
)


def _translate_options(command: Any) -> None:
    """Translate the options that Typer adds to a command and to the commands below it."""
    for option in (command.get_help_option(typer.Context(command)), *command.params):
        text = getattr(option, "help", None)
        if text in TYPER_OPTIONS:
            option.help = t(text)
    for child in getattr(command, "commands", {}).values():
        _translate_options(child)


class _Kapici(TyperGroup):
    """Prepares the output before anything is printed, also for --help and usage errors."""

    def main(self, *args: Any, **kwargs: Any) -> Any:
        make_output_safe(sys.stdout, sys.stderr)
        # On Windows, Typer would replace *, ?, ~, $X and %X% in every argument, also in a device
        # name. Only paths need that; see _expand_path.
        kwargs["windows_expand_args"] = False
        if texts.current() == "tr":
            # Typer may change; an English line is better than a command that fails.
            with contextlib.suppress(Exception):
                _translate_options(self)
        return super().main(*args, **kwargs)


def _translate_typer() -> None:
    """Translate the texts that Typer keeps as settings; it has none for the others."""
    if texts.current() != "tr":
        return
    turkish = {
        "ARGUMENTS_PANEL_TITLE": t("Arguments"),
        "OPTIONS_PANEL_TITLE": t("Options"),
        "COMMANDS_PANEL_TITLE": t("Commands"),
        "ERRORS_PANEL_TITLE": t("Error"),
        "ABORTED_TEXT": t("Aborted."),
        "REQUIRED_LONG_STRING": t("[required]"),
        "DEFAULT_STRING": t("[default: {value}]", value="{}"),
        "RICH_HELP": t(
            "Try [blue]'{command} {option}'[/] for help.",
            command="{command_path}",
            option="{help_option}",
        ),
    }
    for name, text in turkish.items():
        if hasattr(rich_utils, name):
            setattr(rich_utils, name, text)


_translate_typer()


def _confirm(question: str, *, default: bool = False) -> bool:
    """Ask a yes/no question. Only a clear yes is a yes; an unknown answer asks again."""
    if texts.current() != "tr":
        return typer.confirm(question, default=default)
    while True:
        answer = typer.prompt(
            f"{question} {'[E/h]' if default else '[e/H]'}", default="", show_default=False
        )
        answer = answer.strip().lower()
        if answer in ("e", "evet", "y", "yes"):
            return True
        if answer in ("h", "hayır", "hayir", "n", "no"):  # "HAYIR".lower() is "hayir"
            return False
        if not answer:
            return default
        typer.echo(t("Please answer e (yes) or h (no)."))


app = typer.Typer(
    cls=_Kapici,
    help=t("Kapici: keeps an inventory of the devices on your own home network."),
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,  # they could show a topic or token
)


@app.callback()
def main() -> None:
    """The help text is in `app` above."""


@app.command(help=t("Print the version number."))
def version() -> None:
    typer.echo(f"kapici {__version__}")


@app.command(help=t("Scan your own local network with ARP and list the devices found."))
def scan(
    network: Annotated[
        str | None,
        typer.Option("--network", "-n", help=t("Network to scan, e.g. 192.168.1.0/24.")),
    ] = None,
    interface: Annotated[
        str | None, typer.Option("--interface", "-i", help=t("Network interface to use."))
    ] = None,
    timeout: Annotated[
        float, typer.Option(min=0.5, max=30, help=t("Seconds to wait for replies."))
    ] = scanner.DEFAULT_TIMEOUT,
    allow_large: Annotated[
        bool, typer.Option("--allow-large", help=t("Allow networks up to /16."))
    ] = False,
    db: DbOption = None,
    save: Annotated[
        bool, typer.Option("--save/--no-save", help=t("Record the scan in the inventory."))
    ] = True,
    resolve: Annotated[
        bool,
        typer.Option(
            "--resolve/--no-resolve",
            help=t("Look up hostnames with reverse DNS (asks your usual DNS server)."),
        ),
    ] = True,
    send_notifications: Annotated[
        bool,
        typer.Option(
            "--notify/--no-notify",
            help=t("Send a notification for new events, if notifications are set up."),
        ),
    ] = True,
    scheduled_run: Annotated[bool, typer.Option("--scheduled", hidden=True)] = False,
) -> None:
    if not scheduled_run:
        _perform_scan(
            network, interface, timeout, allow_large, db, save, resolve, send_notifications
        )
        return
    if network is not None or interface is not None or db is not None or not save:
        typer.echo(
            t(
                "Error: --scheduled always scans the recorded home network; it cannot be combined "
                "with --network, --interface, --db or --no-save."
            ),
            err=True,
        )
        raise typer.Exit(code=2)

    def perform() -> int:
        home = _read_home(None, create=False)
        if home is None:
            raise scheduled.NoHomeRecorded
        target = str(home.identity.network)
        return _perform_scan(
            target, None, timeout, True, None, True, resolve, send_notifications, record_home=False
        )

    # Nobody reads this output, and systemd would keep the addresses in it in its journal.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        code = scheduled.run(perform)
    raise typer.Exit(code=code)


def _perform_scan(
    network: str | None,
    interface: str | None,
    timeout: float,
    allow_large: bool,
    db: Path | None,
    save: bool,
    resolve: bool,
    send_notifications: bool,
    *,
    record_home: bool = True,
) -> int:
    """Scan, save and print; return the number of devices. Problems end in typer.Exit.

    With `record_home=False` a home network must already be recorded, and none is ever added.
    """
    try:
        if network is None:
            detected, detected_iface = scanner.detect_local_network()
            network = str(detected)
            interface = interface or detected_iface
        target = validate_target(network, allow_large=allow_large)
    except (UnsafeTargetError, NetworkDetectionError) as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=2) from exc

    try:
        gateway = scanner.probe_gateway(timeout=timeout)
    except NetworkDetectionError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=2) from exc
    except scanner.ScanPermissionError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=3) from exc
    if interface is not None and not scanner.same_interface(interface, gateway.iface):
        # The router was checked on gateway.iface; another interface may be another network.
        typer.echo(
            t(
                "Error: the home check ran on {iface}, so Kapici will not scan on "
                "{interface}. Leave out --interface, or use {iface}.",
                iface=gateway.iface,
                interface=interface,
            ),
            err=True,
        )
        raise typer.Exit(code=5)
    here = HomeIdentity(target, gateway.ip, gateway.mac)

    home = _read_home(db, create=save and record_home)
    if home is None and not record_home:
        raise scheduled.NoHomeRecorded
    try:
        check_home(home.identity if home else None, here)
    except NotHomeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=5) from exc

    typer.echo(t("Scanning {target} ...", target=target), err=True)
    try:
        # Always the interface the router was checked on: Scapy's own default can be another one.
        devices = scanner.arp_scan(target, iface=interface or gateway.iface, timeout=timeout)
    except scanner.ScanPermissionError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=3) from exc

    info = enrich.enrich(devices, resolve=resolve)
    status: dict[str, str] = {}
    aliases: dict[str, str] = {}
    if save:
        with _open_store(db) as conn:
            result = store.record_scan(conn, target, devices, info=info)
            if home is None:
                store.set_home(conn, here)
                typer.echo(
                    t(
                        "Home network saved: {target}, router {ip} ({mac}).\n"
                        "Kapici will only scan this network from now on.",
                        target=target,
                        ip=gateway.ip,
                        mac=gateway.mac,
                    ),
                    err=True,
                )
            if send_notifications:
                _notify_after_scan(conn)
            aliases = _names_for_display(conn)
        for event in result.events:
            status.setdefault(event.mac, EVENT_LABELS[event.type])
        if result.baseline:
            typer.echo(
                t(
                    "First scan: these devices are saved as your starting inventory; "
                    "no alerts are raised for them."
                ),
                err=True,
            )

    elif _inventory_exists(db or store.default_db_path()):
        with _open_store(db) as conn:
            aliases = _names_for_display(conn)

    typer.echo(f"{'IP':<16} {'MAC':<18} {t('STATUS'):<11} {t('DEVICE')}")
    for device in devices:
        details = info[device.mac]
        described = _describe(details.vendor, details.hostname, details.random_mac)
        about = f"{aliases.get(device.mac, '')} {described}".strip()
        label = t(status[device.mac]) if device.mac in status else ""
        line = f"{device.ip!s:<16} {device.mac:<18} {label:<11} {about}"
        typer.echo(line.rstrip())
    typer.echo(t("{count} device(s) found.", count=len(devices)), err=True)
    return len(devices)


@app.command(help=t("List every device in the inventory, most recently seen first."))
def devices(db: DbOption = None) -> None:
    with _open_store(db) as conn:
        known = store.list_devices(conn)
    if not known:
        typer.echo(t("The inventory is empty. Run `kapici scan` first."), err=True)
        return
    typer.echo(
        f"{'MAC':<18} {t('LAST IP'):<16} {t('FIRST SEEN'):<17} {t('LAST SEEN'):<17} {t('DEVICE')}"
    )
    for d in known:
        about = " ".join(
            part
            for part in (
                d.alias or "",
                t("(trusted)") if d.trusted else "",
                _describe(d.vendor, d.hostname, d.random_mac),
            )
            if part
        )
        typer.echo(
            f"{d.mac:<18} {d.last_ip:<16} {_local(d.first_seen):<17} "
            f"{_local(d.last_seen):<17} {about}".rstrip()
        )


def _names_for_display(conn: sqlite3.Connection) -> dict[str, str]:
    """The device names; a problem here is a warning, never a failed scan."""
    try:
        return store.get_aliases(conn)
    except sqlite3.Error as exc:
        typer.echo(t("Warning: could not read the device names: {error}", error=exc), err=True)
        return {}


def _notify_after_scan(conn: sqlite3.Connection) -> None:
    """Send waiting events; a problem here is a warning, never a failed scan."""
    try:
        cfg = config.load_notify_config()
        if cfg is None:
            return
        sent = notify.notify_pending(conn, cfg)
    except (config.ConfigError, notify.NotifyError) as exc:
        typer.echo(t("Warning: notification not sent: {error}", error=exc), err=True)
        return
    except sqlite3.Error as exc:
        typer.echo(
            t("Warning: could not read or update waiting notifications: {error}", error=exc),
            err=True,
        )
        return
    if sent:
        typer.echo(t("Notification sent ({count} device(s)).", count=sent), err=True)


@app.command("backup", help=t("Save a copy of the inventory. Safe while a scan is running."))
def backup_command(
    dest: Annotated[
        Path | None,
        typer.Argument(
            metavar="DEST",
            callback=_expand_path,
            help=t("A folder or a new file. Default: the backups folder next to the inventory."),
        ),
    ] = None,
    db: DbOption = None,
) -> None:
    now = datetime.now().astimezone()
    with _open_existing_store(db) as conn:
        try:
            count = backup.check_open(conn).devices
        except backup.DamagedError as exc:
            typer.echo(
                t(
                    "Error: the inventory is damaged ({error}), so no backup was made. "
                    "Go back to an earlier one with `kapici restore`.",
                    error=exc,
                ),
                err=True,
            )
            raise typer.Exit(code=4) from exc
        try:
            if dest is None:
                folder = backup.backups_folder(db or store.default_db_path())
                backup.make_folder(folder)
                path = backup.free_path(folder, now)
            else:
                path = backup.free_path(dest, now) if dest.is_dir() else dest
            path = path.absolute()
            backup.create(conn, path)
        except OSError as exc:
            _file_not_written(exc, t("Error: the backup could not be written: {error}.", error=exc))
    typer.echo(t("Backup written to {path} ({count} device(s)).", path=path, count=count))
    typer.echo(t("It holds personal data. Notification settings are not included."))


@app.command("restore", help=t("Go back to a backup. The current inventory is saved first."))
def restore_command(
    file: Annotated[
        Path,
        typer.Argument(
            metavar="FILE", callback=_expand_path, help=t("A file made by `kapici backup`.")
        ),
    ],
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help=t("Do not ask for confirmation."))
    ] = False,
    db: DbOption = None,
) -> None:
    path = (db or store.default_db_path()).absolute()
    folder = Path(tempfile.mkdtemp(prefix="kapici-"))
    try:
        _restore(file, path, folder, ask=not yes, option=f' --db "{path}"' if db else "")
    finally:
        try:
            files.delete(folder / backup.CHECKED)
            folder.rmdir()
        except OSError:
            typer.echo(
                t(
                    "Warning: a temporary copy could not be deleted. Delete {folder} yourself; "
                    "it holds personal data.",
                    folder=folder,
                ),
                err=True,
            )


def _restore(file: Path, path: Path, folder: Path, *, ask: bool, option: str) -> None:
    try:
        saved, summary = backup.checked_copy(file, folder)
    except backup.RefusedError as exc:
        typer.echo(t("Error: {error} Nothing was changed.", error=exc), err=True)
        raise typer.Exit(code=2) from exc

    present: backup.Summary | None = None
    damaged = False
    try:
        if path.exists():
            present = backup.check_current(path)
            typer.echo(t("Current inventory: {summary}", summary=_summary_text(present)))
    except backup.DamagedError as exc:
        damaged = True
        typer.echo(t("Current inventory: damaged ({error}); it will be kept as a file.", error=exc))
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        _nothing_restored(path, exc)
    typer.echo(t("Backup:            {summary}", summary=_summary_text(summary)))
    if ask and not _confirm(t("Replace the current inventory with the backup?")):
        typer.echo(t("Nothing changed."))
        return

    kept: Path | None = None
    try:
        if present or damaged:
            backups = backup.backups_folder(path)
            backup.make_folder(backups)
            kept = backup.free_path(backups, datetime.now().astimezone(), "before-restore")
        if kept is None:
            backup.put_in_place(saved, path)
        elif damaged:
            backup.replace_damaged(saved, path, kept)
        else:
            with closing(store.open_db(path)) as conn:
                backup.replace_contents(conn, saved, kept)
    except backup.StrandedError as exc:
        typer.echo(
            t("Error: the restore failed. {error}. Move it back to {path}.", error=exc, path=path),
            err=True,
        )
        raise typer.Exit(code=8) from exc
    except OSError as exc:
        text = (
            mark(
                "Error: the copy of the current inventory could not be written: {error}. "
                "Nothing was changed."
            )
            if kept
            else mark("Error: the inventory could not be written: {error}. Nothing was changed.")
        )
        _file_not_written(exc, t(text, error=exc))
    except (sqlite3.Error, RuntimeError) as exc:
        _nothing_restored(path, exc)

    typer.echo(t("Restored {count} device(s) from {file}.", count=summary.devices, file=file))
    if damaged:
        typer.echo(t("The damaged inventory was kept as {path}.", path=kept))
    elif kept:
        typer.echo(t('To undo: kapici restore "{path}"{option}', path=kept, option=option))
    typer.echo(t("Devices first seen after the backup was made will show up as NEW again."))


def _nothing_restored(path: Path, exc: Exception) -> NoReturn:
    typer.echo(
        t(
            "Error: cannot use the inventory at {path}: {error}. Nothing was changed.",
            path=path,
            error=exc,
        ),
        err=True,
    )
    raise typer.Exit(code=4) from exc


def _summary_text(s: backup.Summary) -> str:
    return t(
        "{count} device(s), last scan {time}, home network {network}",
        count=s.devices,
        time=_local(s.last_scan) if s.last_scan else t("never"),
        network=s.home or t("not recorded"),
    )


@app.command("export", help=t("Write the device list to a CSV or JSON file."))
def export_command(
    file: Annotated[
        Path,
        typer.Argument(
            metavar="FILE",
            callback=_expand_path,
            help=t("The file to write, ending in .csv or .json."),
        ),
    ],
    separator: Annotated[
        str | None,
        typer.Option(
            help=t("For CSV: ',' (default), ';' (Excel in Turkish, for example) or 'tab'.")
        ),
    ] = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help=t("Overwrite an existing file without asking."))
    ] = False,
    db: DbOption = None,
) -> None:
    kind = file.suffix.lower()
    sign = export.SEPARATORS.get(separator or ",")
    problem = None
    if kind not in (".csv", ".json"):
        problem = t("the file name must end in .csv or .json.")
    elif separator is not None and kind == ".json":
        problem = t("--separator is only for CSV.")
    elif sign is None:
        problem = t("--separator must be ',', ';' or 'tab'.")
    if problem or sign is None:
        typer.echo(t("Error: {problem}", problem=problem), err=True)
        raise typer.Exit(code=2)

    path = file.absolute()
    overwrite = os.path.lexists(path)
    if overwrite and not yes and not _confirm(t("{path} exists. Overwrite it?", path=path)):
        typer.echo(t("Nothing changed."))
        return
    with _open_existing_store(db) as conn:
        known = store.list_devices(conn)
    content = (
        export.to_csv(known, sign)
        if kind == ".csv"
        else export.to_json(known, datetime.now().astimezone())
    )

    def fill(temporary: Path) -> None:
        temporary.write_bytes(content)

    try:
        (files.replace if overwrite else files.write_new)(path, fill)
    except OSError as exc:
        _file_not_written(exc, t("Error: the export could not be written: {error}.", error=exc))
    typer.echo(t("{count} device(s) written to {path}.", count=len(known), path=path))
    typer.echo(t("The file holds personal data: hide MAC addresses and names before you share it."))


def _file_not_written(exc: OSError, message: str) -> NoReturn:
    """End with `message`, or say that the file already exists when that is the problem."""
    if isinstance(exc, FileExistsError):
        typer.echo(
            t("Error: {path} already exists; nothing was overwritten.", path=exc.filename),
            err=True,
        )
        raise typer.Exit(code=2) from exc
    typer.echo(message, err=True)
    raise typer.Exit(code=8) from exc


name_app = typer.Typer(help=t("Give your devices names."), no_args_is_help=True)
app.add_typer(name_app, name="name")

DeviceArgument = Annotated[
    str, typer.Argument(metavar="DEVICE", help=t("IP address, MAC address or current name."))
]


@name_app.command("set", help=t("Name a device, or change its name."))
def name_set(
    device: DeviceArgument,
    name: Annotated[
        str,
        typer.Argument(metavar="NAME", help=t("Up to {count} characters.", count=names.MAX_LENGTH)),
    ],
    db: DbOption = None,
) -> None:
    try:
        new = names.clean_name(name)
    except names.UnusableNameError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=2) from exc
    with _open_existing_store(db) as conn:
        found = _pick_device(conn, device)
        store.set_alias(conn, found.mac, new)
    typer.echo(t("Named: {name}", name=new))
    typer.echo(_device_line(found))
    if found.alias and found.alias != new:
        typer.echo(t("Previous name: {name}", name=found.alias))


@name_app.command(
    "remove", help=t("Remove the name of a device. The device stays in the inventory.")
)
def name_remove(device: DeviceArgument, db: DbOption = None) -> None:
    with _open_existing_store(db) as conn:
        found = _pick_device(conn, device)
        if found.alias:
            store.set_alias(conn, found.mac, None)
    typer.echo(
        t("Name removed: {name}", name=found.alias)
        if found.alias
        else t("This device has no name.")
    )
    typer.echo(_device_line(found))


def _device_line(d: store.InventoryDevice) -> str:
    about = _describe(d.vendor, d.hostname, d.random_mac)
    seen = t("last seen {time}", time=_local(d.last_seen))
    return f"  {d.mac}  {d.last_ip:<15}  {seen}  {about}".rstrip()


def _pick_device(conn: sqlite3.Connection, wanted: str) -> store.InventoryDevice:
    """The one device `wanted` means; when that is not certain, stop."""
    found = names.find_devices(store.list_devices(conn), wanted)
    if len(found) == 1:
        return found[0]
    if found:
        typer.echo(t("Error: several devices match, so nothing was changed:"), err=True)
        for d in found:
            typer.echo(_device_line(d), err=True)
        typer.echo(t("Use the MAC address of the one you mean."), err=True)
    else:
        typer.echo(
            t("Error: no known device matches. `kapici devices` lists them all."),
            err=True,
        )
    raise typer.Exit(code=2)


notify_app = typer.Typer(help=t("Set up and test push notifications (ntfy)."))
app.add_typer(notify_app, name="notify")


@notify_app.command(
    "init", help=t("Create the notification settings with a new random topic on ntfy.sh.")
)
def notify_init() -> None:
    path = config.default_config_path()
    try:
        cfg = config.init_notify_config(path)
    except config.ConfigError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=6) from exc
    typer.echo(t("Notification settings written to {path}", path=path))
    typer.echo(t("Server: {server}", server=cfg.server))
    typer.echo(t("Topic:  {topic}", topic=cfg.topic))
    typer.echo(
        t(
            "In the ntfy phone app, add a subscription with this server and topic.\n"
            "Keep the topic private: on a public server anyone who knows it can read your "
            "notifications.\nThen run `kapici notify test`."
        )
    )


@notify_app.command("test", help=t("Send one test notification with the current settings."))
def notify_test() -> None:
    try:
        cfg = config.load_notify_config()
    except config.ConfigError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=6) from exc
    if cfg is None:
        typer.echo(t("Error: notifications are not set up. Run `kapici notify init`."), err=True)
        raise typer.Exit(code=6)
    path = config.default_config_path()
    if config.others_can_read(path):
        typer.echo(
            t(
                "Warning: other users can read {path}, and with it your topic. "
                "Run `chmod 600 {path}`.",
                path=path,
            ),
            err=True,
        )
    message = notify.Message(
        t("Kapici test"), t("If you can read this, Kapici notifications work."), "white_check_mark"
    )
    try:
        notify.send(cfg, message)
    except notify.NotifyError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=6) from exc
    typer.echo(t("Test notification sent to {server}/{topic}.", server=cfg.server, topic=cfg.topic))


home_app = typer.Typer(
    help=t("Show or forget the home network Kapici is locked to."),
    invoke_without_command=True,
)
app.add_typer(home_app, name="home")


@home_app.callback()
def home_show(ctx: typer.Context, db: DbOption = None) -> None:
    """Show the recorded home network. The help text is in `home_app` above."""
    if ctx.invoked_subcommand is not None:
        return
    home = _read_home(db, create=False)
    if home is None:
        typer.echo(t("No home network is recorded. The next saved scan records it."), err=True)
        return
    i = home.identity
    typer.echo(
        t(
            "Home network: {network}, router {ip} ({mac}).",
            network=i.network,
            ip=i.gateway_ip,
            mac=i.gateway_mac,
        )
    )
    typer.echo(t("Recorded: {time}", time=_local(home.recorded_at)))


@home_app.command(
    "forget",
    help=t("Forget the home network; the next saved scan records it again. Devices are kept."),
)
def home_forget(
    db: DbOption = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help=t("Do not ask for confirmation."))
    ] = False,
) -> None:
    if _read_home(db, create=False) is None:
        typer.echo(t("No home network is recorded."))
        return
    if not yes and not _confirm(t("Forget the home network?")):
        typer.echo(t("Nothing changed."))
        return
    with _open_store(db) as conn:
        store.forget_home(conn)
    typer.echo(t("Home network forgotten. The next saved scan records it again."))


class LanguageChoice(StrEnum):
    TR = "tr"
    EN = "en"
    AUTO = "auto"


# Each of these is only ever shown in the language it names.
LANGUAGE_TEXTS: dict[language.Source, str] = {
    "env": mark("Language: English (from KAPICI_LANG)."),
    "config": mark("Language: English (chosen with `kapici language`)."),
    "system": mark("Language: English (from the system)."),
}


@app.command("language", help=t("Show or choose the language of Kapici."))
def language_command(
    choice: Annotated[
        LanguageChoice | None,
        typer.Argument(help=t("Turkish, English, or the language of the system.")),
    ] = None,
) -> None:
    if choice is None:
        _, source = language.detect()
        typer.echo(t(LANGUAGE_TEXTS[source]))
        return
    path = config.default_config_path()
    try:
        config.set_language(None if choice is LanguageChoice.AUTO else choice.value)
    except config.ConfigError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=2) from exc
    except OSError as exc:
        typer.echo(t("Error: cannot write {path}: {error}", path=path, error=exc), err=True)
        raise typer.Exit(code=8) from exc

    if choice is LanguageChoice.AUTO:
        texts.use(language.from_system(os.environ))
        typer.echo(t(LANGUAGE_TEXTS["system"]))
    else:
        texts.use("tr" if choice is LanguageChoice.TR else "en")
        typer.echo(t(LANGUAGE_TEXTS["config"]))
    if language.from_env(os.environ):
        typer.echo(t("The environment variable KAPICI_LANG is set and wins until you remove it."))


schedule_app = typer.Typer(
    help=t("Scan automatically while this computer is on."), no_args_is_help=True
)
app.add_typer(schedule_app, name="schedule")


@contextmanager
def _schedule_errors() -> Iterator[None]:
    try:
        yield
    except schedule.ScheduleError as exc:
        typer.echo(t("Error: {problem}", problem=exc), err=True)
        raise typer.Exit(code=7) from exc


@schedule_app.command("install", help=t("Set up scheduled scans, or change how often they run."))
def schedule_install(
    every: Annotated[int, typer.Option(min=5, max=1440, help=t("Minutes between scans."))] = 15,
) -> None:
    with _schedule_errors():
        backend = schedule.backend()
        if system.is_windows():
            schedule_check()
        else:
            _prepare_linux_account()
        backend.install(every)
    typer.echo(
        t(
            "Scheduled scans are set up: every {minutes} minutes. The first one starts now.\n"
            "See how they are doing with `kapici schedule status`.",
            minutes=every,
        )
    )


@schedule_app.command("check", hidden=True)
def schedule_check() -> None:
    """Show what a scheduled scan of this account would use; fail if it could not scan."""
    home = _read_home(None, create=False)
    if home is None:
        command = "kapici scan"
        if not system.is_windows():
            command = "sudo kapici scan"
            path = store.default_db_path()
            if _inventory_exists(path):
                with _open_store(path) as conn:
                    if store.list_devices(conn):
                        # In use, so root's inventory will not be copied over it.
                        command += f" --db {shlex.quote(str(path))}"
        typer.echo(
            t(
                "Error: no home network is recorded, and a scheduled scan never records one. "
                "Run `{command}` at home first.",
                command=command,
            ),
            err=True,
        )
        raise typer.Exit(code=7)
    typer.echo(t("Home network: {network}", network=home.identity.network))
    typer.echo(_alerts_text()[1])


def _prepare_linux_account() -> None:
    """As root: offer to copy root's inventory, then check the account the service will use."""
    from kapici import schedule_linux

    user = schedule_linux.target_user()
    root_home = Path("~root").expanduser()
    if handover.needed(root_home, user) and _confirm(
        t(
            "Scheduled scans run as {user}, but the inventory belongs to root. "
            "Copy it and the notification settings to {user}? Root's copy stays.",
            user=user.pw_name,
        ),
        default=True,
    ):
        handover.copy_to_user(root_home, user)
    checked = schedule_linux.run_as(user, ["schedule", "check"])
    if checked.returncode not in (0, 4, 7):
        raise schedule.ScheduleError(
            t("{user} cannot run Kapici from {prefix}.", user=user.pw_name, prefix=sys.prefix)
        )
    typer.echo(checked.stdout.decode("utf-8", "replace"), nl=False)
    if checked.returncode != 0:
        typer.echo(checked.stderr.decode("utf-8", "replace"), nl=False, err=True)
        raise typer.Exit(code=checked.returncode)


def _alerts_text() -> tuple[bool, str]:
    """Whether Kapici can tell the user that scanning has stopped."""
    try:
        settings = config.load_notify_config()
    except config.ConfigError as exc:
        return False, t("Alerts: off, because the config cannot be used: {error}", error=exc)
    if settings is None:
        return False, t("Alerts: off. Set up notifications with `kapici notify init`.")
    return True, t("Alerts: on, through {server}", server=settings.server)


@schedule_app.command("status", help=t("Show whether scheduled scans are set up and working."))
def schedule_status() -> None:
    with _schedule_errors():
        backend = schedule.backend()
        if not system.is_windows() and os.geteuid() == 0:
            raise schedule.ScheduleError(
                t("Run `kapici schedule status` without sudo, from the account that scans.")
            )
        job = backend.query()
        current = str(backend.program()) if job else ""
    if job is None:
        typer.echo(t("Scheduled scans are not set up. Run `kapici schedule install`."))
        raise typer.Exit(code=7)

    typer.echo(t("Scheduled scans: every {minutes} minutes", minutes=job.minutes))
    healthy = True
    if job.enabled is False:
        healthy = False
        typer.echo(
            t(
                "Warning: scheduled scans are turned off. "
                "Run `kapici schedule install` to turn them on."
            )
        )
    if not os.path.exists(job.program):  # unlike Path.exists, never raises
        healthy = False
        typer.echo(
            t(
                "Warning: {program} no longer exists, so no scan can start. "
                "Run `kapici schedule install` again.",
                program=job.program,
            )
        )
    elif os.path.normcase(job.program) != os.path.normcase(current):
        typer.echo(
            t(
                "Warning: scans use another installation of Kapici: {program}. "
                "Run `kapici schedule install` to use this one.",
                program=job.program,
            )
        )

    folder = store.default_db_path().parent
    state = runlog.load_state(folder)
    outcome = f" - {t(runlog.EXPLANATIONS[state.last_result])}" if state.last_result else ""
    typer.echo(
        t(
            "Last run: {time}{outcome}",
            time=_local(state.last_run) if state.last_run else t("never"),
            outcome=outcome,
        )
    )
    if job.enabled is not False and runlog.is_old(state, job.minutes, datetime.now(UTC)):
        typer.echo(
            t(
                "Note: that is longer ago than expected. "
                "This is normal if the computer was off or asleep. "
                "Otherwise run `kapici schedule install` again."
            )
        )
    success = _local(state.last_success) if state.last_success else t("never")
    typer.echo(t("Last successful scan: {time}", time=success))
    typer.echo(t("Failures in a row: {count}", count=state.failures))
    alerts, text = _alerts_text()
    typer.echo(text)
    waiting = 0
    try:
        if _inventory_exists(store.default_db_path()) and alerts:
            with _open_store(None) as conn:
                waiting = len(store.pending_events(conn))
    except (typer.Exit, sqlite3.Error):
        healthy = False  # no scan can work either; the reason was printed
    if waiting:
        typer.echo(
            t(
                "{count} notification(s) waiting to be sent. Try `kapici notify test`.",
                count=waiting,
            )
        )
    typer.echo(t("Log: {path}", path=folder / runlog.LOG_FILE))
    if not healthy or state.failures >= runlog.ALERT_AFTER:
        raise typer.Exit(code=7)


@schedule_app.command(
    "remove", help=t("Stop scheduled scans. The inventory, home network and settings are kept.")
)
def schedule_remove() -> None:
    with _schedule_errors():
        backend = schedule.backend()
        if system.is_windows():
            removed = backend.remove()
            clean = _remove_run_files(store.default_db_path().parent)
        else:
            from kapici import schedule_linux

            user = schedule_linux.installed_user()  # read it before the unit is gone
            removed = backend.remove()
            clean = True
            if removed and user is not None:
                folder = schedule_linux.data_folder(user)
                clean = handover.as_user(user, lambda: runlog.remove_files(folder))
    if not removed:
        typer.echo(t("Scheduled scans are not set up."))
        return
    typer.echo(t("Scheduled scans removed. The inventory and settings are unchanged."))
    if not clean:
        typer.echo(t("Warning: the log and state files could not be deleted."), err=True)


def _remove_run_files(folder: Path) -> bool:
    try:
        runlog.remove_files(folder)
    except OSError:
        return False
    return True


def _inventory_exists(path: Path) -> bool:
    """Whether there is an inventory at `path`; stop if that cannot be found out."""
    try:
        path.stat()  # unlike exists(), the same in every Python version
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as exc:
        _cannot_open(path, exc)
    return True


def _cannot_open(path: Path, exc: Exception) -> NoReturn:
    typer.echo(
        t("Error: cannot open the inventory at {path}: {error}", path=path, error=exc), err=True
    )
    raise typer.Exit(code=4) from exc


@contextmanager
def _open_existing_store(db: Path | None) -> Iterator[sqlite3.Connection]:
    """Like _open_store, but never creates an inventory; later problems also end cleanly."""
    path = db or store.default_db_path()
    if not _inventory_exists(path):
        typer.echo(t("Error: there is no inventory yet. Run `kapici scan` first."), err=True)
        raise typer.Exit(code=2)
    try:
        with _open_store(path) as conn:
            yield conn
    except sqlite3.Error as exc:
        typer.echo(
            t("Error: cannot use the inventory at {path}: {error}", path=path, error=exc), err=True
        )
        raise typer.Exit(code=4) from exc


def _read_home(db: Path | None, *, create: bool) -> store.Home | None:
    """The recorded home, if any. Without `create`, a missing database is not created."""
    path = db or store.default_db_path()
    if not create and not _inventory_exists(path):
        return None
    with _open_store(path) as conn:
        return store.get_home(conn)


@contextmanager
def _open_store(db: Path | None) -> Iterator[sqlite3.Connection]:
    """Open the inventory, turning database problems into a clean CLI error."""
    path = db or store.default_db_path()
    try:
        conn = store.open_db(path)
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        _cannot_open(path, exc)
    try:
        yield conn
    finally:
        conn.close()
