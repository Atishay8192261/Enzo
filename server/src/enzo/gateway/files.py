"""``GET /files/{path}``: a file from the user's Enzo folder, to save (ADR 0038).

The apps offer the files a reply made as downloads. Only files inside the Enzo folder are served,
never Enzo's own hidden folder, and always as an attachment: a page Enzo wrote is saved, never
opened as part of the gateway's own site (where its scripts could reach the user's chats).
"""

from fastapi import APIRouter, HTTPException, params
from fastapi.responses import FileResponse

from enzo.gateway.conversations import ServiceDep
from enzo.tools.files import FileToolError


def file_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/files", dependencies=[auth])

    @router.get("/{path:path}")
    async def download(path: str, s: ServiceDep) -> FileResponse:
        if s.delivery is None:
            raise HTTPException(404, "There is no Enzo folder here.")
        try:
            real = s.delivery.file(path)
        except FileToolError as exc:
            raise HTTPException(404, str(exc)) from exc
        return FileResponse(
            real,
            filename=real.name,
            content_disposition_type="attachment",
            headers={
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox",
                "Cache-Control": "no-store",
            },
        )

    return router
