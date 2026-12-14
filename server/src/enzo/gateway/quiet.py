"""Quiet hours (ADR 0071): see, set or turn off the window when reports make no notification."""

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.quiet import QuietError, QuietHours


class QuietOut(BaseModel):
    #: "22:00" and "07:30" on the user's clock; null when there are no quiet hours.
    start: str | None
    end: str | None
    #: Reports that made no notification during this window, told when it ends.
    held: int


class QuietIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str = Field(max_length=5)
    end: str = Field(max_length=5)


def _quiet(request: Request) -> QuietHours:
    quiet: QuietHours | None = getattr(request.app.state, "quiet", None)
    if quiet is None:
        raise HTTPException(404, "Quiet hours are not set up here")
    return quiet


def _out(quiet: QuietHours) -> QuietOut:
    state = quiet.read()
    if state.window is None:
        return QuietOut(start=None, end=None, held=state.held)
    window = state.window
    return QuietOut(start=f"{window.start:%H:%M}", end=f"{window.end:%H:%M}", held=state.held)


def quiet_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/quiet", dependencies=[auth])

    @router.get("")
    async def show(request: Request) -> QuietOut:
        return _out(_quiet(request))

    @router.put("")
    async def save(body: QuietIn, request: Request) -> QuietOut:
        quiet = _quiet(request)
        try:
            quiet.set(body.start, body.end)
        except QuietError as exc:
            raise HTTPException(422, str(exc)) from exc
        return _out(quiet)

    @router.delete("")
    async def off(request: Request) -> QuietOut:
        quiet = _quiet(request)
        quiet.off()
        return _out(quiet)

    return router
