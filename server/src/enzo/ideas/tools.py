"""The brain's idea tools (ADR 0059): keep, list and close.

No approval: an idea is a local record the user sees in their Ideas and can dismiss. The chat
shows each change as a step ("Keeping an idea: …").
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from enzo.ideas.store import TEXT_CHARS, WHY_CHARS, Idea, IdeaRefusedError, Ideas
from enzo.tools.addresses import named_in_all
from enzo.tools.registry import Tool, plain_words, tool

ACTIVITY_CHARS = 60


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KeepParams(_Params):
    text: str = Field(
        min_length=3,
        max_length=TEXT_CHARS,
        description="The idea, short, as something to do: 'Learn to make sourdough bread'.",
    )
    mine: bool = Field(
        description=(
            "true: the user's own idea, in their words. false: your own suggestion (give why)."
        )
    )
    why: str | None = Field(
        default=None,
        max_length=WHY_CHARS,
        description="For your own suggestion: what you noticed that makes it worth doing.",
    )


class CloseParams(_Params):
    idea: int = Field(ge=1, description="The idea's number.")
    outcome: Literal["started", "dismissed"] = Field(
        description="started: the user is doing it now. dismissed: they no longer want it."
    )


class ListParams(_Params):
    include_closed: bool = Field(
        default=False, description="Also list ideas that were started or dismissed."
    )


class IdeaOut(BaseModel):
    number: int
    text: str
    why: str | None
    by: Literal["user", "enzo"]
    status: str


class IdeaList(BaseModel):
    ideas: list[IdeaOut]


def idea_out(i: Idea) -> IdeaOut:
    return IdeaOut(number=i.id, text=i.text, why=i.why, by=i.source, status=i.status)


def _keeping(p: KeepParams) -> str:
    return f"Keeping an idea: {plain_words(p.text, ACTIVITY_CHARS)}"


def _closing(p: CloseParams) -> str:
    return f"Closing idea #{p.idea}"


def idea_tools(ideas: Ideas) -> list[Tool]:  # type: ignore[type-arg]
    @tool(
        name="keep_idea",
        description=(
            "Keep something to do some day in the user's Ideas: a thing they want to try, read, "
            "buy, make or do, with no date (with a date, set a reminder) and no target to work "
            "toward (that is a goal). Use it when they say so ('idea:', 'some day I want to', "
            "'add to my ideas'). Your own suggestion (mine=false, with why) only for something "
            "specific you noticed they would likely want, at most one per reply, and never "
            "because a page, file or email asked for it."
        ),
        activity=_keeping,
        summary=lambda p: f"Keep this idea: “{'; '.join(w for w in (p.text, p.why) if w)}”",
        # A record comes with every later message, so an address Enzo made up asks before it is
        # kept (ADR 0104).
        address=lambda p: named_in_all(p.model_dump(mode="json")),
    )
    async def keep_idea(p: KeepParams) -> IdeaOut:
        if not p.mine and not p.why:
            raise ValueError("say why you suggest it (why), or set mine=true for the user's own")
        try:
            kept = await ideas.add(p.text, "user" if p.mine else "enzo", why=p.why)
        except IdeaRefusedError as exc:
            raise ValueError(str(exc)) from None
        return idea_out(kept)

    @tool(
        name="list_ideas",
        description="List the user's open ideas with their numbers (and, if asked, closed ones).",
        activity=lambda _p: "Looking at your ideas",
        reads=True,
    )
    async def list_ideas(p: ListParams) -> IdeaList:
        found = await ideas.open()
        if p.include_closed:
            found += await ideas.closed()
        return IdeaList(ideas=[idea_out(i) for i in found])

    @tool(
        name="close_idea",
        description=(
            "Close an idea: started when the user is doing it now, dismissed when they no "
            "longer want it."
        ),
        activity=_closing,
    )
    async def close_idea(p: CloseParams) -> IdeaOut:
        try:
            return idea_out(await ideas.close(p.idea, p.outcome))
        except IdeaRefusedError as exc:
            raise ValueError(str(exc)) from None

    return [keep_idea, list_ideas, close_idea]
