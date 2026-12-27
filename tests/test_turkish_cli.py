"""The command line in Turkish: the same behaviour, other words."""

import io
import ipaddress
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from kapici import cli, config, export, scanner, store, system, texts
from kapici.cli import app

runner = CliRunner()
ROUTER = scanner.Gateway(ipaddress.IPv4Address("192.168.1.1"), "00:11:22:33:44:55", "eth0")
ONE = [scanner.Device(ipaddress.IPv4Address("192.168.1.5"), "aa:bb:cc:dd:ee:01")]
TWO = [*ONE, scanner.Device(ipaddress.IPv4Address("192.168.1.6"), "aa:bb:cc:dd:ee:02")]
MOVED = [scanner.Device(ipaddress.IPv4Address("192.168.1.9"), "aa:bb:cc:dd:ee:01"), TWO[1]]


@pytest.fixture(autouse=True)
def network(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # a relative path in a test never means the repository
    (tmp_path / "broken.db").write_text("not a database, " * 100)
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: ROUTER)


def _scan(monkeypatch: pytest.MonkeyPatch, found: list[scanner.Device]) -> Any:
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: found)
    return runner.invoke(app, ["scan", "--network", "192.168.1.0/24"])


HELP = """
import json
import typer.main
from kapici import cli
from kapici.turkish import TURKISH

def walk(command, path):
    yield path, command.help
    for param in command.params:
        if param.name not in ("help", "install_completion", "show_completion"):
            yield f"{path} {param.name}", getattr(param, "help", None)
    for name, sub in getattr(command, "commands", {}).items():
        yield from walk(sub, f"{path} {name}")

known = set(TURKISH.values())
print(json.dumps([
    [path, text] for path, text in walk(typer.main.get_command(cli.app), "kapici")
    if text not in known and path not in ("kapici schedule check", "kapici scan scheduled_run")
]))
"""


def _python(*args: str, **env: str) -> "subprocess.CompletedProcess[bytes]":
    # On GitHub, Typer would add colours even if nobody can see them.
    inherited = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "FORCE_COLOR")}
    return subprocess.run(  # noqa: S603
        [sys.executable, *args],
        env={**inherited, "COLUMNS": "100", **env},
        capture_output=True,
        check=False,
    )


def test_help_is_turkish() -> None:
    done = _python("-c", HELP, KAPICI_LANG="tr", PYTHONUTF8="1")
    assert done.returncode == 0, done.stderr
    # The one text with a number in it.
    assert [path for path, _ in json.loads(done.stdout)] == ["kapici name set name"]


def test_typer_headings_are_turkish() -> None:
    done = _python("-m", "kapici", "scan", "--help", KAPICI_LANG="tr", PYTHONUTF8="1")
    output = done.stdout.decode("utf-8")
    assert "Seçenekler" in output
    assert "varsayılan" in output
    assert "Options" not in output
    done = _python("-m", "kapici", "scna", KAPICI_LANG="tr", PYTHONUTF8="1")
    assert done.returncode == 2
    assert "Hata" in done.stderr.decode("utf-8")


ALL_HELP = """
import contextlib
from kapici.cli import app
import typer.main


def show(command, path):
    print("##", *path)
    with contextlib.suppress(SystemExit):
        app([*path, "--help"], prog_name="kapici")
    for name, child in getattr(command, "commands", {}).items():
        show(child, [*path, name])


show(typer.main.get_command(app), [])
"""


@pytest.mark.parametrize("code", ["tr", "en"])
def test_the_help_of_typer_itself_is_translated(code: str) -> None:
    done = _python("-c", ALL_HELP, KAPICI_LANG=code, PYTHONUTF8="1")
    assert done.returncode == 0, done.stderr
    pages = done.stdout.decode("utf-8").split("##")[1:]
    assert len(pages) > 15 and "Usage: kapici [OPTIONS]" in pages[0]
    ours, others = "Bu mesajı gösterir ve çıkar.", "Show this message and exit."
    if code == "en":
        ours, others = others, ours
    for page in pages:
        assert ours in page
        assert others not in page
    assert ("Install completion" in pages[0]) is (code == "en")
    assert ("Show completion" in pages[0]) is (code == "en")


@pytest.mark.parametrize("code", ["tr", "en"])
@pytest.mark.parametrize("command", ["version", "--help"])
def test_a_changed_typer_breaks_no_command(code: str, command: str) -> None:
    script = (
        "from kapici import cli\n"
        "def fail(self, ctx): raise AttributeError('gone')\n"
        "cli.typer.main.get_command(cli.app)  # as before\n"
        "translate = cli._translate_options\n"
        "class Changed:\n"
        "    params = ()\n"
        "    get_help_option = fail\n"
        "cli._translate_options = lambda command: translate(Changed())\n"
        f"cli.app([{command!r}], prog_name='kapici')\n"
    )
    done = _python("-c", script, KAPICI_LANG=code, PYTHONUTF8="1")
    assert done.returncode == 0, done.stderr
    assert b"kapici" in done.stdout


