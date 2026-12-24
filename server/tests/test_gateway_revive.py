"""A gateway that dies under an open app is started again (#421), but only after a crash."""

import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from enzo import cli, launcher
from tests.test_launcher import free_port


def _dead_pid() -> int:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    ports: list[int] = []
    monkeypatch.setattr(launcher, "_start", lambda _state, port, *_a: ports.append(port))
    return ports


def test_a_crashed_gateway_is_started_again(tmp_path: Path, started: list[int]) -> None:
    port = free_port()
    (tmp_path / "gateway.pid").write_text(f"{_dead_pid()}\n")
    assert launcher.revive(tmp_path, port) is True
    assert started == [port]
    assert not (tmp_path / "gateway.pid").exists()  # the new gateway writes its own


def test_a_gateway_stopped_on_purpose_stays_stopped(tmp_path: Path, started: list[int]) -> None:
    # `enzo stop`, the idle stop and a normal exit all remove the pid file first.
    assert launcher.revive(tmp_path, free_port()) is False
    assert started == []


def test_a_running_gateway_is_left_alone(tmp_path: Path, started: list[int]) -> None:
    import os  # noqa: PLC0415

    (tmp_path / "gateway.pid").write_text(f"{os.getpid()}\n")  # alive: a restart keeps its pid
    assert launcher.revive(tmp_path, free_port()) is False
    assert started == []


def test_an_open_app_restarts_it_a_few_times_at_most(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def revive(_state: Path, port: int, _cancel: object = None) -> bool:
        calls.append(port)
        return True  # it keeps crashing

    monkeypatch.setattr(launcher, "revive", revive)
    monkeypatch.setattr(cli, "KEEP_ALIVE_EVERY_S", 0.01)
    done = threading.Event()
    watcher = threading.Thread(target=cli._keep_alive, args=(Path("/nowhere"), 1, done))
    watcher.start()
    watcher.join(timeout=5)
    assert not watcher.is_alive()
    assert len(calls) == cli.KEEP_ALIVE_TRIES


def test_closing_the_app_gives_up_a_restart_under_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time  # noqa: PLC0415

    dead = _dead_pid()  # before Popen is replaced below
    real = subprocess.Popen

    def popen(_argv: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        # A gateway that would take the whole 90 s to answer.
        process: subprocess.Popen[bytes] = real(
            [sys.executable, "-c", "import time; time.sleep(120)"], **kwargs
        )
        return process

    monkeypatch.setattr("enzo.launcher.subprocess.Popen", popen)
    (tmp_path / "gateway.pid").write_text(f"{dead}\n")
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()  # the app closes half a second in
    began = time.monotonic()
    with pytest.raises(launcher.LauncherError, match="given up"):
        launcher.revive(tmp_path, free_port(), cancel)
    assert time.monotonic() - began < 15  # not the 90 s start


def test_closing_the_app_stops_the_watch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(launcher, "revive", lambda *_a: False)
    monkeypatch.setattr(cli, "KEEP_ALIVE_EVERY_S", 0.01)
    done = threading.Event()
    watcher = threading.Thread(target=cli._keep_alive, args=(Path("/nowhere"), 1, done))
    watcher.start()
    done.set()
    watcher.join(timeout=5)
    assert not watcher.is_alive()
