"""Command line interface.

Week 1 skeleton: only the `version` command works. `scan` arrives in week 2.
User-facing strings are in English for now; Turkish translations are planned (see docs).
"""

import typer

from kapici import __version__

app = typer.Typer(
    help="Kapici: keeps an inventory of the devices on your own home network.",
    no_args_is_help=True,
)


@app.command()
def version() -> None:
    """Print the version number."""
    typer.echo(f"kapici {__version__}")


@app.command()
def scan() -> None:
    """Scan the local network (not implemented yet)."""
    typer.echo("Scanning is not implemented yet (planned for week 2).", err=True)
    raise typer.Exit(code=1)
