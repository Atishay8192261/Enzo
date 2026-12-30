"""The user takes control of Enzo's browser for one step and hands it back (ADR 0111).

- ``POST /conversations/{id}/browser/control``: take control. Only from Enzo's web app.
- ``GET  /conversations/{id}/browser/control``: whether someone has control (no secret).
- ``GET  /conversations/{id}/browser/control/frame?control=…``: the page, as the preview shows it.
- ``POST /conversations/{id}/browser/control/input``: one click, key, text, scroll or Back.
- ``DELETE /conversations/{id}/browser/control``: hand back.

Nothing seen or typed is kept or logged: frames are ``no-store``, inputs are never written down,
and the brain is told only when the user had control.
"""

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response, params
from pydantic import BaseModel

from enzo.browser.control import IDLE_S, MAX_S, ControlError, Input, TooSoonError
from enzo.browser.session import Browsers, BrowserToolError, Session
from enzo.gateway.conversations import ServiceDep

#: The longest a control request waits for a step to finish with the page, in seconds.
LOCK_WAIT_S = 2.0


class ControlOut(BaseModel):
    """The app keeps ``control`` in memory only and sends it with each frame and input."""

    control: str
    site: str
    idle_s: float
    max_s: float


class ControlStateOut(BaseModel):
    active: bool
    site: str | None = None
    started_at: datetime | None = None
    idle_s: float = IDLE_S
    max_s: float = MAX_S


def browser_control_routes(auth: params.Depends, *, demo: bool = False) -> APIRouter:
    """Before ``/conversations/{id}``, with the chat routes. Off in the hosted demo."""
    router = APIRouter(prefix="/conversations", dependencies=[auth])

    async def task(request: Request, s: ServiceDep, conversation_id: uuid.UUID) -> Browsers:
        if demo:
            raise HTTPException(403, "taking control of the browser is off in the demo")
        if conversation_id not in await s.store.titles([conversation_id]):
            raise HTTPException(404, "conversation not found")
        browsers: Browsers | None = getattr(request.app.state, "browsers", None)
        gone = browsers.gave_way(conversation_id) if browsers is not None else None
        if gone is not None and browsers is not None and browsers.peek(conversation_id) is None:
            raise HTTPException(409, gone)  # not a dead button: say what became of the page
        if browsers is None or browsers.peek(conversation_id) is None:
            raise HTTPException(404, "no browser task is running in this chat")
        return browsers

    @router.post("/{conversation_id}/browser/control", response_model=ControlOut)
    async def take_control(
        conversation_id: uuid.UUID, request: Request, s: ServiceDep
    ) -> ControlOut:
        if "origin" not in request.headers:
            # The terminal, the SDK and other programs cannot drive the page by hand.
            raise HTTPException(403, "take control from Enzo's web app")
        browsers = await task(request, s, conversation_id)
        session = _session(browsers, conversation_id)
        async with _page(session):
            held = _answer(lambda: browsers.take_control(conversation_id))
        return ControlOut(control=held.id, site=session.site, idle_s=IDLE_S, max_s=MAX_S)

    @router.get("/{conversation_id}/browser/control", response_model=ControlStateOut)
    async def control_state(
        conversation_id: uuid.UUID, request: Request, s: ServiceDep
    ) -> ControlStateOut:
        browsers = await task(request, s, conversation_id)
        session = _session(browsers, conversation_id)
        held = session.controller()
        if held is None:
            return ControlStateOut(active=False)
        return ControlStateOut(active=True, site=session.site, started_at=held.started_at)

    @router.get("/{conversation_id}/browser/control/frame", response_class=Response)
    async def frame(
        conversation_id: uuid.UUID,
        request: Request,
        s: ServiceDep,
        control: Annotated[str, Query(min_length=1, max_length=64)],
    ) -> Response:
        browsers = await task(request, s, conversation_id)
        session = _session(browsers, conversation_id)
        async with _page(session):
            picture = await _answer_async(session.frame(control))
        return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.post("/{conversation_id}/browser/control/input", status_code=204)
    async def user_input(
        conversation_id: uuid.UUID,
        request: Request,
        s: ServiceDep,
        event: Annotated[Input, Body()],
    ) -> None:
        browsers = await task(request, s, conversation_id)
        session = _session(browsers, conversation_id)
        async with _page(session):
            await _answer_async(session.user_input(event))
        browsers.used(conversation_id)

    @router.delete("/{conversation_id}/browser/control", status_code=204)
    async def hand_back(conversation_id: uuid.UUID, request: Request, s: ServiceDep) -> None:
        browsers = await task(request, s, conversation_id)
        if not _answer(lambda: browsers.hand_back(conversation_id)):
            raise HTTPException(404, "nobody has control of this browser")

    return router


def _session(browsers: Browsers, conversation_id: uuid.UUID) -> Session:
    session = browsers.peek(conversation_id)
    if session is None:
        raise HTTPException(404, "no browser task is running in this chat")
    return session


@contextlib.asynccontextmanager
async def _page(session: Session) -> AsyncIterator[None]:
    """One request at a time on the page; a step in progress finishes first."""
    try:
        async with asyncio.timeout(LOCK_WAIT_S):
            await session.lock.acquire()
    except TimeoutError as exc:
        raise HTTPException(409, "busy: Enzo is in the middle of a step") from exc
    try:
        yield
    finally:
        session.lock.release()


def _answer[T](call: Callable[[], T]) -> T:
    try:
        return call()
    except (ControlError, BrowserToolError) as exc:
        raise _refused(exc) from exc


async def _answer_async[T](pending: Awaitable[T]) -> T:
    try:
        return await pending
    except (ControlError, BrowserToolError) as exc:
        raise _refused(exc) from exc


def _refused(exc: Exception) -> HTTPException:
    return HTTPException(429 if isinstance(exc, TooSoonError) else 409, str(exc))
