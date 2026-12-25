"""Looking texts up, and the checks that no translation is missing or wrong."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path
from string import Formatter

import pytest

from kapici import texts
from kapici.turkish import TURKISH

SOURCE = Path(texts.__file__).parent


def _called(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else ""


def _lookups() -> Iterator[tuple[str, str, ast.expr]]:
    """Every call of t and mark: which one, where, and its first argument."""
    for path in sorted(SOURCE.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and _called(node.func) in ("t", "mark"):
                yield _called(node.func), f"{path.name}:{node.lineno}", node.args[0]


def _marked() -> set[str]:
    return {
        arg.value
        for _, _, arg in _lookups()
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
    }


def _placeholders(text: str) -> list[str]:
    return sorted({name for _, name, _, _ in Formatter().parse(text) if name is not None})


def test_english_by_default() -> None:
    assert texts.current() == "en"
    assert texts.t("{count} left", count=3) == "3 left"


def test_turkish_when_chosen(monkeypatch: pytest.MonkeyPatch, turkish: None) -> None:
    monkeypatch.setitem(TURKISH, "{count} left", "{count} kaldı")
    assert texts.current() == "tr"
    assert texts.t("{count} left", count=3) == "3 kaldı"


def test_values_with_braces_stay_as_they_are() -> None:
    assert texts.t("Named: {name}", name="{x} {0}") == "Named: {x} {0}"


def test_every_text_is_a_plain_string() -> None:
    wrong = [
        where
        for kind, where, arg in _lookups()
        if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str))
        and not (kind == "t" and isinstance(arg, ast.Name | ast.Attribute | ast.Subscript))
    ]
    assert not wrong, "t and mark need the text itself, not an f-string or a call"


def test_every_text_has_a_translation() -> None:
    assert sorted(_marked() - TURKISH.keys()) == []


def test_no_translation_is_left_over() -> None:
    assert sorted(TURKISH.keys() - _marked()) == []


@pytest.mark.parametrize("english", TURKISH)
def test_translation_matches(english: str) -> None:
    turkish = TURKISH[english]
    assert _placeholders(turkish) == _placeholders(english)
    commands = re.compile(r"`[^`]+`")
    assert sorted(commands.findall(turkish)) == sorted(commands.findall(english))
    options = re.compile(r"(?<!\S)--[a-z-]+")
    assert sorted(options.findall(turkish)) == sorted(options.findall(english))
    assert turkish.count("\n") == english.count("\n")


SQL = re.compile(r"\s*(SELECT|INSERT|UPDATE|DELETE|CREATE|PRAGMA|ALTER|BEGIN|DROP|ATTACH|DETACH)\b")
TWO_WORDS = re.compile(r"[^\W\d_]{2,}.*\s.*[^\W\d_]{2,}", re.DOTALL)
# Texts that are never translated: the start of each, and why.
EXCEPTIONS: dict[str, dict[str, str]] = {
    "cli.py": {"kapici scan": "a command", "sudo kapici scan": "a command"},
    "backup.py": {
        "typeof({})": "SQL",
        "mac, last_ip": "column names",
        "id, ": "column names",
        "scan_id, ": "column names",
    },
    "config.py": {
        "^(?P<key>": "a pattern",
        "[notify]\nserver = ": "written into the config file",
    },
    "handover.py": {"still root": "caught in the child process"},
    "runlog.py": {"ok {} devices": "the log", "a time without a zone": "caught in load_state"},
    "scanner.py": {"not available at layer 2": "compared with a message from Scapy"},
    "schedule_linux.py": {
        "-P -m kapici scan": "a command",
        "# Written by `kapici schedule install`": "a unit file",
    },
    "schedule_windows.py": {
        "-P -m kapici scan": "a command",
        "<?xml": "the task",
        "Kapici scan (": "the name of the task",
        "incomplete task": "caught in the same function",
    },
}


def _unmarked(module: str) -> list[str]:
    tree = ast.parse((SOURCE / module).read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))  # a docstring
        elif isinstance(node, ast.Call) and _called(node.func) in ("t", "mark"):
            skip.add(id(node.args[0]))
        elif isinstance(node, ast.JoinedStr):
            skip.update(id(part) for part in node.values)
    found = []
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.JoinedStr):
            text = "".join(p.value if isinstance(p, ast.Constant) else "{}" for p in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        else:
            continue
        if TWO_WORDS.search(text) and not SQL.match(text):
            found.append(text)
    return found


@pytest.mark.parametrize(
    "module", [path.name for path in sorted(SOURCE.glob("*.py")) if path.name != "turkish.py"]
)
def test_no_unmarked_text(module: str) -> None:
    allowed = tuple(EXCEPTIONS.get(module, {}))
    assert [text for text in _unmarked(module) if not text.startswith(allowed or "\0")] == []
