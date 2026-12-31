"""Images and videos made with the user's own accounts, with limits and provenance (spec §7.2.2
Media, §11.2; ADR 0045).

- **Bring your own account:** each maker in brains.toml (``[media.models.*]``) belongs to a
  provider the user connects with an API key. Enzo ships no models and no keys.
- **The cost first:** every generation asks with a card that says which account pays, the cost
  (from the provider's published price) and what today has cost so far. Nothing is made without
  that yes. Over the daily limit, it is refused before anyone is asked.
- **Recorded:** each request is a row in the media ledger (prompt, account, model, time, chat,
  cost the card showed, real cost, outcome), failures and safety refusals included.
- **Provenance:** an image is saved in the user's Enzo folder as the provider sent it, and kept in
  the image store with its prompt, model, time and chat (so it can go in a document or be looked
  at again). A video is saved in the folder; the ledger holds its provenance. Both go with the
  reply (``Tool.delivers``, ADR 0038).
- **Limits on what:** a realistic picture of a real, identifiable person is refused (it can be
  used to deceive); the provider's own safety refusals are said as they are, never worked around.
"""

import asyncio
import contextlib
import io
import logging
import os
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import openai
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from enzo.brain.config import MediaConfig, MediaKind, MediaSection, Quality, Shape
from enzo.context import brain_var, conversation_var
from enzo.images.store import ImageError, ImageStore
from enzo.media.ledger import Generation, Limit, MediaLedger, Spent
from enzo.media.providers import (
    Download,
    Made,
    MediaBlockedError,
    MediaFailedError,
    openai_image,
    provider_words,
    xai_image,
    xai_video,
)
from enzo.paths import shown
from enzo.tools.files import FileToolError, Workspace
from enzo.tools.registry import Outgoing, Prepared, Tool, tool

log = logging.getLogger("enzo.media")

IMAGE_TYPES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg"}
IMAGE_TIMEOUT_S = 240.0
VIDEO_TIMEOUT_S = 720.0
MAX_LIMIT_USD = 1000.0

#: Builds the SDK client for a maker with the account's key (tests pass a fake transport).
type ClientFor = Callable[[MediaConfig, str], openai.AsyncOpenAI]


@dataclass(frozen=True, slots=True)
class Accounts:
    """What Enzo knows about the user's accounts, without ever showing a key."""

    #: The account's API key, or None when it is not connected with a key.
    key: Callable[[str], str | None]
    #: The provider is connected only by a plan sign-in (Sign in with ChatGPT).
    plan_only: Callable[[str], bool] = lambda _p: False


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


_PEOPLE: Any = Field(
    default_factory=list,
    max_length=10,
    description=(
        "Real, identifiable people it shows (by name or likeness), e.g. a celebrity, a "
        "politician, the user's friend. Empty when it shows nobody real."
    ),
)
_REALISTIC = Field(
    description="True for a photo-like or lifelike picture; False for a drawing, cartoon, "
    "painting, diagram or icon."
)
_ACCOUNT = Field(
    default=None,
    description="Which of the user's accounts to use (openai or xai); leave empty for Enzo's pick.",
)
_MAKER = Field(default=None, description="Leave empty: Enzo fills it in.")


class ImageParams(_Params):
    prompt: str = Field(min_length=1, max_length=4000, description="What the image shows.")
    save_as: str = Field(
        min_length=5,
        max_length=300,
        description="Where to save it in the Enzo folder, ending .png or .jpg, like "
        "Images/fox-in-snow.png.",
    )
    shape: Shape = "square"
    quality: Quality = Field(
        default="medium", description="low for drafts, medium for most, high costs more."
    )
    real_people: list[str] = _PEOPLE
    realistic: bool = _REALISTIC
    account: Literal["openai", "xai"] | None = _ACCOUNT
    maker: str | None = _MAKER


