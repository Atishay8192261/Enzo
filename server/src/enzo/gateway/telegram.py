"""``/telegram``: the user's own Telegram bot (ADR 0046). The token goes in with
``PUT /connections/telegram`` (the hidden-key flow) and out with ``DELETE``; here the owner
pairs their Telegram account with the code the bot showed them, and chooses whether reminders
and reports come there too."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, params
from pydantic import BaseModel, ConfigDict, Field

from enzo.telegram import PairingError, Status, Telegram


def get_telegram(request: Request) -> Telegram:
    telegram: Telegram | None = getattr(request.app.state, "telegram", None)
    if telegram is None:
        raise HTTPException(503, "Telegram is not set up in this Enzo.")
    return telegram


TelegramDep = Annotated[Telegram, Depends(get_telegram)]


class TelegramOut(BaseModel):
    #: A bot token is saved.
    connected: bool
    #: "off", "connecting", "ok", "offline", "rejected" or "conflict".
    state: str
    #: The bot's @name.
    bot: str | None
    paired: bool
    #: The Telegram account Enzo answers, as Telegram names it.
    owner: str | None
    #: Reminders and reports are sent to Telegram too.
    deliver: bool
    #: Who asked for a pairing code and has not been paired yet.
    waiting: list[str]
    last_contact: datetime | None
    #: What is wrong, in plain words, with how to fix it.
    problem: str | None

    @classmethod
    def of(cls, s: Status) -> "TelegramOut":
        return cls(
            connected=s.connected,
            state=s.state,
            bot=s.bot,
            paired=s.paired,
            owner=s.owner,
            deliver=s.deliver,
            waiting=list(s.waiting),
            last_contact=s.last_contact,
            problem=s.problem,
        )


class PairIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(pattern=r"^\s*\d{6}\s*$")
    timezone: str | None = Field(default=None, max_length=64)


class DeliverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool


def telegram_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/telegram", dependencies=[auth])

    @router.get("")
    def status(t: TelegramDep) -> TelegramOut:
        return TelegramOut.of(t.status())

    @router.post("/pair")
    async def pair(body: PairIn, t: TelegramDep) -> TelegramOut:
        try:
            await t.pair(body.code, body.timezone)
        except PairingError as exc:
            raise HTTPException(409, str(exc)) from exc
        return TelegramOut.of(t.status())

    @router.delete("/pairing")
    async def unpair(t: TelegramDep) -> TelegramOut:
        await t.unpair()
        return TelegramOut.of(t.status())

    @router.put("/deliver")
    async def deliver(body: DeliverIn, t: TelegramDep) -> TelegramOut:
        try:
            await t.set_deliver(on=body.on)
        except PairingError as exc:
            raise HTTPException(409, str(exc)) from exc
        return TelegramOut.of(t.status())

    return router
