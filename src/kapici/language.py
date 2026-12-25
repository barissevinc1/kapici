"""Which language Kapici speaks: KAPICI_LANG, then the config file, then the system.

A value that is missing, unknown or unreadable is no answer, never an error: a problem with the
language must not stop a scan.
"""

from __future__ import annotations

import ctypes
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from kapici import config, system
from kapici.texts import Language

LANGUAGE_ENV = "KAPICI_LANG"
_TURKISH_ON_WINDOWS = 0x1F  # the primary language, the low ten bits of a language number

Source = Literal["env", "config", "system"]


def _known(value: object) -> Language | None:
    name = value.strip().lower() if isinstance(value, str) else ""
    return "tr" if name == "tr" else "en" if name == "en" else None


def from_env(env: Mapping[str, str]) -> Language | None:
    return _known(env.get(LANGUAGE_ENV))


def from_config(path: Path | None = None) -> Language | None:
    try:
        return _known(config.read_language(path))
    except (config.ConfigError, OSError, RuntimeError):  # RuntimeError: no home folder
        return None


def from_system(env: Mapping[str, str]) -> Language:
    """The display language of the Windows user, or the locale variables elsewhere."""
    if system.is_windows():
        try:
            windll: Any = getattr(ctypes, "windll")  # noqa: B009  (exists on Windows only)
            number = int(windll.kernel32.GetUserDefaultUILanguage())
        except (AttributeError, OSError):
            return "en"
        return "tr" if number & 0x3FF == _TURKISH_ON_WINDOWS else "en"
    name = next(filter(None, map(env.get, ("LC_ALL", "LC_MESSAGES", "LANG"))), "")
    return "tr" if name == "tr" or name.startswith(("tr_", "tr.")) else "en"


def detect() -> tuple[Language, Source]:
    """The language that applies, and where it comes from."""
    if chosen := from_env(os.environ):
        return chosen, "env"
    if chosen := from_config():
        return chosen, "config"
    return from_system(os.environ), "system"
