"""``/home``: everything Home shows, in one response (ADR 0101).

Home is a column of bands: what to set up, what needs the user, today's brief, what happened,
Enzo's suggestions and the panels. Each band is composed here from the stores that exist
(feed, approvals, watches, drafts, brief, ideas, goals, library): no business rule lives in
this module. A band with nothing in it is ``[]`` or null, and the apps do not draw it.

The user's choices about Home (items dismissed, built-in panels hidden) are kept in
``home.json`` in Enzo's settings folder, next to ``feed.json``. It holds no secret.
"""

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, params, status
from fastapi import Path as PathParam
from pydantic import BaseModel

from enzo.agent.service import ConversationService
from enzo.brief.drafts import DraftReplies
from enzo.config import Settings
from enzo.gateway.conversations import ServiceDep
from enzo.gateway.feed import FeedItemOut, feed_out
from enzo.gateway.firstrun import finished_at
from enzo.gateway.ideas import IdeaOut, idea_out
from enzo.gateway.scheduled import BriefOut
from enzo.panels.blocks import MAX_BLOCKS, MAX_LIST_ROWS, Block, ListBlock, Progress, Row
from enzo.panels.runner import PanelRunner
from enzo.panels.store import Panel, PanelRefusedError
from enzo.paths import private_dir
from enzo.schedule import Background
from enzo.schedule.recurrence import zone

log = logging.getLogger("enzo.gateway.home")

#: In Enzo's settings folder, next to feed.json. Holds no secret.
HOME_FILE = "home.json"
#: The panels Enzo draws from its own records, in this order.
BUILT_IN = {"goals": "Goals", "ideas": "Ideas", "saved": "Saved"}
#: How many items the happened band reads from the feed, and how many dismissals are kept.
HAPPENED_READ = 50
MAX_DISMISSED = 500
#: The brief reads Google: Home waits this long for it, then goes on without it.
BRIEF_WAIT_S = 8.0
#: Drafts Enzo wrote in the last day are waiting for the user's review.
DRAFTS_FOR = timedelta(days=1)
#: Approvals read across chats.
APPROVALS_READ = 50
SAVED_SHOWN = 5
#: A preview nobody added within this long no longer asks.
PREVIEW_FOR = timedelta(days=3)

Key = Annotated[str, PathParam(min_length=1, max_length=200)]


class SetupOut(BaseModel):
    #: The next thing to connect: a model account first, then Google.
    step: Literal["model", "google"]
    text: str


class OpensOut(BaseModel):
    """What opening a card opens: a chat (at its approval), a watch, or a web address."""

    kind: Literal["chat", "watch", "url"]
    conversation_id: uuid.UUID | None = None
    approval_id: str | None = None
    watch_id: int | None = None
    url: str | None = None


class NeedsOut(BaseModel):
    #: approval: a card waits in a chat. drafts: reply drafts to review. watch: a watch waits
    #: for its yes. panel: a panel preview waits for its yes (its chat shows the preview).
    kind: Literal["approval", "drafts", "watch", "panel"]
    #: One plain line: "Send the email to Sam?".
    text: str
    at: datetime | None
    opens: OpensOut


class HappenedOut(FeedItemOut):
    #: Names the card for ``POST /home/happened/{key}/dismiss``.
    key: str
    #: Work still going (a helper, a workflow run, a task run): it has no end yet.
    running: bool = False


class PanelOut(BaseModel):
    #: goals, ideas or saved; a panel the user asked for has its number.
    key: str
    builtin: bool
    title: str
    #: A short word the apps draw as a 16px icon.
    icon: str
    blocks: list[Block]
    #: When it was last filled (a panel the user asked for).
    refreshed_at: datetime | None = None
    #: preview: shown in a chat, waiting for its yes. on: refreshes on its schedule. failed: the
    #: last refresh did not work (its blocks are the last good ones; ``reason`` says why).
    state: Literal["preview", "on", "failed"] = "on"
    reason: str | None = None
    #: hourly, daily, weekdays or weekly.
    every: str | None = None
    #: A panel the user asked for: its own chat, where its prompt and runs are.
    chat_id: uuid.UUID | None = None
    #: A run is filling it now.
    refreshing: bool = False
    hidden: bool = False


