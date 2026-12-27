"""The rules of a release, see tools/release.py."""

import importlib.util
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from kapici import __version__

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "tools" / "release.py"
if not SCRIPT.exists():
    pytest.skip("the source package has no release tools", allow_module_level=True)


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("release", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = _load()
PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
CHANGELOG = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
HEADING = "## [0.1.0] - 2027-01-05"
LOG = f"""# Changelog

## [Unreleased]

{HEADING}

### Added
- One.

## [0.0.9] - 2026-01-01
- Old.
"""


def test_a_fitting_tag() -> None:
    assert release.problems("v0.1.0", "0.1.0", LOG) == []


@pytest.mark.parametrize(
    "tag", ["0.1.0", "v0.1", "v0.1.1", "v0.1.0-rc1", "V0.1.0", "v0.1.0\n", "", "v0x1.0"]
)
def test_other_tags_are_refused(tag: str) -> None:
    assert release.problems(tag, "0.1.0", LOG)


@pytest.mark.parametrize(
    "heading",
    ["## [0.1.0]", "## [0.1.0] - unreleased", "## [0.1.0] - 2027-13-01", "## [0x1.0] - 2027-01-05"],
)
def test_a_section_without_a_date_is_refused(heading: str) -> None:
    assert release.problems("v0.1.0", "0.1.0", LOG.replace(HEADING, heading))


def test_an_empty_section_is_refused() -> None:
    assert release.problems("v0.1.0", "0.1.0", LOG.replace("### Added\n- One.\n", ""))


def test_headings_alone_are_an_empty_section() -> None:
    assert release.problems("v0.1.0", "0.1.0", LOG.replace("- One.\n", "\n### Fixed\n"))


def test_forgotten_unreleased_entries_are_refused() -> None:
    log = LOG.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Fixed\n- Two.\n")
    assert release.problems("v0.1.0", "0.1.0", log)


def test_a_missing_section_is_refused() -> None:
    assert release.problems("v0.2.0", "0.2.0", LOG)


def test_notes() -> None:
    assert release.notes("0.1.0", LOG) == "### Added\n- One."
    assert release.notes("0.0.9", LOG + "\n[0.0.9]: https://example.org\n") == "- Old."


def test_lowest_versions() -> None:
    text = '[project]\ndependencies = ["typer>=0.29.5", "scapy>=2.6.0"]'
    assert release.lowest(text) == ["typer==0.29.5", "scapy==2.6.0"]


def test_a_dependency_without_a_lower_limit_is_refused() -> None:
    with pytest.raises(ValueError, match="scapy"):
        release.lowest('[project]\ndependencies = ["scapy"]')


def test_every_dependency_has_a_lower_limit() -> None:
    assert len(release.lowest(PYPROJECT)) == 2


def test_the_version_is_written_once() -> None:
    project = tomllib.loads(PYPROJECT)["project"]
    assert "version" not in project
    assert project["dynamic"] == ["version"]


def test_the_changelog_has_this_version() -> None:
    assert release.notes(__version__, CHANGELOG)


def test_the_command_line() -> None:
    def run(*args: str) -> "subprocess.CompletedProcess[str]":
        return subprocess.run(  # noqa: S603
            [sys.executable, str(SCRIPT), *args],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    wrong = run("check", "v9.9.9")
    assert wrong.returncode == 1
    assert "v9.9.9" in wrong.stderr
    assert run("notes").stdout.strip() == release.notes(__version__, CHANGELOG)
    assert run("lowest").stdout.split() == release.lowest(PYPROJECT)
    assert run().returncode == 2
    assert run("check").returncode == 2