def test_help_to_a_narrow_encoding_does_not_crash() -> None:
    done = _python("-m", "kapici", "--help", KAPICI_LANG="tr", PYTHONIOENCODING="cp1252")
    assert done.returncode == 0, done.stderr


def test_scan_and_devices_in_turkish(monkeypatch: pytest.MonkeyPatch, turkish: None) -> None:
    first = _scan(monkeypatch, ONE).output
    assert "Ev ağı kaydedildi" in first
    assert "1 cihaz bulundu" in first
    assert "YENİ" in _scan(monkeypatch, TWO).output
    lines = _scan(monkeypatch, MOVED).stdout.splitlines()
    heading, moved = lines[0], next(line for line in lines if "192.168.1.9" in line)
    assert heading.split() == ["IP", "MAC", "DURUM", "CİHAZ"]
    assert heading.index("DURUM") == moved.index("IP DEĞİŞTİ")

    lines = runner.invoke(app, ["devices"]).stdout.splitlines()
    assert lines[0].split("  ")[0] == "MAC"
    for title in ("SON IP", "İLK GÖRÜLME", "SON GÖRÜLME", "CİHAZ"):
        assert title in lines[0]
    assert lines[0].index("SON IP") == lines[1].index("192.168.")
    assert lines[0].index("İLK GÖRÜLME") == lines[1].index(f"{datetime.now():%Y}")


def test_labels_fit_their_columns(turkish: None) -> None:
    labels = [texts.t(label) for label in cli.EVENT_LABELS.values()]
    assert labels == ["YENİ", "DÖNDÜ", "IP DEĞİŞTİ"]
    assert max(map(len, labels)) <= 11
    assert all(len(texts.t(title)) <= 17 for title in ("FIRST SEEN", "LAST SEEN", "LAST IP"))


@pytest.mark.parametrize(
    ("answer", "forgotten"),
    [("e", True), ("E", True), ("evet", True), ("EVET", True), ("y", True), ("yes", True)]
    + [("h", False), ("H", False), ("hayır", False), ("Hayır", False), ("HAYIR", False)]
    + [("hayir", False), ("n", False), ("no", False), ("", False), (" e ", True)],
)
def test_answers(
    monkeypatch: pytest.MonkeyPatch, turkish: None, answer: str, forgotten: bool
) -> None:
    _scan(monkeypatch, ONE)
    result = runner.invoke(app, ["home", "forget"], input=f"{answer}\n")
    assert result.exit_code == 0
    assert "[e/H]" in result.output
    assert (runner.invoke(app, ["home"]).stdout == "") is forgotten


def test_unknown_answer_asks_again(monkeypatch: pytest.MonkeyPatch, turkish: None) -> None:
    _scan(monkeypatch, ONE)
    result = runner.invoke(app, ["home", "forget"], input="belki\nh\n")
    assert result.output.count("[e/H]") == 2
    assert "192.168.1.0/24" in runner.invoke(app, ["home"]).stdout


def test_end_of_input_changes_nothing(monkeypatch: pytest.MonkeyPatch, turkish: None) -> None:
    _scan(monkeypatch, ONE)
    assert runner.invoke(app, ["home", "forget"], input="belki\n").exit_code == 1
    assert "192.168.1.0/24" in runner.invoke(app, ["home"]).stdout


def test_default_yes(monkeypatch: pytest.MonkeyPatch, turkish: None) -> None:
    prompts: list[str] = []

    def prompt(text: str, **kwargs: object) -> str:
        prompts.append(text)
        return ""

    monkeypatch.setattr(cli.typer, "prompt", prompt)
    assert cli._confirm("Devam?", default=True)
    assert prompts == ["Devam? [E/h]"]


@pytest.mark.parametrize(
    ("args", "code"),
    [
        (["scan", "--network", "8.8.8.0/24"], 2),
        (["devices", "--db", "broken.db"], 4),
        (["backup"], 2),
        (["restore", "yok.db"], 2),
        (["export", "liste.txt"], 2),
        (["notify", "test"], 6),
        (["schedule", "check"], 7),
    ],
)
def test_exit_codes_are_the_same(args: list[str], code: int) -> None:
    english = runner.invoke(app, args)
    texts.use("tr")
    turkish = runner.invoke(app, args)
    assert (english.exit_code, turkish.exit_code) == (code, code)
    assert english.output != turkish.output
    assert "Hata: " in turkish.output
    assert "Error" not in turkish.output


