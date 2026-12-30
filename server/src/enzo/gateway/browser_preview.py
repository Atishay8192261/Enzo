"""``GET /conversations/{id}/browser/preview``: the browser task's page as it is now (ADR 0099).

The web app asks again as soon as a picture comes, so the page moves while Enzo works; the
session sets the pace. Each picture is blacked out like ``browser_screenshot`` and never kept: not
in the image store, the chat, the trace or the logs.
"""

import uuid

from fastapi import APIRouter, HTTPException, Request, Response, params

from enzo.browser.session import Browsers, BrowserToolError
from enzo.gateway.conversations import ServiceDep
from enzo.tools.registry import ToolStoppedError


def browser_preview_routes(auth: params.Depends) -> APIRouter:
    """Before ``/conversations/{id}``, with the chat routes."""
    router = APIRouter(prefix="/conversations", dependencies=[auth])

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
        try:
            picture = await session.look()
        except (BrowserToolError, ToolStoppedError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return Response(picture, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    return router
