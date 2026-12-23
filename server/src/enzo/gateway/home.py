"""``/home``: everything Home shows, in one response (ADR 0101).

Home is a column of bands: what to set up, what needs the user, today's brief, what happened,
Enzo's suggestions and the panels. Each band is composed here from the stores that exist
(feed, approvals, watches, drafts, brief, ideas, goals, library): no business rule lives in
this module. A band with nothing in it is ``[]`` or null, and the apps do not draw it.

The user's choices about Home (items dismissed, built-in panels hidden) are kept in
``home.json`` in Enzo's settings folder, next to ``feed.json``. It holds no secret.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request, params, status
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from enzo.agent.service import ConversationService
from enzo.brief.drafts import DraftReplies
from enzo.config import Settings
from enzo.gateway.conversations import ServiceDep
from enzo.gateway.feed import FeedItemOut, feed_out
from enzo.gateway.firstrun import finished_at
from enzo.gateway.ideas import IdeaOut, idea_out
from enzo.gateway.scheduled import BriefOut
from enzo.home import connect, patterns
from enzo.home.deadlines import Deadlines
from enzo.home.kept import KeptAnswers
from enzo.home.state import (
    MAX_LAYOUT,
    arranged,
    dismiss,
    read_choices,
    read_layout,
    save_layout,
    set_hidden,
)
from enzo.home.weather import Weather, WeatherError, forget_place, keep_place, read_place
from enzo.hooks.sources import PollError
from enzo.ideas import Idea
from enzo.panels.blocks import MAX_BLOCKS, MAX_LIST_ROWS, Block, ListBlock, Progress, Row
from enzo.panels.runner import PanelRunner
from enzo.panels.store import Panel, PanelRefusedError
from enzo.schedule import Background, Job
from enzo.schedule.recurrence import zone
from enzo.skills import learn
from enzo.tools.registry import plain_words

log = logging.getLogger("enzo.gateway.home")

#: The panels Enzo draws from its own records, in this order.
BUILT_IN = {
    "weather": "Weather",
    "calendar": "Calendar",
    "inbox": "Inbox",
    "goals": "Goals",
    "ideas": "Ideas",
    "saved": "Saved",
    "automations": "Automations",
}
#: How many items the happened band reads from the feed.
HAPPENED_READ = 50
#: The brief reads Google: Home waits this long for it, then goes on without it.
BRIEF_WAIT_S = 8.0
#: Drafts Enzo wrote in the last day are waiting for the user's review.
DRAFTS_FOR = timedelta(days=1)
#: Approvals read across chats.
APPROVALS_READ = 50
SAVED_SHOWN = 5
#: The calendar and inbox widgets read Google: Home waits this long, then says so.
GOOGLE_WAIT_S = 6.0
#: The built-in widgets that read the user's Google account (read-only, as the brief does).
GOOGLE_PANELS = ("calendar", "inbox")
#: A preview nobody added within this long no longer asks.
PREVIEW_FOR = timedelta(days=3)
#: Automations listed, and the longest line of each.
MAX_AUTOMATIONS = 30
LINE = 80

Key = Annotated[str, PathParam(min_length=1, max_length=200)]


class ConnectOut(BaseModel):
    """A service Enzo could not use because it is not connected (ADR 0102 #2)."""

    service: Literal["google", "github", "model"]
    #: "Google": the part the app draws in bold.
    label: str
    #: What Enzo would have done, in the user's words: "read your email".
    reason: str
    #: The whole sentence, plain: "Connect Google so Enzo can read your email."
    text: str
    #: Where the Connect keycap goes in Settings: "connections" or "accounts".
    settings_section: str


class SetupOut(BaseModel):
    #: The next thing to connect: a model account first, then Google. None when only
    #: ``connect`` has cards.
    step: Literal["model", "google"] | None = None
    text: str | None = None
    #: One per service that was needed and is not connected, and not dismissed for 30 days.
    connect: list[ConnectOut] = Field(default_factory=list)


class OpensOut(BaseModel):
    """What opening a card opens: a chat (at its approval), a watch, or a web address."""

    kind: Literal["chat", "watch", "url"]
    conversation_id: uuid.UUID | None = None
    approval_id: str | None = None
    watch_id: int | None = None
    url: str | None = None


class DeadlineOut(BaseModel):
    """An email from the last week that usually carries a date to act on (ADR 0102 #3)."""

    #: Names the card for ``POST /home/happened/{key}/dismiss``.
    key: str
    #: bill, renewal, travel, invite or delivery.
    kind: str
    #: Outside words, cleaned: show as text.
    sender: str
    subject: str
    at: datetime | None
    gmail_url: str


class NeedsOut(BaseModel):
    #: approval: a card waits in a chat. drafts: reply drafts to review. watch: a watch waits
    #: for its yes. panel: a panel preview waits for its yes (its chat shows the preview).
    #: deadline: an email with a date to act on (``deadline`` has it; it opens in Gmail).
    kind: Literal["approval", "drafts", "watch", "panel", "deadline"]
    deadline: DeadlineOut | None = None
    #: One plain line: "Send the email to Sam?".
    text: str
    at: datetime | None
    opens: OpensOut


class HappenedOut(FeedItemOut):
    #: Names the card for ``POST /home/happened/{key}/dismiss``.
    key: str
    #: Work still going (a helper, a workflow run, a task run): it has no end yet.
    running: bool = False


class PartOut(BaseModel):
    text: str
    #: The part the app draws in the strong tone.
    strong: bool


class RoutineOut(BaseModel):
    weekday: str | None = None
    time: str | None = None


class SuggestionOut(IdeaOut):
    """An open Enzo idea. A repeated ask the coach noticed is kind ``pattern`` (ADR 0102 #1)."""

    kind: Literal["idea", "pattern"] = "idea"
    #: pattern: what the user keeps asking, in their words.
    ask: str | None = None
    #: pattern: the rhythm of those asks; None when they have none.
    routine: RoutineOut | None = None
    #: pattern: "You ask for **the sales numbers** on **Mondays**", as parts.
    parts: list[PartOut] = Field(default_factory=list)
    #: pattern with a routine: the words that set it up, typed into a chat by the app.
    schedule_text: str | None = None


class AutomationOut(BaseModel):
    """One thing that runs on its own; cancel it with the endpoint for its kind."""

    #: task or reminder (``DELETE /scheduled/{id}``), watch (``DELETE /watches/{id}``) or
    #: panel (``DELETE /panels/{id}``).
    kind: Literal["task", "reminder", "watch", "panel"]
    id: int
    text: str
    #: When it runs next, in the user's words; None when it has none (a watch waiting for its yes).
    next: str | None = None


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
    #: The user made it span the whole row of Home's grid.
    wide: bool = False
    #: The automations panel: the same rows as its list block, with what is needed to cancel each.
    items: list[AutomationOut] | None = None
    #: What the panel needs from the user before it can show anything: "location" (the
    #: weather panel, until the user shares where they are) or "google" (the calendar and
    #: inbox panels, until Google is connected).
    asks: Literal["location", "google"] | None = None
    #: The inbox panel: how many unread, "20+" when there may be more.
    count: str | None = None


class LayoutIn(BaseModel):
    """How the user arranged Home's panels: every key in the order shown, and the wide ones."""

    model_config = ConfigDict(extra="forbid")

    order: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(max_length=MAX_LAYOUT)
    wide: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default=[], max_length=MAX_LAYOUT
    )


