"""Enzo stays on, on the user's own computer (ADR 0134): turned on by the first app that opens, on
the fake service manager of ``fakes`` that really runs the gateway."""

import json
import os
import signal
import webbrowser
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest

from enzo import __version__, cli, launcher, rosetta, updates
from enzo.deploy import record, service, stay_on
from enzo.paths import state_dir
from tests.deploy import fakes
from tests.deploy.test_service import machine

__all__ = ["machine"]

#: What the user's own terminal has: none of the ENZO_ names the tests need.
TERMINAL = {"PATH": "/usr/bin:/home/x/p/node_modules/.bin:/home/x/.local/bin:rel", "LANG": "C"}

HOME_CHECK = stay_on._home_is_the_users


@pytest.fixture
def enzo(machine: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> Iterator[service.Systemd]:
    """Enzo installed for a user, with nothing running yet."""
    monkeypatch.setenv("FAKE_RUN", "1")
    monkeypatch.setenv("ENZO_PORT", str(fakes.free_port()))
    monkeypatch.setattr(updates, "upgrade_argv", lambda: ["uv"])
    exe = fakes.enzo_command(machine["bin"])
    monkeypatch.setattr(service, "this_enzo", lambda: exe)
    monkeypatch.setattr(stay_on, "_home_is_the_users", lambda: True)
    monkeypatch.setattr(service, "manager", lambda: service.Systemd(machine["home"]))
    yield service.Systemd(machine["home"])
    service.remove()


def port() -> int:
    return int(os.environ["ENZO_PORT"])


def turn_on() -> bool:
    return stay_on.ensure(environ=TERMINAL, say=lambda _: None)


@pytest.mark.timeout(120)
def test_the_first_app_turns_it_on_and_closing_it_stops_nothing(
    enzo: service.Systemd, machine: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert turn_on()
    assert service.here()
    calls = fakes.calls(machine["state"])
    assert "systemctl --user enable enzo.service" in calls  # it starts with the computer
    assert not [c for c in calls if "linger" in c]  # nothing about the system is changed unasked
    with cli._gateway() as gateway:
        assert gateway.url == launcher.url_for(port())  # the port the sign-in pages know
        assert gateway.token
    first = launcher.health(port())
    assert first is not None
    assert turn_on()  # the next app: nothing is started again
    calls = fakes.calls(machine["state"])
    assert calls.count("systemctl --user restart enzo.service") == 1
    kept = service.terminal_env()
    assert kept == {"PATH": "/usr/bin:/home/x/.local/bin", "LANG": "C"}  # no project's programs
    assert (state_dir() / service.RECORD).stat().st_mode & 0o777 == 0o600

    # `enzo stop` stops it for now; the next app starts it again.
    assert cli.stop() == 0
    assert launcher.health(port()) is None
    assert "comes back when you open it" in capsys.readouterr().out
    with cli._gateway():
        assert launcher.health(port()) is not None


@pytest.mark.timeout(120)
def test_it_moves_to_the_version_that_opens_it(
    enzo: service.Systemd, machine: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert turn_on()
    real, answered = launcher.health, iter([{"status": "ok", "version": "0.0.1"}])
    monkeypatch.setattr(launcher, "health", lambda p: next(answered, None) or real(p))
    with cli._gateway():
        pass
    restarts = fakes.calls(machine["state"]).count("systemctl --user restart enzo.service")
    assert restarts == 2


@pytest.mark.timeout(120)
def test_turned_off_it_stays_off_and_enzo_works_as_before(
    enzo: service.Systemd, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert turn_on()
    stay_on.turn_off()
    assert launcher.health(port()) is not None  # the open app keeps its Enzo
    assert not enzo.unit_path.exists()
    assert service.recorded_port() is None
    monkeypatch.setattr(stay_on, "__version__", "9.9.9")
    assert not turn_on()  # after an update too
    with cli._gateway():
        pass
    assert launcher.health(port()) is None  # the last app closed, nothing left to do


def _started_by_the_manager(monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    monkeypatch.setattr(cli, "_ready_to_migrate", lambda *_: pytest.fail("it started"))
    return cli.serve_gateway(managed=False, service=True)


def test_turned_off_a_crash_does_not_bring_it_back(
    enzo: service.Systemd, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service manager starts what it had loaded once more; nothing on disk asks for it."""
    assert _started_by_the_manager(monkeypatch) == 0


def test_another_users_enzo_on_the_port_is_not_this_ones(
    enzo: service.Systemd, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = {"status": "ok", "version": __version__}
    monkeypatch.setattr(launcher, "health", lambda _: answer)
    monkeypatch.setattr(launcher, "port_taken", lambda _: True)
    monkeypatch.setattr(launcher, "listener_is_mine", lambda _: False)
    assert not turn_on()  # else this user's Enzo never starts, on no other port either
    assert service.recorded_port() is None

    service._write_record(port(), "systemd", {})  # one that came first after a restart
    assert _started_by_the_manager(monkeypatch) == 1  # tried again


@pytest.mark.timeout(120)
def test_never_a_second_enzo_beside_an_open_app(
    enzo: service.Systemd, machine: dict[str, Path]
) -> None:
    state = state_dir()
    launcher.attach(state, port(), say=lambda _: None)
    try:
        assert not turn_on()
        assert not enzo.unit_path.exists()
    finally:
        (state / "clients" / str(os.getpid())).unlink()
    pid = launcher._gateway_pid(state)
    assert pid is not None  # left on in the background by an app that closed
    assert turn_on()
    assert launcher._gateway_pid(state) not in (None, pid)  # one took the other's place


def test_what_cannot_run_is_undone_and_tried_again_by_the_next_version_only(
    enzo: service.Systemd, monkeypatch: pytest.MonkeyPatch
) -> None:
    tried = []

    def broken(*_a: object, **_k: object) -> service.Installed:
        tried.append(1)
        raise service.ServiceError("systemctl enable failed")

    monkeypatch.setattr(service, "install", broken)
    assert not turn_on()
    assert not turn_on()
    assert tried == [1]
    saved = json.loads((state_dir() / stay_on.CHOICE).read_text())
    assert saved == {"on": False, "version": __version__, "failed": "systemctl enable failed"}
    monkeypatch.setattr(stay_on, "__version__", "9.9.9")
    assert not turn_on()
    assert tried == [1, 1]


@pytest.mark.parametrize("why", ["a clone", "their own way", "another machine"])
def test_left_alone_where_it_is_not_the_users_plain_enzo(
    enzo: service.Systemd, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    environ = dict(TERMINAL)
    if why == "a clone":
        monkeypatch.setattr(updates, "upgrade_argv", lambda: None)
    elif why == "their own way":
        environ["ENZO_DATABASE_URL"] = "postgresql://mine"
    else:
        monkeypatch.setattr(record, "load", lambda _: object())
    assert not stay_on.ensure(environ=environ, say=lambda _: None)
    assert not enzo.unit_path.exists()


def test_a_test_copy_with_a_home_of_its_own_never_opens_the_users_data(
    enzo: service.Systemd, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service starts with the user's own home: it would open the other Enzo's database."""
    assert stay_on._wanted(TERMINAL)
    monkeypatch.setattr(stay_on, "_home_is_the_users", HOME_CHECK)
    assert not stay_on._wanted(TERMINAL)  # ``machine`` has a home of its own


def test_it_says_so_once(enzo: service.Systemd) -> None:
    said: list[str] = []
    stay_on.tell(said.append)  # not on: nothing to say
    stay_on.chosen(on=True)
    stay_on.tell(said.append)
    stay_on.tell(said.append)
    assert said == [stay_on.TOLD]


@pytest.mark.timeout(120)
def test_enzo_web_gives_the_terminal_back(
    enzo: service.Systemd, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "web_bundled", lambda: True)
    monkeypatch.setattr(webbrowser, "open", lambda _: True)
    monkeypatch.setattr(stay_on, "_wanted", lambda _: True)
    signal.alarm(60)  # it used to wait for Ctrl+C here
    assert cli.web() == 0
    signal.alarm(0)
    assert launcher.health(port()) is not None
    said = capsys.readouterr().out
    assert "Ctrl+C" not in said
    assert stay_on.TOLD in said


@pytest.mark.timeout(120)
def test_an_update_starts_it_again_on_the_new_version_but_never_under_running_work(
    enzo: service.Systemd,
    machine: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert turn_on()
    monkeypatch.setattr(updates, "newest_release", lambda _: "9.9.9")
    monkeypatch.setattr(
        updates, "upgrade", lambda *_a, **_k: updates.Upgraded(ok=True, version="9.9.9", output="")
    )
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: False)
    first = enzo.status().pid

    monkeypatch.setattr(launcher, "working", lambda *_: True)
    assert cli.update() == 0
    assert "when you next open it" in capsys.readouterr().out
    assert enzo.status().pid == first

    monkeypatch.setattr(launcher, "working", lambda *_: False)
    assert cli.update() == 0
    assert launcher.health(port()) is not None
    assert enzo.status().pid not in (None, first)


@pytest.mark.timeout(120)
def test_the_apps_have_its_switch(enzo: service.Systemd) -> None:
    assert turn_on()
    token = launcher.auth_headers(state_dir(), port())
    with httpx2.Client(base_url=launcher.url_for(port()), headers=token) as c:
        assert c.get("/stay-on", headers={"Authorization": "none"}).status_code == 401
        assert c.get("/stay-on").json() == {"on": True}
        assert c.put("/stay-on", json={"on": False}).json() == {"on": False}
        assert not enzo.unit_path.exists()
        assert c.get("/healthz").status_code == 200  # this page keeps its Enzo
        assert c.put("/stay-on", json={"on": True}).json() == {"on": True}
    assert turn_on()  # the next app that opens


def test_a_terminal_with_folders_of_its_own_keeps_the_old_way(enzo: service.Systemd) -> None:
    """A login doesn't know them: the service would start on an empty database."""
    assert not stay_on.ensure(environ={**TERMINAL, "XDG_DATA_HOME": "/data"}, say=lambda _: None)
