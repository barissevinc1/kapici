"""Command line interface.

User-facing strings are in English for now; Turkish translations are planned (see docs).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from kapici import __version__, enrich, notify, scanner, store
from kapici.network import NetworkDetectionError, UnsafeTargetError, validate_target

DbOption = Annotated[
    Path | None,
    typer.Option("--db", help="Inventory database. Default: ~/.local/share/kapici/kapici.db."),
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
    notify_on: Annotated[
        str,
        typer.Option(
            "--notify-on",
            help="Comma-separated events to push via ntfy: new, back, ip_changed. "
            "Empty to send nothing. Needs KAPICI_NTFY_URL.",
        ),
    ] = "new",
) -> None:
    """Scan your own local network with ARP and list the devices found."""
    notify_types, ntfy = _notification_setup(notify_on)
    try:
        if network is None:
            detected, detected_iface = scanner.detect_local_network()
            network = str(detected)
            interface = interface or detected_iface
        target = validate_target(network, allow_large=allow_large)
    except (UnsafeTargetError, NetworkDetectionError) as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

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
            if ntfy and notify_types:
                _send_pending(conn, ntfy, notify_types)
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


@app.command(name="notify-test")
def notify_test() -> None:
    """Send a test notification to check the ntfy settings."""
    _types, ntfy = _notification_setup("")
    if ntfy is None:
        typer.echo(
            f"Error: set {notify.URL_ENV} first (and {notify.TOKEN_ENV} if needed).", err=True
        )
        raise typer.Exit(code=2)
    try:
        notify.send(ntfy, "Kapici: test", "Notifications from Kapici work.")
    except notify.NotifyError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=5) from exc
    typer.echo("Test notification sent.")


def _notification_setup(notify_on: str) -> tuple[set[str], notify.NtfyConfig | None]:
    types = {t.strip() for t in notify_on.split(",") if t.strip()}
    unknown = types - set(notify.TITLES)
    if unknown:
        typer.echo(
            f"Error: unknown event(s) for --notify-on: {', '.join(sorted(unknown))}. "
            f"Use: {', '.join(notify.TITLES)}.",
            err=True,
        )
        raise typer.Exit(code=2)
    try:
        return types, notify.NtfyConfig.from_env()
    except notify.NotifyError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc


def _send_pending(conn: sqlite3.Connection, ntfy: notify.NtfyConfig, types: set[str]) -> None:
    """Push events that were not delivered yet; failed ones are retried next scan."""
    pending = store.pending_events(conn, types)
    if not pending:
        return
    try:
        notify.notify_events(ntfy, pending)
    except notify.NotifyError as exc:
        typer.echo(f"Warning: notification not sent, will retry next scan: {exc}", err=True)
        return
    store.mark_notified(conn, (e.id for e in pending))
    typer.echo(f"Sent a notification about {len(pending)} event(s).", err=True)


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
