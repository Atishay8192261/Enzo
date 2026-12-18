"""The installed `enzo`: the launcher starts the gateway on the bundled Postgres, shares it between
open apps and stops both after the last one closes (#23)."""

import atexit
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest

from enzo import bundled_db, cli, launcher
from enzo.accounts.vault import generate_key
from enzo.config import Settings
from enzo.gateway_token import known_token
from enzo.schedule.recurrence import zone
from tests.fakes import fake_key


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def postgres_running(data: Path) -> bool:
    found = subprocess.run(  # noqa: S603 - fixed command
        ["pgrep", "-f", str(bundled_db.pgdata(data))],  # noqa: S607
        capture_output=True,
        check=False,
    )
    return found.returncode == 0


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, int]:
    """An installed Enzo's folders, in a temp home, on its own port."""
    data, state = tmp_path / "data", tmp_path / "state"
    monkeypatch.setenv("ENZO_DATA_DIR", str(data))
    monkeypatch.setenv("ENZO_STATE_DIR", str(state))
    monkeypatch.setenv("ENZO_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ENZO_WORKSPACE_DIR", str(tmp_path / "Enzo"))
    monkeypatch.setenv("ENZO_VAULT_KEY", generate_key())
    monkeypatch.delenv("ENZO_DATABASE_URL", raising=False)
    return data, state, free_port()


@pytest.mark.timeout(120)
def test_the_last_app_to_close_stops_the_gateway_and_its_database(
    installed: tuple[Path, Path, int],
) -> None:
    data, state, port = installed
    said: list[str] = []
    gateway = launcher.attach(state, port, say=said.append, first_start=True)
    try:
        assert gateway.started
        assert said == [
            "Starting Enzo. First start only: setting up your database (about a minute)…"
        ]
        assert launcher.health(port) is not None
        assert postgres_running(data)  # the bundled database came up with it

        # The installed gateway writes its own log (#48): not on a screen nobody sees.
        # An installed gateway makes its own token (ADR 0097): a bare question is refused.
        assert httpx2.get(f"{gateway.url}/brains", timeout=10).status_code == 401
        sent = {"Authorization": f"Bearer {known_token(state)}"}
        assert httpx2.get(f"{gateway.url}/brains", headers=sent, timeout=10).status_code == 200
        log = state / "logs" / "gateway.log"
        written = [json.loads(line) for line in log.read_text().splitlines()]
        events = [x["event"] for x in written]
        assert events[:3] == ["database.pgvector", "database.ready", "gateway.start"]
        # A source checkout has no checked pgvector build: the wheel's own is never used.
        assert written[0]["state"] == "source"
        assert written[1]["first_start"] is True
        assert {"event": "http", "method": "GET", "path": "/brains", "status": 200}.items() <= (
            written[-1].items()
        )
        assert (state / "logs" / "startup.log").read_text() == ""  # nothing went wrong

        other_app = state / "clients" / str(os.getppid())  # a second app, still open
        other_app.touch()
        launcher.release(state)
        assert launcher.health(port) is not None  # still needed by the other app

        other_app.unlink()
        (state / "clients" / str(os.getpid())).touch()
        launcher.release(state)
        assert launcher.health(port) is None
        assert not postgres_running(data)  # regression: Postgres outlived the gateway
        assert not (state / launcher.GATEWAY_PID).exists()
    finally:
        pid = launcher._gateway_pid(state)
        if pid is not None:
            launcher._stop(state, pid)