class VideoParams(_Params):
    prompt: str = Field(min_length=1, max_length=4000, description="What happens in the video.")
    save_as: str = Field(
        min_length=5,
        max_length=300,
        description="Where to save it in the Enzo folder, ending .mp4, like Videos/waves.mp4.",
    )
    seconds: int = Field(default=6, ge=1, le=15)
    shape: Shape = "landscape"
    real_people: list[str] = _PEOPLE
    realistic: bool = _REALISTIC
    account: Literal["openai", "xai"] | None = _ACCOUNT
    maker: str | None = _MAKER


class SpendingParams(_Params):
    pass


class LimitParams(_Params):
    daily_usd: float | None = Field(
        ge=0,
        le=MAX_LIMIT_USD,
        description="The new daily limit in US dollars; null turns the limit off.",
    )


class Generated(BaseModel):
    path: str
    location: str
    kind: MediaKind
    account: str
    model: str
    #: "$0.053", or "unknown" when the provider reported nothing and no price is published.
    cost: str
    #: The image's id in Enzo's image store: put it in a document, or look at it again.
    image_id: str | None = None
    revised_prompt: str | None = None
    seconds: int | None = None
    spent_today: str
    daily_limit: str


class Spending(BaseModel):
    spent_today: str
    daily_limit: str
    made_today: int
    unknown_costs_today: int
    makers: list[str]


class LimitSet(BaseModel):
    daily_limit: str


@dataclass(frozen=True, slots=True)
class Plan:
    name: str
    cfg: MediaConfig
    estimate: Decimal | None
    spent: Spent
    limit: Limit


class MediaRefusedError(Exception):
    """Not made, and nothing paid: the reason in plain words."""


def money(value: Decimal | float | None) -> str:
    """Dollars as people read them: "$2.00", "$0.053" (a tenth of a cent shows under $1)."""
    if value is None:
        return "unknown"
    amount = Decimal(str(value))
    if amount >= 1 or amount == 0:
        return f"${amount:.2f}"
    words = f"{amount.quantize(Decimal('0.001')):.3f}"
    return "$" + (words[:-1] if words.endswith("0") else words)


def limit_words(limit: Limit) -> str:
    return "none" if limit.daily_usd is None else f"{money(limit.daily_usd)} a day"


