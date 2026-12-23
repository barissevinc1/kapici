"""Command line interface.

User-facing strings are in English for now; Turkish translations are planned (see docs).
"""

from __future__ import annotations

import io
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, TextIO

import typer

from kapici import __version__, config, enrich, notify, scanner, scheduled, store
from kapici.network import (
    HomeIdentity,
    NetworkDetectionError,
    NotHomeError,
    UnsafeTargetError,
    check_home,
    validate_target,
)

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

    raise typer.Exit(code=scheduled.run(perform))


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
        devices = scanner.arp_scan(target, iface=interface, timeout=timeout)
    except scanner.ScanPermissionError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=3) from exc

    info = enrich.enrich(devices, resolve=resolve)
    status: dict[str, str] = {}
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
        for event in result.events:
            status.setdefault(event.mac, EVENT_LABELS[event.type])
        if result.baseline:
            typer.echo(
                "First scan: these devices are saved as your starting inventory; "
                "no alerts are raised for them.",
                err=True,
            )

    typer.echo(f"{'IP':<16} {'MAC':<18} {'STATUS':<11} DEVICE")
    for device in devices:
        details = info[device.mac]
        about = _describe(details.vendor, details.hostname, details.random_mac)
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
