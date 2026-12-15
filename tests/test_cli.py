from typer.testing import CliRunner

from kapici import __version__
from kapici.cli import app

runner = CliRunner()


def test_version_prints_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_scan_not_ready_yet() -> None:
    result = runner.invoke(app, ["scan"])
    assert result.exit_code == 1
