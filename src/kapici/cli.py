"""Command line interface.

Every text for the user goes through `t` (see texts.py). Typer builds the help when this module is
imported, so the language is chosen here, before the first help text.
"""

from __future__ import annotations

import contextlib
import io
import os
import shlex
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, NoReturn, TextIO

import typer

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

DbOption = Annotated[
    Path | None,
    typer.Option(
        "--db",
        help=(
            "Inventory database. Default: ~/.local/share/kapici/kapici.db (Linux), "
            "%LOCALAPPDATA%\\kapici\\kapici.db (Windows)."
        ),
    ),
]

EVENT_LABELS = {"new": "NEW", "back": "BACK", "ip_changed": "IP CHANGED"}


def _local(moment: datetime) -> str:
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def _fit(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def _describe(vendor: str | None, hostname: str | None, random_mac: bool) -> str:
    maker = "(random MAC)" if random_mac else (vendor or "")
    return " ".join(part for part in (_fit(maker, 24), hostname or "") if part)


app = typer.Typer(
    help="Kapici: keeps an inventory of the devices on your own home network.",
    no_args_is_help=True,
)


def make_output_safe(*streams: TextIO) -> None:
    """Replace characters a stream cannot encode instead of crashing.

    A Windows console redirected to a file uses a legacy code page; a device name with,
    say, an emoji would otherwise raise UnicodeEncodeError in the middle of a scan.
    """
    for stream in streams:
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")


@app.callback()
def main() -> None:
    """Kapici: keeps an inventory of the devices on your own home network."""
    make_output_safe(sys.stdout, sys.stderr)


@app.command()
def version() -> None:
    """Print the version number."""
    typer.echo(f"kapici {__version__}")


@app.command()
def scan(
    network: Annotated[
        str | None,
        typer.Option("--network", "-n", help="Network to scan, e.g. 192.168.1.0/24."),
    ] = None,
    interface: Annotated[
        str | None, typer.Option("--interface", "-i", help="Network interface to use.")
    ] = None,
    timeout: Annotated[
        float, typer.Option(min=0.5, max=30, help="Seconds to wait for replies.")
    ] = scanner.DEFAULT_TIMEOUT,
    allow_large: Annotated[
        bool, typer.Option("--allow-large", help="Allow networks up to /16.")
    ] = False,
    db: DbOption = None,
    save: Annotated[
        bool, typer.Option("--save/--no-save", help="Record the scan in the inventory.")
    ] = True,
    resolve: Annotated[
        bool,
        typer.Option(
            "--resolve/--no-resolve",
            help="Look up hostnames with reverse DNS (asks your usual DNS server).",
        ),
    ] = True,
    send_notifications: Annotated[
        bool,
        typer.Option(
            "--notify/--no-notify",
            help="Send a notification for new events, if notifications are set up.",
        ),
    ] = True,
    scheduled_run: Annotated[bool, typer.Option("--scheduled", hidden=True)] = False,
) -> None:
    """Scan your own local network with ARP and list the devices found."""
    if not scheduled_run:
        _perform_scan(
            network, interface, timeout, allow_large, db, save, resolve, send_notifications
        )
        return
    if network is not None or interface is not None or db is not None or not save:
        typer.echo(
            "Error: --scheduled always scans the recorded home network; it cannot be combined "
            "with --network, --interface, --db or --no-save.",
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
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    try:
        gateway = scanner.probe_gateway(timeout=timeout)
    except NetworkDetectionError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    except scanner.ScanPermissionError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=3) from exc
    if interface is not None and not scanner.same_interface(interface, gateway.iface):
        # The router was checked on gateway.iface; another interface may be another network.
        typer.echo(
            f"Error: the home check ran on {gateway.iface}, so Kapici will not scan on "
            f"{interface}. Leave out --interface, or use {gateway.iface}.",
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

    typer.echo(f"Scanning {target} ...", err=True)
    try:
        # Always the interface the router was checked on: Scapy's own default can be another one.
        devices = scanner.arp_scan(target, iface=interface or gateway.iface, timeout=timeout)
    except scanner.ScanPermissionError as exc:
        typer.echo(f"Error: {exc}", err=True)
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
                    f"Home network saved: {target}, router {gateway.ip} ({gateway.mac}).\n"
                    "Kapici will only scan this network from now on.",
                    err=True,
                )
            if send_notifications:
                _notify_after_scan(conn)
            aliases = _names_for_display(conn)
        for event in result.events:
            status.setdefault(event.mac, EVENT_LABELS[event.type])
        if result.baseline:
            typer.echo(
                "First scan: these devices are saved as your starting inventory; "
                "no alerts are raised for them.",
                err=True,
            )

    elif (db or store.default_db_path()).exists():
        with _open_store(db) as conn:
            aliases = _names_for_display(conn)

    typer.echo(f"{'IP':<16} {'MAC':<18} {'STATUS':<11} DEVICE")
    for device in devices:
        details = info[device.mac]
        described = _describe(details.vendor, details.hostname, details.random_mac)
        about = f"{aliases.get(device.mac, '')} {described}".strip()
        line = f"{device.ip!s:<16} {device.mac:<18} {status.get(device.mac, ''):<11} {about}"
        typer.echo(line.rstrip())
    typer.echo(f"{len(devices)} device(s) found.", err=True)
    return len(devices)


@app.command()
def devices(db: DbOption = None) -> None:
    """List every device in the inventory, most recently seen first."""
    with _open_store(db) as conn:
        known = store.list_devices(conn)
    if not known:
        typer.echo("The inventory is empty. Run `kapici scan` first.", err=True)
        return
    typer.echo(f"{'MAC':<18} {'LAST IP':<16} {'FIRST SEEN':<17} {'LAST SEEN':<17} DEVICE")
    for d in known:
        about = " ".join(
            part
            for part in (
                d.alias or "",
                "(trusted)" if d.trusted else "",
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
        typer.echo(f"Warning: could not read the device names: {exc}", err=True)
        return {}


def _notify_after_scan(conn: sqlite3.Connection) -> None:
    """Send waiting events; a problem here is a warning, never a failed scan."""
    try:
        cfg = config.load_notify_config()
        if cfg is None:
            return
        sent = notify.notify_pending(conn, cfg)
    except (config.ConfigError, notify.NotifyError) as exc:
        typer.echo(f"Warning: notification not sent: {exc}", err=True)
        return
    except sqlite3.Error as exc:
        typer.echo(f"Warning: could not read or update waiting notifications: {exc}", err=True)
        return
    if sent:
        typer.echo(f"Notification sent ({sent} device(s)).", err=True)


@app.command("backup")
def backup_command(
    dest: Annotated[
        Path | None,
        typer.Argument(
            metavar="DEST",
            help="A folder or a new file. Default: the backups folder next to the inventory.",
        ),
    ] = None,
    db: DbOption = None,
) -> None:
    """Save a copy of the inventory. Safe while a scan is running."""
    now = datetime.now().astimezone()
    with _open_existing_store(db) as conn:
        try:
            count = backup.check_open(conn).devices
        except backup.DamagedError as exc:
            typer.echo(
                f"Error: the inventory is damaged ({exc}), so no backup was made. "
                "Go back to an earlier one with `kapici restore`.",
                err=True,
            )
            raise typer.Exit(code=4) from exc
        try:
            if dest is None:
                folder = backup.backups_folder(db or store.default_db_path())
                folder.mkdir(mode=0o700, exist_ok=True)
                path = backup.free_path(folder, now)
            else:
                path = backup.free_path(dest, now) if dest.is_dir() else dest
            path = path.absolute()
            backup.create(conn, path)
        except OSError as exc:
            _file_not_written(exc, "backup")
    typer.echo(f"Backup written to {path} ({count} device(s)).")
    typer.echo("It holds personal data. Notification settings are not included.")


@app.command("restore")
def restore_command(
    file: Annotated[Path, typer.Argument(metavar="FILE", help="A file made by `kapici backup`.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
    db: DbOption = None,
) -> None:
    """Go back to a backup. The current inventory is saved first."""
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
                f"Warning: a temporary copy could not be deleted. Delete {folder} yourself; "
                "it holds personal data.",
                err=True,
            )


def _restore(file: Path, path: Path, folder: Path, *, ask: bool, option: str) -> None:
    try:
        saved, summary = backup.checked_copy(file, folder)
    except backup.RefusedError as exc:
        typer.echo(f"Error: {exc} Nothing was changed.", err=True)
        raise typer.Exit(code=2) from exc

    present: backup.Summary | None = None
    damaged = False
    try:
        if path.exists():
            present = backup.check_current(path)
            typer.echo(f"Current inventory: {_summary_text(present)}")
    except backup.DamagedError as exc:
        damaged = True
        typer.echo(f"Current inventory: damaged ({exc}); it will be kept as a file.")
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        _nothing_restored(path, exc)
    typer.echo(f"Backup:            {_summary_text(summary)}")
    if ask and not typer.confirm("Replace the current inventory with the backup?"):
        typer.echo("Nothing changed.")
        return

    kept: Path | None = None
    try:
        if present or damaged:
            backups = backup.backups_folder(path)
            backups.mkdir(mode=0o700, exist_ok=True)
            kept = backup.free_path(backups, datetime.now().astimezone(), "before-restore")
        if kept is None:
            backup.put_in_place(saved, path)
        elif damaged:
            backup.replace_damaged(saved, path, kept)
        else:
            with closing(store.open_db(path)) as conn:
                backup.replace_contents(conn, saved, kept)
    except backup.StrandedError as exc:
        typer.echo(f"Error: the restore failed. {exc}. Move it back to {path}.", err=True)
        raise typer.Exit(code=8) from exc
    except OSError as exc:
        what = "copy of the current inventory" if kept else "inventory"
        _file_not_written(exc, what, " Nothing was changed.")
    except (sqlite3.Error, RuntimeError) as exc:
        _nothing_restored(path, exc)

    typer.echo(f"Restored {summary.devices} device(s) from {file}.")
    if damaged:
        typer.echo(f"The damaged inventory was kept as {kept}.")
    elif kept:
        typer.echo(f'To undo: kapici restore "{kept}"{option}')
    typer.echo("Devices first seen after the backup was made will show up as NEW again.")


def _nothing_restored(path: Path, exc: Exception) -> NoReturn:
    typer.echo(f"Error: cannot use the inventory at {path}: {exc}. Nothing was changed.", err=True)
    raise typer.Exit(code=4) from exc


def _summary_text(s: backup.Summary) -> str:
    scan_time = _local(s.last_scan) if s.last_scan else "never"
    return f"{s.devices} device(s), last scan {scan_time}, home network {s.home or 'not recorded'}"


@app.command("export")
def export_command(
    file: Annotated[
        Path, typer.Argument(metavar="FILE", help="The file to write, ending in .csv or .json.")
    ],
    separator: Annotated[
        str | None,
        typer.Option(help="For CSV: ',' (default), ';' (Excel in Turkish, for example) or 'tab'."),
    ] = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Overwrite an existing file without asking.")
    ] = False,
    db: DbOption = None,
) -> None:
    """Write the device list to a CSV or JSON file."""
    kind = file.suffix.lower()
    sign = export.SEPARATORS.get(separator or ",")
    problem = None
    if kind not in (".csv", ".json"):
        problem = "the file name must end in .csv or .json."
    elif separator is not None and kind == ".json":
        problem = "--separator is only for CSV."
    elif sign is None:
        problem = "--separator must be ',', ';' or 'tab'."
    if problem or sign is None:
        typer.echo(f"Error: {problem}", err=True)
        raise typer.Exit(code=2)

    path = file.absolute()
    overwrite = os.path.lexists(path)
    if overwrite and not yes and not typer.confirm(f"{path} exists. Overwrite it?"):
        typer.echo("Nothing changed.")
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
        _file_not_written(exc, "export")
    typer.echo(f"{len(known)} device(s) written to {path}.")
    typer.echo("The file holds personal data: hide MAC addresses and names before you share it.")


def _file_not_written(exc: OSError, what: str, note: str = "") -> NoReturn:
    if isinstance(exc, FileExistsError):
        typer.echo(f"Error: {exc.filename} already exists; nothing was overwritten.", err=True)
        raise typer.Exit(code=2) from exc
    typer.echo(f"Error: the {what} could not be written: {exc}.{note}", err=True)
    raise typer.Exit(code=8) from exc


name_app = typer.Typer(help="Give your devices names.", no_args_is_help=True)
app.add_typer(name_app, name="name")

DeviceArgument = Annotated[
    str, typer.Argument(metavar="DEVICE", help="IP address, MAC address or current name.")
]


@name_app.command("set")
def name_set(
    device: DeviceArgument,
    name: Annotated[
        str, typer.Argument(metavar="NAME", help=f"Up to {names.MAX_LENGTH} characters.")
    ],
    db: DbOption = None,
) -> None:
    """Name a device, or change its name."""
    try:
        new = names.clean_name(name)
    except names.UnusableNameError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc
    with _open_existing_store(db) as conn:
        found = _pick_device(conn, device)
        store.set_alias(conn, found.mac, new)
    typer.echo(f"Named: {new}")
    typer.echo(_device_line(found))
    if found.alias and found.alias != new:
        typer.echo(f"Previous name: {found.alias}")


@name_app.command("remove")
def name_remove(device: DeviceArgument, db: DbOption = None) -> None:
    """Remove the name of a device. The device stays in the inventory."""
    with _open_existing_store(db) as conn:
        found = _pick_device(conn, device)
        if found.alias:
            store.set_alias(conn, found.mac, None)
    typer.echo(f"Name removed: {found.alias}" if found.alias else "This device has no name.")
    typer.echo(_device_line(found))


def _device_line(d: store.InventoryDevice) -> str:
    about = _describe(d.vendor, d.hostname, d.random_mac)
    return f"  {d.mac}  {d.last_ip:<15}  last seen {_local(d.last_seen)}  {about}".rstrip()


def _pick_device(conn: sqlite3.Connection, wanted: str) -> store.InventoryDevice:
    """The one device `wanted` means; when that is not certain, stop."""
    found = names.find_devices(store.list_devices(conn), wanted)
    if len(found) == 1:
        return found[0]
    if found:
        typer.echo("Error: several devices match, so nothing was changed:", err=True)
        for d in found:
            typer.echo(_device_line(d), err=True)
        typer.echo("Use the MAC address of the one you mean.", err=True)
    else:
        typer.echo(
            "Error: no known device matches. `kapici devices` lists them all.",
            err=True,
        )
    raise typer.Exit(code=2)


notify_app = typer.Typer(help="Set up and test push notifications (ntfy).")
app.add_typer(notify_app, name="notify")


@notify_app.command("init")
def notify_init() -> None:
    """Create the notification settings with a new random topic on ntfy.sh."""
    path = config.default_config_path()
    try:
        cfg = config.init_notify_config(path)
    except config.ConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=6) from exc
    typer.echo(f"Notification settings written to {path}")
    typer.echo(f"Server: {cfg.server}")
    typer.echo(f"Topic:  {cfg.topic}")
    typer.echo(
        "In the ntfy phone app, add a subscription with this server and topic.\n"
        "Keep the topic private: on a public server anyone who knows it can read your "
        "notifications.\nThen run `kapici notify test`."
    )


@notify_app.command("test")
def notify_test() -> None:
    """Send one test notification with the current settings."""
    try:
        cfg = config.load_notify_config()
    except config.ConfigError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=6) from exc
    if cfg is None:
        typer.echo("Error: notifications are not set up. Run `kapici notify init`.", err=True)
        raise typer.Exit(code=6)
    message = notify.Message(
        "Kapici test", "If you can read this, Kapici notifications work.", "white_check_mark"
    )
    try:
        notify.send(cfg, message)
    except notify.NotifyError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=6) from exc
    typer.echo(f"Test notification sent to {cfg.server}/{cfg.topic}.")