class HomeOut(BaseModel):
    setup: SetupOut | None
    needs_you: list[NeedsOut]
    today: BriefOut | None
    happened: list[HappenedOut]
    suggestions: list[IdeaOut]
    panels: list[PanelOut]


def panel_out(p: Panel, *, refreshing: bool) -> PanelOut:
    """A panel the user asked for, as Home draws it."""
    return PanelOut(
        key=str(p.id),
        builtin=False,
        title=p.title,
        icon=p.icon,
        blocks=[] if p.hidden else p.blocks or [],
        refreshed_at=p.refreshed_at,
        state=p.state,
        reason=p.reason,
        every=p.every,
        chat_id=p.chat_id,
        refreshing=refreshing,
        hidden=p.hidden,
    )


# What the user chose, in home.json.


def read_choices(config_dir: Path) -> tuple[list[str], list[str]]:
    """The happened keys the user dismissed, and the built-in panels they hid."""
    try:
        raw = json.loads((config_dir / HOME_FILE).read_text(encoding="utf-8"))
        dismissed, hidden = raw["dismissed"], raw["hidden"]
    except (OSError, ValueError, KeyError, TypeError):
        return [], []
    if not all(isinstance(x, str) for x in (*dismissed, *hidden)):
        return [], []
    return dismissed, hidden


def _write_choices(config_dir: Path, dismissed: list[str], hidden: list[str]) -> None:
    path = private_dir(config_dir) / HOME_FILE
    temp = path.with_suffix(".tmp")
    record = {"dismissed": dismissed[-MAX_DISMISSED:], "hidden": hidden}
    temp.write_text(json.dumps(record) + "\n", encoding="utf-8")
    temp.replace(path)


def dismiss(config_dir: Path, key: str) -> None:
    dismissed, hidden = read_choices(config_dir)
    if key not in dismissed:
        _write_choices(config_dir, [*dismissed, key], hidden)


def set_hidden(config_dir: Path, key: str, *, hide: bool) -> None:
    dismissed, hidden = read_choices(config_dir)
    wanted = [k for k in hidden if k != key] + ([key] if hide else [])
    _write_choices(config_dir, dismissed, wanted)


# The bands.


async def _setup(request: Request, s: ConversationService, cfg: Settings) -> SetupOut | None:
    if not any(s.router.available(name) for name in s.router.config.brains):
        return SetupOut(step="model", text="Connect a model account so Enzo can answer.")
    accounts = getattr(request.app.state, "accounts", None)
    done = await asyncio.to_thread(finished_at, cfg.config_dir)
    if accounts is not None and not accounts.connected("google") and done is None:
        return SetupOut(
            step="google", text="Connect Google so Enzo can see your mail and calendar."
        )
    return None


