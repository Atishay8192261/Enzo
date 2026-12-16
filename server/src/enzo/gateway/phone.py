"""Phone pings (ADR 0083): see, turn on (with the user's own ntfy server) or off, and test them.

The answer holds the secret topic: the user subscribes to it in the ntfy app."""

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.phone import Phone, PhoneError, PhoneState


class PhoneOut(BaseModel):
    on: bool
    server: str
    #: The secret topic; null while off.
    topic: str | None
    #: The link to subscribe to in the ntfy app; null while off.
    subscribe: str | None


class PhoneIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: The user's own ntfy server; left out: the one set before (ntfy.sh at first).
    server: str | None = Field(default=None, max_length=200)


class TestOut(BaseModel):
    sent: bool


def _phone(request: Request) -> Phone:
    phone: Phone | None = getattr(request.app.state, "phone", None)
    if phone is None:
        raise HTTPException(404, "Phone pings are not set up here")
    return phone


def _out(state: PhoneState) -> PhoneOut:
    return PhoneOut(on=state.on, server=state.server, topic=state.topic, subscribe=state.subscribe)


def phone_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/phone", dependencies=[auth])

    @router.get("")
    async def show(request: Request) -> PhoneOut:
        return _out(_phone(request).state())

    @router.put("")
    async def on(body: PhoneIn, request: Request) -> PhoneOut:
        try:
            return _out(_phone(request).turn_on(body.server))
        except PhoneError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.delete("")
    async def off(request: Request) -> PhoneOut:
        return _out(_phone(request).turn_off())

    @router.post("/test")
    async def test(request: Request) -> TestOut:
        phone = _phone(request)
        if not phone.state().on:
            raise HTTPException(409, "Phone pings are off: turn them on first (/phone on).")
        return TestOut(sent=await phone.test())

    return router
