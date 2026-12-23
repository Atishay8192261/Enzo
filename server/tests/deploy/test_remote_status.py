"""`enzo deploy status` right after the machine restarted: the service runs, the gateway does not
answer yet. Found 2026-12-23 on a real restart (GitHub runner, a Debian container over SSH): it
printed "✗ Always-on Enzo: running on target: see enzo deploy status", from that very command."""

from typing import Any

import pytest

from enzo.deploy import remote
from enzo.deploy.record import Deployment

DEP = Deployment("me@target", 8789, "/home/me/.local/bin/enzo", "Linux", "x86_64", "0.4.1", "now")


def say_status(found: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> tuple[int, list[str]]:
    monkeypatch.setattr(remote, "remote_status", lambda _dep, **_kw: found)
    lines: list[str] = []
    code = remote.status(DEP, say=lines.append)
    return code, lines


def test_a_service_still_starting_says_so_and_shows_its_last_log_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = {"state": "running", "gateway": None, "boot": True, "journal": ["Started enzo.service"]}
    code, lines = say_status(found, monkeypatch)
    assert code == 1
    assert "starting on" in lines[0]
    assert "doesn't answer yet" in lines[0]
    assert "see enzo deploy status" not in " ".join(lines)
    assert "    Started enzo.service" in lines


def test_a_stopped_service_points_to_its_log(monkeypatch: pytest.MonkeyPatch) -> None:
    code, lines = say_status({"state": "failed", "journal": ["boom"]}, monkeypatch)
    assert code == 1
    assert lines[0].endswith("failed on target: enzo deploy logs shows why")
    assert "    boom" in lines


def test_a_running_gateway_is_one_good_line(monkeypatch: pytest.MonkeyPatch) -> None:
    found = {"state": "running", "gateway": "0.4.1", "boot": True, "accounts": ["openai"]}
    code, lines = say_status(found, monkeypatch)
    assert code == 0
    assert lines[0].startswith("✓ Always-on Enzo: running 0.4.1 on target")