@pytest.mark.timeout(120)
@pytest.mark.parametrize(
    "token", [None, fake_key("gateway")], ids=["own token", "configured token"]
)
def test_the_last_app_leaves_the_gateway_in_background_for_held_quiet_digest(
    installed: tuple[Path, Path, int],
    monkeypatch: pytest.MonkeyPatch,
    token: str | None,
) -> None:
    # With a gateway token set, the launcher must ask with it: a bare question gets a 401,
    # which once read as "nothing held" and stopped the gateway with the digest unsent.
    _, state, port = installed
    config = state.parent / "config"
    monkeypatch.setenv("ENZO_NOTIFY", "0")
    if token is not None:
        monkeypatch.setenv("ENZO_API_TOKEN", token)
    gateway = launcher.attach(state, port, say=lambda _m: None, first_start=True)
    try:
        assert gateway.started
        headers = {"Authorization": f"Bearer {known_token(state)}"}
        now = datetime.now(zone(None))
        start = (now - timedelta(hours=1)).strftime("%H:%M")
        end = (now + timedelta(hours=1)).strftime("%H:%M")
        config.mkdir(parents=True, exist_ok=True)
        (config / "quiet.json").write_text(
            json.dumps({"start": start, "end": end, "held": 2}) + "\n",
            encoding="utf-8",
        )
        said: list[str] = []
        launcher.release(state, port, say=said.append)
        assert launcher.health(port) is not None
        assert (state / launcher.BACKGROUND).exists()
        assert (state / launcher.GATEWAY_PID).exists()
        assert said == [
            f"Enzo stays on in the background for your 2 quiet-hours updates (until {end}). "
            "`enzo stop` turns it off."
        ]

        pid = launcher._gateway_pid(state)
        assert pid is not None
        process = launcher._children.get(pid)
        assert process is not None

        past_start = (now - timedelta(hours=3)).strftime("%H:%M")
        past_end = (now - timedelta(hours=1)).strftime("%H:%M")
        reply = httpx2.put(
            f"{gateway.url}/quiet",
            json={"start": past_start, "end": past_end},
            headers=headers,
            timeout=10,
        )
        assert reply.status_code == 200
        process.wait(timeout=30)
        launcher._children.pop(pid, None)

        assert launcher.health(port) is None
        assert json.loads((config / "quiet.json").read_text(encoding="utf-8")) == {
            "held": 0,
            "start": past_start,
            "end": past_end,
        }
        written = [
            json.loads(line)
            for line in (state / "logs" / "gateway.log").read_text(encoding="utf-8").splitlines()
        ]
        assert any(x.get("event") == "quiet.over" and x.get("held") == 2 for x in written)
        assert any(x.get("event") == "gateway.idle_stop" for x in written)
        assert not (state / launcher.GATEWAY_PID).exists()
        assert not (state / launcher.BACKGROUND).exists()
    finally:
        pid = launcher._gateway_pid(state)
        if pid is not None:
            launcher._stop(state, pid)


def test_release_sends_the_gateway_token_only_to_a_listener_of_this_user(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token = fake_key("gateway")
    monkeypatch.setenv("ENZO_API_TOKEN", token)
    mine = {"yes": False}
    monkeypatch.setattr(launcher, "listener_is_mine", lambda _port: mine["yes"])
    assert launcher.auth_headers(tmp_path, 8787) == {}
    mine["yes"] = True
    assert launcher.auth_headers(tmp_path, 8787) == {"Authorization": f"Bearer {token}"}
    monkeypatch.delenv("ENZO_API_TOKEN")
    assert launcher.auth_headers(tmp_path, 8787) == {}


def test_quiet_held_formats_valid_window_canonically(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx2,
        "get",
        lambda *_a, **_k: httpx2.Response(200, json={"held": 2, "start": "22:00", "end": "7:30"}),
    )
    assert launcher.quiet_held(8787) == (2, "07:30")


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"held": 0, "start": "22:00", "end": "07:30"},
        {"held": -1, "start": "22:00", "end": "07:30"},
        {"held": True, "start": "22:00", "end": "07:30"},
        {"held": "2", "start": "22:00", "end": "07:30"},
        {"held": 2, "start": None, "end": "07:30"},
        {"held": 2, "start": "22:00", "end": ""},
        {"held": 2, "start": "22:00", "end": 730},
        {"held": 2, "start": "22:00", "end": "25:00"},
        {"held": 2, "start": "22:00", "end": "not-a-time"},
        {"held": 2, "start": "22:00", "end": "22:00"},
    ],
)
def test_quiet_held_rejects_malformed_gateway_payloads(
    monkeypatch: pytest.MonkeyPatch, body: object
) -> None:
    monkeypatch.setattr(httpx2, "get", lambda *_a, **_k: httpx2.Response(200, json=body))
    assert launcher.quiet_held(8787) is None


