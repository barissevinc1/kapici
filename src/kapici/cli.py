"""Command line interface.

User-facing strings are in English for now; Turkish translations are planned (see docs).
"""

from __future__ import annotations

from typing import Annotated

import typer

from kapici import __version__, scanner
from kapici.network import NetworkDetectionError, UnsafeTargetError, validate_target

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
) -> None:
    """Scan your own local network with ARP and list the devices found."""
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

    typer.echo(f"{'IP':<16} MAC")
    for device in devices:
        typer.echo(f"{device.ip!s:<16} {device.mac}")
    typer.echo(f"{len(devices)} device(s) found.", err=True)