class HomeOut(BaseModel):
    setup: SetupOut | None
    needs_you: list[NeedsOut]
    today: BriefOut | None
    happened: list[HappenedOut]
    suggestions: list[SuggestionOut]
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


# The bands.


async def _setup(request: Request, s: ConversationService, cfg: Settings) -> SetupOut | None:
    accounts = getattr(request.app.state, "accounts", None)
    models = any(s.router.available(name) for name in s.router.config.brains)
    step: SetupOut | None = None
    if not models:
        step = SetupOut(step="model", text="Connect a model account so Enzo can answer.")
    elif (
        accounts is not None
        and not cfg.demo  # the hosted demo has no Google sign-in (ADR 0103)
        and not accounts.connected("google")
        and await asyncio.to_thread(finished_at, cfg.config_dir) is None
    ):
        step = SetupOut(
            step="google", text="Connect Google so Enzo can see your mail and calendar."
        )
    asked = await asyncio.to_thread(connect.pending, cfg.config_dir)
    cards = [
        ConnectOut(
            service=service,
            label=connect.SERVICES[service][0],
            reason=reason,
            text=connect.words(service, reason),
            settings_section=connect.SERVICES[service][1],
        )
        for service, reason in asked
        if (
            not models
            if service == "model"
            else accounts is not None and not accounts.connected(service)
        )
        and (step is None or step.step != service)  # the first-run step already says it
    ]
    if cards:
        step = (step or SetupOut()).model_copy(update={"connect": cards})
    return step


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


