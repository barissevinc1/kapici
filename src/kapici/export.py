"""The device list as CSV or JSON."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kapici.store import InventoryDevice

COLUMNS = ("name", "ip", "mac", "vendor", "hostname", "random_mac", "first_seen", "last_seen")
SEPARATORS = {",": ",", ";": ";", "\t": "\t", "tab": "\t"}
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def _cell(text: str | None) -> str:
    """Text a spreadsheet will not run: a device chooses its own hostname."""
    text = text or ""
    return "'" + text if text.startswith(_FORMULA_STARTS) else text


def to_csv(devices: Sequence[InventoryDevice], separator: str = ",") -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter=separator, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for d in devices:
        writer.writerow(
            [
                _cell(d.alias),
                d.last_ip,
                d.mac,
                _cell(d.vendor),
                _cell(d.hostname),
                "yes" if d.random_mac else "no",
                *(
                    f"{moment.astimezone():%Y-%m-%d %H:%M}"
                    for moment in (d.first_seen, d.last_seen)
                ),
            ]
        )
    # With a byte order mark, or Excel shows Turkish letters wrongly.
    return out.getvalue().encode("utf-8-sig")


def to_json(devices: Sequence[InventoryDevice], now: datetime) -> bytes:
    def stamp(moment: datetime) -> str:
        return moment.astimezone(UTC).isoformat(timespec="seconds")

    entries = [
        dict(
            zip(
                COLUMNS,
                (
                    d.alias,
                    d.last_ip,
                    d.mac,
                    d.vendor,
                    d.hostname,
                    d.random_mac,
                    stamp(d.first_seen),
                    stamp(d.last_seen),
                ),
                strict=True,
            )
        )
        for d in devices
    ]
    data = {"exported_at": stamp(now), "devices": entries}
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
