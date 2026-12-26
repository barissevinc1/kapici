import os
import re
import stat
import sys
from pathlib import Path

import pytest

from kapici import config, system

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")


def write(path: Path, text: str, mode: int = 0o600) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.chmod(path, mode)
    return path


@pytest.fixture
def cfg_path(isolated_config: Path) -> Path:
    return isolated_config / "kapici" / "config.toml"


def test_default_path_follows_xdg(isolated_config: Path) -> None:
    assert config.default_config_path() == isolated_config / "kapici" / "config.toml"


def test_windows_config_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: True)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert config.default_config_path() == tmp_path / "Roaming" / "kapici" / "config.toml"


def test_missing_file_or_section_means_off(cfg_path: Path) -> None:
    assert config.load_notify_config(cfg_path) is None
    write(cfg_path, "[other]\nx = 1\n")
    assert config.load_notify_config(cfg_path) is None


def test_defaults(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\ntopic = "kapici-abc"\n')
    cfg = config.load_notify_config(cfg_path)
    assert cfg is not None
    assert cfg.server == "https://ntfy.sh"
    assert cfg.topic == "kapici-abc"
    assert cfg.detail == "minimal"
    assert cfg.events == frozenset({"new"})
    assert cfg.token is None
    assert cfg.allow_http is False


def test_trailing_slash_is_stripped(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\nserver = "https://example.org/ntfy/"\ntopic = "t"\n')
    cfg = config.load_notify_config(cfg_path)
    assert cfg is not None and cfg.server == "https://example.org/ntfy"


def test_http_refused(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\nserver = "http://10.0.0.2"\ntopic = "t"\n')
    with pytest.raises(config.ConfigError, match="https"):
        config.load_notify_config(cfg_path)


def test_http_allowed_with_flag(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\nserver = "http://10.0.0.2"\ntopic = "t"\nallow_http = true\n')
    cfg = config.load_notify_config(cfg_path)
    assert cfg is not None and cfg.server == "http://10.0.0.2"


def test_http_never_with_token(cfg_path: Path) -> None:
    write(
        cfg_path,
        '[notify]\nserver = "http://10.0.0.2"\ntopic = "t"\nallow_http = true\ntoken = "tk_x"\n',
    )
    with pytest.raises(config.ConfigError, match="token"):
        config.load_notify_config(cfg_path)
    write(cfg_path, '[notify]\nserver = "http://10.0.0.2"\ntopic = "t"\nallow_http = true\n')
    with pytest.raises(config.ConfigError, match="token"):
        config.load_notify_config(cfg_path, env={"KAPICI_NTFY_TOKEN": "tk_env"})


@pytest.mark.parametrize("topic", ["", "has space", "a/b", "x" * 65])
def test_bad_topic(cfg_path: Path, topic: str) -> None:
    write(cfg_path, f'[notify]\ntopic = "{topic}"\n')
    with pytest.raises(config.ConfigError, match="topic"):
        config.load_notify_config(cfg_path)


def test_missing_topic(cfg_path: Path) -> None:
    write(cfg_path, "[notify]\n")
    with pytest.raises(config.ConfigError, match="topic"):
        config.load_notify_config(cfg_path)


def test_bad_detail(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\ntopic = "t"\ndetail = "everything"\n')
    with pytest.raises(config.ConfigError, match="detail"):
        config.load_notify_config(cfg_path)


@pytest.mark.parametrize("events", ['["new", "left"]', '"new"'])
def test_bad_event(cfg_path: Path, events: str) -> None:
    write(cfg_path, f'[notify]\ntopic = "t"\nevents = {events}\n')
    with pytest.raises(config.ConfigError, match="events"):
        config.load_notify_config(cfg_path)


@POSIX
def test_token_in_loose_file_refused(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\ntopic = "t"\ntoken = "tk_secret"\n', mode=0o644)
    with pytest.raises(config.ConfigError, match="chmod 600") as exc:
        config.load_notify_config(cfg_path)
    assert "tk_secret" not in str(exc.value)


def test_windows_skips_mode_check(cfg_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "is_windows", lambda: True)
    write(cfg_path, '[notify]\ntopic = "t"\ntoken = "tk_secret"\n', mode=0o644)
    cfg = config.load_notify_config(cfg_path)
    assert cfg is not None and cfg.token == "tk_secret"


def test_env_token_overrides(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\ntopic = "t"\ntoken = "tk_file"\n')
    cfg = config.load_notify_config(cfg_path, env={"KAPICI_NTFY_TOKEN": "tk_env"})
    assert cfg is not None and cfg.token == "tk_env"


def test_empty_env_token_is_ignored(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\ntopic = "t"\n')
    cfg = config.load_notify_config(cfg_path, env={"KAPICI_NTFY_TOKEN": ""})
    assert cfg is not None and cfg.token is None


def test_invalid_toml_is_config_error(cfg_path: Path) -> None:
    write(cfg_path, "[notify\ntopic = \n")
    with pytest.raises(config.ConfigError):
        config.load_notify_config(cfg_path)


def test_token_not_in_repr_or_errors(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\ntopic = "t"\ntoken = "tk_secret"\n')
    cfg = config.load_notify_config(cfg_path)
    assert cfg is not None
    assert "tk_secret" not in repr(cfg)
    write(cfg_path, '[notify]\ntopic = "t"\ntoken = "tk_secret"\ndetail = "bad"\n')
    with pytest.raises(config.ConfigError) as exc:
        config.load_notify_config(cfg_path)
    assert "tk_secret" not in str(exc.value)


def test_init_creates_owner_only_file_with_random_topic(tmp_path: Path) -> None:
    first = config.init_notify_config(tmp_path / "a" / "config.toml")
    second = config.init_notify_config(tmp_path / "b" / "config.toml")
    assert re.fullmatch(r"kapici-[a-z0-9]{24}", first.topic)
    assert first.topic != second.topic
    loaded = config.load_notify_config(tmp_path / "a" / "config.toml")
    assert loaded == first
    if sys.platform != "win32":
        assert stat.S_IMODE((tmp_path / "a" / "config.toml").stat().st_mode) == 0o600
        assert stat.S_IMODE((tmp_path / "a").stat().st_mode) == 0o700


def test_init_appends_to_existing_file(cfg_path: Path) -> None:
    write(cfg_path, "[other]\nx = 1\n")
    created = config.init_notify_config(cfg_path)
    assert "[other]" in cfg_path.read_text()
    assert config.load_notify_config(cfg_path) == created


def test_init_refuses_existing_section(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\ntopic = "t"\n')
    with pytest.raises(config.ConfigError, match="already"):
        config.init_notify_config(cfg_path)
    assert cfg_path.read_text() == '[notify]\ntopic = "t"\n'


def test_credentials_in_server_url_refused(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\nserver = "https://me:hunter2@example.org"\ntopic = "t"\n')
    with pytest.raises(config.ConfigError, match="KAPICI_NTFY_TOKEN") as exc:
        config.load_notify_config(cfg_path)
    assert "hunter2" not in str(exc.value)


def test_malformed_server_url_is_config_error(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\nserver = "https://[broken"\ntopic = "t"\n')
    with pytest.raises(config.ConfigError, match="https://"):
        config.load_notify_config(cfg_path)


@pytest.mark.parametrize("token", ["tk_se cret", "tk_se\ncret", "tk_secrét"])
def test_malformed_token_refused_without_echo(cfg_path: Path, token: str) -> None:
    write(cfg_path, '[notify]\ntopic = "t"\n')
    with pytest.raises(config.ConfigError, match="token") as exc:
        config.load_notify_config(cfg_path, env={"KAPICI_NTFY_TOKEN": token})
    assert "tk_se" not in str(exc.value)


def test_env_token_surrounding_whitespace_is_ignored(cfg_path: Path) -> None:
    write(cfg_path, '[notify]\ntopic = "t"\n')
    cfg = config.load_notify_config(cfg_path, env={"KAPICI_NTFY_TOKEN": "tk_env\r\n"})
    assert cfg is not None and cfg.token == "tk_env"


@pytest.mark.parametrize(
    "server",
    [
        "https://example.org/a b",
        "https://example.org/é",
        "https://example.org:abc",
        "https://example.org/?x=1",
        "https://example.org/#x",
    ],
)
def test_unusable_server_urls_refused(cfg_path: Path, server: str) -> None:
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_text(f'[notify]\nserver = "{server}"\ntopic = "t"\n', encoding="utf-8")
    with pytest.raises(config.ConfigError, match="server"):
        config.load_notify_config(cfg_path)


def test_file_saved_with_bom_loads(cfg_path: Path) -> None:
    # Some Windows editors put a byte order mark at the start of UTF-8 files.
    cfg_path.parent.mkdir(parents=True)
    cfg_path.write_bytes(b'\xef\xbb\xbf[notify]\r\ntopic = "t"\r\n')
    cfg = config.load_notify_config(cfg_path)
    assert cfg is not None and cfg.topic == "t"


def test_unreadable_file_is_config_error(cfg_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(*args: object, **kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "exists", denied)
    monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(config.ConfigError, match="Permission denied"):
        config.load_notify_config(cfg_path)


def test_init_in_unwritable_folder_is_config_error(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("not a folder")
    with pytest.raises(config.ConfigError):
        config.init_notify_config(tmp_path / "file" / "config.toml")


def _language_file(content: bytes) -> Path:
    path = config.default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_set_language_creates_the_file() -> None:
    config.set_language("tr")
    path = config.default_config_path()
    assert path.read_bytes() == b'language = "tr"\n'
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    ("before", "value", "after"),
    [
        (b'language = "en"\n', "tr", b'language = "tr"\n'),
        (b"language='en'  # mine\nx = 1\n", "tr", b'language="tr"  # mine\nx = 1\n'),
        (
            b'# top\n\n[notify]\ntopic = "a"\n',
            "tr",
            b'language = "tr"\n# top\n\n[notify]\ntopic = "a"\n',
        ),
        (b'# top\nlanguage = "en"\n[notify]\n', None, b"# top\n[notify]\n"),
        (b'language = "en"', None, b""),
        (b"language = 5\n", "en", b'language = "en"\n'),
        (b"[x]\r\ny = 1\r\n", "tr", b'language = "tr"\r\n[x]\r\ny = 1\r\n'),
        (
            b'\xef\xbb\xbflanguage = "en"\r\nx = 1\r\n',
            "tr",
            b'\xef\xbb\xbflanguage = "tr"\r\nx = 1\r\n',
        ),
        (b'[x]\nlanguage = "en"\n', "tr", b'language = "tr"\n[x]\nlanguage = "en"\n'),
        (b'[x]\nlanguage = "en"\n', None, b'[x]\nlanguage = "en"\n'),
        ('# ağ\n"language" = "tr"\n'.encode(), "en", '# ağ\n"language" = "en"\n'.encode()),
    ],
)
def test_set_language_changes_only_its_line(before: bytes, value: str | None, after: bytes) -> None:
    path = _language_file(before)
    config.set_language(value)
    assert path.read_bytes() == after


@pytest.mark.parametrize(
    "content",
    [
        b'x = """\nlanguage = "en"\n"""\n',
        b'x = [\n[1],\n]\nlanguage = "en"\n',
        b"language = [\n1,\n2]\n",
        b"language = [",
        b"\xff\xfe",
    ],
)
def test_set_language_refuses_a_file_it_cannot_edit_safely(content: bytes) -> None:
    path = _language_file(content)
    with pytest.raises(config.ConfigError):
        config.set_language("tr")
    assert path.read_bytes() == content
    assert [p.name for p in path.parent.iterdir()] == [path.name]


def test_auto_without_a_file_creates_none() -> None:
    config.set_language(None)
    assert not config.default_config_path().parent.exists()


@pytest.mark.skipif(os.name != "posix", reason="symbolic links need extra rights on Windows")
def test_set_language_follows_a_symbolic_link(tmp_path: Path) -> None:
    real = tmp_path / "dotfiles.toml"
    real.write_text('language = "en"\n')
    path = config.default_config_path()
    path.parent.mkdir(parents=True)
    path.symlink_to(real)
    config.set_language("tr")
    assert path.is_symlink()
    assert real.read_text() == 'language = "tr"\n'


def test_language_does_not_disturb_notifications() -> None:
    created = config.init_notify_config()
    config.set_language("tr")
    assert config.load_notify_config() == created


def test_topic_is_not_in_the_repr() -> None:
    created = config.init_notify_config()
    assert created.topic not in repr(created)
