"""Scheduled scans through systemd.

The service runs as the ordinary user who installed it, with CAP_NET_RAW and nothing else.
Installing needs root once, because the unit files live in /etc.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from kapici import language
from kapici.schedule import SYSTEM_PATH, Job, ScheduleError
from kapici.texts import t

if TYPE_CHECKING:
    from pwd import struct_passwd

UNIT_DIR = Path("/etc/systemd/system")
SERVICE = "kapici-scan.service"
TIMER = "kapici-scan.timer"
ARGUMENTS = "-P -m kapici scan --scheduled"


def _quote(value: str, *, command: bool = False) -> str:
    """Quote a value for a unit file, where %, and $ in commands, are special."""
    if re.search(r"[\x00-\x1f\x7f]", value):
        raise ScheduleError(t("A path contains a control character, so systemd cannot use it."))
    value = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return '"' + (value.replace("$", "$$") if command else value) + '"'


def _unquote(value: str) -> str:
    value = value.replace("$$", "$").replace("%%", "%")
    return re.sub(r"\\(.)", r"\1", value)


def _locale() -> str:
    """The language of the system for the service, which may not get the user's LANG.

    One of two fixed values, never text from the environment. What the owner chose with
    `kapici language` still wins, because Kapici reads the config before LANG.
    """
    return "tr_TR.UTF-8" if language.from_system(os.environ) == "tr" else "C.UTF-8"


def service_unit(program: str, user: str, data_folder: Path) -> str:
    if user == "root" or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", user):
        raise ScheduleError(t("Scheduled scans cannot run as {user}.", user=repr(user)))
    return f"""# Written by `kapici schedule install`.
[Unit]
Description=Kapici: scan your own home network for new devices

[Service]
Type=oneshot
User={user}
ExecStart={_quote(program, command=True)} {ARGUMENTS}
TimeoutStartSec=10min
StandardOutput=null
StandardError=null
AmbientCapabilities=CAP_NET_RAW
CapabilityBoundingSet=CAP_NET_RAW
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths={_quote(str(data_folder))}
PrivateTmp=yes
CacheDirectory=kapici
CacheDirectoryMode=0700
Environment=XDG_CACHE_HOME=/var/cache/kapici
Environment=LANG={_locale()}
"""


def timer_unit(minutes: int) -> str:
    # A oneshot service never becomes "active", so the interval counts from the end of a run.
    return f"""# Written by `kapici schedule install`.
[Unit]
Description=Kapici: run scheduled scans

[Timer]
OnBootSec=2min
OnUnitInactiveSec={minutes}min
Unit={SERVICE}

[Install]
WantedBy=timers.target
"""


def program() -> str:
    return str(Path(sys.prefix) / "bin" / "python")


def _need_root(action: str) -> None:
    if os.geteuid() != 0:
        raise ScheduleError(
            t("Changing systemd units needs root: `sudo kapici schedule {action}`.", action=action)
        )


def target_user() -> struct_passwd:
    """The ordinary user behind sudo: the one whose inventory the service uses."""
    import pwd

    _need_root("install")
    try:
        uid = int(os.environ.get("SUDO_UID", "0"))
        if uid > 0:
            return pwd.getpwuid(uid)
    except (ValueError, KeyError, OverflowError):
        pass
    raise ScheduleError(
        t(
            "Scheduled scans never run as root. Run `sudo kapici schedule install` from your "
            "normal account instead of a root login."
        )
    )


def installed_user() -> struct_passwd | None:
    """The account the installed service runs as."""
    import pwd

    try:
        text = (UNIT_DIR / SERVICE).read_text(encoding="utf-8")
        match = re.search(r"^User=(.+)$", text, re.MULTILINE)
        return pwd.getpwnam(match.group(1)) if match else None
    except (OSError, UnicodeDecodeError, KeyError):
        return None


def data_folder(user: struct_passwd) -> Path:
    return Path(user.pw_dir) / ".local" / "share" / "kapici"


def _run(args: list[str]) -> subprocess.CompletedProcess[bytes]:
    path = shutil.which(args[0], path=SYSTEM_PATH)
    if path is None:
        raise ScheduleError(
            t("{program} was not found; scheduled scans need systemd.", program=args[0])
        )
    try:
        return subprocess.run(  # noqa: S603  (program from the system folders, no shell)
            [path, *args[1:]], capture_output=True, timeout=60, check=False, cwd="/"
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ScheduleError(
            t("{program} could not be run ({error}).", program=args[0], error=type(exc).__name__)
        ) from exc


def run_as(user: struct_passwd, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    """Run Kapici as `user`, with nothing from root's environment, like the service does."""
    environment = [f"HOME={user.pw_dir}", f"PATH={SYSTEM_PATH}", f"LANG={_locale()}"]
    command = [program(), "-P", "-m", "kapici", *args]
    return _run(["runuser", "-u", user.pw_name, "--", "/usr/bin/env", "-i", *environment, *command])


