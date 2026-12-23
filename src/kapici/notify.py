"""Push notifications through an ntfy server.

A failed send never loses an event: events stay "not notified" and the next scan retries.
Neither the token nor the topic is ever put in an error message.
"""

from __future__ import annotations

import http.client
import sqlite3
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from kapici import store
from kapici.config import Detail, NotifyConfig

TIMEOUT = 10.0
MAX_LINES = 10

Sender = Callable[[str, bytes, Mapping[str, str], float], None]

_TITLES = {"new": "New device on your network", "back": "Device back", "ip_changed": "IP changed"}
_TAGS = {"new": "rotating_light", "back": "wave", "ip_changed": "arrows_counterclockwise"}


class NotifyError(Exception):
    """The notification could not be delivered."""


@dataclass(frozen=True)
class Message:
    title: str
    body: str
    tags: str


def _line(event: store.PendingEvent, detail: Detail) -> str:
    maker = "(random MAC)" if event.random_mac else (event.vendor or "")
    parts = [event.ip, maker]
    if detail == "full":
        parts = [event.alias or "", *parts, event.hostname or "", event.mac]
    line = " ".join(part for part in parts if part)
    if event.type == "ip_changed" and event.old_ip:
        line += f" (was {event.old_ip})"
    return line


def build_message(events: Sequence[store.PendingEvent], detail: Detail) -> Message:
    """One message for a batch of events; at most MAX_LINES device lines."""
    kinds = {e.type for e in events}
    if len(kinds) == 1:
        (kind,) = kinds
        title = _TITLES[kind]
        if kind == "new" and len(events) > 1:
            title = "New devices on your network"
        tags = _TAGS[kind]
    else:
        title, tags = "Network changes", "bell"
    lines = [_line(e, detail) for e in events[:MAX_LINES]]
    if len(events) > MAX_LINES:
        lines.append(f"and {len(events) - MAX_LINES} more")
    return Message(title=title, body="\n".join(lines), tags=tags)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: that would resend the token, maybe elsewhere or over http."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _http_post(url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> None:
    try:
        # The scheme was checked when the config was loaded (https, or http only when allowed).
        request = urllib.request.Request(  # noqa: S310
            url, data=body, headers=dict(headers), method="POST"
        )
        with _OPENER.open(request, timeout=timeout) as response:
            response.read()
    except urllib.error.HTTPError as exc:
        raise NotifyError(f"the server answered HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, TimeoutError):
            raise NotifyError("timed out") from None
        raise NotifyError(f"cannot reach the server ({reason})") from None
    except TimeoutError:
        raise NotifyError("timed out") from None
    except OSError as exc:
        raise NotifyError(f"network error ({exc.strerror or type(exc).__name__})") from None
    except (http.client.HTTPException, ValueError):
        # These errors can quote the URL or a header, so their text is never shown.
        raise NotifyError("the server address or its reply is not valid") from None


def send(config: NotifyConfig, message: Message, *, sender: Sender | None = None) -> None:
    headers = {"Title": message.title, "Tags": message.tags}
    if config.token:
        headers["Authorization"] = f"Bearer {config.token}"
    post = sender or _http_post
    post(f"{config.server}/{config.topic}", message.body.encode("utf-8"), headers, TIMEOUT)


def notify_pending(
    conn: sqlite3.Connection, config: NotifyConfig, *, sender: Sender | None = None
) -> int:
    """Send the waiting events as one message; return how many devices it listed.

    Events of types the config does not ask for are marked too, so turning a type on
    later does not replay old history. On failure nothing is marked.
    """
    pending = store.pending_events(conn)
    kept = [e for e in pending if e.type in config.events]
    if kept:
        send(config, build_message(kept, config.detail), sender=sender)
    store.mark_notified(conn, [e.id for e in pending])
    return len(kept)
