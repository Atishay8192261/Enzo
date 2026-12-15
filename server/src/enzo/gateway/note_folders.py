from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.notes.store import Folder, Notes, NotesError
from enzo.paths import shown


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder: str = Field(min_length=1, max_length=500)


class FolderOut(BaseModel):
    id: int
    folder: str


def notes_of(request: Request) -> Notes:
    found: Notes | None = getattr(request.app.state, "notes", None)
    if found is None:
        raise HTTPException(503, "Notes are not set up.")
    return found


NotesDep = Annotated[Notes, Depends(notes_of)]


def note_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/note-folders", dependencies=[auth])

    @router.get("")
    async def folders(notes: NotesDep) -> list[FolderOut]:
        return [_out(f) for f in await notes.folders()]

    @router.post("", status_code=201)
    async def grant(body: GrantIn, notes: NotesDep) -> FolderOut:
        try:
            return _out(await notes.grant(body.folder))
        except NotesError as exc:
            raise HTTPException(422, str(exc)) from None

    @router.delete("/{folder_id}", status_code=204)
    async def revoke(folder_id: int, notes: NotesDep) -> Response:
        if not await notes.revoke(folder_id):
            raise HTTPException(404, "No matching notes folder.")
        return Response(status_code=204)

    return router


def _out(folder: Folder) -> FolderOut:
    return FolderOut(id=folder.id, folder=shown(folder.path))
