"""The guides: links that work, both languages, and no clone needed."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
if not (ROOT / "docs" / "tr").exists():
    pytest.skip("no guides here", allow_module_level=True)

ENGLISH = sorted((ROOT / "docs").glob("*.md"))
TURKISH = sorted((ROOT / "docs" / "tr").glob("*.md"))
PAGES = [ROOT / "README.md", ROOT / "README.tr.md", *ENGLISH, *TURKISH]
HERE = "https://github.com/barissevinc1/kapici/blob/main/"
FENCE = re.compile(r"^```.*?^```$", re.MULTILINE | re.DOTALL)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _links(path: Path) -> list[str]:
    return re.findall(r"\]\(([^)\s]+)\)", FENCE.sub("", _read(path)))


def _anchors(path: Path) -> set[str]:
    headings = re.findall(r"^#+ (.+)$", FENCE.sub("", _read(path)), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-") for text in headings}


def _name(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


@pytest.mark.parametrize("page", PAGES, ids=_name)
def test_links_lead_somewhere(page: Path) -> None:
    for link in _links(page):
        if link.startswith(HERE):
            target, _, anchor = link.removeprefix(HERE).partition("#")
            path = ROOT / target
        elif re.match(r"[a-z]+:", link):
            continue
        else:
            target, _, anchor = link.partition("#")
            path = page.parent / target if target else page
        # The source package leaves out the files for contributors.
        if (ROOT / ".github").exists() or path.is_relative_to(ROOT / "docs"):
            assert path.exists(), link
        assert not anchor or anchor in _anchors(path), link


def test_the_readme_has_full_links() -> None:
    # PyPI shows the same page, and has none of the other files.
    assert [link for link in _links(ROOT / "README.md") if not link.startswith("https://")] == []


@pytest.mark.parametrize("page", ENGLISH, ids=_name)
def test_guides_exist_in_both_languages(page: Path) -> None:
    found = re.match(r"# .+\n\n\[Türkçe\]\((tr/[a-z-]+\.md)\)\n", _read(page))
    assert found
    back = re.match(r"# .+\n\n\[English\]\(\.\./([a-z-]+\.md)\)\n", _read(ROOT / "docs" / found[1]))
    assert back
    assert back[1] == page.name
    assert len(ENGLISH) == len(TURKISH)


@pytest.mark.parametrize("page", PAGES, ids=_name)
def test_guides_do_not_need_a_clone(page: Path) -> None:
    text = re.split(r"^## (?:Development|Geliştirme)$", _read(page), flags=re.MULTILINE)[0]
    assert ".venv" not in text


def _commands(path: Path) -> list[str]:
    lines = [
        line for block in FENCE.findall(_read(path)) for line in block.splitlines()[1:-1] if line
    ]
    return [line for line in lines if not line.startswith("#")]


@pytest.mark.parametrize("name", ["install.md", "tr/kurulum.md"])
def test_deleting_is_a_step_of_its_own(name: str) -> None:
    # Pasted as one block, the deletion would run even if the step before it failed.
    blocks = [
        b for b in FENCE.findall(_read(ROOT / "docs" / name)) if "/kapici" in b or "\\kapici" in b
    ]
    deleting = [b for b in blocks if "Remove-Item" in b or "sudo rm" in b]
    assert len(deleting) == 2
    for block in deleting:
        assert "schedule" not in block
        # A clone has no pyvenv.cfg in its top folder.
        assert "Remove-Item" not in block or 'if (Test-Path "$HOME\\kapici\\pyvenv.cfg")' in block


def test_the_install_guides_have_the_same_commands() -> None:
    commands = _commands(ROOT / "docs" / "install.md")
    assert commands == _commands(ROOT / "docs" / "tr" / "kurulum.md")
    assert len(commands) > 10