def test_export_is_the_same_in_both_languages(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _scan(monkeypatch, ONE)
    with store.open_db(store.default_db_path()) as conn:
        known = store.list_devices(conn)
    conn.close()
    now = datetime.now().astimezone()
    english = export.to_csv(known, ","), export.to_json(known, now)
    texts.use("tr")
    assert (export.to_csv(known, ","), export.to_json(known, now)) == english


@pytest.fixture
def code_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_console_code_page", lambda: 857)
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.delenv("PYTHONUTF8", raising=False)
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)


def _written(monkeypatch: pytest.MonkeyPatch, *, real: bool = True) -> bytes:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1254", newline="\n")
    if real:
        monkeypatch.setattr(sys, "__stdout__", stream)
    cli.make_output_safe(stream)
    stream.write("ağ ı ş")
    stream.flush()
    return raw.getvalue()


def test_redirected_output_uses_the_console_encoding(
    code_page: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _written(monkeypatch) == "ağ ı ş".encode("cp857")


def test_other_streams_keep_their_encoding(
    code_page: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _written(monkeypatch, real=False) == "ağ ı ş".encode("cp1254")


@pytest.mark.parametrize("number", [0, 99999])
def test_unusable_code_page_is_ignored(
    code_page: None, monkeypatch: pytest.MonkeyPatch, number: int
) -> None:
    monkeypatch.setattr(cli, "_console_code_page", lambda: number)
    assert _written(monkeypatch) == "ağ ı ş".encode("cp1254")


def test_no_console_is_no_code_page(code_page: None, monkeypatch: pytest.MonkeyPatch) -> None:
    # Since Python 3.14, "cp0" is an encoding on Windows.
    monkeypatch.setattr(cli, "_console_code_page", lambda: 0)
    monkeypatch.setattr(cli.codecs, "lookup", lambda name: pytest.fail(f"looked up {name}"))
    assert cli._redirected_encoding() is None


@pytest.mark.parametrize("name", ["PYTHONUTF8", "PYTHONIOENCODING"])
def test_chosen_encoding_is_kept(
    code_page: None, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setenv(name, "1")
    assert _written(monkeypatch) == "ağ ı ş".encode("cp1254")


@pytest.mark.parametrize(
    ("config_text", "expected"),
    [
        ("[notify", "geçerli bir TOML dosyası değil"),
        ("notify = 1", "bir bölüm olmalı"),
        ('[notify]\ntopic = "gizli konu"', "topic 1-64 karakter"),
        ('[notify]\ntopic = "gizli"\ntoken = "tk gizli"', "token'larda hiç bulunmayan"),
        ('[notify]\ntopic = "gizli"\nserver = "http://x"', "allow_http = true yazın"),
        ('[notify]\ntopic = "gizli"\nserver = "http://x"\ntoken = "tkgizli"', "şifrelenmeden"),
        ('[notify]\ntopic = "gizli"\nserver = "https://gizli:p@x"', "parola içermemeli"),
        ('[notify]\ntopic = "gizli"\ndetail = "gizli"', '"minimal" veya "full"'),
    ],
)
def test_config_errors_in_turkish_hide_secrets(
    turkish: None, config_text: str, expected: str
) -> None:
    path = config.default_config_path()
    path.parent.mkdir(parents=True)
    path.write_text(config_text, encoding="utf-8")
    path.chmod(0o600)
    result = runner.invoke(app, ["notify", "test"])
    assert result.exit_code == 6
    assert expected in result.output
    assert "gizli" not in result.output


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["scan", "-n", "8.8.8.0/24"], "özel bir ağ değil"),
        (["scan", "-n", "10.0.0.0/8"], "--allow-large kullanın"),
        (["scan", "-n", "10.0.0.0/8", "--allow-large"], "en büyük ağ: /16"),
        (["restore", "broken.db"], "Yedek kullanılamıyor"),
        (["restore", "yok.db"], "Böyle bir dosya yok"),
        (["name", "set", "192.168.1.5", " "], "Ad boş olamaz"),
        (["name", "set", "192.168.1.5", "10.0.0.1"], "benzeyemez"),
    ],
)
def test_errors_in_turkish(turkish: None, args: list[str], expected: str) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert expected in result.output


@pytest.mark.parametrize(("windows", "expected"), [(True, "Npcap'i kurup"), (False, "ham soket")])
def test_missing_permission_in_turkish(
    monkeypatch: pytest.MonkeyPatch, turkish: None, windows: bool, expected: str
) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: windows)

    def refuse(**kwargs: object) -> None:
        raise scanner.ScanPermissionError(scanner.permission_hint())

    monkeypatch.setattr(scanner, "probe_gateway", refuse)
    result = runner.invoke(app, ["scan", "-n", "192.168.1.0/24"])
    assert result.exit_code == 3
    assert expected in result.output


