"""``/setup``: the guided first run (decision 2026-12-03, ADR 0048).

The apps run the steps themselves with the account flows that already exist (sign-in, hidden
keys, ``/check``). The gateway remembers that setup was finished, so later
starts go straight to the chat, and answers the Mac step's check with the same permission checks
as ``enzo doctor``.
"""

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, params
from pydantic import BaseModel

from enzo import __version__, desktop
from enzo.config import Settings
from enzo.deploy import service
from enzo.paths import private_dir

#: In Enzo's settings folder, next to connections.json. Holds no secret.
SETUP_FILE = "setup.json"


class SetupOut(BaseModel):
    #: Setup was finished once: `enzo` opens the chat (`enzo setup` or /setup runs it again).
    done: bool
    finished_at: datetime | None
    #: The step for macOS permissions applies (a Mac with desktop control on).
    mac: bool


class PermissionOut(BaseModel):
    ok: bool
    #: What is allowed, or what is off with where to turn it on (the same lines as doctor).
    line: str


class DesktopOut(BaseModel):
    ok: bool
    checks: list[PermissionOut]


def finished_at(config_dir: Path) -> datetime | None:
    """When setup was finished here, or None (never, or the file is unreadable: run it again)."""
    try:
        raw = json.loads((config_dir / SETUP_FILE).read_text(encoding="utf-8"))
        return datetime.fromisoformat(raw["finished_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def mark_finished(config_dir: Path) -> datetime:
    now = datetime.now(UTC)
    record = {"finished_at": now.isoformat(), "version": __version__}
    path = private_dir(config_dir) / SETUP_FILE
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(record) + "\n", encoding="utf-8")
    temp.replace(path)
    return now


def desktop_checks() -> DesktopOut:
    """Screen Recording and Accessibility on a Mac (``enzo.desktop.readiness``, as in doctor),
    asked in the gateway: it is the process that will use them."""
    ready = desktop.readiness()
    checks = [PermissionOut(ok=c.ok, line=c.line) for c in ready.checks]
    return DesktopOut(ok=ready.ok, checks=checks)


def setup_routes(auth: params.Depends, cfg: Settings) -> APIRouter:
    router = APIRouter(prefix="/setup", dependencies=[auth])
    mac = sys.platform == "darwin" and cfg.desktop is not False

    def status() -> SetupOut:
        when = finished_at(cfg.config_dir)
        # An Enzo that stays on opens the page itself, when a task first needs it (ADR 0134).
        return SetupOut(done=when is not None, finished_at=when, mac=mac and not service.here())

    @router.get("")
    def get_setup() -> SetupOut:
        return status()

    @router.post("/done")
    def finish() -> SetupOut:
        mark_finished(cfg.config_dir)
        return status()

    @router.get("/desktop")
    async def desktop() -> DesktopOut:
        return await asyncio.to_thread(desktop_checks)

    return router