class Media:
    """Plans, runs and records generations; the tools and the gateway use it."""

    def __init__(
        self,
        section: MediaSection,
        ledger: MediaLedger,
        accounts: Accounts,
        workspace: Path,
        images: ImageStore,
        client_for: ClientFor,
        download: Download,
    ) -> None:
        self.section = section
        self.ledger = ledger
        self.accounts = accounts
        self.workspace = Workspace(workspace)
        self.images = images
        self.client_for = client_for
        self.download = download
        self._lock = asyncio.Lock()
        self._pending = Decimal(0)

    # -- choosing a maker ---------------------------------------------------------------------

    def makers(self, kind: MediaKind) -> list[tuple[str, MediaConfig]]:
        """This kind's makers, recommended first, in the file's order."""
        found = [(n, c) for n, c in self.section.models.items() if c.kind == kind]
        return sorted(found, key=lambda m: not m[1].recommended)

    def choose(
        self, kind: MediaKind, account: str | None, maker: str | None
    ) -> tuple[str, MediaConfig]:
        if maker is not None:  # pinned when the user was asked: that one, or none
            cfg = self.section.models.get(maker)
            if (
                cfg is not None
                and cfg.kind == kind
                and cfg.available
                and self.accounts.key(cfg.provider)
            ):
                return maker, cfg
            msg = f"the account approved for this ({maker}) cannot make it now"
            raise MediaRefusedError(msg)
        options = [(n, c) for n, c in self.makers(kind) if account is None or c.provider == account]
        for name, cfg in options:
            if cfg.available and self.accounts.key(cfg.provider):
                return name, cfg
        raise MediaRefusedError(self._none_ready(kind, account, options))

    def _none_ready(
        self, kind: MediaKind, account: str | None, options: Sequence[tuple[str, MediaConfig]]
    ) -> str:
        noun = "images" if kind == "image" else "videos"
        if not options:
            who = provider_words(account) if account else "any account Enzo knows"
            return f"Enzo has no way to make {noun} with {who}."
        reasons = []
        for _name, cfg in options:
            who = provider_words(cfg.provider)
            if not cfg.available:
                reasons.append(f"{who} has no {kind} API now: {cfg.note or 'not available yet'}.")
            elif self.accounts.plan_only(cfg.provider):
                reasons.append(
                    f"Signing in with ChatGPT does not cover making {noun} yet: connect an "
                    f"{who} API key with /login {cfg.provider}."
                )
            else:
                reasons.append(f"Connect a {who} account with /login {cfg.provider}.")
        return f"Making {noun} needs one of the user's own accounts. " + " ".join(
            dict.fromkeys(reasons)
        )

    # -- the plan (and the card) --------------------------------------------------------------

    async def plan(self, p: ImageParams | VideoParams) -> Plan:
        kind: MediaKind = "image" if isinstance(p, ImageParams) else "video"
        _likeness(p)
        self._target(p.save_as, kind)
        name, cfg = self.choose(kind, p.account, p.maker)
        estimate = _estimate(cfg, p)
        spent = await self.ledger.spent_today()
        limit = await self.ledger.limit()
        if limit.daily_usd is not None:
            so_far = spent.usd + self._pending
            if so_far + (estimate or 0) > limit.daily_usd:
                raise MediaRefusedError(
                    f"That would go over the daily limit for images and videos "
                    f"({money(limit.daily_usd)}): today has cost {money(so_far)} and this would "
                    f"cost about {money(estimate)}. The user can raise the limit (Settings, Images "
                    "and videos; /media limit in the terminal), or it can wait until tomorrow."
                )
        return Plan(name, cfg, estimate, spent, limit)

    def card(self, plan: Plan, p: ImageParams | VideoParams) -> str:
        who = provider_words(plan.cfg.provider)
        what = (
            f"a {p.quality}-quality {p.shape} image"
            if isinstance(p, ImageParams)
            else f"a {p.seconds}-second {p.shape} video"
        )
        cost = (
            f"about {money(plan.estimate)}"
            if plan.estimate is not None
            else "cost unknown (no published price)"
        )
        limit = plan.limit.daily_usd
        today = f"Today so far: {money(plan.spent.usd)}" + (
            f" of the {money(limit)} daily limit" if limit is not None else ""
        )
        people = (
            f" It shows {', '.join(p.real_people)}, not as a real photo." if p.real_people else ""
        )
        return (
            f"Make {what} with your {who} account ({plan.cfg.model}), saved as {p.save_as}: "
            f"“{_short(p.prompt)}”. {cost.capitalize()}, charged to your {who} account. "
            f"{today}.{people}"
        )

    # -- making it ------------------------------------------------------------------------------

    async def make(self, p: ImageParams | VideoParams) -> Generated:
        """Make it, if the user approved this exact request (its maker is pinned only then)."""
        if p.maker is None:
            await self.plan(p)  # the reason it was refused, when there is one
            msg = "it was not approved; ask again so the user sees the cost first"
            raise MediaRefusedError(msg)
        async with self._lock:
            plan = await self.plan(p)
            reserved = plan.estimate or Decimal(0)
            self._pending += reserved
        try:
            return await self._make(plan, p)
        finally:
            async with self._lock:
                self._pending -= reserved

    async def _make(self, plan: Plan, p: ImageParams | VideoParams) -> Generated:
        target = self._target(p.save_as, plan.cfg.kind)
        key = self.accounts.key(plan.cfg.provider)
        if key is None:  # disconnected since the card
            raise MediaRefusedError(self._none_ready(plan.cfg.kind, p.account, []))
        began = datetime.now(UTC)
        clock = time.perf_counter()
        try:
            async with self.client_for(plan.cfg, key) as client:
                made = await self._call(client, plan.cfg, p)
        except MediaFailedError as exc:
            await self._record(plan, p, began, clock, exc)
            raise
        saved, image_id = await self._save(made, target, p, plan)
        cost = made.cost_usd
        await self.ledger.record(
            Generation(
                kind=plan.cfg.kind,
                maker=plan.name,
                provider=plan.cfg.provider,
                model=made.model,
                prompt=p.prompt,
                started_at=began,
                latency_ms=(time.perf_counter() - clock) * 1000,
                outcome="made",
                estimated_usd=plan.estimate,
                cost_usd=cost,
                revised_prompt=made.revised_prompt,
                path=saved,
                image_id=image_id,
                seconds=made.seconds,
            )
        )
        log.info(
            "media.made",
            extra={"kind": plan.cfg.kind, "maker": plan.name, "known_cost": cost is not None},
        )
        spent = await self.ledger.spent_today()
        return Generated(
            path=saved,
            location=shown(target),
            kind=plan.cfg.kind,
            account=provider_words(plan.cfg.provider),
            model=made.model,
            cost=money(cost if cost is not None else None),
            image_id=image_id,
            revised_prompt=made.revised_prompt,
            seconds=made.seconds,
            spent_today=money(spent.usd),
            daily_limit=limit_words(plan.limit),
        )

    async def _call(
        self, client: openai.AsyncOpenAI, cfg: MediaConfig, p: ImageParams | VideoParams
    ) -> Made:
        if isinstance(p, ImageParams):
            fmt = IMAGE_TYPES[PurePosixPath(p.save_as).suffix.lower()]
            if cfg.api == "openai-images":
                return await openai_image(client, cfg, p.prompt, p.shape, p.quality, fmt)
            if cfg.api == "xai-images":
                return await xai_image(client, cfg, p.prompt, p.shape)
        elif cfg.api == "xai-videos":
            return await xai_video(client, cfg, p.prompt, p.shape, p.seconds, self.download)
        msg = f"{provider_words(cfg.provider)} has no such API in Enzo yet."
        raise MediaRefusedError(msg)

    async def _record(
        self,
        plan: Plan,
        p: ImageParams | VideoParams,
        began: datetime,
        clock: float,
        exc: MediaFailedError,
    ) -> None:
        await self.ledger.record(
            Generation(
                kind=plan.cfg.kind,
                maker=plan.name,
                provider=plan.cfg.provider,
                model=plan.cfg.model,
                prompt=p.prompt,
                started_at=began,
                latency_ms=(time.perf_counter() - clock) * 1000,
                outcome="blocked" if isinstance(exc, MediaBlockedError) else "failed",
                estimated_usd=None,
                cost_usd=exc.cost_usd,
                error=str(exc),
            )
        )
        log.info("media.failed", extra={"kind": plan.cfg.kind, "maker": plan.name})

    async def _save(
        self, made: Made, target: Path, p: ImageParams | VideoParams, plan: Plan
    ) -> tuple[str, str | None]:
        if await asyncio.to_thread(target.exists):
            msg = f"{p.save_as} was created meanwhile; the result was not saved over it"
            raise MediaRefusedError(msg)
        data = made.data
        image_id: str | None = None
        if plan.cfg.kind == "image":
            data = _as_type(data, IMAGE_TYPES[target.suffix.lower()])
            try:
                kept = await asyncio.to_thread(
                    self.images.keep,
                    made.data,
                    source="generated",
                    name=target.name,
                    brain=brain_var.get(),
                    chat=conversation_var.get(),
                    prompt=p.prompt,
                    model=f"{provider_words(plan.cfg.provider)} {made.model}",
                )
                image_id = kept.id
            except ImageError as exc:
                log.warning("media.not_kept", extra={"why": str(exc)})
        target.parent.mkdir(parents=True, exist_ok=True)
        _write(target, data)
        root = self.workspace.resolve(".", folder_ok=True)
        return target.relative_to(root).as_posix(), image_id

    def _target(self, relative: str, kind: MediaKind) -> Path:
        try:
            path = self.workspace._writable(relative)
        except FileToolError as exc:
            raise MediaRefusedError(str(exc)) from None
        suffix = path.suffix.lower()
        if kind == "image" and suffix not in IMAGE_TYPES:
            msg = f"{relative} must end in .png or .jpg"
            raise MediaRefusedError(msg)
        if kind == "video" and suffix != ".mp4":
            msg = f"{relative} must end in .mp4"
            raise MediaRefusedError(msg)
        if path.exists():
            msg = f"{relative} already exists; pick another name"
            raise MediaRefusedError(msg)
        return path

    # -- spending -------------------------------------------------------------------------------

    async def spending(self) -> Spending:
        spent = await self.ledger.spent_today()
        limit = await self.ledger.limit()
        makers = [
            f"{n}: {c.kind}, {provider_words(c.provider)} {c.model}"
            + ("" if c.available else " (not available)")
            + ("" if not c.available or self.accounts.key(c.provider) else " (not connected)")
            for n, c in self.section.models.items()
        ]
        return Spending(
            spent_today=money(spent.usd),
            daily_limit=limit_words(limit),
            made_today=spent.count,
            unknown_costs_today=spent.unknown,
            makers=makers,
        )


