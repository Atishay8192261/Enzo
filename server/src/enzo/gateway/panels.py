"""``/panels``: the user's answers about the panels they asked Enzo to build (ADR 0101 #6, #8).

The panels themselves are in ``GET /home``. A panel starts as a preview a chat shows; ``add`` is
the user's yes and names that preview's token. Changing a panel's prompt or interval is a new
preview, not an edit.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, params, status
from pydantic import BaseModel, ConfigDict, Field

from enzo.gateway.home import PanelOut, panel_out
from enzo.panels.runner import PanelRunner
from enzo.panels.store import PanelRefusedError


class AddIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The preview the user saw: only its own token turns it on.
    token: str = Field(min_length=1, max_length=64)


class MoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    move: Literal["up", "down"]


def panel_runner(request: Request) -> PanelRunner:
    found: PanelRunner | None = getattr(request.app.state, "panels", None)
    if found is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "panels are not running")
    return found


RunnerDep = Annotated[PanelRunner, Depends(panel_runner)]


def panel_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/panels", dependencies=[auth])

    @router.post("/{panel_id}/add")
    async def add(panel_id: int, body: AddIn, r: RunnerDep) -> PanelOut:
        """The user's yes: the preview they saw becomes a panel that refreshes on its schedule."""
        try:
            return panel_out(await r.add(panel_id, body.token), refreshing=False)
        except PanelRefusedError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None

    @router.post("/{panel_id}/refresh")
    async def refresh(panel_id: int, r: RunnerDep) -> PanelOut:
        """Run it now, in the background: the apps redraw on its ``panel`` event."""
        try:
            return panel_out(await r.refresh(panel_id), refreshing=True)
        except PanelRefusedError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None

    @router.patch("/{panel_id}")
    async def move(panel_id: int, body: MoveIn, r: RunnerDep) -> PanelOut:
        try:
            moved = await r.panels.move(panel_id, body.move)
        except PanelRefusedError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None
        return panel_out(moved, refreshing=r.running(panel_id))

    @router.delete("/{panel_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def remove(panel_id: int, r: RunnerDep) -> None:
        try:
            await r.remove(panel_id)
        except PanelRefusedError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None

    return router
