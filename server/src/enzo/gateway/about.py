"""About you (ADR 0061): show and change the user's standing instructions."""

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.about import MAX_ABOUT_CHARS, About, AboutChangedError, AboutError, AboutText
from enzo.gateway.playbooks import Opened, open_in_editor
from enzo.paths import shown


class AboutOut(BaseModel):
    text: str
    #: The file as shown (a hash; null: there is none yet): send it back with an edit.
    seen: str | None
    #: Why it is not used (a secret, too long); null when it is.
    problem: str | None
    #: Where the file is, as the user would type it.
    location: str
    limit: int = MAX_ABOUT_CHARS


class AboutEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The whole text; empty removes it. Longer texts are refused with a reason (422).
    text: str = Field(max_length=4 * MAX_ABOUT_CHARS)
    #: ``seen`` from when the user opened it: nothing is saved over a newer change.
    seen: str | None


def _about(request: Request) -> About:
    about: About | None = request.app.state.service.about
    if about is None:
        raise HTTPException(404, "About you is not set up here")
    return about


def _out(about: About, read: AboutText) -> AboutOut:
    return AboutOut(
        text=read.text, seen=read.seen, problem=read.problem, location=shown(about.path)
    )


def about_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/about", dependencies=[auth])

    @router.get("")
    async def show(request: Request) -> AboutOut:
        about = _about(request)
        return _out(about, about.read())

    @router.put("")
    async def save(edit: AboutEdit, request: Request) -> AboutOut:
        about = _about(request)
        try:
            return _out(about, about.save(edit.text, seen=edit.seen))
        except AboutChangedError as exc:
            raise HTTPException(409, str(exc)) from exc
        except AboutError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.post("/open")
    async def open_file(request: Request) -> Opened:
        about = _about(request)
        path = about.ensure()
        return Opened(location=shown(path), opened=await open_in_editor(str(path)))

    return router
