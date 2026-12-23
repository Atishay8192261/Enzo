"""``/media``: what images and videos cost today, the daily limit, what was made (ADR 0045)."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException, Request, params, status
from pydantic import BaseModel, Field

from enzo.accounts.service import AccountsService
from enzo.brain import transport
from enzo.brain.config import BrainsConfig, MediaConfig
from enzo.images.store import ImageStore
from enzo.later import later
from enzo.media.ledger import MediaLedger
from enzo.media.providers import Download, downloader, provider_words
from enzo.media.tools import MAX_LIMIT_USD, Accounts, Media
from enzo.store.repository import Store

if TYPE_CHECKING:
    import openai
else:
    openai = later("openai")  # loads with the first request, not when Enzo starts


def build_media(
    store: Store, config: BrainsConfig, acct: AccountsService, workspace: Path, images: ImageStore
) -> Media:
    """Images and videos with the user's own keys; a plan sign-in alone does not cover them."""
    section = config.media

    def client_for(cfg: MediaConfig, key: str) -> "openai.AsyncOpenAI":
        return openai.AsyncOpenAI(
            api_key=key,
            base_url=cfg.base_url,
            timeout=transport.TIMEOUT,
            max_retries=0,  # one request, one charge (ADR 0002)
            http_client=transport.brain_http_client(),
        )

    async def download(url: str) -> bytes:
        async with transport.brain_http_client() as http:
            fetch: Download = downloader(http)
            return await fetch(url)

    accounts = Accounts(
        key=acct.api_key,
        plan_only=lambda p: acct.connected(p) and acct.api_key(p) is None,
    )
    return Media(
        section,
        MediaLedger(store.engine, section.daily_usd),
        accounts,
        workspace,
        images,
        client_for,
        download,
    )


class MakerOut(BaseModel):
    name: str
    kind: Literal["image", "video"]
    provider: str
    #: The provider in words: "OpenAI", "xAI".
    account: str
    model: str
    recommended: bool
    #: False: the provider has no such API now (``note`` says why).
    available: bool
    #: The user connected this provider with a key.
    connected: bool
    note: str | None
    #: The price as published, in words ("$0.053 an image (medium, square)"); None: unknown.
    price: str | None


class MadeOut(BaseModel):
    kind: str
    account: str
    model: str
    prompt: str
    started_at: datetime
    outcome: str
    cost_usd: float | None
    estimated_usd: float | None
    path: str | None
    error: str | None


class MediaOut(BaseModel):
    spent_today_usd: float
    #: None: no limit.
    limit_usd: float | None
    #: The user set the limit (else it is Enzo's default).
    limit_chosen: bool
    made_today: int
    unknown_costs_today: int
    makers: list[MakerOut]
    recent: list[MadeOut]


class LimitIn(BaseModel):
    #: USD a day; null turns the limit off.
    daily_usd: float | None = Field(ge=0, le=MAX_LIMIT_USD)


def media_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(prefix="/media", dependencies=[auth])

    @router.get("")
    async def overview(request: Request) -> MediaOut:
        return await _overview(_media(request))

    @router.put("/limit")
    async def set_limit(body: LimitIn, request: Request) -> MediaOut:
        media = _media(request)
        new = None if body.daily_usd is None else Decimal(str(body.daily_usd))
        await media.ledger.set_limit(new)
        return await _overview(media)

    return router


def _media(request: Request) -> Media:
    media = getattr(request.app.state, "media", None)
    if not isinstance(media, Media):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "media is not set up")
    return media


async def _overview(media: Media) -> MediaOut:
    spent = await media.ledger.spent_today()
    limit = await media.ledger.limit()
    rows = await media.ledger.recent(20)
    return MediaOut(
        spent_today_usd=float(spent.usd),
        limit_usd=None if limit.daily_usd is None else float(limit.daily_usd),
        limit_chosen=limit.chosen,
        made_today=spent.count,
        unknown_costs_today=spent.unknown,
        makers=[
            MakerOut(
                name=name,
                kind=cfg.kind,
                provider=cfg.provider,
                account=provider_words(cfg.provider),
                model=cfg.model,
                recommended=cfg.recommended,
                available=cfg.available,
                connected=media.accounts.key(cfg.provider) is not None,
                note=cfg.note,
                price=_price(cfg),
            )
            for name, cfg in media.section.models.items()
        ],
        recent=[
            MadeOut(
                kind=r.kind,
                account=provider_words(r.provider),
                model=r.model,
                prompt=r.prompt,
                started_at=r.started_at,
                outcome=r.outcome,
                cost_usd=None if r.cost_usd is None else float(r.cost_usd),
                estimated_usd=None if r.estimated_usd is None else float(r.estimated_usd),
                path=r.path,
                error=r.error,
            )
            for r in rows
        ],
    )


def _price(cfg: MediaConfig) -> str | None:
    pricing = cfg.pricing
    if pricing is None:
        return None
    if pricing.per_image is not None:
        medium = pricing.per_image.get("medium", {}).get("square")
        if medium is not None:
            return f"${medium} an image (medium quality, square)"
    if pricing.flat_per_image is not None:
        return f"${pricing.flat_per_image} an image"
    if pricing.per_second is not None:
        return f"${pricing.per_second} a second of video"
    return None
