"""The optional config file: the `language` and the `[notify]` section.

Notifications are off unless the file has a `[notify]` section. The topic works like a
password on a public ntfy server, and a token is a password, so neither is ever put in an
error message.
"""

from __future__ import annotations

import os
import re
import secrets
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from kapici import files, system
from kapici.texts import t

DEFAULT_SERVER = "https://ntfy.sh"
TOKEN_ENV = "KAPICI_NTFY_TOKEN"  # noqa: S105  (the variable name, not a secret)
EVENT_TYPES = frozenset({"new", "back", "ip_changed"})
DETAILS = ("minimal", "full")
_TOPIC = re.compile(r"[-_A-Za-z0-9]{1,64}")
# Visible ASCII only: anything else cannot go into an HTTP header or URL as it is.
_TOKEN = re.compile(r"[!-~]+")
_SERVER = re.compile(r"[!-~]+")
_TOPIC_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"

_BYTE_ORDER_MARK = b"\xef\xbb\xbf"
_LANGUAGE_LINE = re.compile(
    r"""^(?P<key>[ \t]*(?:language|"language"|'language')[ \t]*=[ \t]*)"""
    r"""(?:"[^"\r\n]*"|'[^'\r\n]*'|[^#\r\n]*?)"""
    r"""(?P<rest>[ \t]*(?:\#[^\r\n]*)?(?:\r?\n|\Z))""",
    re.MULTILINE,
)
_SECTION = re.compile(r"^[ \t]*\[", re.MULTILINE)
_NOTIFY = re.compile(r"^[ \t]*\[[ \t]*notify[ \t]*\]", re.MULTILINE)

Detail = Literal["minimal", "full"]


class ConfigError(ValueError):
    """The config file cannot be used as it is."""


@dataclass(frozen=True)
class NotifyConfig:
    server: str
    topic: str = field(repr=False)  # works like a password
    token: str | None = field(repr=False)
    detail: Detail
    events: frozenset[str]
    allow_http: bool


def default_config_path() -> Path:
    """Linux: `$XDG_CONFIG_HOME/kapici/config.toml`; Windows: `%APPDATA%\\kapici\\config.toml`."""
    if system.is_windows():
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "kapici" / "config.toml"


def generate_topic() -> str:
    """A topic nobody can guess: on a public server, knowing it is enough to read along."""
    return "kapici-" + "".join(secrets.choice(_TOPIC_ALPHABET) for _ in range(24))


def _read(path: Path) -> dict[str, Any] | None:
    try:
        # utf-8-sig: some Windows editors save UTF-8 files with a byte order mark.
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (ValueError, RecursionError) as exc:  # also a huge number or very deep nesting
        raise ConfigError(t("{path} is not valid TOML: {error}", path=path, error=exc)) from exc
    except OSError as exc:
        raise ConfigError(t("Cannot read {path}: {error}", path=path, error=exc.strerror)) from exc


def others_can_read(path: Path) -> bool:
    """Whether other users have access to the file. Not checked on Windows."""
    if system.is_windows():
        return False
    try:
        return bool(path.stat().st_mode & 0o077)
    except OSError:
        return False


def read_language(path: Path | None = None) -> object:
    """The `language` value as it is in the file; None without one."""
    data = _read(path or default_config_path())
    return None if data is None else data.get("language")


def set_language(value: str | None, path: Path | None = None) -> None:
    """Write the `language` line, or remove it for None. Nothing else in the file changes.

    Raises ConfigError for a file that cannot be edited safely, OSError for one that cannot be
    read or written.
    """
    path = Path(os.path.realpath(path or default_config_path()))  # keep a symbolic link
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = b""
    try:
        text = raw.decode("utf-8-sig")
        data = tomllib.loads(text)
    except (ValueError, RecursionError) as exc:  # also a huge number or very deep nesting
        raise ConfigError(t("{path} is not valid TOML: {error}", path=path, error=exc)) from exc
    if data.get("language") == value:
        return

    expected = {key: item for key, item in data.items() if key != "language"}
    if value is not None:
        expected["language"] = value
    new = _with_language(text, value)
    try:
        safe = tomllib.loads(new) == expected
    except ValueError:
        safe = False
    if not safe:
        # For example a text over several lines that looks like the line or like a section.
        raise ConfigError(
            t("The language line in {path} could not be changed safely; edit it there.", path=path)
        )

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    mark = _BYTE_ORDER_MARK if raw.startswith(_BYTE_ORDER_MARK) else b""
    content = mark + new.encode("utf-8")

    def fill(temporary: Path) -> None:
        temporary.write_bytes(content)

    files.replace(path, fill)


def _with_language(text: str, value: str | None) -> str:
    section = _SECTION.search(text)
    top = text[: section.start()] if section else text
    line = _LANGUAGE_LINE.search(top)
    if line is None:
        end = "\r\n" if "\r\n" in text else "\n"
        return text if value is None else f'language = "{value}"{end}{text}'
    new = "" if value is None else f'{line["key"]}"{value}"{line["rest"]}'
    return text[: line.start()] + new + text[line.end() :]


def with_notify_from(text: str, source: str) -> str | None:
    """`text` plus the `[notify]` section of `source`, both the content of a config file.

    None if `text` has such a section, `source` has none, or they cannot be combined safely.
    """
    try:
        mine, other = tomllib.loads(text), tomllib.loads(source)
        start = _NOTIFY.search(source)
        if "notify" in mine or "notify" not in other or start is None:
            return None
        end = _SECTION.search(source, start.end())
        section = source[start.start() : end.start() if end else len(source)]
        gap = "\n" if not text or text.endswith("\n") else "\n\n"
        new = text + gap + section
        return new if tomllib.loads(new) == {**mine, "notify": other["notify"]} else None
    except (ValueError, RecursionError):
        return None