def _likeness(p: ImageParams | VideoParams) -> None:
    """A lifelike picture of a real person can pass for real: never made (spec §12)."""
    if p.real_people and p.realistic:
        names = ", ".join(p.real_people)
        msg = (
            f"Enzo does not make realistic pictures or videos of real people ({names}): they "
            "can be passed off as real. A clearly drawn style (cartoon, illustration) is fine "
            "when it is not meant to deceive."
        )
        raise MediaRefusedError(msg)


def _estimate(cfg: MediaConfig, p: ImageParams | VideoParams) -> Decimal | None:
    pricing = cfg.pricing
    if pricing is None:
        return None
    if isinstance(p, ImageParams):
        if pricing.per_image is not None:
            price = pricing.per_image.get(p.quality, {}).get(p.shape)
            return None if price is None else Decimal(str(price))
        if pricing.flat_per_image is not None:
            return Decimal(str(pricing.flat_per_image))
        return None
    if pricing.per_second is not None:
        return Decimal(str(pricing.per_second)) * p.seconds
    return None


def _short(text: str, limit: int = 300) -> str:
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return line if len(line) <= limit else f"{line[: limit - 1]}…"


def _as_type(data: bytes, fmt: str) -> bytes:
    """The image as the file's type: kept as sent when it already is (its credentials too)."""
    is_png = data.startswith(b"\x89PNG")
    is_jpeg = data.startswith(b"\xff\xd8")
    if (fmt == "png" and is_png) or (fmt == "jpeg" and is_jpeg):
        return data
    try:
        with Image.open(io.BytesIO(data)) as im:
            out = io.BytesIO()
            if fmt == "jpeg":
                im.convert("RGB").save(out, "JPEG", quality=92)
            else:
                im.save(out, "PNG")
            return out.getvalue()
    except (OSError, ValueError) as exc:
        msg = f"the image that came back could not be read ({type(exc).__name__})"
        raise MediaFailedError(msg) from None