def test_a_port_taken_by_another_program_is_explained(installed: tuple[Path, Path, int]) -> None:
    _, state, _ = installed
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        with pytest.raises(launcher.LauncherError, match=f"Port {port} is used by another program"):
            launcher.attach(state, port, say=lambda _m: None)


def test_a_first_start_says_why_it_takes_a_minute_and_waits_longer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#56: the first start sat silent for 51 s while the database was set up."""
    started: list[float] = []
    monkeypatch.setattr(launcher, "_start", lambda _s, _p, timeout_s: started.append(timeout_s))
    monkeypatch.setattr(launcher, "health", lambda _p: None)
    monkeypatch.setattr(launcher, "port_taken", lambda _p: False)
    said: list[str] = []
    launcher.attach(tmp_path, 1, say=said.append)
    launcher.attach(tmp_path, 1, say=said.append, first_start=True)
    assert said == [
        "Starting Enzo…",
        "Starting Enzo. First start only: setting up your database (about a minute)…",
    ]
    assert started == [launcher.START_TIMEOUT_S, launcher.FIRST_START_TIMEOUT_S]


@pytest.mark.parametrize(
    ("database_url", "made", "first"),
    [
        (None, None, True),
        (None, "PG_VERSION", False),
        (None, "", True),  # a first start cut short: the folder is there, the database is not
        ("postgresql+asyncpg://x/y", None, False),
    ],
)
def test_the_app_knows_when_a_start_is_the_first(
    installed: tuple[Path, Path, int],
    monkeypatch: pytest.MonkeyPatch,
    database_url: str | None,
    made: str | None,
    first: bool,
) -> None:
    data, _, _ = installed
    if database_url:
        monkeypatch.setenv("ENZO_DATABASE_URL", database_url)
    if made is not None:
        bundled_db.pgdata(data).mkdir(parents=True)
        if made:
            (bundled_db.pgdata(data) / made).write_text("16\n")
    seen: list[bool] = []

    def attach(_state: Path, port: int, *, first_start: bool) -> launcher.Gateway:
        seen.append(first_start)
        return launcher.Gateway(launcher.url_for(port), True)

    monkeypatch.setattr(launcher, "attach", attach)
    monkeypatch.setattr(launcher, "release", lambda _s, _port=None: None)
    with cli._gateway():
        pass
    assert seen == [first]