home_app = typer.Typer(
    help="Show or forget the home network Kapici is locked to.",
    invoke_without_command=True,
)
app.add_typer(home_app, name="home")


@home_app.callback()
def home_show(ctx: typer.Context, db: DbOption = None) -> None:
    """Show the recorded home network."""
    if ctx.invoked_subcommand is not None:
        return
    home = _read_home(db, create=False)
    if home is None:
        typer.echo("No home network is recorded. The next saved scan records it.", err=True)
        return
    i = home.identity
    typer.echo(f"Home network: {i.network}, router {i.gateway_ip} ({i.gateway_mac}).")
    typer.echo(f"Recorded: {_local(home.recorded_at)}")


@home_app.command("forget")
def home_forget(
    db: DbOption = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask for confirmation.")] = False,
) -> None:
    """Forget the home network; the next saved scan records it again. Devices are kept."""
    if _read_home(db, create=False) is None:
        typer.echo("No home network is recorded.")
        return
    if not yes and not typer.confirm("Forget the home network?"):
        typer.echo("Nothing changed.")
        return
    with _open_store(db) as conn:
        store.forget_home(conn)
    typer.echo("Home network forgotten. The next saved scan records it again.")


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
    help="Scan automatically while this computer is on.", no_args_is_help=True
)
app.add_typer(schedule_app, name="schedule")


