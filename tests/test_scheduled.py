import ipaddress
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from kapici import config, notify, runlog, scanner, scheduled, store, texts
from kapici.cli import app
from kapici.network import HomeIdentity
from kapici.runlog import Result, State

runner = CliRunner()
HOME = ipaddress.IPv4Network("192.168.1.0/24")
ROUTER = scanner.Gateway(ipaddress.IPv4Address("192.168.1.1"), "00:11:22:33:44:55", "eth0")
ONE = [scanner.Device(ipaddress.IPv4Address("192.168.1.5"), "aa:bb:cc:dd:ee:01")]


def folder() -> Path:
    return store.default_db_path().parent


def record_home(network: ipaddress.IPv4Network = HOME) -> None:
    conn = store.open_db(store.default_db_path())
    store.set_home(conn, HomeIdentity(network, ROUTER.ip, ROUTER.mac))
    conn.close()


def must_not_run(*args: Any, **kwargs: Any) -> None:
    raise AssertionError("must not run")


@pytest.fixture(autouse=True)
def network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: ROUTER)
    monkeypatch.setattr(scanner, "arp_scan", lambda *a, **k: ONE)
    monkeypatch.setattr(scanner, "detect_local_network", must_not_run)


def test_scheduled_never_records_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scanner, "probe_gateway", must_not_run)
    monkeypatch.setattr(scanner, "arp_scan", must_not_run)
    result = runner.invoke(app, ["scan", "--scheduled"])
    assert result.exit_code == 2
    assert runlog.load_state(folder()).last_result is Result.NO_HOME
    assert not store.default_db_path().exists()


def test_forgotten_home_is_not_recorded_again() -> None:
    record_home()
    assert runner.invoke(app, ["home", "forget", "--yes"]).exit_code == 0
    assert runner.invoke(app, ["scan", "--scheduled"]).exit_code == 2
    conn = store.open_db(store.default_db_path())
    assert store.get_home(conn) is None


@pytest.mark.parametrize("cidr", ["192.168.1.0/24", "192.168.0.0/16"])
def test_scheduled_scans_recorded_network(monkeypatch: pytest.MonkeyPatch, cidr: str) -> None:
    home = ipaddress.IPv4Network(cidr)
    record_home(home)
    seen: list[Any] = []

    def fake_scan(target: Any, **kwargs: Any) -> list[scanner.Device]:
        seen.append((target, kwargs["iface"]))
        return ONE

    monkeypatch.setattr(scanner, "arp_scan", fake_scan)
    assert runner.invoke(app, ["scan", "--scheduled"]).exit_code == 0
    assert seen == [(home, ROUTER.iface)]  # the interface the router was checked on
    state = runlog.load_state(folder())
    assert (state.last_result, state.failures) == (Result.OK, 0)
    assert "ok 1 devices" in (folder() / runlog.LOG_FILE).read_text()


def test_scheduled_away_sweeps_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    record_home()
    other = scanner.Gateway(ROUTER.ip, "66:55:44:33:22:11", "eth0")
    monkeypatch.setattr(scanner, "probe_gateway", lambda **kw: other)
    monkeypatch.setattr(scanner, "arp_scan", must_not_run)
    assert runner.invoke(app, ["scan", "--scheduled"]).exit_code == 5
    state = runlog.load_state(folder())
    assert (state.last_result, state.failures) == (Result.AWAY, 0)


@pytest.mark.parametrize(
    ("error", "code", "expected"),
    [
        (typer.Exit(2), 2, Result.NO_ROUTER),
        (typer.Exit(3), 3, Result.CANNOT_SEND),
        (typer.Exit(4), 4, Result.INVENTORY),
        (typer.Exit(5), 5, Result.AWAY),
        (scheduled.NoHomeRecorded(), 2, Result.NO_HOME),
        (sqlite3.OperationalError("disk full"), 4, Result.INVENTORY),
        (KeyError("x"), 1, Result.UNEXPECTED),
    ],
)
def test_results_and_exit_codes(error: Exception, code: int, expected: Result) -> None:
    def perform() -> int:
        raise error

    assert scheduled.run(perform) == code
    assert runlog.load_state(folder()).last_result is expected


