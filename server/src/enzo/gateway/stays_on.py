"""``/stay-on``: whether Enzo stays on when no app is open, and its switch (ADR 0134)."""

import asyncio

from fastapi import APIRouter, HTTPException, params
from pydantic import BaseModel

from enzo.deploy import stay_on
from enzo.deploy.service import ServiceError


class StayOn(BaseModel):
    #: null: there is nothing to switch here (a clone, or an Enzo that another machine keeps on).
    on: bool | None


class SetStayOn(BaseModel):
    on: bool


def stay_on_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/stay-on", dependencies=[auth])

    @router.get("")
    async def look() -> StayOn:
        return StayOn(on=stay_on.is_on())

    @router.put("")
    async def switch(body: SetStayOn) -> StayOn:
        """Off: this Enzo goes on until it is closed, and does not come back by itself. On: from
        the next app that opens, since the service has to take this one's place."""
        now = stay_on.is_on()
        if now is None:
            raise HTTPException(409, "This Enzo is not kept on by this computer.")
        try:
            if body.on and not now:
                stay_on.chosen(on=True)
            elif not body.on:
                await asyncio.to_thread(stay_on.turn_off)
        except (ServiceError, OSError) as exc:
            raise HTTPException(500, str(exc)) from exc
        return StayOn(on=stay_on.is_on())

    return router