@contextmanager
def _schedule_errors() -> Iterator[None]:
    try:
        yield
    except schedule.ScheduleError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=7) from exc


@schedule_app.command("install")
def schedule_install(
    every: Annotated[int, typer.Option(min=5, max=1440, help="Minutes between scans.")] = 15,
) -> None:
    """Set up scheduled scans, or change how often they run."""
    with _schedule_errors():
        backend = schedule.backend()
        if system.is_windows():
            schedule_check()
        else:
            _prepare_linux_account()
        backend.install(every)
    typer.echo(
        f"Scheduled scans are set up: every {every} minutes. The first one starts now.\n"
        "See how they are doing with `kapici schedule status`."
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
            if path.exists():
                with _open_store(path) as conn:
                    if store.list_devices(conn):
                        # In use, so root's inventory will not be copied over it.
                        command += f" --db {shlex.quote(str(path))}"
        typer.echo(
            "Error: no home network is recorded, and a scheduled scan never records one. "
            f"Run `{command}` at home first.",
            err=True,
        )
        raise typer.Exit(code=7)
    typer.echo(f"Home network: {home.identity.network}")
    typer.echo(_alerts_text()[1])


def _prepare_linux_account() -> None:
    """As root: offer to copy root's inventory, then check the account the service will use."""
    from kapici import schedule_linux

    user = schedule_linux.target_user()
    root_home = Path("~root").expanduser()
    if handover.needed(root_home, user) and typer.confirm(
        f"Scheduled scans run as {user.pw_name}, but the inventory belongs to root. "
        f"Copy it and the notification settings to {user.pw_name}? Root's copy stays.",
        default=True,
    ):
        handover.copy_to_user(root_home, user)
    checked = schedule_linux.run_as(user, ["schedule", "check"])
    if checked.returncode not in (0, 4, 7):
        raise schedule.ScheduleError(f"{user.pw_name} cannot run Kapici from {sys.prefix}.")
    typer.echo(checked.stdout.decode("utf-8", "replace"), nl=False)
    if checked.returncode != 0:
        typer.echo(checked.stderr.decode("utf-8", "replace"), nl=False, err=True)
        raise typer.Exit(code=checked.returncode)


def _alerts_text() -> tuple[bool, str]:
    """Whether Kapici can tell the user that scanning has stopped."""
    try:
        settings = config.load_notify_config()
    except config.ConfigError as exc:
        return False, f"Alerts: off, because the config cannot be used: {exc}"
    if settings is None:
        return False, "Alerts: off. Set up notifications with `kapici notify init`."
    return True, f"Alerts: on, through {settings.server}"


@schedule_app.command("status")
def schedule_status() -> None:
    """Show whether scheduled scans are set up and working."""
    with _schedule_errors():
        backend = schedule.backend()
        if not system.is_windows() and os.geteuid() == 0:
            raise schedule.ScheduleError(
                "Run `kapici schedule status` without sudo, from the account that scans."
            )
        job = backend.query()
        current = str(backend.program()) if job else ""
    if job is None:
        typer.echo("Scheduled scans are not set up. Run `kapici schedule install`.")
        raise typer.Exit(code=7)

    typer.echo(f"Scheduled scans: every {job.minutes} minutes")
    healthy = True
    if not os.path.exists(job.program):  # unlike Path.exists, never raises
        healthy = False
        typer.echo(
            f"Warning: {job.program} no longer exists, so no scan can start. "
            "Run `kapici schedule install` again."
        )
    elif os.path.normcase(job.program) != os.path.normcase(current):
        typer.echo(
            f"Warning: scans use another installation of Kapici: {job.program}. "
            "Run `kapici schedule install` to use this one."
        )

    folder = store.default_db_path().parent
    state = runlog.load_state(folder)
    outcome = f" - {runlog.EXPLANATIONS[state.last_result]}" if state.last_result else ""
    typer.echo(f"Last run: {_local(state.last_run) if state.last_run else 'never'}{outcome}")
    success = _local(state.last_success) if state.last_success else "never"
    typer.echo(f"Last successful scan: {success}")
    typer.echo(f"Failures in a row: {state.failures}")
    alerts, text = _alerts_text()
    typer.echo(text)
    if alerts and store.default_db_path().exists():
        waiting = 0
        try:
            with _open_store(None) as conn:
                waiting = len(store.pending_events(conn))
        except (typer.Exit, sqlite3.Error):
            healthy = False  # no scan can work either; _open_store has said why
        if waiting:
            typer.echo(f"{waiting} notification(s) waiting to be sent. Try `kapici notify test`.")
    typer.echo(f"Log: {folder / runlog.LOG_FILE}")
    if not healthy or state.failures >= runlog.ALERT_AFTER:
        raise typer.Exit(code=7)


@schedule_app.command("remove")
def schedule_remove() -> None:
    """Stop scheduled scans. The inventory, home network and settings are kept."""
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
        typer.echo("Scheduled scans are not set up.")
        return
    typer.echo("Scheduled scans removed. The inventory and settings are unchanged.")
    if not clean:
        typer.echo("Warning: the log and state files could not be deleted.", err=True)


def _remove_run_files(folder: Path) -> bool:
    try:
        runlog.remove_files(folder)
    except OSError:
        return False
    return True


@contextmanager
def _open_existing_store(db: Path | None) -> Iterator[sqlite3.Connection]:
    """Like _open_store, but never creates an inventory; later problems also end cleanly."""
    path = db or store.default_db_path()
    try:
        missing = not path.exists()
    except OSError as exc:
        typer.echo(f"Error: cannot open the inventory at {path}: {exc}", err=True)
        raise typer.Exit(code=4) from exc
    if missing:
        typer.echo("Error: there is no inventory yet. Run `kapici scan` first.", err=True)
        raise typer.Exit(code=2)
    try:
        with _open_store(path) as conn:
            yield conn
    except sqlite3.Error as exc:
        typer.echo(f"Error: cannot use the inventory at {path}: {exc}", err=True)
        raise typer.Exit(code=4) from exc


def _read_home(db: Path | None, *, create: bool) -> store.Home | None:
    """The recorded home, if any. Without `create`, a missing database is not created."""
    path = db or store.default_db_path()
    if not create and not path.exists():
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
        typer.echo(f"Error: cannot open the inventory at {path}: {exc}", err=True)
        raise typer.Exit(code=4) from exc
    try:
        yield conn
    finally:
        conn.close()
