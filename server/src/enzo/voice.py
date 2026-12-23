"""Voice notes: what the user says becomes text, with their own OpenAI account (ADR 0052).

Checked 2026-12-04 (developers.openai.com):

- ``POST /v1/audio/transcriptions`` with ``gpt-transcribe`` (``gpt-4o-transcribe`` and
  ``whisper-1`` are deprecated, shut down 2027-02-26). Files up to 25 MB: flac, mp3, mp4, mpeg,
  mpga, m4a, ogg, wav, webm. The reply is ``{"text", "languages", "usage"}``; ``usage`` is
  ``{"type": "duration", "seconds"}`` for a model billed by the minute ($0.0045 for
  gpt-transcribe).
- Speaking replies is not built: the speech endpoint's models shut down 2027-01-06.

The audio is sent to OpenAI once and never kept. Each call is a row in ``voice_notes`` (account,
model, length, cost, how it ended), without the words: they go with the message the user sends.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.brain.config import VoiceConfig
from enzo.later import later
from enzo.media.providers import provider_words
from enzo.store.schema import VoiceNoteRow

if TYPE_CHECKING:
    import openai
else:
    openai = later("openai")  # loads with the first request, not when Enzo starts

log = logging.getLogger("enzo.voice")

#: OpenAI's limit for one file.
MAX_BYTES = 25 * 2**20

#: Builds the SDK client with the account's key (tests pass a fake transport).
type ClientFor = Callable[[VoiceConfig, str], openai.AsyncOpenAI]


class VoiceError(Exception):
    """Why a voice note did not become text, in plain words, with the HTTP status to answer."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class Status:
    available: bool
    #: Why not, in words; None when available.
    reason: str | None
    #: "OpenAI", the model, and its published price per minute (None: unknown).
    account: str | None
    model: str | None
    per_minute_usd: float | None


@dataclass(frozen=True, slots=True)
class Transcript:
    text: str
    #: How long the audio was, as the provider reports it.
    seconds: Decimal | None
    #: None: unknown (never 0).
    cost_usd: Decimal | None
    model: str


#: How each kind of recording starts: (offset, bytes) -> the extension OpenAI reads.
SIGNATURES: tuple[tuple[int, bytes, str], ...] = (
    (0, b"\x1a\x45\xdf\xa3", "webm"),  # Chrome, Firefox (MediaRecorder)
    (0, b"OggS", "ogg"),
    (4, b"ftyp", "m4a"),  # Safari (MediaRecorder), voice memos
    (8, b"WAVE", "wav"),
    (0, b"fLaC", "flac"),
    (0, b"ID3", "mp3"),
)


def audio_type(data: bytes) -> str | None:
    """The file extension OpenAI reads for these bytes, from the bytes themselves."""
    for offset, magic, kind in SIGNATURES:
        if data[offset : offset + len(magic)] == magic:
            return kind
    if len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0:  # an MP3 frame, no tag
        return "mp3"
    return None


class Voice:
    def __init__(
        self,
        cfg: VoiceConfig | None,
        key: Callable[[str], str | None],
        engine: AsyncEngine,
        client_for: ClientFor,
    ) -> None:
        self.cfg = cfg
        self._key = key
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        self._client_for = client_for

    def status(self) -> Status:
        cfg = self.cfg
        if cfg is None:
            return Status(False, "Voice notes are not set up in this Enzo.", None, None, None)
        who = provider_words(cfg.provider)
        reason = None
        if self._key(cfg.provider) is None:
            reason = (
                f"Voice notes need an {who} API key: connect one with /login {cfg.provider}"
                " (a ChatGPT sign-in is not used for them)."
            )
        return Status(reason is None, reason, who, cfg.model, cfg.per_minute)

    async def transcribe(self, data: bytes) -> Transcript:
        cfg, status = self.cfg, self.status()
        key = self._key(cfg.provider) if cfg else None
        if cfg is None or key is None:
            raise VoiceError(status.reason or "Voice notes are not available.", 409)
        if not data:
            raise VoiceError("The recording is empty.", 422)
        kind = audio_type(data)
        if kind is None:
            raise VoiceError("Enzo cannot read that kind of recording.", 415)
        began, clock = datetime.now(UTC), time.perf_counter()
        try:
            async with self._client_for(cfg, key) as client:
                made = await self._call(client, cfg, data, kind)
        except VoiceError as exc:
            await self._record(cfg, began, clock, len(data), None, "failed", str(exc))
            raise
        await self._record(cfg, began, clock, len(data), made, "transcribed", None)
        seconds = None if made.seconds is None else float(made.seconds)
        log.info("voice.transcribed", extra={"seconds": seconds, "bytes": len(data)})
        return made

    async def _call(
        self, client: "openai.AsyncOpenAI", cfg: VoiceConfig, data: bytes, kind: str
    ) -> Transcript:
        who = provider_words(cfg.provider)
        try:
            raw = await client.audio.transcriptions.with_raw_response.create(
                model=cfg.model, file=(f"note.{kind}", data)
            )
        except openai.APIStatusError as exc:
            raise _failed(exc, who) from None
        except openai.APIConnectionError as exc:
            msg = f"Enzo could not reach {who} ({type(exc).__name__})."
            raise VoiceError(msg, 502) from None
        try:
            body = raw.http_response.json()
            text = str(body["text"])
        except (ValueError, KeyError, TypeError):
            raise VoiceError(f"{who} sent back something Enzo cannot read.", 502) from None
        seconds = _seconds(body.get("usage"))
        cost = None
        if seconds is not None and cfg.per_minute is not None:
            cost = seconds * Decimal(str(cfg.per_minute)) / 60
        return Transcript(text=text.strip(), seconds=seconds, cost_usd=cost, model=cfg.model)

    async def _record(
        self,
        cfg: VoiceConfig,
        began: datetime,
        clock: float,
        size: int,
        made: Transcript | None,
        outcome: str,
        error: str | None,
    ) -> None:
        async with self._sessions.begin() as s:
            s.add(
                VoiceNoteRow(
                    provider=cfg.provider,
                    model=cfg.model,
                    started_at=began,
                    latency_ms=(time.perf_counter() - clock) * 1000,
                    bytes=size,
                    seconds=made.seconds if made else None,
                    cost_usd=made.cost_usd if made else None,
                    outcome=outcome,
                    error=error,
                )
            )


def _seconds(usage: object) -> Decimal | None:
    if not isinstance(usage, dict) or usage.get("type") != "duration":
        return None
    try:
        seconds = Decimal(str(usage["seconds"]))
    except (KeyError, ArithmeticError):
        return None
    return seconds if seconds.is_finite() and seconds >= 0 else None


def _failed(exc: "openai.APIStatusError", who: str) -> VoiceError:
    if exc.status_code in (401, 403):
        return VoiceError(f"{who} did not accept the key: check it with /check.", 502)
    if exc.status_code == 429:
        return VoiceError(f"{who} says too many requests, or the account is out of credit.", 502)
    if exc.status_code in (400, 413, 415):
        return VoiceError(f"{who} could not read that recording ({exc.status_code}).", 422)
    return VoiceError(f"{who} could not turn it into text ({exc.status_code}).", 502)