def _write(path: Path, data: bytes) -> None:
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
        raise


# -- the tools ----------------------------------------------------------------------------------


def media_tools(media: Media) -> list[Tool[Any, Any]]:
    async def prepare_image(p: ImageParams) -> Prepared[ImageParams]:
        return await _prepared(media, p)

    async def prepare_video(p: VideoParams) -> Prepared[VideoParams]:
        return await _prepared(media, p)

    @tool(
        name="generate_image",
        description=(
            "Make an image with one of the user's own accounts (OpenAI or xAI) and save it in "
            "their Enzo folder; it is attached to your reply, and its image id can go in a "
            "document. Each image costs money: the user sees the cost and approves first. Say "
            "honestly who it shows: a realistic picture of a real person is never made."
        ),
        activity=lambda p: "Making an image",
        prepare=prepare_image,
        always_asks="it spends money",
        outbound=_sends,
        delivers=_saved,
        timeout_s=IMAGE_TIMEOUT_S,
    )
    async def generate_image(p: ImageParams) -> Generated:
        return await _run(media, p)

    @tool(
        name="generate_video",
        description=(
            "Make a short video (1-15 seconds) with one of the user's own accounts where its "
            "provider offers video (xAI), and save it in their Enzo folder; it is attached to "
            "your reply. It costs money: the user sees the cost and approves first. It can take "
            "a few minutes."
        ),
        activity=lambda p: "Making a video (this can take a few minutes)",
        prepare=prepare_video,
        always_asks="it spends money",
        outbound=_sends,
        delivers=_saved,
        timeout_s=VIDEO_TIMEOUT_S,
    )
    async def generate_video(p: VideoParams) -> Generated:
        return await _run(media, p)

    @tool(
        name="media_spending",
        description="What images and videos cost today, the daily limit, and which accounts can "
        "make them.",
        activity=lambda p: "Checking what images and videos cost today",
        reads=True,
    )
    async def media_spending(p: SpendingParams) -> Spending:
        return await media.spending()

    async def prepare_limit(p: LimitParams) -> Prepared[LimitParams]:
        now = (await media.ledger.limit()).daily_usd
        new = None if p.daily_usd is None else Decimal(str(p.daily_usd))
        # Lowering it, or setting one where there was none, is always safe; anything else asks.
        raising = now is not None and (new is None or new > now)
        before = "no limit" if now is None else money(now)
        after = "no limit" if new is None else f"{money(new)} a day"
        summary = f"Change the daily limit for images and videos from {before} to {after}"
        return Prepared(p, summary=summary, ask=raising)

    @tool(
        name="set_media_limit",
        description=(
            "Set the user's daily spending limit for images and videos, when they ask. Lowering "
            "it happens at once; raising or removing it needs their approval."
        ),
        activity=lambda p: "Changing the daily limit for images and videos",
        prepare=prepare_limit,
        always_asks="it lets Enzo spend more",
    )
    async def set_media_limit(p: LimitParams) -> LimitSet:
        new = None if p.daily_usd is None else Decimal(str(p.daily_usd))
        return LimitSet(daily_limit=limit_words(await media.ledger.set_limit(new)))

    return [generate_image, generate_video, media_spending, set_media_limit]


async def _prepared[P: (ImageParams, VideoParams)](media: Media, p: P) -> Prepared[P]:
    """Pin the account's maker and ask with the cost. A refused one is not asked about: it
    runs only to say why (nothing is sent or paid)."""
    try:
        plan = await media.plan(p)
    except MediaRefusedError:
        # Not asked about, and unpinned: it runs only to say why, and can never be made.
        return Prepared(p.model_copy(update={"maker": None}), ask=False)
    pinned = p.model_copy(update={"maker": plan.name})
    return Prepared(pinned, summary=media.card(plan, pinned), ask=True)


async def _run(media: Media, p: ImageParams | VideoParams) -> Generated:
    try:
        return await media.make(p)
    except MediaRefusedError as exc:
        raise MediaRefusedError(f"Not made, and nothing was paid: {exc}") from None
    except MediaBlockedError as exc:
        raise MediaBlockedError(
            f"{exc} Enzo did not change the request to get around it; tell the user plainly."
        ) from None


def _sends(p: ImageParams | VideoParams) -> list[Outgoing]:
    return [Outgoing(text=p.prompt, channel="message")]


def _saved(p: ImageParams | VideoParams) -> str:
    return p.save_as
