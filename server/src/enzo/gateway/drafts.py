"""Draft replies ahead (ADR 0082): see whether they are on, or turn them on or off.

Turning them on here is the user's own action in an app (``/brief drafts on``), like the card's
yes in a chat."""

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, StrictBool

from enzo.brief.drafts import DraftReplies, status_words


class DraftsOut(BaseModel):
    on: StrictBool
    #: What to know now, in plain words: it needs a brief, or Gmail, first.
    words: str


class DraftsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: StrictBool


def _drafts(request: Request) -> DraftReplies:
    drafts: DraftReplies | None = getattr(request.app.state, "drafts", None)
    if drafts is None:
        raise HTTPException(404, "Draft replies are not set up here")
    return drafts


async def _out(request: Request, drafts: DraftReplies) -> DraftsOut:
    words = await status_words(drafts, request.app.state.background.schedule)
    return DraftsOut(on=drafts.on(), words=words)


def draft_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/brief/drafts", dependencies=[auth])

    @router.get("")
    async def show(request: Request) -> DraftsOut:
        drafts = _drafts(request)
        return await _out(request, drafts)

    @router.put("")
    async def save(body: DraftsIn, request: Request) -> DraftsOut:
        drafts = _drafts(request)
        drafts.set(body.on)
        return await _out(request, drafts)

    return router
