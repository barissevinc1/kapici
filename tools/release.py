"""The rules of a release: does the tag fit, what are the notes, which libraries are the oldest.

    python tools/release.py check v0.1.0
    python tools/release.py notes
    python tools/release.py lowest

Used by the workflows. It needs only the standard library.
"""

from __future__ import annotations

import re
import sys
import tomllib
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _section(version: str, changelog: str) -> tuple[str, str] | None:
    """What follows the version in its heading, and the text below the heading."""
    pattern = rf"^## \[{re.escape(version)}\](.*)\n((?:(?!## |\[[^\]]+\]: ).*\n?)*)"
    found = re.search(pattern, changelog, re.MULTILINE)
    return (found[1], found[2].strip()) if found else None


def _is_date(text: str) -> bool:
    if not re.fullmatch(r" - [0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return False
    try:
        date.fromisoformat(text.removeprefix(" - "))
    except ValueError:
        return False
    return True


def _has_entries(text: str) -> bool:
    return any(line.strip() and not line.startswith("#") for line in text.splitlines())


def problems(tag: str, version: str, changelog: str) -> list[str]:
    """Why this tag must not be released; empty if all is well."""
    found = []
    if tag != f"v{version}":
        found.append(f"the tag {tag!r} does not fit version {version}")
    section = _section(version, changelog)
    if section is None:
        found.append(f"the changelog has no section for {version}")
    else:
        if not _is_date(section[0]):
            found.append(f"the changelog section for {version} has no release date")
        if not _has_entries(section[1]):
            found.append(f"the changelog section for {version} is empty")
    unreleased = _section("Unreleased", changelog)
    if unreleased and _has_entries(unreleased[1]):
        found.append("the changelog still has entries under Unreleased")
    return found


def notes(version: str, changelog: str) -> str:
    section = _section(version, changelog)
    return section[1] if section else ""


def lowest(pyproject: str) -> list[str]:
    """The oldest libraries that Kapici accepts, for pip."""
    pins = []
    for dependency in tomllib.loads(pyproject)["project"]["dependencies"]:
        found = re.fullmatch(r"([A-Za-z0-9._-]+)>=([0-9.]+)", dependency)
        if found is None:
            raise ValueError(f"expected name>=version: {dependency}")
        pins.append(f"{found[1]}=={found[2]}")
    return pins


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _version() -> str:
    found = re.search(r'^__version__ = "([^"]+)"$', _read("src/kapici/__init__.py"), re.MULTILINE)
    if found is None:
        raise ValueError("no version in src/kapici/__init__.py")
    return found[1]


def main(args: list[str]) -> int:
    match args:
        case ["check", tag]:
            found = problems(tag, _version(), _read("CHANGELOG.md"))
            for problem in found:
                print(f"Error: {problem}", file=sys.stderr)
            return 1 if found else 0
        case ["notes"]:
            sys.stdout.buffer.write((notes(_version(), _read("CHANGELOG.md")) + "\n").encode())
            return 0
        case ["lowest"]:
            print("\n".join(lowest(_read("pyproject.toml"))))
            return 0
        case _:
            print(__doc__, file=sys.stderr)
            return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
