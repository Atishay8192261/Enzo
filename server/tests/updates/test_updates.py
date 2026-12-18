"""A newer Enzo: noticed from PyPI at most every 12 hours, installed from the apps with one
click, refused when it would stop work or install something the user did not see (ADR 0054)."""

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import cast

import httpx2
import pytest
from pydantic import SecretStr

from enzo import __version__, rosetta, updates
from enzo.agent.service import ConversationService
from enzo.config import Settings
from enzo.gateway import updates as gateway_updates
from enzo.gateway.app import create_app

NEWER = "99.0.0"


class Index:
    """PyPI's JSON API for enzo-agent, counting the calls."""

    def __init__(self, version: str = NEWER, *, down: bool = False) -> None:
        self.version, self.down, self.calls = version, down, 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.calls += 1
        assert str(request.url) == updates.INDEX
        if self.down:
            raise httpx2.ConnectError("offline", request=request)
        return httpx2.Response(200, json={"info": {"version": self.version}})


class Service:
    """Only what /update asks of the conversation service."""

    def __init__(self) -> None:
        self.busy = False

    def working(self) -> bool:
        return self.busy


class Rig:
    def __init__(self, tmp_path: Path, index: Index, *, token: str | None = None) -> None:
        self.config = tmp_path / "config"
        cfg = Settings(
            env="test",
            config_dir=self.config,
            api_token=SecretStr(token) if token else None,
        )
        self.service = Service()
        self.app = create_app(cfg, service=cast("ConversationService", self.service))
        self.app.state.update_transport = httpx2.MockTransport(index)
        self.restarts = 0
        self.app.state.restart = self.restart

    def restart(self) -> None:
        self.restarts += 1

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app), base_url="http://enzo"
        )


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Checks on, and this copy installed by the install script (a uv tool environment)."""
    monkeypatch.setenv("ENZO_UPDATE_CHECK", "on")
    monkeypatch.setattr(updates, "upgrade_argv", lambda: ["uv", "tool", "upgrade", "enzo-agent"])


async def test_a_newer_release_is_offered_with_one_click(tmp_path: Path, installed: None) -> None:
    index = Index()
    rig = Rig(tmp_path, index)
    async with rig.client() as c:
        found = (await c.get("/update")).json()
        assert found == {
            "current": __version__,
            "latest": NEWER,
            "available": True,
            "can_update": True,
            "how": None,
            "notes": f"{updates.RELEASES}/tag/v{NEWER}",
        }
        await c.get("/update")
    assert index.calls == 1  # the answer is kept for 12 hours
    saved = json.loads((rig.config / updates.UPDATE_FILE).read_text())
    assert saved["latest"] == NEWER


async def test_the_same_or_an_older_release_or_a_pre_release_is_not_offered(
    tmp_path: Path, installed: None
) -> None:
    for version in (__version__, "0.0.1", "100.0.0rc1", "not-a-version"):
        (tmp_path / version).mkdir()
        async with Rig(tmp_path / version, Index(version)).client() as c:
            found = (await c.get("/update")).json()
        assert found["latest"] == version
        assert found["available"] is False, version
        assert found["can_update"] is False
        assert found["notes"] == updates.RELEASES


async def test_offline_says_nothing_and_asks_again_next_time(
    tmp_path: Path, installed: None
) -> None:
    index = Index(down=True)
    async with Rig(tmp_path, index).client() as c:
        assert (await c.get("/update")).json()["latest"] is None
        index.down = False
        assert (await c.get("/update")).json()["latest"] == NEWER
    assert index.calls == 2


async def test_checks_turned_off_never_ask(
    tmp_path: Path, installed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENZO_UPDATE_CHECK", "off")
    index = Index()
    async with Rig(tmp_path, index).client() as c:
        found = (await c.get("/update")).json()
    assert (found["latest"], found["available"], index.calls) == (None, False, 0)


async def test_a_check_is_kept_for_twelve_hours(tmp_path: Path) -> None:
    index = Index()
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(index)) as http:
        now = time.time()
        await updates.latest(tmp_path, http, now=now)
        await updates.latest(tmp_path, http, now=now + updates.EVERY_S - 1)
        assert index.calls == 1
        await updates.latest(tmp_path, http, now=now + updates.EVERY_S)
        assert index.calls == 2


@pytest.mark.parametrize(
    ("where", "argv", "restart", "how"),
    [
        ("always_on", ["uv"], True, "run `enzo update`, then `enzo deploy update`"),
        ("copy", None, True, "wasn't installed by the install command"),
        ("by hand", ["uv"], False, "Run `enzo update`, then start Enzo again."),
    ],
)
async def test_where_the_apps_cannot_update_they_say_how(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    where: str,
    argv: list[str] | None,
    restart: bool,
    how: str,
) -> None:
    monkeypatch.setenv("ENZO_UPDATE_CHECK", "on")
    monkeypatch.setattr(updates, "upgrade_argv", lambda: argv)
    monkeypatch.setattr(updates, "upgrade", _never)
    rig = Rig(tmp_path, Index())
    rig.app.state.always_on = where == "always_on"
    if not restart:
        del rig.app.state.restart
    async with rig.client() as c:
        found = (await c.get("/update")).json()
        assert found["available"] is True
        assert found["can_update"] is False
        assert how in found["how"]
        refused = await c.post("/update", json={"version": NEWER})
    assert refused.status_code == 409
    assert how in refused.json()["detail"]


def _never(_version: str) -> updates.Upgraded:
    raise AssertionError("nothing may be installed here")


async def test_update_installs_what_the_user_saw_then_restarts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: None
) -> None:
    ran: list[str] = []

    def upgrade(version: str) -> updates.Upgraded:
        ran.append(version)
        return updates.Upgraded(ok=True, version=NEWER, output="Updated enzo-agent")

    monkeypatch.setattr(updates, "upgrade", upgrade)
    rig = Rig(tmp_path, Index())
    async with rig.client() as c:
        done = await c.post("/update", json={"version": NEWER})
    assert done.status_code == 200, done.text
    assert done.json() == {"version": NEWER, "restarting": True}
    assert (ran, rig.restarts) == ([NEWER], 1)


async def test_a_turn_that_started_during_the_install_ends_before_the_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: None
) -> None:
    rig = Rig(tmp_path, Index())
    monkeypatch.setattr(gateway_updates, "IDLE_POLL_S", 0.01)

    def upgrade(_version: str) -> updates.Upgraded:
        rig.service.busy = True  # the user sent a message meanwhile
        return updates.Upgraded(ok=True, version=NEWER, output="")

    monkeypatch.setattr(updates, "upgrade", upgrade)
    seen: list[int] = []

    async def finish_the_turn() -> None:
        await asyncio.sleep(0.3)
        seen.append(rig.restarts)  # still waiting for the turn
        rig.service.busy = False

    async with rig.client() as c:
        turn = asyncio.create_task(finish_the_turn())
        done = await c.post("/update", json={"version": NEWER})
        await turn
    assert done.json()["restarting"] is True
    assert seen == [0]
    assert rig.restarts == 1


class Runner:
    def __init__(self) -> None:
        self.running = False

    def busy(self) -> bool:
        return self.running


class Background:
    """Background work a restart would cut short: a daily brief, a scheduled task, a watch."""

    def __init__(self) -> None:
        self.runner = Runner()


async def test_background_work_holds_the_update_and_the_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: None
) -> None:
    rig = Rig(tmp_path, Index())
    rig.app.state.background = background = Background()
    monkeypatch.setattr(gateway_updates, "IDLE_POLL_S", 0.01)
    background.runner.running = True  # a daily brief is reading the calendar
    monkeypatch.setattr(updates, "upgrade", _never)
    async with rig.client() as c:
        refused = await c.post("/update", json={"version": NEWER})
    assert refused.status_code == 409

    def upgrade(_version: str) -> updates.Upgraded:
        background.runner.running = True  # a brief started while it installed
        return updates.Upgraded(ok=True, version=NEWER, output="")

    background.runner.running = False
    monkeypatch.setattr(updates, "upgrade", upgrade)
    seen: list[int] = []

    async def brief_ends() -> None:
        await asyncio.sleep(0.3)
        seen.append(rig.restarts)
        background.runner.running = False

    async with rig.client() as c:
        ending = asyncio.create_task(brief_ends())
        assert (await c.post("/update", json={"version": NEWER})).status_code == 200
        await ending
    assert (seen, rig.restarts) == ([0], 1)


@pytest.fixture
def uv_steps(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[list[str]]:
    """uv faked (each command recorded), and the release's two files served from here."""
    ran: list[list[str]] = []

    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        ran.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    def files(version: str, folder: Path) -> tuple[Path, Path]:
        return folder / f"c-{version}.txt", folder / f"r-{version}.txt"

    monkeypatch.setattr(
        updates, "upgrade_argv", lambda: ["/bin/uv", "tool", "upgrade", "enzo-agent"]
    )
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: False)
    monkeypatch.setattr("enzo.updates.subprocess.run", run)
    monkeypatch.setattr(updates, "_release_files", files)
    monkeypatch.setattr(updates, "installed_version", lambda: "0.3.0")
    return ran