def test_unexpected_error_logs_type_only() -> None:
    def perform() -> int:
        raise ValueError("bad reply from aa:bb:cc:dd:ee:01 at 192.168.1.5")

    assert scheduled.run(perform) == 1
    log = (folder() / runlog.LOG_FILE).read_text()
    assert "ValueError" in log
    assert "aa:bb" not in log and "192.168" not in log


@pytest.mark.parametrize(
    "extra", [["-n", "192.168.1.0/24"], ["-i", "eth0"], ["--no-save"], ["--db", "x.db"]]
)
def test_scheduled_conflicts(monkeypatch: pytest.MonkeyPatch, extra: list[str]) -> None:
    record_home()
    monkeypatch.setattr(scanner, "probe_gateway", must_not_run)
    result = runner.invoke(app, ["scan", "--scheduled", *extra])
    assert result.exit_code == 2
    assert "--scheduled" in result.output
    assert runlog.load_state(folder()) == State()


@pytest.mark.parametrize("router", ["00:11:22:33:44:55", "66:55:44:33:22:11"])
def test_scheduled_prints_no_addresses(monkeypatch: pytest.MonkeyPatch, router: str) -> None:
    # systemd keeps everything a service prints in the journal.
    record_home()
    monkeypatch.setattr(
        scanner, "probe_gateway", lambda **kw: scanner.Gateway(ROUTER.ip, router, "eth0")
    )
    assert runner.invoke(app, ["scan", "--scheduled"]).output == ""


def test_scheduled_without_console(monkeypatch: pytest.MonkeyPatch) -> None:
    # pythonw.exe has no console: both streams are None.
    record_home()
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    with pytest.raises(SystemExit) as exc:
        app(["scan", "--scheduled"])
    assert exc.value.code in (0, None)
    assert runlog.load_state(folder()).last_result is Result.OK


def test_scheduled_hidden_from_help() -> None:
    assert "--scheduled" not in runner.invoke(app, ["scan", "--help"]).output


def test_manual_scan_leaves_state_alone() -> None:
    assert runner.invoke(app, ["scan", "-n", "192.168.1.0/24"]).exit_code == 0
    assert not (folder() / runlog.STATE_FILE).exists()


# --- the "scanning has stopped" alert ---


class Posts:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bytes, Any]] = []
        self.fail = False

    def __call__(self, url: str, body: bytes, headers: Any, timeout: float) -> None:
        self.calls.append((url, body, headers))
        if self.fail:
            raise notify.NotifyError("timed out")


@pytest.fixture
def posts(monkeypatch: pytest.MonkeyPatch) -> Posts:
    config.init_notify_config()
    recorder = Posts()
    monkeypatch.setattr(notify, "_http_post", recorder)
    return recorder


def fail(times: int, code: int = 3) -> None:
    def perform() -> int:
        raise typer.Exit(code)

    for _ in range(times):
        assert scheduled.run(perform) == code


def test_alert_on_third_failure_only(posts: Posts) -> None:
    fail(2)
    assert posts.calls == []
    fail(3)
    assert len(posts.calls) == 1
    _url, body, headers = posts.calls[0]
    assert headers["Title"] == "Kapici has stopped scanning"
    assert "kapici schedule status" in body.decode()
    assert runlog.EXPLANATIONS[Result.CANNOT_SEND] in body.decode()


def test_alert_again_after_recovery(posts: Posts) -> None:
    fail(3)
    assert scheduled.run(lambda: 4) == 0
    fail(3)
    assert len(posts.calls) == 2


def test_alert_retried_until_accepted(posts: Posts) -> None:
    posts.fail = True
    fail(3)
    posts.fail = False
    fail(2)
    assert len(posts.calls) == 2  # refused at 3, accepted at 4, silent at 5


