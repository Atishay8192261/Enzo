"""``GET /files/{path}``: a file from the user's Enzo folder, to save (ADR 0038). ``GET /files?q=``:
the files a message may name with ``@`` (ADR 0076).

The apps offer the files a reply made as downloads. Only files inside the Enzo folder are served,
never Enzo's own hidden folder, and always as an attachment: a page Enzo wrote is saved, never
opened as part of the gateway's own site (where its scripts could reach the user's chats).
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, params
from fastapi.responses import FileResponse
from pydantic import BaseModel

from enzo.coding import Projects
from enzo.gateway.conversations import ServiceDep
from enzo.references import search
from enzo.tools.files import FileToolError


class FoundOut(BaseModel):
    #: What goes after "@": "Documents/plan.docx", or "~/code/app/src/main.py" in a project.
    path: str
    #: "Enzo folder", or the project's name.
    where: str


def file_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/files", dependencies=[auth])

    @router.get("")
    async def find(
        request: Request, s: ServiceDep, q: Annotated[str, Query(max_length=200)] = ""
    ) -> list[FoundOut]:
        """Files to name with ``@``: the Enzo folder and the granted projects, best match first."""
        projects: Projects | None = getattr(request.app.state, "projects", None)
        granted = await projects.all() if projects is not None else []
        workspace = s.delivery.workspace if s.delivery is not None else None
        found = await search(q, workspace, granted)
        return [FoundOut(path=f.path, where=f.where) for f in found]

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
