"""``/feed``: what Enzo did on its own, across every chat, newest first (spec §10.1).

Reminders, scheduled task reports, watch reports, and how helpers and workflow runs ended each
arrive in one chat's timeline. The feed gathers them, so the user sees in one place what
happened while they were away, and opens the chat an item arrived in. Items newer than the
"seen" mark are new; the apps move the mark when the user has looked.
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, params
from pydantic import AwareDatetime, BaseModel

from enzo.agent.service import ConversationService
from enzo.config import Settings
from enzo.gateway.conversations import ServiceDep
from enzo.paths import private_dir
from enzo.schedule import Background
from enzo.schedule.recurrence import zone
from enzo.subagents import Subagents
from enzo.workflows import Workflows

#: In Enzo's settings folder, next to setup.json. Holds no secret.
FEED_FILE = "feed.json"

type Kind = Literal["reminder", "task", "brief", "watch", "helper", "workflow"]


class FeedItemOut(BaseModel):
    kind: Kind
    #: A reminder: delivered. A task run: reported, finished, needs_approval or failed. A brief:
    #: reported or failed. A watch: reported, needs_approval, failed or stopped. A helper or a
    #: run: waiting, done, failed, stopped or interrupted.
    outcome: str
    #: A task: what it does. A watch: what it watches.
    task: str | None
    #: A reminder's words or a report; a helper's or a run's line, worded whole.
    text: str
    #: It arrived well after its time: Enzo was not running then.
    late: bool
    #: When a reminder, task or watch was due, in the user's zone: "Fri 09:00".
    due: str | None
    #: When it arrived.
    at: datetime
    #: The chat it arrived in: opening the item opens this chat.
    conversation_id: uuid.UUID
    chat_title: str | None
    #: A task's, watch's or helper's own chat, where the whole run can be read.
    chat_id: uuid.UUID | None
    #: The item asked for the user's approval when it arrived (history: it stays true).
    needs_you: bool
    #: Its card is still open now: the chat it waits in (``chat_id``, else
    #: ``conversation_id``) has an approval waiting, as the conversation endpoint counts them.
    #: Always false when ``needs_you`` is false.
    card_open: bool = False
    #: Newer than the seen mark.
    new: bool


class FeedOut(BaseModel):
    items: list[FeedItemOut]
    #: How many of these items are new.
    unread: int
    seen_at: datetime | None


class SeenIn(BaseModel):
    #: The newest item the user saw: anything that arrived after it stays new.
    until: AwareDatetime


def seen_at(config_dir: Path) -> datetime | None:
    try:
        raw = json.loads((config_dir / FEED_FILE).read_text(encoding="utf-8"))
        return datetime.fromisoformat(raw["seen_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def mark_seen(config_dir: Path, until: datetime) -> datetime:
    """Move the mark forward (never back, never past now)."""
    old = seen_at(config_dir)
    mark = min(until, datetime.now(UTC))
    if old is not None and old >= mark:
        return old
    path = private_dir(config_dir) / FEED_FILE
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"seen_at": mark.isoformat()}) + "\n", encoding="utf-8")
    temp.replace(path)
    return mark


async def gather(request: Request, limit: int) -> list[FeedItemOut]:
    """The latest items from each kind of background work, before titles and the new flag."""
    state = request.app.state
    bg: Background | None = getattr(state, "background", None)
    helpers: Subagents | None = getattr(state, "helpers", None)
    workflows: Workflows | None = getattr(state, "workflows", None)
    found: list[FeedItemOut] = []
    if bg is not None:
        found += [
            _item(
                n.kind,
                n.outcome,
                chat,
                n.delivered_at,
                n.text,
                task=n.task,
                late=n.late,
                own=n.chat_id,
                due=_when(n.due_at, n.timezone),
            )
            for chat, n in await bg.schedule.latest(limit)
        ]
        if bg.watcher is not None:
            found += [
                _item(
                    "watch",
                    r.outcome,
                    chat,
                    r.delivered_at,
                    r.text,
                    task=r.what,
                    late=r.late,
                    own=r.chat_id,
                    due=_when(r.detected_at, r.timezone),
                )
                for chat, r in await bg.watcher.hooks.latest(limit)
            ]
    if helpers is not None:
        found += [
            _item("helper", h.kind, chat, h.created_at, h.text, own=h.chat_id)
            for chat, h in await helpers.store.latest(limit)
        ]
    if workflows is not None:
        asked: set[int] = set()
        for chat, w in await workflows.store.latest(limit):  # newest first
            # A step can wait again after its first card was answered: only its newest line
            # opens the step's chat; an older one is history, never a card waiting again.
            newest = w.step_id is not None and w.step_id not in asked
            if w.step_id is not None:
                asked.add(w.step_id)
            own = await _waiting_step_chat(workflows, helpers, w.step_id) if newest else None
            found.append(_item("workflow", w.kind, chat, w.created_at, w.text, own=own))
    found.sort(key=lambda i: i.at, reverse=True)
    return found[:limit]


async def _waiting_step_chat(
    workflows: Workflows, helpers: Subagents | None, step_id: int | None
) -> uuid.UUID | None:
    """The chat of the step a "waiting" line is about, while that step still waits: its card
    is there, not in the chat the run reports to. None once it was answered or ended, and for
    every other line (no step)."""
    if helpers is None or step_id is None:
        return None
    step = await workflows.store.step(step_id)
    if step is None or step.status != "waiting":
        return None
    helper = await helpers.store.by_step(step.id)
    return helper.chat_id if helper is not None else None


def _when(at: datetime, timezone: str) -> str:
    return f"{at.astimezone(zone(timezone)):%a %H:%M}"


def _item(  # noqa: PLR0913 - one item's fields
    kind: Kind,
    outcome: str,
    chat: uuid.UUID,
    at: datetime,
    text: str,
    *,
    task: str | None = None,
    late: bool = False,
    own: uuid.UUID | None = None,
    due: str | None = None,
) -> FeedItemOut:
    return FeedItemOut(
        kind=kind,
        outcome=outcome,
        task=task,
        text=text,
        late=late,
        due=due,
        at=at,
        conversation_id=chat,
        chat_title=None,
        chat_id=own,
        needs_you=outcome in ("needs_approval", "waiting"),
        new=False,
    )


def _waits_in(item: FeedItemOut) -> uuid.UUID | None:
    """The chat holding an item's card: its own chat (a task's, a watch's or a step's), else
    the chat it arrived in. None for a workflow line with no step chat: an older line, or a
    step no longer waiting, whose card is not in the chat the run reports to."""
    if item.kind == "workflow" and item.chat_id is None:
        return None
    return item.chat_id or item.conversation_id


async def feed_out(
    request: Request, s: ConversationService, config_dir: Path, limit: int
) -> FeedOut:
    """The latest items, each with its chat's title, whether it is new, and whether its card is
    still open (Home reads this too)."""
    found = await gather(request, limit)
    titles = await s.store.titles(i.conversation_id for i in found)
    mark = await asyncio.to_thread(seen_at, config_dir)
    if mark is None:  # the first look: what came before the feed existed is not new
        mark = await asyncio.to_thread(mark_seen, config_dir, datetime.now(UTC))
    items = [
        i.model_copy(update={"chat_title": titles[i.conversation_id], "new": i.at > mark})
        for i in found
        if i.conversation_id in titles  # a chat in the trash takes its items with it
    ]
    asked = {chat for i in items if i.needs_you and (chat := _waits_in(i)) is not None}
    waiting = {chat for chat in asked if await s.pending_approvals(chat)}
    items = [
        i.model_copy(update={"card_open": True}) if i.needs_you and _waits_in(i) in waiting else i
        for i in items
    ]
    return FeedOut(items=items, unread=sum(i.new for i in items), seen_at=mark)


def feed_routes(auth: params.Depends, cfg: Settings) -> APIRouter:
    router = APIRouter(prefix="/feed", dependencies=[auth])

    @router.get("")
    async def get_feed(
        request: Request, s: ServiceDep, limit: Annotated[int, Query(ge=1, le=200)] = 50
    ) -> FeedOut:
        return await feed_out(request, s, cfg.config_dir, limit)

    @router.post("/seen")
    async def seen(
        body: SeenIn,
        request: Request,
        s: ServiceDep,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> FeedOut:
        await asyncio.to_thread(mark_seen, cfg.config_dir, body.until)
        return await feed_out(request, s, cfg.config_dir, limit)

    return router
