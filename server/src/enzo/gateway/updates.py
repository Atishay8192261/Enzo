"""``/update``: a newer Enzo, and installing it from the apps (no command to run).

``GET`` says whether a release newer than this one is out (checked against PyPI at most every
12 hours) and whether this copy can install it here. ``POST`` installs it, then restarts the
gateway on the new code. The apps show a banner; the web app reloads once the new gateway
answers, and the terminal app restarts itself through the launcher.
"""

import asyncio
from collections.abc import Callable

import httpx2
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict

from enzo import __version__, rosetta, updates
from enzo.agent.service import ConversationService
from enzo.config import Settings
from enzo.gateway.conversations import ServiceDep

#: While waiting for a turn to end before restarting on the new code.
IDLE_POLL_S = 0.5


class UpdateOut(BaseModel):
    current: str
    #: The newest release (None: not known, e.g. offline or checks turned off).
    latest: str | None
    available: bool
    #: The apps can install it here with one click.
    can_update: bool
    #: When they can't: what the user does instead.
    how: str | None
    notes: str


class UpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    #: The release the user saw in the banner: only that one is installed.
    version: str


class UpdatedOut(BaseModel):
    version: str
    #: The gateway restarts on the new code right after this answer.
    restarting: bool


def update_routes(auth: params.Depends, cfg: Settings) -> APIRouter:
    router = APIRouter(prefix="/update", dependencies=[auth])
    busy = asyncio.Lock()

    async def look(request: Request) -> UpdateOut:
        latest: str | None = None
        if updates.checking():
            transport = getattr(request.app.state, "update_transport", None)
            async with httpx2.AsyncClient(transport=transport) as http:
                latest = (await updates.latest(cfg.config_dir, http)).version
        available = updates.newer(latest)
        how = _how(request)
        return UpdateOut(
            current=__version__,
            latest=latest,
            available=available,
            can_update=available and how is None,
            how=how if available else None,
            notes=f"{updates.RELEASES}/tag/v{latest}" if available else updates.RELEASES,
        )

    @router.get("")
    async def check(request: Request) -> UpdateOut:
        return await look(request)

    @router.post("")
    async def install(
        body: UpdateIn, request: Request, s: ServiceDep, after: BackgroundTasks
    ) -> UpdatedOut:
        """Install the release the user saw, then restart on it. Refused while Enzo works on
        something: a restart would stop it midway."""
        found = await look(request)
        if not found.available or found.latest != body.version:
            raise HTTPException(409, f"Enzo {body.version} is not the newest release to install")
        if found.how is not None:
            raise HTTPException(409, found.how)
        if _working(request, s) or busy.locked():
            raise HTTPException(409, "Enzo is busy with something: update once it is done")
        async with busy:
            done = await asyncio.to_thread(updates.upgrade, body.version)
        if not done.ok or done.version is None:
            tail = "\n".join(done.output.splitlines()[-5:])
            raise HTTPException(502, f"The update did not install. {tail}".strip())
        restarting = done.version != __version__
        if restarting:
            restart: Callable[[], None] = request.app.state.restart
            after.add_task(_when_idle, lambda: _working(request, s), restart)  # after answering
        return UpdatedOut(version=done.version, restarting=restarting)

    return router


class WorkingOut(BaseModel):
    #: Replies, helpers, workflow steps and scheduled runs going on now.
    jobs: int


def working_route(auth: params.Depends) -> APIRouter:
    router = APIRouter(dependencies=[auth])

    @router.get("/working")
    async def working(request: Request, s: ServiceDep) -> WorkingOut:
        """Asked by the last app as it closes: Enzo stays on until this is 0 (spec §9.2)."""
        return WorkingOut(jobs=s.working() or int(_working(request, s)))

    return router


def _working(request: Request, s: ConversationService) -> bool:
    """Anything a restart would cut short: a turn in any chat, or background work (a scheduled
    task, a helper, a workflow, a daily brief, a watch check)."""
    background = getattr(request.app.state, "background", None)
    return bool(s.working()) or (background is not None and background.runner.busy())


async def _when_idle(working: Callable[[], bool], restart: Callable[[], None]) -> None:
    """Restart once nothing runs: something may have started while the update installed."""
    while working():  # noqa: ASYNC110 - no single "all done" event exists; twice a second is plenty
        await asyncio.sleep(IDLE_POLL_S)
    restart()


def _how(request: Request) -> str | None:
    """None when the apps can install an update here, else what the user does instead."""
    state = request.app.state
    if getattr(state, "always_on", False):
        return (
            "This is your always-on Enzo: on your computer, run `enzo update`, "
            "then `enzo deploy update`."
        )
    if rosetta.under_rosetta():
        return "Run `enzo update` once in a terminal: it moves Enzo to your Mac's own Python."
    if updates.upgrade_argv() is None:
        return f"This copy wasn't installed by the install command. Run it again: {updates.INSTALL}"
    if getattr(state, "restart", None) is None:
        return "Run `enzo update`, then start Enzo again."
    return None
