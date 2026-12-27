"""Guards for the workflows: nothing may reach PyPI without the owner's approval."""

import re
from pathlib import Path

import pytest

FOLDER = Path(__file__).parents[1] / ".github" / "workflows"
if not FOLDER.exists():
    pytest.skip("the source package has no workflows", allow_module_level=True)

RELEASE = FOLDER / "release.yml"
WORKFLOWS = sorted(FOLDER.glob("*.y*ml"))
ON_PUSH = "    if: github.event_name == 'push'\n"


def _jobs(path: Path) -> dict[str, str]:
    """The text of each job, by its name."""
    text = path.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z]+):\n", text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_actions_are_pinned(path: Path) -> None:
    used = re.findall(r"uses: (\S+)", path.read_text(encoding="utf-8"))
    assert used
    for action in used:
        assert action.startswith("./") or re.search(r"@[0-9a-f]{40}$", action), action


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_rights_are_read_only_by_default(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "\npermissions:\n  contents: read\n\n" in text
    assert "pull_request_target" not in text
    assert "write-all" not in text


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda path: path.name)
def test_no_expression_in_a_command(path: Path) -> None:
    # An expression becomes part of the script: a tag name could then run commands.
    text = path.read_text(encoding="utf-8")
    commands = re.findall(r"^( *)(?:- )?run: (.*\n(?:\1 {2,}.*\n|\n)*)", text, re.MULTILINE)
    assert commands
    for _, command in commands:
        assert "${{" not in command


def test_only_the_last_two_jobs_have_more_rights() -> None:
    everything = "".join(path.read_text(encoding="utf-8") for path in WORKFLOWS)
    assert re.findall(r"[a-z-]+: write\b", everything) == ["id-token: write", "contents: write"]
    jobs = _jobs(RELEASE)
    assert "      id-token: write\n" in jobs["pypi"]
    assert "      contents: write\n" in jobs["github"]


def test_only_a_tag_can_publish() -> None:
    text = RELEASE.read_text(encoding="utf-8")
    start = text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert re.findall(r"^  ([a-z_]+):", start, re.MULTILINE) == ["push", "workflow_dispatch"]
    assert '    tags: ["v*"]\n' in start
    assert "branches" not in start
    jobs = _jobs(RELEASE)
    assert ON_PUSH in jobs["pypi"]
    assert ON_PUSH in jobs["github"]


def test_the_upload_waits_for_approval_and_does_nothing_else() -> None:
    job = _jobs(RELEASE)["pypi"]
    assert "    environment: pypi\n" in job
    assert "run:" not in job
    used = re.findall(r"uses: ([^@\s]+)", job)
    assert used == ["actions/download-artifact", "pypa/gh-action-pypi-publish"]


def test_a_tag_needs_the_approval_rule() -> None:
    # GitHub creates a missing environment without any protection.
    job = _jobs(RELEASE)["check"]
    assert "environments/pypi" in job
    assert "required_reviewers" in job
    assert "continue-on-error" not in RELEASE.read_text(encoding="utf-8")


def test_the_package_contents_are_checked() -> None:
    job = _jobs(FOLDER / "ci.yml")["build"]
    for name in ("superpowers", "github", "devcontainer", "tools"):
        assert name in job


def test_order_of_the_jobs() -> None:
    jobs = _jobs(RELEASE)
    needs = {name: re.findall(r"^    needs: (.*)$", job, re.M) for name, job in jobs.items()}
    assert needs == {"check": [], "package": ["check"], "pypi": ["package"], "github": ["pypi"]}
    assert "    uses: ./.github/workflows/ci.yml\n" in jobs["package"]
    assert "always()" not in RELEASE.read_text(encoding="utf-8")
