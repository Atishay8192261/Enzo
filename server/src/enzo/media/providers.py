"""Making images and videos through the user's own accounts (ADR 0045), on the official OpenAI
SDK (xAI's API is OpenAI-compatible for images; its video calls go through the same client).

Checked 2026-11-30:

- OpenAI images: ``POST /v1/images/generations`` (``gpt-image-2``: size, quality, base64 PNG or
  JPEG, ``usage`` in tokens). A refusal is a 400 with ``code = "moderation_blocked"`` and
  ``moderation_details.moderation_stage`` (input or output).
- OpenAI video: Sora 2 and the Videos API were shut down on 2026-09-24, with no replacement.
- xAI images: ``POST /v1/images/generations`` (``aspect_ratio``, ``response_format=b64_json``;
  ``usage.cost_in_usd_ticks``, 1e10 ticks to the dollar).
- xAI video: ``POST /v1/videos/generations`` returns ``request_id``; ``GET /v1/videos/{id}`` is
  ``pending``, ``done`` (``video.url``, temporary; ``respect_moderation``) or ``failed``.

Every failure is said in plain words, and a provider's safety refusal is reported as exactly that:
Enzo never rewrites a prompt to get around it.
"""

import asyncio
import base64
import binascii
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

import httpx2

from enzo.brain.config import MediaConfig, Quality, Shape
from enzo.later import later

if TYPE_CHECKING:
    import openai
else:
    openai = later("openai")  # loads with the first request, not when Enzo starts

#: OpenAI image sizes for each shape (the three sizes with published per-image prices).
OPENAI_SIZES: dict[Shape, str] = {
    "square": "1024x1024",
    "portrait": "1024x1536",
    "landscape": "1536x1024",
}
XAI_IMAGE_RATIOS: dict[Shape, str] = {"square": "1:1", "portrait": "2:3", "landscape": "3:2"}
XAI_VIDEO_RATIOS: dict[Shape, str] = {"square": "1:1", "portrait": "9:16", "landscape": "16:9"}
TICKS_PER_USD = Decimal(10_000_000_000)
#: The most a video download may be (a 15-second 1080p clip is far smaller).
MAX_VIDEO_BYTES = 200 * 1024 * 1024
POLL_S = 5.0
VIDEO_WAIT_S = 600.0

PROVIDER_WORDS = {"openai": "OpenAI", "xai": "xAI"}


def provider_words(provider: str) -> str:
    return PROVIDER_WORDS.get(provider, provider)


@dataclass(frozen=True, slots=True)
class Made:
    data: bytes
    media_type: str
    model: str
    #: None: unknown (no usage and no price), never 0.
    cost_usd: Decimal | None
    revised_prompt: str | None = None
    seconds: int | None = None


class MediaFailedError(Exception):
    """The provider did not make it, in plain words. ``cost_usd``: what it still cost, if known."""

    def __init__(self, message: str, *, cost_usd: Decimal | None = None) -> None:
        super().__init__(message)
        self.cost_usd = cost_usd


class MediaBlockedError(MediaFailedError):
    """The provider's own safety system refused it."""


type Client = openai.AsyncOpenAI
type Download = Callable[[str], Awaitable[bytes]]


# -- images ---------------------------------------------------------------------------------------


async def openai_image(
    client: Client, cfg: MediaConfig, prompt: str, shape: Shape, quality: Quality, fmt: str
) -> Made:
    try:
        raw = await client.images.with_raw_response.generate(
            model=cfg.model,
            prompt=prompt,
            n=1,
            size=cast("Any", OPENAI_SIZES[shape]),
            quality=quality,
            output_format="jpeg" if fmt == "jpeg" else "png",
            moderation="auto",
        )
    except openai.APIStatusError as exc:
        raise _failed(exc, "OpenAI") from None
    except openai.APIConnectionError as exc:
        raise MediaFailedError(f"Enzo could not reach OpenAI ({type(exc).__name__}).") from None
    body = _json(raw.http_response, "OpenAI")
    data, revised = _first_image(body, "OpenAI")
    return Made(
        data=data,
        media_type="image/jpeg" if fmt == "jpeg" else "image/png",
        model=cfg.model,
        cost_usd=openai_cost(cfg, body.get("usage")),
        revised_prompt=revised,
    )