async def _deadlines(request: Request, cfg: Settings) -> list[NeedsOut]:
    """Email with a date to act on, from the cache; a background read fills it."""
    found: Deadlines | None = getattr(request.app.state, "deadlines", None)
    if found is None:
        return []
    gone = set(read_choices(cfg.config_dir)[0])
    return [
        NeedsOut(
            kind="deadline",
            text=f"“{d.subject}” from {d.sender}",
            at=d.at,
            opens=OpensOut(kind="url", url=d.gmail_url),
            deadline=DeadlineOut(
                key=d.key,
                kind=d.kind,
                sender=d.sender,
                subject=d.subject,
                at=d.at,
                gmail_url=d.gmail_url,
            ),
        )
        for d in await found.current(BRIEF_WAIT_S)
        if d.key not in gone
    ]


def _clip(text: str, n: int = 60) -> str:
    one = " ".join(text.split())
    return one if len(one) <= n else one[: n - 1] + "…"


def _pattern(idea: Idea, asked: list[tuple[datetime, str]], tz: ZoneInfo) -> SuggestionOut:
    """A coach idea as a pattern card: the asks like this one say when the user keeps asking."""
    ask = idea.ask or ""
    mine = learn.words(ask)
    found = patterns.routine(
        [at for at, said in asked if learn.similar(mine, learn.words(said))], tz
    )
    parts = [PartOut(text="You ask for ", strong=False), PartOut(text=_clip(ask), strong=True)]
    if found is not None:
        joined, when = (
            (" on ", f"{found['weekday']}s") if "weekday" in found else (" around ", found["time"])
        )
        parts += [PartOut(text=joined, strong=False), PartOut(text=when, strong=True)]
    return SuggestionOut(
        **idea_out(idea).model_dump(),
        kind="pattern",
        ask=ask,
        routine=RoutineOut(**found) if found else None,
        parts=parts,
        schedule_text=patterns.schedule_text(ask, found),
    )


async def _suggestions(s: ConversationService, timezone: str | None) -> list[SuggestionOut]:
    """Enzo's open ideas; ones the coach made from a repeated ask are pattern cards."""
    ideas = [i for i in await s.ideas.open() if i.source == "enzo"] if s.ideas is not None else []
    asked: list[tuple[datetime, str]] = []
    if any(i.ask for i in ideas):
        asked = await s.store.user_asks(datetime.now(UTC) - learn.WINDOW, learn.PAST_ASKS)
    tz = zone(timezone)
    return [
        _pattern(i, asked, tz) if i.ask else SuggestionOut(**idea_out(i).model_dump())
        for i in ideas
    ]


async def _automations(request: Request) -> list[AutomationOut]:
    """What runs on its own: tasks, repeating reminders, watches and panels (ADR 0102 #5)."""
    found: list[AutomationOut] = []
    bg: Background | None = getattr(request.app.state, "background", None)
    if bg is not None:
        for j in await bg.schedule.active():
            if j.kind == "task" or (j.kind == "reminder" and j.repeat != "once"):
                found.append(_job_row(j))
        if bg.watcher is not None:
            found += [
                AutomationOut(
                    kind="watch",
                    id=h.id,
                    text=plain_words(f"Watch: {h.what}", LINE),
                    next=h.local(h.next_poll_at) if h.status == "on" else None,
                )
                for h in await bg.watcher.hooks.listed()
            ]
    runner: PanelRunner | None = getattr(request.app.state, "panels", None)
    if runner is not None:
        found += [
            AutomationOut(
                kind="panel", id=p.id, text=plain_words(f"Panel: {p.title}", LINE), next=p.every
            )
            for p in await runner.panels.listed()
        ]
    return found[:MAX_AUTOMATIONS]


