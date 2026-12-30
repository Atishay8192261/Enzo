"""Ctrl+C while Enzo starts or serves (#420): one plain line, no traceback, nothing left running."""

import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import uvicorn

from enzo import cli, launcher
from tests.test_launcher import free_port, installed  # noqa: F401 - the fixture


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A reaped child is gone; an unreaped one shows as a zombie, which is not running either.
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split()[2]
    except OSError:
        return True
    return state != "Z"


def test_ctrl_c_while_the_gateway_starts_stops_what_it_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[int] = []
    real = subprocess.Popen

    def popen(_argv: list[str], **kwargs: Any) -> subprocess.Popen[bytes]:
        # A gateway that takes long to start, like the first database setup.
        process: subprocess.Popen[bytes] = real(
            [sys.executable, "-c", "import time; time.sleep(60)"], **kwargs
        )
        started.append(process.pid)
        return process

    def health(_port: int) -> None:
        raise KeyboardInterrupt  # Ctrl+C while the launcher waits for it to answer

    monkeypatch.setattr("enzo.launcher.subprocess.Popen", popen)
    monkeypatch.setattr(launcher, "health", health)
    with pytest.raises(KeyboardInterrupt):
        launcher._start(tmp_path, free_port(), 30)
    (pid,) = started
    deadline = time.monotonic() + 10
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _alive(pid), "the half-started gateway was left running"


def test_ctrl_c_in_any_command_is_one_plain_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def interrupted(**_kw: object) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "chat", interrupted)
    try:
        code = cli.main([])
    except KeyboardInterrupt:
        pytest.fail("Ctrl+C escaped as a traceback")
    assert code == 130
    err = capsys.readouterr().err
    assert err.strip() == "Stopped."
    assert "Traceback" not in err


def test_ctrl_c_stops_enzo_serve_with_one_line(
    installed: tuple[Path, Path, int],  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ENZO_DATABASE_URL", "postgresql+asyncpg://nobody@127.0.0.1:1/none")
    monkeypatch.setattr("enzo.store.migrate.upgrade", lambda _url: None)
    # No database here: the backup a new version makes before migrating reads it first.
    monkeypatch.setattr("enzo.backup.before_update", lambda *_a, **_k: None)
    monkeypatch.setattr(
        "enzo.gateway.app.create_app", lambda *_a, **_k: SimpleNamespace(state=SimpleNamespace())
    )

    def run(_self: uvicorn.Server, *_a: object, **_k: object) -> None:
        raise KeyboardInterrupt  # what asyncio.run raises after uvicorn's clean shutdown

    monkeypatch.setattr(uvicorn.Server, "run", run)
    try:
        code = cli.main(["serve"])
    except KeyboardInterrupt:
        pytest.fail("Ctrl+C escaped as a traceback")
    assert code == 0
    err = capsys.readouterr().err
    assert "Enzo stopped." in err
    assert "Traceback" not in err
    assert "KeyboardInterrupt" not in err
