"""Names the owner gives to devices: which ones are usable, and which device was meant."""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from collections.abc import Sequence
from typing import TYPE_CHECKING

from kapici.texts import t

if TYPE_CHECKING:
    from kapici.store import InventoryDevice

MAX_LENGTH = 40
_MAC = re.compile(r"[0-9a-f]{2}(?::[0-9a-f]{2}){5}|[0-9a-f]{2}(?:-[0-9a-f]{2}){5}", re.IGNORECASE)
# Python folds these letters by English rules, so IŞIK would not match ışık. Treating them all
# alike can only add a match, and several matches never change anything.
_TURKISH_I = str.maketrans({"İ": "i", "I": "i", "ı": "i"})


class UnusableNameError(ValueError):
    """The text cannot be used as a device name; the message says why."""


def _as_mac(text: str) -> str | None:
    return text.lower().replace("-", ":") if _MAC.fullmatch(text) else None


def _as_ip(text: str) -> str | None:
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return None


def _key(name: str) -> str:
    return unicodedata.normalize("NFC", name).translate(_TURKISH_I).casefold()


def clean_name(text: str) -> str:
    """The name as it will be stored."""
    name = unicodedata.normalize("NFC", text.strip(" "))
    if not name:
        raise UnusableNameError(t("A name cannot be empty."))
    if len(name) > MAX_LENGTH:
        raise UnusableNameError(t("A name can have at most {count} characters.", count=MAX_LENGTH))
    if not name.isprintable():
        raise UnusableNameError(
            t("The name contains an invisible or control character. Type it instead of pasting it.")
        )
    if _as_mac(name) or _as_ip(name):
        raise UnusableNameError(t("A name cannot look like an IP or MAC address."))
    return name


def find_devices(devices: Sequence[InventoryDevice], wanted: str) -> list[InventoryDevice]:
    """Every device that `wanted` can mean: a MAC address, a last known IP address or a name."""
    wanted = wanted.strip()
    if mac := _as_mac(wanted):
        return [d for d in devices if d.mac == mac]
    if ip := _as_ip(wanted):
        return [d for d in devices if d.last_ip == ip]
    return [d for d in devices if d.alias and _key(d.alias) == _key(wanted)]