def _job_row(j: Job) -> AutomationOut:
    words = f"{j.schedule[:1].upper()}{j.schedule[1:]} · {j.text}"
    return AutomationOut(
        kind=j.kind,
        id=j.id,
        text=plain_words(words, LINE),
        next=j.next_words,
    )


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


async def _built_in(s: ConversationService, key: str, tz: ZoneInfo) -> list[Block]:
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
        rows = [
            Row(
                title=i.title,
                detail=i.kind.replace("_", " "),
                value=f"{i.updated_at.astimezone(tz):%-d %b}",
            )
            for i in items
        ]
        blocks += [ListBlock(type="list", rows=rows)] if rows else []
    return blocks


async def _panels(
    request: Request, s: ConversationService, cfg: Settings, timezone: str | None = None
) -> list[PanelOut]:
    hidden = set(read_choices(cfg.config_dir)[1])
    runner: PanelRunner | None = getattr(request.app.state, "panels", None)
    # The hosted demo has no Google sign-in (ADR 0103): no calendar or inbox there.
    google = (
        {}
        if cfg.demo
        else dict(
            zip(
                GOOGLE_PANELS,
                await asyncio.gather(
                    *(_google(request, k, timezone, hidden=k in hidden) for k in GOOGLE_PANELS)
                ),
                strict=True,
            )
        )
    )
    built_in = []
    for key, title in BUILT_IN.items():
        if key == "weather":
            if not cfg.demo:  # a demo visitor's location is never asked for (ADR 0103)
                built_in.append(await _weather(request, cfg, hidden=key in hidden))
            continue
        if key in GOOGLE_PANELS:
            if key in google:
                built_in.append(google[key])
            continue
        items = await _automations(request) if key == "automations" and key not in hidden else None
        rows = [Row(title=i.text, detail=i.kind, value=i.next or "") for i in items or []]
        built_in.append(
            PanelOut(
                key=key,
                builtin=True,
                title=title,
                icon=key,
                blocks=(
                    []
                    if key in hidden
                    else [ListBlock(type="list", rows=rows[:MAX_LIST_ROWS])]
                    if rows
                    else await _built_in(s, key, zone(timezone))
                ),
                hidden=key in hidden,
                items=items,
            )
        )
    own = (
        [panel_out(p, refreshing=runner.running(p.id)) for p in await runner.panels.listed()]
        if runner is not None
        else []
    )
    order, wide = await asyncio.to_thread(read_layout, cfg.config_dir)
    panels = arranged(built_in + own, lambda p: p.key, order)
    for p in panels:
        p.wide = p.key in wide
    return panels


async def _google(request: Request, key: str, timezone: str | None, *, hidden: bool) -> PanelOut:
    """Today's events or the newest unread mail, read through Google's read-only tools the
    way the brief reads them (no model call). Titles, subjects and senders are shown as data:
    one line, cut short, inert. Until Google is connected, the ask to connect it. Answers are
    kept about a minute (``enzo.home.kept``), so a reload does not ask Google again."""
    icon = "calendar" if key == "calendar" else "mail"
    out = PanelOut(key=key, builtin=True, title=BUILT_IN[key], icon=icon, blocks=[], hidden=hidden)
    kept = _kept(request)
    accounts = getattr(request.app.state, "accounts", None)
    if accounts is None or not accounts.connected("google"):
        kept.forget()  # a later account's widgets never show this one's answers
        out.asks = "google"
        return out
    bg: Background | None = getattr(request.app.state, "background", None)
    if hidden or bg is None or bg.briefs is None:
        return out
    brief = bg.briefs.brief
    tz = zone(timezone).key

    async def read() -> GoogleAnswer:
        try:
            async with asyncio.timeout(GOOGLE_WAIT_S):
                if key == "calendar":
                    events = await brief.agenda(tz)
                    return GoogleAnswer([Row(title=t, value=when) for when, t in events])
                mail, unread, more = await brief.unread()
                rows = [Row(title=subject, detail=sender) for subject, sender in mail]
                return GoogleAnswer(rows, count=f"{unread}+" if more else str(unread))
        except TimeoutError:
            return GoogleAnswer(failed="Google took too long to answer. Try again soon.")
        except PollError as exc:
            return GoogleAnswer(failed=plain_words(str(exc), 160))
        except Exception:
            log.exception("home.google_failed", extra={"panel": key})
            return GoogleAnswer(failed="Enzo could not read it (see enzo logs).")

    answer = await kept.get((key, tz if key == "calendar" else ""), read)
    if answer.failed is not None:
        out.state, out.reason = "failed", answer.failed
        return out
    out.count = answer.count
    out.blocks = [ListBlock(type="list", rows=answer.rows[:MAX_LIST_ROWS])] if answer.rows else []
    return out


