"""``/setup``: the guided first run is remembered once finished, and the Mac step's check is the
one `enzo doctor` makes (ADR 0048)."""

import json
import sys
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from enzo.config import Settings
from enzo.desktop import Check, Readiness
from enzo.gateway import firstrun
from enzo.gateway.app import create_app


def client(tmp_path: Path, **settings: object) -> httpx2.AsyncClient:
    cfg = Settings(env="test", config_dir=tmp_path / "config", **settings)  # type: ignore[arg-type]
    app = create_app(cfg)
    return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo")


async def test_setup_runs_until_it_is_finished_once(tmp_path: Path) -> None:
    async with client(tmp_path) as c:
        first = (await c.get("/setup")).json()
        assert first["done"] is False
        assert first["finished_at"] is None
        assert (await c.get("/setup")).json()["done"] is False  # asking changes nothing
        done = (await c.post("/setup/done")).json()
        assert done["done"] is True
        assert done["finished_at"] is not None
        again = (await c.get("/setup")).json()
        assert again == done
    saved = tmp_path / "config" / "setup.json"
    assert json.loads(saved.read_text())["finished_at"] == done["finished_at"].replace(
        "Z", "+00:00"
    )
    assert saved.parent.stat().st_mode & 0o777 == 0o700


async def test_an_unreadable_record_means_setup_runs_again(tmp_path: Path) -> None:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "setup.json").write_text("{not json")
    async with client(tmp_path) as c:
        assert (await c.get("/setup")).json()["done"] is False


async def test_the_setup_routes_need_the_token(tmp_path: Path) -> None:
    async with client(tmp_path, api_token=SecretStr("t0ken-for-tests")) as c:
        assert (await c.get("/setup")).status_code == 401
        assert (await c.post("/setup/done")).status_code == 401
        assert (await c.get("/setup/desktop")).status_code == 401
        ok = await c.get("/setup", headers={"authorization": "Bearer t0ken-for-tests"})
        assert ok.status_code == 200
    assert not (tmp_path / "config" / "setup.json").exists()


@pytest.mark.parametrize(
    ("platform", "desktop", "mac"),
    [
        ("darwin", None, True),
        ("darwin", False, False),  # ENZO_DESKTOP=0: no permissions to ask for
        ("linux", None, False),
    ],
)
async def test_the_mac_step_applies_on_a_mac_with_desktop_control_on(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    desktop: bool | None,
    *,
    mac: bool,
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    async with client(tmp_path, desktop=desktop) as c:
        assert (await c.get("/setup")).json()["mac"] is mac


async def test_the_mac_check_is_doctors_permission_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    off = "Screen Recording is off: in System Settings → Privacy & Security → …, turn on Terminal"
    ready = Readiness(
        "macOS", (Check(ok=False, line=off), Check(ok=True, line="Accessibility: allowed"))
    )
    monkeypatch.setattr(firstrun.desktop, "readiness", lambda: ready)
    async with client(tmp_path) as c:
        body = (await c.get("/setup/desktop")).json()
    assert body == {
        "ok": False,
        "checks": [{"ok": False, "line": off}, {"ok": True, "line": "Accessibility: allowed"}],
    }
