"""Which language applies."""

import ctypes
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import config, files, language, system
from kapici.cli import app


def _write(text: str) -> Path:
    path = config.default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(language, "from_system", lambda env: "tr")
    _write('language = "tr"\n')
    monkeypatch.setenv("KAPICI_LANG", "en")
    assert language.detect() == ("en", "env")
    monkeypatch.delenv("KAPICI_LANG")
    assert language.detect() == ("tr", "config")
    _write('language = "en"\n')
    assert language.detect() == ("en", "config")
    _write("")
    assert language.detect() == ("tr", "system")


@pytest.mark.parametrize(
    ("value", "expected"),
    [("tr", "tr"), (" TR ", "tr"), ("en", "en"), ("", None), ("de", None), ("turkish", None)],
)
def test_variable(value: str, expected: str | None) -> None:
    assert language.from_env({"KAPICI_LANG": value}) == expected


@pytest.mark.parametrize(
    "text",
    ['language = "de"', "language = 5", "language = [", "[language]\ntr = 1", "[x]\nlanguage='tr'"],
)
def test_unusable_config_is_no_answer(text: str) -> None:
    _write(text)
    assert language.from_config() is None


def test_unreadable_config_is_no_answer() -> None:
    config.default_config_path().mkdir(parents=True)
    assert language.from_config() is None


def test_no_home_folder_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(config, "default_config_path", fail)
    assert language.from_config() is None


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"LANG": "tr_TR.UTF-8"}, "tr"),
        ({"LANG": "tr"}, "tr"),
        ({"LANG": "tr.UTF-8"}, "tr"),
        ({"LANG": "en_US.UTF-8"}, "en"),
        ({"LANG": "C.UTF-8"}, "en"),
        ({"LANG": "trv_TW.UTF-8"}, "en"),
        ({}, "en"),
        ({"LC_ALL": "", "LANG": "tr_TR.UTF-8"}, "tr"),
        ({"LC_ALL": "en_US.UTF-8", "LANG": "tr_TR.UTF-8"}, "en"),
        ({"LC_MESSAGES": "tr_TR.UTF-8", "LANG": "en_US.UTF-8"}, "tr"),
    ],
)
def test_linux_variables(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], expected: str
) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: False)
    assert language.from_system(env) == expected


@pytest.mark.parametrize(("number", "expected"), [(0x041F, "tr"), (0x0409, "en"), (0, "en")])
def test_windows_display_language(
    monkeypatch: pytest.MonkeyPatch, number: int, expected: str
) -> None:
    kernel32 = SimpleNamespace(GetUserDefaultUILanguage=lambda: number)
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel32), raising=False)
    assert language.from_system({"LANG": "tr_TR.UTF-8"}) == expected


def test_windows_without_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(), raising=False)
    assert language.from_system({}) == "en"


runner = CliRunner()


def _language(*args: str) -> Any:
    return runner.invoke(app, ["language", *args])


def test_shows_language_and_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(language, "from_system", lambda env: "en")
    assert _language().output == "Language: English (from KAPICI_LANG).\n"
    monkeypatch.delenv("KAPICI_LANG")
    assert _language().output == "Language: English (from the system).\n"
    _write('language = "en"\n')
    assert _language().output == "Language: English (chosen with `kapici language`).\n"


def test_confirms_in_the_new_language(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(language, "from_system", lambda env: "en")
    monkeypatch.delenv("KAPICI_LANG")
    result = _language("tr")
    assert (result.exit_code, result.output) == (
        0,
        "Dil: Türkçe (`kapici language` ile seçildi).\n",
    )
    assert language.detect() == ("tr", "config")
    assert _language("auto").output == "Language: English (from the system).\n"
    assert language.detect() == ("en", "system")


def test_says_when_the_variable_wins() -> None:
    result = _language("tr")
    assert "Dil: Türkçe" in result.output
    assert "KAPICI_LANG" in result.output
    assert language.detect() == ("en", "env")


def test_exit_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _language("de").exit_code == 2
    path = _write("language = [")
    assert _language("tr").exit_code == 2
    assert path.read_text(encoding="utf-8") == "language = ["
    _write("")

    def fail(*args: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(files, "replace", fail)
    result = _language("tr")
    assert result.exit_code == 8
    assert "Permission denied" in result.output


def test_other_commands_run_with_a_broken_config(monkeypatch: pytest.MonkeyPatch) -> None:
    _write("language = [")
    env = {**os.environ, "PYTHONUTF8": "1"}
    del env["KAPICI_LANG"]
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "kapici", "devices"], env=env, capture_output=True, check=False
    )
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("text", ["x = " + "9" * 5000, "x = " + "[" * 3000])
def test_config_that_breaks_the_parser(text: str) -> None:
    path = _write(text)
    assert language.from_config() is None
    result = _language("tr")
    assert result.exit_code == 2
    assert isinstance(result.exception, SystemExit)
    assert path.read_text(encoding="utf-8") == text