async def _needs_you(request: Request, s: ConversationService) -> list[NeedsOut]:
    found: list[NeedsOut] = []
    waiting = await s.store.waiting_approvals(APPROVALS_READ)
    open_cards = {
        c: {r.id for r in await s.pending_approvals(c)}
        for c in {r.conversation_id for r in waiting}
    }
    found += [
        NeedsOut(
            kind="approval",
            text=r.summary or "Enzo is waiting for your approval.",
            at=r.requested_at,
            opens=OpensOut(kind="chat", conversation_id=r.conversation_id, approval_id=r.id),
        )
        for r in waiting
        if r.id in open_cards[r.conversation_id]
    ]
    drafts: DraftReplies | None = getattr(request.app.state, "drafts", None)
    written = drafts.drafted(datetime.now(UTC) - DRAFTS_FOR) if drafts is not None else []
    if written:
        many = "reply drafts" if len(written) != 1 else "reply draft"
        found.append(
            NeedsOut(
                kind="drafts",
                text=f"{len(written)} {many} Enzo wrote",
                at=max(d.at for d in written),
                opens=OpensOut(kind="url", url="https://mail.google.com/mail/#drafts"),
            )
        )
    bg: Background | None = getattr(request.app.state, "background", None)
    if bg is not None and bg.watcher is not None:
        found += [
            NeedsOut(
                kind="watch",
                text=f"Turn on the watch: {h.what}",
                at=None,
                opens=OpensOut(kind="watch", watch_id=h.id),
            )
            for h in await bg.watcher.hooks.listed()
            if h.status == "off"
        ]
    runner: PanelRunner | None = getattr(request.app.state, "panels", None)
    if runner is not None:
        found += [
            NeedsOut(
                kind="panel",
                text=f"Add the panel “{p.title}” to Home",
                at=p.created_at,
                opens=OpensOut(kind="chat", conversation_id=p.chat_id),
            )
            for p in await runner.panels.previews(datetime.now(UTC) - PREVIEW_FOR)
        ]
    return found


async def _today(request: Request, timezone: str | None) -> BriefOut | None:
    """The brief now, as ``/brief`` gives it; None when it is not running, or too slow."""
    bg: Background | None = getattr(request.app.state, "background", None)
    if bg is None or bg.briefs is None:
        return None
    try:
        async with asyncio.timeout(BRIEF_WAIT_S):
            made = await bg.briefs.brief.compose(zone(timezone).key)
    except TimeoutError:
        log.warning("home.brief_slow")
        return None
    except Exception:
        log.exception("home.brief_failed")
        return None
    return BriefOut(headline=made.headline, text=made.text)


def _key(item: FeedItemOut) -> str:
    return f"{item.kind}:{item.conversation_id}:{int(item.at.timestamp() * 1_000_000)}"


async def _running(request: Request) -> list[FeedItemOut]:
    """Work going now: helpers, workflow runs and task runs, oldest first."""
    state = request.app.state
    now = datetime.now(UTC)

    def item(
        kind: Literal["helper", "workflow", "task"],
        text: str,
        chat: uuid.UUID | None,
        own: uuid.UUID | None,
        at: datetime,
    ) -> FeedItemOut | None:
        if chat is None:
            return None
        return FeedItemOut(
            kind=kind,
            outcome="running",
            task=text if kind == "task" else None,
            text=text,
            late=False,
            due=None,
            at=at,
            conversation_id=chat,
            chat_title=None,
            chat_id=own,
            needs_you=False,
            new=True,
        )

    found: list[FeedItemOut | None] = []
    if (helpers := getattr(state, "helpers", None)) is not None:
        found += [
            item("helper", h.title, h.parent_id, h.chat_id, h.created_at)
            for h in await helpers.store.open()
            if h.status == "working" and h.step_id is None  # a step shows with its run
        ]
    if (workflows := getattr(state, "workflows", None)) is not None:
        found += [
            item("workflow", r.title, r.conversation_id, None, r.created_at)
            for r in await workflows.store.open()
            if r.status == "running"
        ]
    if (bg := getattr(state, "background", None)) is not None:
        found += [
            item("task", j.text, j.conversation_id, j.chat_id, now)
            for j in await bg.schedule.running()
        ]
    return [i for i in found if i is not None]


async def _happened(request: Request, s: ConversationService, cfg: Settings) -> list[HappenedOut]:
    """Running work first, then what arrived since the user last looked and was not dismissed.
    An item whose card is still open is in Needs you instead."""
    feed = await feed_out(request, s, cfg.config_dir, HAPPENED_READ)
    gone = set(read_choices(cfg.config_dir)[0])
    running = await _running(request)
    titles = await s.store.titles(i.conversation_id for i in running)
    shown = [
        HappenedOut(
            **{**i.model_dump(), "chat_title": titles[i.conversation_id]},
            key=f"running:{i.kind}:{i.conversation_id}",
            running=True,
        )
        for i in running
        if i.conversation_id in titles
    ]
    return shown + [
        HappenedOut(**i.model_dump(), key=_key(i))
        for i in feed.items
        if i.new and not i.card_open and _key(i) not in gone
    ]


