"""Quiet hours (ADR 0071) and nudge controls (ADR 0095): see, set or turn off the window, the quiet
days and the Feed-only kinds, when reports make no notification."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.quiet import QuietError, QuietHours, Window


class QuietOut(BaseModel):
    #: "22:00" and "07:30" on the user's clock; null when there are no quiet hours.
    start: str | None
    end: str | None
    #: "mon" … "sun": whole days with no notifications, in week order.
    days: list[str]
    #: Kinds of report that never notify, at any hour ("brief", "watch", …).
    feed_only: list[str]
    #: Reports that made no notification during this quiet, told when it ends.
    held: int


class QuietIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Any of the four may be left out: it stays as it was. A window needs both ends.
    start: str | None = Field(default=None, max_length=5)
    end: str | None = Field(default=None, max_length=5)
    days: list[Annotated[str, Field(max_length=20)]] | None = Field(default=None, max_length=20)
    feed_only: list[Annotated[str, Field(max_length=20)]] | None = Field(
        default=None, max_length=20
    )


def _quiet(request: Request) -> QuietHours:
    quiet: QuietHours | None = getattr(request.app.state, "quiet", None)
    if quiet is None:
        raise HTTPException(404, "Quiet hours are not set up here")
    return quiet


def _out(quiet: QuietHours) -> QuietOut:
    state = quiet.read()
    window = state.window
    return QuietOut(
        start=None if window is None else f"{window.start:%H:%M}",
        end=None if window is None else f"{window.end:%H:%M}",
        days=list(state.days),
        feed_only=list(state.feed_only),
        held=state.held,
    )


def quiet_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/quiet", dependencies=[auth])

    @router.get("")
    async def show(request: Request) -> QuietOut:
        return _out(_quiet(request))

    @router.put("")
    async def save(body: QuietIn, request: Request) -> QuietOut:
        quiet = _quiet(request)
        try:
            if (body.start is None) != (body.end is None):
                msg = "Quiet hours need a start and an end that differ, like 22:00-07:30."
                raise QuietError(msg)
            window = (
                None
                if body.start is None or body.end is None
                else Window.parse(body.start, body.end)
            )
            quiet.update(window=window, days=body.days, feed_only=body.feed_only)
        except QuietError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _out(quiet)

    @router.delete("")
    async def off(request: Request) -> QuietOut:
        quiet = _quiet(request)
        quiet.off()
        return _out(quiet)

    return router