def _systemctl(*args: str) -> None:
    result = _run(["systemctl", *args])
    if result.returncode != 0:
        reason = result.stderr.decode("utf-8", "replace").strip()
        raise ScheduleError(
            t("systemctl {command} failed. {reason}", command=args[0], reason=reason)
        )


def install(minutes: int) -> None:
    """Write both units and start the timer; the first scan follows at once."""
    _need_root("install")
    user = target_user()
    service = service_unit(program(), user.pw_name, data_folder(user))
    if run_as(user, ["version"]).returncode != 0:
        raise ScheduleError(
            t("{user} cannot run Kapici from {prefix}.", user=user.pw_name, prefix=sys.prefix)
        )

    files = {UNIT_DIR / SERVICE: service, UNIT_DIR / TIMER: timer_unit(minutes)}
    before = {path: path.read_bytes() if path.exists() else None for path in files}
    try:
        for path, text in files.items():
            path.write_text(text, encoding="utf-8")
            os.chmod(path, 0o644)
        _systemctl("daemon-reload")
        _systemctl("enable", TIMER)
        _systemctl("restart", TIMER)
    except (OSError, ScheduleError) as exc:
        _roll_back(before)
        raise ScheduleError(t("The schedule was not installed. {error}", error=exc)) from exc


def _roll_back(before: dict[Path, bytes | None]) -> None:
    """Put the previous units back, or leave nothing behind if there were none."""
    updating = all(old is not None for old in before.values())
    with suppress(ScheduleError):
        if not updating:
            _run(["systemctl", "disable", "--now", TIMER])
    for path, old in before.items():
        with suppress(OSError):
            if old is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(old)
    with suppress(ScheduleError):
        _run(["systemctl", "daemon-reload"])
        if updating:
            _run(["systemctl", "restart", TIMER])


def query() -> Job | None:
    """Read the installed units; this needs no root."""
    try:
        service = (UNIT_DIR / SERVICE).read_text(encoding="utf-8")
        timer = (UNIT_DIR / TIMER).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise ScheduleError(t("The Kapici units could not be read.")) from exc
    command = re.search(r'^ExecStart="((?:[^"\\]|\\.)*)"', service, re.MULTILINE)
    interval = re.search(r"^OnUnitInactiveSec=(\d+)min$", timer, re.MULTILINE)
    if command is None or interval is None:
        raise ScheduleError(
            t("The Kapici units were changed by hand. Run `sudo kapici schedule install` again.")
        )
    return Job(
        program=_unquote(command.group(1)), minutes=int(interval.group(1)), enabled=_timer_is_on()
    )


def _timer_is_on() -> bool | None:
    """Whether the timer runs now and after a restart; None without a clear answer."""
    try:
        enabled, active = (
            _run(["systemctl", question, TIMER]).stdout.decode("utf-8", "replace").strip()
            for question in ("is-enabled", "is-active")
        )
    except ScheduleError:
        return None
    if enabled in ("disabled", "masked") or active in ("inactive", "failed"):
        return False
    return True if (enabled, active) == ("enabled", "active") else None


def remove() -> bool:
    files = [UNIT_DIR / SERVICE, UNIT_DIR / TIMER]
    if not any(path.exists() for path in files):
        return False
    _need_root("remove")
    _systemctl("disable", "--now", TIMER)
    try:
        for path in files:
            path.unlink(missing_ok=True)
    except OSError as exc:
        raise ScheduleError(
            t("Could not delete {path}: {error}", path=exc.filename, error=exc.strerror)
        ) from exc
    _systemctl("daemon-reload")
    return True
