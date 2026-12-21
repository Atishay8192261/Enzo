"""``GET /conversations/{id}/browser/preview``: the browser task's page as it is now (ADR 0099).

One picture taken when asked, blacked out like ``browser_screenshot``, never kept: not in the
image store, the chat, the trace or the logs.
"""

import asyncio
import time
import uuid

from fastapi import APIRouter, HTTPException, Request, Response, params

from enzo.browser.session import Browsers, BrowserToolError
from enzo.gateway.conversations import ServiceDep

#: The longest a preview waits for a step to finish with the page, in seconds.
LOCK_WAIT_S = 2.0
#: The shortest time between two previews of the same chat, in seconds.
MIN_GAP_S = 1.0


def browser_preview_routes(auth: params.Depends) -> APIRouter:
    """Before ``/conversations/{id}``, with the chat routes."""
    router = APIRouter(prefix="/conversations", dependencies=[auth])
    last_asked: dict[uuid.UUID, float] = {}

    @router.get("/{conversation_id}/browser/preview", response_class=Response)
    async def browser_preview(
        conversation_id: uuid.UUID, request: Request, s: ServiceDep
    ) -> Response:
        # In the list only when the chat exists and is not in the trash.
        if conversation_id not in await s.store.titles([conversation_id]):
            raise HTTPException(404, "conversation not found")
        browsers: Browsers | None = getattr(request.app.state, "browsers", None)
        session = browsers.peek(conversation_id) if browsers else None
        if session is None:
            raise HTTPException(404, "no browser task is running in this chat")
        now = time.monotonic()
        if now - last_asked.get(conversation_id, -MIN_GAP_S) < MIN_GAP_S:
            raise HTTPException(429, "the preview was just taken; try again in a moment")
        last_asked[conversation_id] = now
        try:
            async with asyncio.timeout(LOCK_WAIT_S):
                await session.lock.acquire()
        except TimeoutError as exc:
            raise HTTPException(409, "busy: Enzo is in the middle of a step") from exc
        try:
            png = await session.screenshot(announce=False)
        except BrowserToolError as exc:
            raise HTTPException(409, str(exc)) from exc
        finally:
            session.lock.release()
        return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})

    return router