@pytest.mark.parametrize(
    "args", [["devices"], ["backup"], ["home"], ["name", "remove", "x"], ["export", "x.csv"]]
)
def test_db_option_with_a_folder(args: list[str], tmp_path: Path) -> None:
    folder = tmp_path / "photos"
    folder.mkdir(mode=0o755)
    before = folder.stat().st_mode
    try:
        result = runner.invoke(app, [*args, "--db", str(folder)])
        assert result.exit_code == 4
        assert "it is a folder, not a file" in " ".join(result.output.split())
        assert folder.stat().st_mode == before
        texts.use("tr")
        result = runner.invoke(app, [*args, "--db", str(folder)])
        assert "bu bir klasör, dosya değil" in " ".join(result.output.split())
    finally:
        folder.chmod(0o755)
    assert list(folder.iterdir()) == []


@pytest.mark.parametrize(
    ("encoding", "expected"),
    [("cp857", "ağ... 'a' \"b\" - - ?"), ("cp437", "a?... 'a' \"b\" - - ?"), ("utf-8", None)],
)
def test_missing_characters_become_plain_text(encoding: str, expected: str | None) -> None:
    text = "ağ… ‘a’ “b” – — ☃"
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding=encoding, newline="\n")
    cli.make_output_safe(stream)
    stream.write(text)
    stream.flush()
    assert raw.getvalue().decode(encoding) == (expected or text)


def test_arguments_reach_typer_unexpanded(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(cli.TyperGroup, "main", lambda self, *a, **k: seen.update(k))
    app(["version"])
    assert seen["windows_expand_args"] is False


@pytest.mark.parametrize("name", ["TV *", "%KAPICI_TEST%", "$KAPICI_TEST", "~", "?.db"])
def test_a_name_is_stored_as_typed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    # A real process: on Windows, Typer would expand the arguments itself.
    _scan(monkeypatch, ONE)
    for other in ("TV 1", "TV 2", "a.db"):
        (tmp_path / other).write_text("")
    monkeypatch.setenv("KAPICI_TEST", "expanded")
    done = _python("-m", "kapici", "name", "set", "192.168.1.5", name, PYTHONUTF8="1")
    assert done.returncode == 0, done.stderr
    assert f"Named: {name}" in done.stdout.decode("utf-8")


@pytest.fixture
def home_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A home folder, on a system that counts as Windows."""
    folder = tmp_path / "home"
    folder.mkdir()
    for name in ("HOME", "USERPROFILE", "KAPICI_TEST"):
        monkeypatch.setenv(name, str(folder))
    monkeypatch.setattr(system, "is_windows", lambda: True)
    return folder


@pytest.mark.parametrize("start", ["~", "$KAPICI_TEST"])
def test_paths_are_expanded_on_windows(
    monkeypatch: pytest.MonkeyPatch, home_folder: Path, tmp_path: Path, start: str
) -> None:
    # The Windows shells leave ~ and variables to the program.
    _scan(monkeypatch, ONE)
    before = sorted(p.name for p in tmp_path.iterdir())
    for args in (["backup", f"{start}/b.db"], ["export", f"{start}/x.csv"]):
        assert runner.invoke(app, args).exit_code == 0
    assert runner.invoke(app, ["restore", "--yes", f"{start}/b.db"]).exit_code == 0
    result = runner.invoke(app, ["devices", "--db", f"{start}/b.db"])
    assert "aa:bb:cc:dd:ee:01" in result.stdout
    assert {"b.db", "x.csv"} <= {p.name for p in home_folder.iterdir()}
    assert sorted(p.name for p in tmp_path.iterdir()) == before


def test_an_existing_path_is_taken_as_typed(home_folder: Path, tmp_path: Path) -> None:
    (tmp_path / "$KAPICI_TEST").write_text("x")
    assert cli._expand_path(Path("$KAPICI_TEST")) == Path("$KAPICI_TEST")
    assert cli._expand_path(None) is None


def test_paths_are_left_to_the_shell_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: False)
    assert cli._expand_path(Path("~/x")) == Path("~/x")


@pytest.mark.skipif(sys.platform != "win32", reason="needs a real Windows")
def test_percent_variables_in_a_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _scan(monkeypatch, ONE)
    path = r"%LOCALAPPDATA%\kapici\kapici.db"
    done = _python("-m", "kapici", "devices", "--db", path, PYTHONUTF8="1")
    assert "aa:bb:cc:dd:ee:01" in done.stdout.decode("utf-8"), done.stderr


def test_tracebacks_never_show_values() -> None:
    # A token or topic could be in a local variable.
    assert app.pretty_exceptions_show_locals is False
