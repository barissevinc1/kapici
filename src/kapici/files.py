"""Write a file completely or not at all."""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Callable
from pathlib import Path


def _patiently(action: Callable[[], None]) -> None:
    """Try again for a moment while a virus scanner holds the file (Windows)."""
    for _ in range(5):
        try:
            action()
            return
        except PermissionError:
            time.sleep(0.2)
    action()


def move(source: Path, target: Path) -> None:
    _patiently(lambda: os.replace(source, target))


def delete(path: Path) -> None:
    _patiently(lambda: path.unlink(missing_ok=True))


def replace(path: Path, fill: Callable[[Path], None]) -> None:
    """Let `fill` write a temporary file, owner-only on Linux, and give it the name `path`."""
    # Not through tempfile: on Windows it retries almost for ever if the folder refuses new files.
    temporary = path.parent / f".kapici-{secrets.token_hex(8)}.tmp"
    os.close(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        fill(temporary)
        move(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def write_new(path: Path, fill: Callable[[Path], None]) -> None:
    """Like `replace`, but raise FileExistsError if there is a file already."""
    # Taking the name first means that two runs at the same time cannot both get it.
    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        replace(path, fill)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
