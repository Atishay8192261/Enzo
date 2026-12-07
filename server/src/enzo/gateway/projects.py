"""``/projects``: the code project folders the user lets Enzo work in (ADR 0041).

The user's own ``/projects add <folder>`` grants a folder (typing it is their yes); the same
rules as the brain's card apply (never home, ~/Library, hidden or system folders).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, params, status
from pydantic import BaseModel, ConfigDict, Field

from enzo.coding import Project, ProjectError, Projects
from enzo.coding.notes import read_notes


class ProjectOut(BaseModel):
    id: int
    name: str
    #: As the user would type it: ~/code/app.
    folder: str
    path: str
    #: The project's notes file Enzo follows there ("AGENTS.md"), if it has one it can read.
    notes: str | None = None


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    folder: str = Field(min_length=1, max_length=500)


def projects_of(request: Request) -> Projects:
    found: Projects | None = getattr(request.app.state, "projects", None)
    if found is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "projects are not set up")
    return found


ProjectsDep = Annotated[Projects, Depends(projects_of)]


def project_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/projects", dependencies=[auth])

    @router.get("")
    async def list_projects(projects: ProjectsDep) -> list[ProjectOut]:
        return [_out(p) for p in await projects.all()]

    @router.post("", status_code=status.HTTP_201_CREATED)
    async def grant(body: GrantIn, projects: ProjectsDep) -> ProjectOut:
        try:
            return _out(await projects.grant(body.folder))
        except ProjectError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None

    @router.delete("/{which}")
    async def revoke(which: str, projects: ProjectsDep) -> ProjectOut:
        try:
            return _out(await projects.revoke(which))
        except ProjectError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None

    return router


def _out(p: Project) -> ProjectOut:
    found = read_notes(p)
    notes = found.file if found is not None and found.text else None
    return ProjectOut(id=p.id, name=p.name, folder=p.shown, path=str(p.path), notes=notes)
