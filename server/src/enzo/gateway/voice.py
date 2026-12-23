"""``/voice``: whether voice notes work, and ``POST /voice`` to turn one into text (ADR 0052).

The body is the recording itself (its type comes from its bytes, not the header). It is sent to
the user's own account once and never kept or logged; only the words come back.
"""

from typing import TYPE_CHECKING

from fastapi import APIRouter, HTTPException, Request, params
from pydantic import BaseModel

from enzo.accounts.service import AccountsService
from enzo.brain import transport
from enzo.brain.config import BrainsConfig, VoiceConfig
from enzo.later import later
from enzo.store.repository import Store
from enzo.voice import MAX_BYTES, Voice, VoiceError

if TYPE_CHECKING:
    import openai
else:
    openai = later("openai")


class VoiceStatusOut(BaseModel):
    available: bool
    #: Why not, in words; null when available.
    reason: str | None
    account: str | None
    model: str | None
    #: The published price per minute of audio; null: unknown.
    per_minute_usd: float | None


class TranscriptOut(BaseModel):
    text: str
    seconds: float | None
    #: null: unknown (never 0).
    cost_usd: float | None
    model: str


def voice_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/voice", dependencies=[auth])

    @router.get("")
    async def voice_status(request: Request) -> VoiceStatusOut:
        s = _voice(request).status()
        return VoiceStatusOut(
            available=s.available,
            reason=s.reason,
            account=s.account,
            model=s.model,
            per_minute_usd=s.per_minute_usd,
        )

    @router.post("")
    async def transcribe(request: Request) -> TranscriptOut:
        voice = _voice(request)
        _sent_by_the_app(request)
        try:
            made = await voice.transcribe(await _body(request))
        except VoiceError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        return TranscriptOut(
            text=made.text,
            seconds=None if made.seconds is None else float(made.seconds),
            cost_usd=None if made.cost_usd is None else float(made.cost_usd),
            model=made.model,
        )

    return router


def _voice(request: Request) -> Voice:
    voice = getattr(request.app.state, "voice", None)
    if not isinstance(voice, Voice):
        raise HTTPException(503, "Voice notes are not set up in this Enzo.")
    return voice


def _sent_by_the_app(request: Request) -> None:
    """Refuse a type any web page may send to another site unasked (no CORS preflight): the
    gateway has no token by default, and each recording costs the user money. The apps send
    application/octet-stream, which a browser only sends cross-site after a preflight the
    gateway never answers."""
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if kind != "application/octet-stream" and not kind.startswith("audio/"):
        raise HTTPException(415, "Send the recording as application/octet-stream or audio/*.")


async def _body(request: Request) -> bytes:
    """The recording, refused as soon as it passes the limit (never read past it)."""
    too_big = HTTPException(
        413, f"That recording is too long: the most is {MAX_BYTES // 2**20} MB."
    )
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise too_big
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BYTES:
            raise too_big
        chunks.append(chunk)
    return b"".join(chunks)


def build_voice(store: Store, config: BrainsConfig, acct: AccountsService) -> Voice:
    """Voice notes with the user's own key; a plan sign-in alone does not cover them."""

    def client_for(cfg: VoiceConfig, key: str) -> "openai.AsyncOpenAI":
        return openai.AsyncOpenAI(
            api_key=key,
            base_url=cfg.base_url,
            timeout=transport.TIMEOUT,
            max_retries=0,  # one request, one charge (ADR 0002)
            http_client=transport.brain_http_client(),
        )

    return Voice(config.voice, acct.api_key, store.engine, client_for)