def load_notify_config(
    path: Path | None = None, env: Mapping[str, str] | None = None
) -> NotifyConfig | None:
    """Read and check the `[notify]` section; None when notifications are not set up."""
    path = path or default_config_path()
    env = os.environ if env is None else env
    data = _read(path)
    if data is None or "notify" not in data:
        return None
    section = data["notify"]
    if not isinstance(section, dict):
        raise ConfigError(t("[notify] in {path} must be a section.", path=path))

    topic = section.get("topic")
    if not isinstance(topic, str) or not _TOPIC.fullmatch(topic):
        raise ConfigError(
            t(
                "[notify] topic in {path} must be 1-64 letters, digits, '-' or '_'. "
                "Run `kapici notify init` to generate one.",
                path=path,
            )
        )

    file_token = section.get("token")
    if file_token is not None and not isinstance(file_token, str):
        raise ConfigError(t("[notify] token in {path} must be a string.", path=path))
    if file_token and others_can_read(path):
        raise ConfigError(
            t(
                "{path} holds a token but other users can read it. Run `chmod 600 {path}`, "
                "or remove the token from the file and set {variable} instead.",
                path=path,
                variable=TOKEN_ENV,
            )
        )
    token = env.get(TOKEN_ENV, "").strip() or file_token or None
    if token is not None and not _TOKEN.fullmatch(token):
        raise ConfigError(
            t(
                "The ntfy token ({variable}, or token in {path}) contains a space, a line break "
                "or another character that tokens never have.",
                variable=TOKEN_ENV,
                path=path,
            )
        )

    allow_http = section.get("allow_http", False)
    if not isinstance(allow_http, bool):
        raise ConfigError(t("[notify] allow_http in {path} must be true or false.", path=path))
    server = _check_server(section.get("server", DEFAULT_SERVER), path, allow_http, token)

    detail = section.get("detail", "minimal")
    if detail not in DETAILS:
        raise ConfigError(t('[notify] detail in {path} must be "minimal" or "full".', path=path))

    events = section.get("events", ["new"])
    if (
        not isinstance(events, list)
        or not events
        or not all(isinstance(e, str) and e in EVENT_TYPES for e in events)
    ):
        raise ConfigError(
            t(
                '[notify] events in {path} must be a list of "new", "back" and "ip_changed".',
                path=path,
            )
        )

    return NotifyConfig(
        server=server,
        topic=topic,
        token=token,
        detail=cast(Detail, detail),
        events=frozenset(events),
        allow_http=allow_http,
    )


def _check_server(value: object, path: Path, allow_http: bool, token: str | None) -> str:
    if not isinstance(value, str):
        raise ConfigError(t("[notify] server in {path} must be a URL.", path=path))
    server = value.rstrip("/")
    try:
        parts = urlsplit(server)
        host = parts.hostname
        _ = parts.port  # raises ValueError when it is not a number
    except ValueError:  # also an unclosed "[" in an IPv6 address
        host = None
    if host is None or parts.scheme not in ("https", "http") or not _SERVER.fullmatch(server):
        raise ConfigError(t("[notify] server in {path} must be an https:// URL.", path=path))
    if "?" in server or "#" in server:
        raise ConfigError(t("[notify] server in {path} must not contain '?' or '#'.", path=path))
    if "@" in parts.netloc:
        raise ConfigError(
            t(
                "[notify] server in {path} must not contain a user name or password. "
                "Put an access token in {variable} instead.",
                path=path,
                variable=TOKEN_ENV,
            )
        )
    if parts.scheme == "http":
        if token is not None:
            raise ConfigError(
                t(
                    "[notify] server in {path} uses plain http://, which is never used with a "
                    "token: the token would travel unencrypted. Use https://.",
                    path=path,
                )
            )
        if not allow_http:
            raise ConfigError(
                t(
                    "[notify] server in {path} must start with https:// "
                    "(set allow_http = true to allow http:// without a token).",
                    path=path,
                )
            )
    return server


def init_notify_config(path: Path | None = None) -> NotifyConfig:
    """Add a `[notify]` section with a fresh random topic, creating the file if needed."""
    path = path or default_config_path()
    existing = _read(path)
    if existing is not None and "notify" in existing:
        raise ConfigError(t("{path} already has a [notify] section; edit it there.", path=path))

    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            path.touch(mode=0o600)
        os.chmod(path, 0o600)

        current = path.read_text(encoding="utf-8-sig")
        prefix = (
            ""
            if not current or current.endswith("\n\n")
            else ("\n" if current.endswith("\n") else "\n\n")
        )
        section = (
            "[notify]\n"
            f'server = "{DEFAULT_SERVER}"\n'
            f'topic = "{generate_topic()}"\n'
            f'# token = "tk_..."   # optional; or set {TOKEN_ENV}\n'
            'detail = "minimal"      # "minimal" (IP + vendor) or "full" (+ hostname, MAC)\n'
            'events = ["new"]        # any of "new", "back", "ip_changed"\n'
        )
        with path.open("a", encoding="utf-8") as fh:
            fh.write(prefix + section)
    except OSError as exc:
        raise ConfigError(t("Cannot write {path}: {error}", path=path, error=exc.strerror)) from exc

    created = load_notify_config(path)
    if created is None:  # pragma: no cover - we just wrote the section
        raise ConfigError(t("Could not write the [notify] section to {path}.", path=path))
    return created