async def _built_in(s: ConversationService, key: str) -> list[Block]:
    """What a built-in panel shows, from Enzo's records (no model call)."""
    blocks: list[Block] = []
    if key == "goals" and s.goals is not None:
        for goal in (await s.goals.open())[:MAX_BLOCKS]:
            done = sum(step.done for step in goal.steps)
            blocks.append(
                Progress(type="progress", label=goal.title, value=done, max=max(len(goal.steps), 1))
            )
    elif key == "ideas" and s.ideas is not None:
        own = [Row(title=i.text) for i in await s.ideas.open() if i.source == "user"]
        blocks += [ListBlock(type="list", rows=own[:MAX_LIST_ROWS])] if own else []
    elif key == "saved" and s.library is not None:
        items = await s.library.items(limit=SAVED_SHOWN)
        rows = [Row(title=i.title, detail=i.kind, value=f"{i.updated_at:%-d %b}") for i in items]
        blocks += [ListBlock(type="list", rows=rows)] if rows else []
    return blocks


async def _panels(request: Request, s: ConversationService, cfg: Settings) -> list[PanelOut]:
    hidden = set(read_choices(cfg.config_dir)[1])
    runner: PanelRunner | None = getattr(request.app.state, "panels", None)
    built_in = [
        PanelOut(
            key=key,
            builtin=True,
            title=title,
            icon=key,
            blocks=[] if key in hidden else await _built_in(s, key),
            hidden=key in hidden,
        )
        for key, title in BUILT_IN.items()
    ]
    if runner is None:
        return built_in
    own = [panel_out(p, refreshing=runner.running(p.id)) for p in await runner.panels.listed()]
    return built_in + own


def home_routes(auth: params.Depends, cfg: Settings) -> APIRouter:
    router = APIRouter(prefix="/home", dependencies=[auth])

    @router.get("")
    async def home(request: Request, s: ServiceDep, timezone: str | None = None) -> HomeOut:
        today = asyncio.create_task(_today(request, timezone))
        try:
            ideas = await s.ideas.open() if s.ideas is not None else []
            return HomeOut(
                setup=await _setup(request, s, cfg),
                needs_you=await _needs_you(request, s),
                today=await today,
                happened=await _happened(request, s, cfg),
                suggestions=[idea_out(i) for i in ideas if i.source == "enzo"],
                panels=await _panels(request, s, cfg),
            )
        finally:
            today.cancel()

    @router.post("/happened/{key}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
    async def dismiss_happened(key: Key) -> None:
        await asyncio.to_thread(dismiss, cfg.config_dir, key)

    @router.post("/panels/{key}/hide", status_code=status.HTTP_204_NO_CONTENT)
    async def hide(request: Request, key: Key) -> None:
        await _hiding(request, key, hide=True)

    @router.post("/panels/{key}/show", status_code=status.HTTP_204_NO_CONTENT)
    async def show(request: Request, key: Key) -> None:
        await _hiding(request, key, hide=False)

    async def _hiding(request: Request, key: str, *, hide: bool) -> None:
        if key in BUILT_IN:
            await asyncio.to_thread(set_hidden, cfg.config_dir, key, hide=hide)
            return
        runner: PanelRunner | None = getattr(request.app.state, "panels", None)
        try:
            if runner is None or not key.isdecimal() or not (await runner.panels.get(int(key))):
                raise PanelRefusedError(f"no panel {key}")
            await runner.panels.set_hidden(int(key), hidden=hide)
        except PanelRefusedError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None

    return router