def test_the_install_is_the_version_shown_with_every_file_checked_first(
    uv_steps: list[list[str]],
) -> None:
    """Security review: `uv tool upgrade` installed whatever PyPI served, checking no hashes.
    Now every file is checked against the release's SHA-256 in a throwaway environment first
    (wheels only, none of their code runs), then installed from exactly those files."""
    done = updates.upgrade("0.3.0")
    assert (done.ok, done.version) == (True, "0.3.0")
    venv, check, install = uv_steps
    assert venv[:5] == ["/bin/uv", "venv", "-q", "--python", sys.executable]
    assert check[:3] == ["/bin/uv", "pip", "install"]
    assert check[-4:-1] == ["--require-hashes", "--no-build", "-r"]
    assert check[-1].endswith("r-0.3.0.txt")
    assert install[:6] == ["/bin/uv", "tool", "install", "--upgrade", "--offline", "--no-build"]
    assert install[-3] == "--constraints"
    assert install[-2].endswith("c-0.3.0.txt")
    assert install[-1] == "enzo-agent==0.3.0"


def test_a_download_that_does_not_match_installs_nothing(
    uv_steps: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(argv: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        uv_steps.append(argv)
        code = 1 if argv[1] == "pip" else 0
        return subprocess.CompletedProcess(argv, code, "", "Hash mismatch for `anyio==4.0.0`")

    monkeypatch.setattr("enzo.updates.subprocess.run", run)
    done = updates.upgrade("0.3.0")
    assert done.ok is False
    assert "did not match the SHA-256" in done.output
    assert [argv[1] for argv in uv_steps] == ["venv", "pip"]


def test_without_the_release_hashes_nothing_is_installed(
    uv_steps: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(_version: str, _folder: Path) -> tuple[Path, Path]:
        raise httpx2.ConnectError("offline")

    monkeypatch.setattr(updates, "_release_files", missing)
    done = updates.upgrade("0.3.0")
    assert done.ok is False
    assert "could not be downloaded" in done.output
    assert uv_steps == []


def test_a_rosetta_install_moves_only_when_asked(
    uv_steps: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The apps send a Rosetta install to `enzo update`, which moves it to a native Python."""
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: True)
    assert updates.upgrade("0.3.0").ok is False
    assert uv_steps == []
    assert updates.upgrade("0.3.0", move_to_arm64=True).ok is True
    venv, _, install = uv_steps
    assert venv[4] == rosetta.ARM64_PYTHON
    assert install[6:8] == ["--python", rosetta.ARM64_PYTHON]


async def test_under_rosetta_the_apps_say_to_run_enzo_update(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: None
) -> None:
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: True)
    async with Rig(tmp_path, Index()).client() as c:
        found = (await c.get("/update")).json()
    assert found["can_update"] is False
    assert "Run `enzo update` once" in found["how"]


async def test_update_is_refused_unless_it_is_the_release_shown_and_enzo_is_idle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: None
) -> None:
    monkeypatch.setattr(updates, "upgrade", _never)
    rig = Rig(tmp_path, Index())
    async with rig.client() as c:
        other = await c.post("/update", json={"version": "98.0.0"})
        assert other.status_code == 409
        assert "98.0.0" in other.json()["detail"]
        # A web page could POST these without asking first (CORS-simple): never installs.
        simple = await c.post(
            "/update",
            content=json.dumps({"version": NEWER}),
            headers={"content-type": "text/plain"},
        )
        assert simple.status_code == 422
        extra = await c.post("/update", json={"version": NEWER, "force": True})
        assert extra.status_code == 422
        rig.service.busy = True
        busy = await c.post("/update", json={"version": NEWER})
        assert busy.status_code == 409
        assert "busy" in busy.json()["detail"]
    assert rig.restarts == 0


async def test_a_failed_install_says_why_and_keeps_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: None
) -> None:
    output = "\n".join(f"line {n}" for n in range(9)) + "\nerror: no space left on device"
    monkeypatch.setattr(
        updates,
        "upgrade",
        lambda _v: updates.Upgraded(ok=False, version=__version__, output=output),
    )
    rig = Rig(tmp_path, Index())
    async with rig.client() as c:
        failed = await c.post("/update", json={"version": NEWER})
    assert failed.status_code == 502
    detail = failed.json()["detail"]
    assert detail.startswith("The update did not install.")
    assert detail.endswith("no space left on device")
    assert "line 4" not in detail  # only the last lines
    assert rig.restarts == 0


async def test_an_install_that_changed_nothing_does_not_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: None
) -> None:
    monkeypatch.setattr(
        updates, "upgrade", lambda _v: updates.Upgraded(ok=True, version=__version__, output="")
    )
    rig = Rig(tmp_path, Index())
    async with rig.client() as c:
        done = (await c.post("/update", json={"version": NEWER})).json()
    assert done == {"version": __version__, "restarting": False}
    assert rig.restarts == 0


async def test_the_update_routes_need_the_token(tmp_path: Path, installed: None) -> None:
    rig = Rig(tmp_path, Index(), token="t0ken-for-tests")
    async with rig.client() as c:
        assert (await c.get("/update")).status_code == 401
        assert (await c.post("/update", json={"version": NEWER})).status_code == 401


def test_the_upgrade_command_is_uv_tool_in_a_uv_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.updates.shutil.which", lambda _: "/home/me/.local/bin/uv")
    monkeypatch.setattr("enzo.updates.sys.prefix", "/home/me/.local/share/uv/tools/enzo-agent")
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: False)
    assert updates.upgrade_argv() == ["/home/me/.local/bin/uv", "tool", "upgrade", "enzo-agent"]
    monkeypatch.setattr(rosetta, "under_rosetta", lambda: True)
    assert updates.upgrade_argv() == [
        "/home/me/.local/bin/uv",
        "tool",
        "install",
        "--upgrade",
        "--python",
        rosetta.ARM64_PYTHON,
        "enzo-agent",
    ]
    monkeypatch.setattr("enzo.updates.sys.prefix", "/home/me/enzo/server/.venv")  # a clone
    assert updates.upgrade_argv() is None
    monkeypatch.setattr("enzo.updates.sys.prefix", "/home/me/.local/share/uv/tools/enzo-agent")
    monkeypatch.setattr("enzo.updates.shutil.which", lambda _: None)
    assert updates.upgrade_argv() is None