@dataclass(frozen=True)
class GoogleAnswer:
    """One Google read for a widget: its rows and count, or why it failed."""

    rows: list[Row] = field(default_factory=list)
    count: str | None = None
    failed: str | None = None


def _kept(request: Request) -> KeptAnswers[GoogleAnswer]:
    kept: KeptAnswers[GoogleAnswer] | None = getattr(request.app.state, "google_kept", None)
    if kept is None:
        kept = request.app.state.google_kept = KeptAnswers()
    return kept


async def _weather(request: Request, cfg: Settings, *, hidden: bool) -> PanelOut:
    """Today's weather where the user said they are, or the ask to share it."""
    out = PanelOut(key="weather", builtin=True, title="Weather", icon="weather", blocks=[])
    out.hidden = hidden
    place = await asyncio.to_thread(read_place, cfg.config_dir)
    if place is None:
        out.asks = "location"
        return out
    weather: Weather | None = getattr(request.app.state, "weather", None)
    if hidden or weather is None:
        return out
    try:
        out.blocks = await weather.blocks(place)
    except WeatherError as exc:
        out.state, out.reason = "failed", str(exc)
    return out


class LocationIn(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    unit: Literal["fahrenheit", "celsius"] = "fahrenheit"


def home_routes(auth: params.Depends, cfg: Settings) -> APIRouter:
    router = APIRouter(prefix="/home", dependencies=[auth])

    @router.get("")
    async def home(request: Request, s: ServiceDep, timezone: str | None = None) -> HomeOut:
        today = asyncio.create_task(_today(request, timezone))
        deadlines = asyncio.create_task(_deadlines(request, cfg))  # waits like the brief, no more
        try:
            return HomeOut(
                setup=await _setup(request, s, cfg),
                needs_you=[*await _needs_you(request, s), *await deadlines],
                today=await today,
                happened=await _happened(request, s, cfg),
                suggestions=await _suggestions(s, timezone),
                panels=await _panels(request, s, cfg, timezone),
            )
        finally:
            today.cancel()
            deadlines.cancel()

    @router.post("/happened/{key}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
    async def dismiss_happened(key: Key) -> None:
        await asyncio.to_thread(dismiss, cfg.config_dir, key)

    @router.post("/connect/{service}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
    async def dismiss_connect(service: str) -> None:
        """Take a connection card off Home for 30 days."""
        if service not in connect.SERVICES:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no service {service}")
        await asyncio.to_thread(connect.dismiss, cfg.config_dir, service)

    @router.post("/weather/location", status_code=status.HTTP_204_NO_CONTENT)
    async def share_location(body: LocationIn) -> None:
        """Keep where the user is, for the weather panel: sent only when they press Share."""
        if cfg.demo:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no weather in the demo")
        await asyncio.to_thread(
            keep_place, cfg.config_dir, body.latitude, body.longitude, body.unit
        )

    @router.delete("/weather/location", status_code=status.HTTP_204_NO_CONTENT)
    async def forget_location() -> None:
        await asyncio.to_thread(forget_place, cfg.config_dir)

    @router.put("/layout", status_code=status.HTTP_204_NO_CONTENT)
    async def arrange(body: LayoutIn) -> None:
        """The user dragged a panel or changed its size: kept for every app that shows Home."""
        await asyncio.to_thread(save_layout, cfg.config_dir, body.order, body.wide)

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