def test_alert_never_repeats_when_it_cannot_be_remembered(
    posts: Posts, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = runlog.save_state

    def locked(where: Path, state: State) -> None:
        if state.alerted:
            raise PermissionError("held by a virus scanner")
        real(where, state)

    monkeypatch.setattr(runlog, "save_state", locked)
    fail(6)
    assert len(posts.calls) <= 1


def test_no_alert_when_away(posts: Posts) -> None:
    fail(10, code=5)
    assert posts.calls == []


def test_away_between_failures_still_alerts(posts: Posts) -> None:
    fail(2)
    fail(1, code=5)
    fail(1)
    assert len(posts.calls) == 1


def test_being_away_does_not_send_a_waiting_alert(posts: Posts) -> None:
    posts.fail = True
    fail(3)
    posts.fail = False
    fail(1, code=5)
    assert len(posts.calls) == 1


def test_no_alert_without_config() -> None:
    fail(4)  # the autouse no_real_http fixture raises if anything is sent
    assert runlog.load_state(folder()).alerted is False


@pytest.mark.parametrize("line", ['events = ["back"]', 'detail = "full"'])
def test_alert_ignores_other_settings(posts: Posts, line: str) -> None:
    path = config.default_config_path()
    path.write_text(f'[notify]\ntopic = "t"\n{line}\n')
    record_home()
    fail(3)
    assert len(posts.calls) == 1
    body = posts.calls[0][1].decode()
    assert "192.168" not in body and ROUTER.mac not in body


def test_unwritable_state_does_not_crash(posts: Posts, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*args: Any, **kwargs: Any) -> None:
        raise OSError(28, "No space left on device")

    runlog.save_state(folder(), State(last_run=datetime.now(UTC), failures=2))
    monkeypatch.setattr(runlog, "save_state", full)
    monkeypatch.setattr(runlog, "append_log", full)
    fail(3)
    assert posts.calls == []  # it could not remember having sent it, so it would repeat forever
    assert scheduled.run(lambda: 1) == 4


def test_broken_config_does_not_crash() -> None:
    path = config.default_config_path()
    path.parent.mkdir(parents=True)
    path.write_text("[notify\n")
    fail(4)


def test_log_state_and_alert_have_no_names(posts: Posts, monkeypatch: pytest.MonkeyPatch) -> None:
    record_home()
    assert runner.invoke(app, ["scan", "--scheduled"]).exit_code == 0
    assert runner.invoke(app, ["name", "set", ONE[0].mac, "Salon TV"]).exit_code == 0
    assert runner.invoke(app, ["scan", "--scheduled"]).output == ""

    def no_rights(**kwargs: Any) -> None:
        raise scanner.ScanPermissionError("no rights")

    monkeypatch.setattr(scanner, "probe_gateway", no_rights)
    for _ in range(3):
        assert runner.invoke(app, ["scan", "--scheduled"]).exit_code == 3
    assert len(posts.calls) == 1
    written = [(folder() / f).read_text() for f in (runlog.LOG_FILE, runlog.STATE_FILE)]
    assert all("Salon" not in text for text in [*written, posts.calls[0][1].decode()])


@pytest.mark.parametrize("result", list(Result))
def test_alert_in_turkish(turkish: None, result: Result) -> None:
    message = scheduled.alert_message(result)
    assert message.title == "Kapıcı taramayı durdurdu"
    explanation, command = message.body.split("\n")
    assert explanation == texts.t(runlog.EXPLANATIONS[result]) != runlog.EXPLANATIONS[result]
    assert "`kapici schedule status`" in command


def test_log_and_state_are_the_same_in_both_languages() -> None:
    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    written = []
    for language in ("en", "tr"):
        texts.use(language)  # type: ignore[arg-type]
        for result in Result:
            runlog.append_log(folder(), now, result, devices=3, error="ValueError")
        runlog.save_state(folder(), State(last_run=now, last_result=Result.AWAY, failures=2))
        written.append([(folder() / n).read_text() for n in (runlog.LOG_FILE, runlog.STATE_FILE)])
        runlog.remove_files(folder())
    assert written[0] == written[1]
    assert "Not on the home network" in written[0][0]
