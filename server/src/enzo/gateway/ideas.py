"""``/ideas``: things to do some day, the user's own and Enzo's suggestions (ADR 0059)."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, params, status
from pydantic import BaseModel, ConfigDict, Field

from enzo.gateway.conversations import ServiceDep
from enzo.ideas import Idea, IdeaRefusedError, Ideas
from enzo.ideas.store import TEXT_CHARS


class IdeaOut(BaseModel):
    id: int
    text: str
    #: Why Enzo suggests it; None for the user's own.
    why: str | None
    #: "user": the user's own idea; "enzo": Enzo's suggestion.
    source: str
    status: str
    created_at: datetime
    closed_at: datetime | None
    #: The chat it came from, when it still exists.
    conversation_id: uuid.UUID | None


class NewIdea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=TEXT_CHARS)


class CloseIdea(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: started: the user is doing it now (its words go in a new chat's message box).
    status: Literal["started", "dismissed"]


def idea_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/ideas", dependencies=[auth])

    @router.get("")
    async def list_ideas(s: ServiceDep, which: Literal["open", "closed"] = "open") -> list[IdeaOut]:
        ideas = _ideas(s.ideas)
        return [idea_out(i) for i in await (ideas.open() if which == "open" else ideas.closed())]

    @router.post("", status_code=201)
    async def keep(body: NewIdea, s: ServiceDep) -> IdeaOut:
        """The user's own idea, typed into the view."""
        try:
            return idea_out(await _ideas(s.ideas).add(body.text, "user"))
        except IdeaRefusedError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.patch("/{idea}")
    async def close(idea: int, body: CloseIdea, s: ServiceDep) -> IdeaOut:
        try:
            return idea_out(await _ideas(s.ideas).close(idea, body.status))
        except IdeaRefusedError as exc:
            raise HTTPException(404, str(exc)) from exc

    return router


def _ideas(ideas: Ideas | None) -> Ideas:
    if ideas is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "ideas are not set up")
    return ideas


def idea_out(i: Idea) -> IdeaOut:
    return IdeaOut(
        id=i.id,
        text=i.text,
        why=i.why,
        source=i.source,
        status=i.status,
        created_at=i.created_at,
        closed_at=i.closed_at,
        conversation_id=i.conversation_id,
    )