def openai_cost(cfg: MediaConfig, usage: object) -> Decimal | None:
    """What an OpenAI image cost, from the tokens its reply reports and the published rates."""
    rates = cfg.pricing.token_rates if cfg.pricing else None
    if rates is None or not isinstance(usage, Mapping):
        return None
    try:
        inputs = usage.get("input_tokens_details") or {}
        outputs = usage.get("output_tokens_details")
        text_in = int(inputs.get("text_tokens", 0))
        image_in = int(inputs.get("image_tokens", 0))
        if text_in + image_in != int(usage["input_tokens"]):
            return None
        if outputs is not None and int(outputs.get("text_tokens", 0)):
            return None  # text output has no published rate for image models
        image_out = int(usage["output_tokens"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    per_million = (
        Decimal(str(rates.text_input)) * text_in
        + Decimal(str(rates.image_input)) * image_in
        + Decimal(str(rates.image_output)) * image_out
    )
    return per_million / Decimal(1_000_000)


async def xai_image(client: Client, cfg: MediaConfig, prompt: str, shape: Shape) -> Made:
    try:
        raw = await client.images.with_raw_response.generate(
            model=cfg.model,
            prompt=prompt,
            n=1,
            response_format="b64_json",
            extra_body={"aspect_ratio": XAI_IMAGE_RATIOS[shape]},
        )
    except openai.APIStatusError as exc:
        raise _failed(exc, "xAI") from None
    except openai.APIConnectionError as exc:
        raise MediaFailedError(f"Enzo could not reach xAI ({type(exc).__name__}).") from None
    body = _json(raw.http_response, "xAI")
    data, revised = _first_image(body, "xAI")
    first = (body.get("data") or [{}])[0]
    media_type = str(first.get("mime_type") or _sniff(data))
    cost = _ticks(body.get("usage"))
    if cost is None and cfg.pricing and cfg.pricing.flat_per_image is not None:
        cost = Decimal(str(cfg.pricing.flat_per_image))
    return Made(data, media_type, cfg.model, cost, revised)


# -- video ----------------------------------------------------------------------------------------


async def xai_video(  # noqa: PLR0913 - one call, its own options
    client: Client,
    cfg: MediaConfig,
    prompt: str,
    shape: Shape,
    seconds: int,
    download: Download,
    *,
    poll_s: float = POLL_S,
    wait_s: float = VIDEO_WAIT_S,
) -> Made:
    try:
        started = await client.post(
            "/videos/generations",
            cast_to=object,
            body={
                "model": cfg.model,
                "prompt": prompt,
                "duration": seconds,
                "aspect_ratio": XAI_VIDEO_RATIOS[shape],
                "resolution": "720p",
            },
        )
        request = str(_mapping(started).get("request_id") or "")
        if not request:
            msg = "xAI did not start the video (no request id came back)."
            raise MediaFailedError(msg)
        deadline = time.monotonic() + wait_s
        while True:
            state = _mapping(await client.get(f"/videos/{request}", cast_to=object))
            status = state.get("status")
            if status == "done":
                return await _finished_video(cfg, state, seconds, download)
            if status in {"failed", "expired"}:
                error = _mapping(state.get("error"))
                why = str(error.get("message") or "no reason given")
                msg = f"xAI could not make the video: {why}"
                raise MediaFailedError(msg, cost_usd=_ticks(state.get("usage")))
            if time.monotonic() > deadline:
                msg = (
                    f"xAI had not finished the video after {int(wait_s // 60)} minutes; "
                    "Enzo stopped waiting"
                )
                raise MediaFailedError(msg)
            await asyncio.sleep(poll_s)
    except openai.APIStatusError as exc:
        raise _failed(exc, "xAI") from None
    except openai.APIConnectionError as exc:
        raise MediaFailedError(f"Enzo could not reach xAI ({type(exc).__name__}).") from None


async def _finished_video(
    cfg: MediaConfig, state: Mapping[str, Any], seconds: int, download: Download
) -> Made:
    video = _mapping(state.get("video"))
    cost = _ticks(state.get("usage"))
    length = int(video.get("duration") or seconds)
    if cost is None and cfg.pricing and cfg.pricing.per_second is not None:
        cost = Decimal(str(cfg.pricing.per_second)) * length
    if video.get("respect_moderation") is False:
        msg = "xAI's safety system blocked the finished video, so there is nothing to show."
        raise MediaBlockedError(msg, cost_usd=cost)
    url = str(video.get("url") or "")
    if urlsplit(url).scheme != "https":
        msg = "xAI said the video is done but gave no secure link to it."
        raise MediaFailedError(msg, cost_usd=cost)
    data = await download(url)
    return Made(data, "video/mp4", str(state.get("model") or cfg.model), cost, seconds=length)


def downloader(http: httpx2.AsyncClient) -> Download:
    """Fetches a finished video from the provider's temporary link: no key is sent with it, and
    it stops at ``MAX_VIDEO_BYTES``."""

    async def fetch(url: str) -> bytes:
        try:
            async with http.stream("GET", url) as response:
                if response.status_code != httpx2.codes.OK:
                    msg = f"The video link answered {response.status_code}."
                    raise MediaFailedError(msg)
                chunks: list[bytes] = []
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_VIDEO_BYTES:
                        msg = "The video is too big to save (over 200 MB)."
                        raise MediaFailedError(msg)
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx2.HTTPError as exc:
            msg = f"Enzo could not download the video ({type(exc).__name__})."
            raise MediaFailedError(msg) from None

    return fetch


# -- reading replies ------------------------------------------------------------------------------


def _mapping(value: object) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _json(response: httpx2.Response, who: str) -> Mapping[str, Any]:
    try:
        return _mapping(response.json())
    except ValueError:
        msg = f"{who} sent a reply Enzo could not read."
        raise MediaFailedError(msg) from None


def _first_image(body: Mapping[str, Any], who: str) -> tuple[bytes, str | None]:
    items = body.get("data")
    first = _mapping(items[0]) if isinstance(items, list) and items else {}
    encoded = first.get("b64_json")
    if not isinstance(encoded, str) or not encoded:
        msg = f"{who} sent no image back."
        raise MediaFailedError(msg)
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        msg = f"{who} sent an image Enzo could not read."
        raise MediaFailedError(msg) from None
    revised = first.get("revised_prompt")
    return data, revised if isinstance(revised, str) else None


def _ticks(usage: object) -> Decimal | None:
    ticks = _mapping(usage).get("cost_in_usd_ticks")
    if isinstance(ticks, int) and not isinstance(ticks, bool) and ticks >= 0:
        return Decimal(ticks) / TICKS_PER_USD
    return None


def _sniff(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


def _failed(exc: "openai.APIStatusError", who: str) -> MediaFailedError:
    """A provider's error in plain words; its safety refusals said as exactly that."""
    body = _mapping(exc.body)
    code = str(body.get("code") or "")
    message = str(body.get("message") or "").strip()
    if code == "moderation_blocked":
        stage = _mapping(body.get("moderation_details")).get("moderation_stage")
        where = {
            "input": "the request (the prompt or its images)",
            "output": "the image it made",
        }.get(str(stage), "the request")
        return MediaBlockedError(f"{who}'s safety system blocked {where}.")
    if exc.status_code in (401, 403):
        return MediaFailedError(
            f"{who} refused the account's key ({exc.status_code}): check it with /check."
        )
    if exc.status_code == 429:
        return MediaFailedError(
            f"{who} says the account hit a rate or spending limit (429): {message or 'try later'}"
        )
    detail = f": {message}" if message else ""
    return MediaFailedError(f"{who} could not make it ({exc.status_code}){detail}")
