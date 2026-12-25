import os
from pathlib import Path

import pytest

# Before anything imports kapici.cli, which chooses its language once, at import.
os.environ["KAPICI_LANG"] = "en"

from kapici import enrich, texts  # noqa: E402


@pytest.fixture(autouse=True)
def english(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts in English, whatever this machine or another test uses."""
    monkeypatch.setenv("KAPICI_LANG", "en")
    monkeypatch.setattr(texts, "_language", "en")


@pytest.fixture
def turkish(english: None) -> None:
    texts.use("tr")


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from the real inventory in the user's home."""
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("LOCALAPPDATA", str(data))  # the Windows equivalent
    return data


@pytest.fixture(autouse=True)
def no_real_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never send reverse DNS queries; they pass their own resolver when needed."""
    monkeypatch.setattr(enrich, "_reverse_dns", lambda ip: None)


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from the user's real config and notification token."""
    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("APPDATA", str(config))  # the Windows equivalent
    monkeypatch.delenv("KAPICI_NTFY_TOKEN", raising=False)
    return config


@pytest.fixture(autouse=True)
def no_real_http(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never reach a real ntfy server; they pass their own sender when needed."""
    from kapici import notify

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("no real HTTP in tests")

    monkeypatch.setattr(notify, "_http_post", refuse)


@pytest.fixture(autouse=True)
def no_real_scheduler(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never touch the machine's scheduler, except the ones marked for exactly that."""
    if request.node.get_closest_marker("real_scheduler"):
        return
    from kapici import schedule_linux, schedule_windows

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("no real scheduler in tests")

    monkeypatch.setattr(schedule_linux, "_run", refuse)
    monkeypatch.setattr(schedule_windows, "_run", refuse)