def test_a_gateway_that_dies_at_start_shows_its_last_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = "import sys; print('database is locked'); sys.exit(3)"
    real = subprocess.Popen

    def popen(_argv: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        process: subprocess.Popen[bytes] = real([sys.executable, "-c", script], **kwargs)
        return process

    monkeypatch.setattr("enzo.launcher.subprocess.Popen", popen)
    with pytest.raises(launcher.LauncherError) as failed:
        launcher._start(tmp_path, free_port(), 10)
    startup = tmp_path / "logs" / "startup.log"
    assert str(failed.value) == (
        f"Enzo's gateway did not start. The end of its log ({startup}):\ndatabase is locked"
    )
    assert (tmp_path / "logs").stat().st_mode & 0o777 == 0o700


def test_a_gateway_started_by_hand_is_never_stopped(tmp_path: Path) -> None:
    """Only a gateway the launcher started (it wrote its pid file) is stopped on close."""
    state = tmp_path / "state"
    (state / "clients").mkdir(parents=True)
    launcher.release(state)  # no pid file: nothing to stop, nothing raised
    assert not (state / launcher.GATEWAY_PID).exists()


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGTERM])
def test_a_closed_terminal_still_releases_the_gateway(
    sig: signal.Signals, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: closing the window (SIGHUP) or a kill (SIGTERM) left the gateway running."""
    released: list[Path] = []
    monkeypatch.setattr(
        launcher, "attach", lambda _s, port, **_k: launcher.Gateway(launcher.url_for(port), True)
    )
    monkeypatch.setattr(launcher, "release", lambda s, _port=None: released.append(s))

    def app_running() -> None:
        with cli._gateway():
            os.kill(os.getpid(), sig)
            time.sleep(5)  # pragma: no cover - the signal ends the app first

    with pytest.raises(SystemExit) as ended:
        app_running()
    assert ended.value.code == 128 + sig
    assert len(released) == 1
    assert signal.getsignal(sig) is not cli._exit_on_signal


def test_a_folders_env_file_does_not_set_enzo_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`enzo` runs in whatever folder the user is in: a downloaded folder's .env must not set
    its address, token or model server."""
    (tmp_path / ".env").write_text("ENZO_HOST=0.0.0.0\nENZO_API_TOKEN=known\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ENZO_HOST", raising=False)
    monkeypatch.delenv("ENZO_API_TOKEN", raising=False)
    settings = Settings()
    assert settings.host == "127.0.0.1"
    assert settings.api_token is None


def test_enzos_own_processes_import_nothing_from_the_users_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A downloaded folder's psutil.py or enzo/ would otherwise run inside the gateway."""
    from enzo.desktop.overlay import Overlay  # noqa: PLC0415

    started: list[list[str]] = []

    class StartedError(Exception):
        pass

    def popen(argv: list[str], **_kw: object) -> None:
        started.append(argv)
        raise StartedError

    monkeypatch.setattr(subprocess, "Popen", popen)
    with pytest.raises(StartedError):
        launcher._start(tmp_path, 1)

    def execv(_path: str, argv: list[str]) -> None:
        started.append(argv)
        raise StartedError

    monkeypatch.setattr(os, "execv", execv)
    monkeypatch.setattr(atexit, "_run_exitfuncs", lambda: None)
    with pytest.raises(StartedError):
        cli._restart_on_new_code(logging.getLogger("test"))
    started.append(Overlay()._argv)
    assert len(started) == 3
    for argv in started:
        assert argv[:3] == [sys.executable, "-P", "-m"]


def test_the_token_goes_to_no_other_users_program_on_the_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Something answering on 8787 like Enzo would get the token and the keys typed at /login."""
    from enzo import __version__  # noqa: PLC0415

    monkeypatch.setattr(launcher, "health", lambda _p: {"version": __version__})
    monkeypatch.setattr(launcher, "listener_is_mine", lambda _p: False)
    with pytest.raises(launcher.LauncherError, match="not one of your programs"):
        launcher.attach(tmp_path, 1, say=lambda _m: None)
    monkeypatch.setattr(launcher, "listener_is_mine", lambda _p: True)
    assert not launcher.attach(tmp_path, 1, say=lambda _m: None).started


def test_enzo_server_requires_the_installed_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from enzo import __main__ as server  # noqa: PLC0415

    monkeypatch.setenv("ENZO_STATE_DIR", str(tmp_path))
    monkeypatch.delenv("ENZO_API_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["enzo-server"])
    made: list[Any] = []
    monkeypatch.setattr(server, "create_app", made.append)
    monkeypatch.setattr("enzo.logs.configure", lambda: None)
    monkeypatch.setattr("uvicorn.run", lambda *_a, **_kw: None)
    server.main()
    (settings,) = made
    assert settings.api_token is not None
    assert settings.api_token.get_secret_value() == known_token(tmp_path)
