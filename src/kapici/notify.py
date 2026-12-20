"""Push notifications through ntfy (https://ntfy.sh or a self-hosted server).

The ntfy URL includes the topic, which works like a password on a public
server, and an access token may be needed as well. Both are read from
environment variables only, never from command-line options, which other
users on the machine can see in the process list.
"""

from __future__ import annotations

import ipaddress
import os
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from kapici.store import PendingEvent

URL_ENV = "KAPICI_NTFY_URL"
TOKEN_ENV = "KAPICI_NTFY_TOKEN"  # noqa: S105 - the name of a variable, not a secret
REQUEST_TIMEOUT = 10.0
# At most this many devices are listed in one notification.
MAX_LISTED = 10

TITLES = {
    "new": "new device",
    "back": "device back",
    "ip_changed": "IP address changed",
}


class NotifyError(RuntimeError):
    """The notification could not be sent."""


@dataclass(frozen=True)
class NtfyConfig:
    url: str
    token: str | None = None

    @classmethod
    def from_env(cls) -> NtfyConfig | None:
        """Read the configuration from the environment; None when not set up."""
        url = os.environ.get(URL_ENV, "").strip()
        if not url:
            return None
        token = os.environ.get(TOKEN_ENV, "").strip() or None
        return cls(url=validate_url(url), token=token)


def validate_url(url: str) -> str:
    """Accept https anywhere, and plain http only for a server on your own network."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise NotifyError(f"{URL_ENV} must look like https://ntfy.sh/your-secret-topic")
    if not parts.path.strip("/"):
        raise NotifyError(f"{URL_ENV} must include a topic, e.g. https://ntfy.sh/your-topic")
    if parts.username or parts.password:
        raise NotifyError(f"Put the access token in {TOKEN_ENV}, not in the URL.")
    if parts.scheme == "http" and not _is_local_host(parts.hostname):
        raise NotifyError(
            "Plain http is only allowed for an ntfy server on your own network; use https."
        )
    return url


def _is_local_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_private or address.is_loopback


def _describe(event: PendingEvent) -> str:
    name = event.alias or event.hostname or event.vendor or "unknown device"
    if event.random_mac and not (event.alias or event.hostname):
        name = "device with a random MAC"
    line = f"{name} ({event.mac}) at {event.ip}"
    if event.type == "ip_changed" and event.old_ip:
        line += f", was {event.old_ip}"
    return line


def build_message(events: Sequence[PendingEvent]) -> tuple[str, str, str]:
    """Title, body and ntfy priority for one notification covering `events`."""
    types = {e.type for e in events}
    if len(types) == 1:
        kind = TITLES[next(iter(types))]
        title = f"Kapici: {len(events)} {kind}" + ("s" if len(events) > 1 else "")
    else:
        title = f"Kapici: {len(events)} network changes"
    lines = [
        (f"New: {_describe(e)}" if len(types) > 1 and e.type == "new" else _describe(e))
        for e in events[:MAX_LISTED]
    ]
    if len(events) > MAX_LISTED:
        lines.append(f"... and {len(events) - MAX_LISTED} more. Run `kapici devices`.")
    priority = "high" if "new" in types else "default"
    return title, "\n".join(lines), priority


def send(config: NtfyConfig, title: str, body: str, priority: str = "default") -> None:
    """POST one message to ntfy."""
    headers = {
        # HTTP headers must be ASCII; the body may be any UTF-8 text.
        "Title": title.encode("ascii", "replace").decode("ascii"),
        "Priority": priority,
        "Tags": "house",
        "Content-Type": "text/plain; charset=utf-8",
    }
    if config.token:
        headers["Authorization"] = f"Bearer {config.token}"
    request = urllib.request.Request(  # noqa: S310 - scheme checked in validate_url
        config.url, data=body.encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:  # noqa: S310
            if response.status >= 300:
                raise NotifyError(f"ntfy answered HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        hint = " (check the access token)" if exc.code in (401, 403) else ""
        raise NotifyError(f"ntfy answered HTTP {exc.code}{hint}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise NotifyError(f"could not reach ntfy: {exc}") from exc


def notify_events(config: NtfyConfig, events: Sequence[PendingEvent]) -> None:
    """Send one notification for all `events`; raises NotifyError on failure."""
    if events:
        send(config, *build_message(events))
