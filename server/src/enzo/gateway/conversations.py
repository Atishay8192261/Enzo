"""Conversation endpoints: create, read, choose a brain, run turns over SSE (approvals:
``enzo.gateway.approvals``)."""

import logging
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Annotated, Any, Protocol, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request, params
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field, model_validator

from enzo.agent.delivery import (
    Delivery,
    cards_of_turn,
    cards_per_message,
    per_reply,
    reply_of_message,
)
from enzo.agent.grounding import Outside, outside_of, unchecked_of_turn, unchecked_per_message
from enzo.agent.loop import (
    ApprovalNeeded,
    SessionApproved,
    ToolFinished,
    ToolStarted,
    TurnDone,
)
from enzo.agent.service import (
    AlreadyAnswered,
    Began,
    ConversationNotFoundError,
    ConversationService,
    ImageNotFoundError,
    Joined,
    ServiceEvent,
    TakenBack,
    TurnFailed,
    TurnInProgressError,
    TurnMeta,
    Waiting,
)
from enzo.agent.temporary import remove_pending
from enzo.agent.used import Used
from enzo.brain.config import TIERS
from enzo.brain.models import IMAGE_ID_PATTERN, Message, TextDelta, ToolCall
from enzo.brain.router import CantSeeImagesError
from enzo.browser.held import login_card
from enzo.browser.session import Browsers
from enzo.compaction import Compacted, Compaction, ContextUse
from enzo.compaction.view import turn_positions
from enzo.context import BrowserInUse, ComputerInUse, StepSays
from enzo.gateway.usage import ConversationUsageOut, per_turn, usage_of
from enzo.steer import joined
from enzo.store.repository import ConversationInfo, ConversationKind
from enzo.store.turns import MAX_WAITING, LineFullError, NotTheSameMessageError
from enzo.subagents import Subagents
from enzo.tools.focus import focused
from enzo.tools.registry import GENERIC_ACTIVITY, ToolRegistry
from enzo.tools.unstored import sources_of, sources_of_turn

log = logging.getLogger("enzo.gateway.conversations")


def get_service(request: Request) -> ConversationService:
    service: ConversationService = request.app.state.service
    return service


ServiceDep = Annotated[ConversationService, Depends(get_service)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewConversation(_In):
    kind: ConversationKind = "main"
    title: str | None = Field(default=None, max_length=200)
    #: A model or tier chosen before the first message (the chat is created with it).
    brain: str | None = None
    #: Enzo learns nothing from it and deletes it later (ADR 0065).
    temporary: bool = False


class ContextOut(BaseModel):
    """How full a chat's prompt is before its next message, in tokens (EZ-12)."""

    brain: str
    tokens: int
    #: Of ``compact_at``: at 100 the next message has older turns summarized first.
    percent: int
    compact_at: int
    #: A prompt above this is never sent.
    limit: int
    instructions: int
    recalled: int
    chat: int
    summary: int

    @classmethod
    def of(cls, use: ContextUse) -> Self:
        return cls(
            brain=use.brain,
            tokens=use.tokens,
            percent=use.percent,
            compact_at=use.compact_at,
            limit=use.limit,
            instructions=use.instructions,
            recalled=use.recalled,
            chat=use.chat,
            summary=use.summary,
        )


class Rename(_In):
    title: str = Field(min_length=1, max_length=200)


class ChatOut(BaseModel):
    """One past chat, for the list (#38)."""

    id: uuid.UUID
    title: str | None
    brain: str | None
    created_at: datetime
    last_active: datetime
    #: How many messages the user sent in it.
    messages: int
    #: The user's main chat (ADR 0059): listed first.
    pinned: bool = False


class LoginCardOut(BaseModel):
    #: The page's origin: "https://example.com".
    site: str | None
    username_hint: str | None


class ApprovalOut(BaseModel):
    """An approval card, as the live ``approval_needed`` event shows it."""

    id: str
    tool: str
    arguments: dict[str, Any]
    summary: str | None
    detail: str | None
    #: Private details the action includes, one plain line each (ADR 0029).
    privacy: list[str] = Field(default_factory=list)
    #: What "Approve for this session" would also cover, in plain words ("pytest in
    #: ~/code/calc"); null: this action asks every time (ADR 0049).
    session: str | None = None
    #: When ``session`` is null: why this action asks every time, e.g. "deletes".
    always_asks: str | None = None
    #: A one-time sign-in card (gap 2): the site and a username hint. The app asks for a
    #: username and password and sends them to ``…/approvals/{id}/login``, never into the chat.
    login: LoginCardOut | None = None


class WaitingOut(BaseModel):
    """A message of the user's that Enzo has not started on (ADR 0117)."""

    id: uuid.UUID
    text: str
    images: list[str]
    since: datetime
    #: "Send later": it waits for the end of what Enzo does now, instead of joining it.
    later: bool

    @classmethod
    def of(cls, w: Waiting) -> Self:
        return cls(id=w.id, text=w.text, images=list(w.images), since=w.since, later=w.later)


#: The longest message: a very long pasted document is kept as a file and read from there
#: (ADR 0024), so it is not refused.
MAX_MESSAGE_CHARS = 1_000_000


class WaitingIn(_In):
    message: str | None = Field(default=None, min_length=1, max_length=MAX_MESSAGE_CHARS)
    later: bool | None = None


class OrderIn(_In):
    order: list[uuid.UUID] = Field(max_length=MAX_WAITING)


class StopIn(_In):
    #: The turn the user saw running: a press that comes late never stops the next one.
    turn: uuid.UUID | None = None
    #: "Stop and send": only the reply ends; helpers keep working.
    reply_only: bool = False


class ConversationOut(BaseModel):
    id: uuid.UUID
    kind: str
    title: str | None
    brain: str | None
    #: Cards still waiting for the user, so a reopened app shows them (#39).
    pending_approvals: list[ApprovalOut] = Field(default_factory=list)
    #: A reply is being written right now (another window, or one that lost its stream).
    running: bool = False
    #: The turn that runs: what Stop names, and what ``/live`` follows.
    turn: uuid.UUID | None = None
    #: What the user sent and Enzo has not started on, in the order it goes.
    waiting: list[WaitingOut] = Field(default_factory=list)
    #: The user's main chat (ADR 0059).
    pinned: bool = False
    #: Enzo learns nothing from it and deletes it later (ADR 0065).
    temporary: bool = False
    #: The site its open browser task is on, so a reopened app shows the browser again
    #: (a card may be asking the user to take control there, ADR 0111).
    browser: str | None = None


class ForkIn(_In):
    #: Keep the first ``turns`` turns (a turn starts at a user message); none: the whole chat.
    turns: int | None = Field(default=None, ge=1)


class ForkOut(BaseModel):
    id: uuid.UUID
    title: str | None


class MainOut(BaseModel):
    id: uuid.UUID


class StopOut(BaseModel):
    #: False: no reply was running, so there was nothing to stop.
    stopping: bool


class BrainChoice(_In):
    brain: str | None


#: A change to a waiting message that came too late.
HAS_IT = "Enzo has this message already."
#: The most images one message can carry.
MAX_IMAGES = 10
#: The most chats one list call returns: the apps ask for more as the user scrolls back.
MAX_LISTED = 500


class TurnIn(_In):
    #: May be empty when the message is only images.
    message: str = Field(default="", max_length=MAX_MESSAGE_CHARS)
    timezone: str | None = Field(default=None, max_length=64)
    device: str | None = Field(default=None, max_length=64)
    #: The app's own id for this message. Sent again with it (the answer never arrived), the
    #: message is not run twice: the reply streams from its start again (ADR 0117).
    id: uuid.UUID | None = None
    #: "Send later": it waits until Enzo has finished what it does now. Without it, a message
    #: sent while Enzo works joins that work after the step that runs.
    later: bool = False
    #: Images kept with ``POST /images`` first, in the order the user attached them.
    images: list[str] = Field(default_factory=list, max_length=MAX_IMAGES)

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        if not self.message.strip() and not self.images:
            msg = "a message needs words or an image"
            raise ValueError(msg)
        if any(not re.fullmatch(IMAGE_ID_PATTERN, i) for i in self.images):
            msg = "images must be image ids from POST /images"
            raise ValueError(msg)
        return self


def _browser_site(request: Request, conversation: uuid.UUID) -> str | None:
    browsers: Browsers | None = getattr(request.app.state, "browsers", None)
    task = browsers.peek(conversation) if browsers is not None else None
    return task.site if task is not None else None


def conversation_routes(auth: params.Depends) -> APIRouter:
    """The ``/conversations`` endpoints, behind the gateway's auth dependency."""
    router = APIRouter(prefix="/conversations", dependencies=[auth])

    @router.post("", status_code=201)
    async def create_conversation(body: NewConversation, s: ServiceDep) -> ConversationOut:
        _known_brain(s, body.brain)
        conversation_id = await s.store.create_conversation(
            body.kind, body.title, body.brain, temporary=body.temporary
        )
        return ConversationOut(
            id=conversation_id,
            kind=body.kind,
            title=body.title,
            brain=body.brain,
            temporary=body.temporary,
        )

    @router.get("")
    async def list_conversations(
        s: ServiceDep, limit: Annotated[int, Query(ge=1, le=MAX_LISTED)] = 30
    ) -> list[ChatOut]:
        """The main chat, then past chats with at least one message, most recently active
        first (#38, ADR 0059). The apps ask for more as the user scrolls back."""
        return [
            ChatOut(
                id=c.id,
                title=c.title,
                brain=c.brain,
                created_at=c.created_at,
                last_active=c.last_active,
                messages=c.messages,
                pinned=c.pinned,
            )
            for c in await s.store.chats(limit, main_first=True)
        ]

    _literal(router)
    _fork(router)
    _context(router)
    _temporary(router)

    @router.patch("/{conversation_id}", status_code=204)
    async def rename(conversation_id: uuid.UUID, body: Rename, s: ServiceDep) -> None:
        await _require(s, conversation_id)
        await s.store.rename(conversation_id, " ".join(body.title.split()))

    @router.delete("/{conversation_id}", status_code=204)
    async def move_to_trash(conversation_id: uuid.UUID, s: ServiceDep) -> None:
        """Out of the list, never destroyed: it can still be opened by id."""
        await _require(s, conversation_id)
        await s.store.move_to_trash(conversation_id)
        s.grants.end(conversation_id)  # what was approved for its session ends with it

    @router.get("/{conversation_id}")
    async def get_conversation(
        conversation_id: uuid.UUID, request: Request, s: ServiceDep
    ) -> ConversationOut:
        info = await _require(s, conversation_id)
        pending = await s.pending_approvals(conversation_id)
        return ConversationOut(
            id=info.id,
            kind=info.kind,
            title=info.title,
            brain=info.brain,
            pending_approvals=[
                ApprovalOut(
                    id=r.id,
                    tool=r.tool,
                    arguments=s.registry.shown_arguments(r.tool, r.arguments),
                    summary=r.summary,
                    detail=r.detail,
                    privacy=r.privacy or [],
                    session=(r.session or {}).get("words"),
                    always_asks=(r.session or {}).get("always"),
                    login=_login_card(r.tool, r.arguments),
                )
                for r in pending
            ],
            running=s.running(conversation_id),
            turn=s.turn(conversation_id),
            waiting=[WaitingOut.of(w) for w in await s.waiting(conversation_id)],
            pinned=info.pinned,
            temporary=info.temporary,
            browser=_browser_site(request, conversation_id),
        )

    @router.put("/{conversation_id}/brain", status_code=204)
    async def choose_brain(conversation_id: uuid.UUID, body: BrainChoice, s: ServiceDep) -> None:
        _known_brain(s, body.brain)
        await _require(s, conversation_id)
        await s.store.set_brain(conversation_id, body.brain)

    @router.get("/{conversation_id}/messages")
    async def messages(conversation_id: uuid.UUID, s: ServiceDep) -> list[dict[str, Any]]:
        await _require(s, conversation_id)
        ran = await s.store.tool_calls(conversation_id)
        origins = await s.store.origins(conversation_id)
        history = await s.store.history(conversation_id)
        shown = _shown_all(history, s.registry, ran)
        for i, origin in origins.items():
            # A scheduled run, a watch, a helper's brief or helpers' reports: not the user typing.
            shown[i]["origin"] = origin
        _mark_summaries(shown, history, await s.store.compactions(conversation_id))
        shown = _attach_files(shown, history, s.delivery, outside_of(s.registry))
        return _attach_used(shown, history, await s.used(conversation_id))

    @router.get("/{conversation_id}/usage")
    async def usage(conversation_id: uuid.UUID, s: ServiceDep) -> ConversationUsageOut:
        """What this chat used, in total and per user message (#49)."""
        await _require(s, conversation_id)
        calls = await s.store.brain_calls(conversation_id)
        turns = per_turn(await s.store.saves(conversation_id), calls)
        return ConversationUsageOut(total=usage_of(calls), turns=[usage_of(t) for t in turns])

    async def start_turn(
        conversation_id: uuid.UUID, body: TurnIn, s: ServiceDep
    ) -> AsyncIterator[ServiceEvent]:
        meta = TurnMeta(timezone=body.timezone, device=body.device)
        return await _guard(
            s.send(
                conversation_id,
                body.message,
                meta,
                images=body.images,
                turn=body.id,
                later=body.later,
            )
        )

    async def start_resume(
        conversation_id: uuid.UUID, s: ServiceDep
    ) -> AsyncIterator[ServiceEvent]:
        return await _guard(s.resume(conversation_id))

    @router.post(
        "/{conversation_id}/turns",
        response_class=EventSourceResponse,
    )
    async def turn(
        conversation_id: uuid.UUID,
        events: Annotated[AsyncIterator[ServiceEvent], Depends(start_turn)],
        s: ServiceDep,
    ) -> AsyncIterator[ServerSentEvent]:
        async for event in _shown_events(s, conversation_id, events):
            yield event

    @router.post(
        "/{conversation_id}/resume",
        response_class=EventSourceResponse,
    )
    async def resume(
        conversation_id: uuid.UUID,
        events: Annotated[AsyncIterator[ServiceEvent], Depends(start_resume)],
        s: ServiceDep,
    ) -> AsyncIterator[ServerSentEvent]:
        async for event in _shown_events(s, conversation_id, events):
            yield event

    _line(router)
    return router


async def _shown_events(
    s: ConversationService, conversation_id: uuid.UUID, events: AsyncIterator[ServiceEvent]
) -> AsyncIterator[ServerSentEvent]:
    async for event in events:
        yield _sse(
            event,
            s.delivery,
            await _context_after(s, conversation_id, event),
            outside_of(s.registry),
            s.unstored(),
            await _used_after(s, conversation_id, event),
        )


def _line(router: APIRouter) -> None:
    """What waits in a chat, for every window, and the reply that runs (ADR 0117)."""

    @router.post("/{conversation_id}/stop")
    async def stop(
        conversation_id: uuid.UUID, s: ServiceDep, body: StopIn | None = None
    ) -> StopOut:
        """Stop the reply being written (#46), and the helpers it handed work to. What already
        streamed is kept, and what waits goes next."""
        await _require(s, conversation_id)
        said = body or StopIn()
        return StopOut(
            stopping=await s.stop(conversation_id, turn=said.turn, reply_only=said.reply_only)
        )

    @router.patch("/{conversation_id}/waiting/{message_id}", status_code=204)
    async def change(
        conversation_id: uuid.UUID, message_id: uuid.UUID, body: WaitingIn, s: ServiceDep
    ) -> None:
        await _require(s, conversation_id)
        if not await s.change_waiting(
            conversation_id, message_id, text=body.message, later=body.later
        ):
            raise HTTPException(409, HAS_IT)

    @router.delete("/{conversation_id}/waiting/{message_id}")
    async def take_back(
        conversation_id: uuid.UUID, message_id: uuid.UUID, s: ServiceDep
    ) -> WaitingOut:
        """Out of the line, and back to the app that asked, to edit or drop."""
        await _require(s, conversation_id)
        taken = await s.take_back(conversation_id, message_id)
        if taken is None:
            raise HTTPException(409, HAS_IT)
        return WaitingOut.of(taken)

    @router.put("/{conversation_id}/waiting", status_code=204)
    async def reorder(conversation_id: uuid.UUID, body: OrderIn, s: ServiceDep) -> None:
        await _require(s, conversation_id)
        await s.reorder_waiting(conversation_id, body.order)

    def following(
        conversation_id: uuid.UUID, s: ServiceDep, messages: Annotated[int, Query(ge=0)] = 0
    ) -> AsyncIterator[ServiceEvent]:
        return s.follow(conversation_id, messages)

    @router.get("/{conversation_id}/live", response_class=EventSourceResponse)
    async def live(
        conversation_id: uuid.UUID,
        events: Annotated[AsyncIterator[ServiceEvent], Depends(following)],
        s: ServiceDep,
    ) -> AsyncIterator[ServerSentEvent]:
        """The reply that runs, for a window that has read ``messages`` of the chat: from there
        on, then as it happens. Nothing runs (it just ended): only ``answered``."""
        async for event in _shown_events(s, conversation_id, events):
            yield event


def _context(router: APIRouter) -> None:
    @router.get("/{conversation_id}/context")
    async def context(conversation_id: uuid.UUID, s: ServiceDep) -> ContextOut | None:
        """How full the chat is (EZ-12); null when no model account is connected."""
        await _require(s, conversation_id)
        use = await s.context(conversation_id)
        return ContextOut.of(use) if use else None


class ErasedOut(BaseModel):
    """How many chats were deleted for good."""

    chats: int


class TrashedChatOut(ChatOut):
    """A chat in the trash, and when it was put there."""

    trashed_at: datetime


def _literal(router: APIRouter) -> None:
    """Fixed paths (``/main``, ``/trash``): added before ``/{conversation_id}`` so they win."""
    _main_chat(router)
    _trash(router)


def _trash(router: APIRouter) -> None:
    """The trash (ADR 0018): deleted chats are kept, so the user can bring one back."""

    @router.get("/trash")
    async def trashed(
        s: ServiceDep, limit: Annotated[int, Query(ge=1, le=MAX_LISTED)] = 30
    ) -> list[TrashedChatOut]:
        return [
            TrashedChatOut(
                id=c.id,
                title=c.title,
                brain=c.brain,
                created_at=c.created_at,
                last_active=c.last_active,
                messages=c.messages,
                pinned=c.pinned,
                trashed_at=c.trashed_at,
            )
            for c in await s.store.trash(limit)
            if c.trashed_at is not None
        ]

    @router.delete("/trash", response_model=ErasedOut)
    async def empty_trash(request: Request, s: ServiceDep) -> ErasedOut:
        """Delete every chat in the trash for good. It can't be undone: the apps ask first."""
        return ErasedOut(chats=len(await _erase(s, request, None)))

    @router.delete("/trash/{conversation_id}", response_model=ErasedOut)
    async def delete_forever(
        conversation_id: uuid.UUID, request: Request, s: ServiceDep
    ) -> ErasedOut:
        """Delete one chat in the trash for good. It can't be undone: the apps ask first."""
        if not await _erase(s, request, conversation_id):
            raise HTTPException(404, "this chat is not in the trash")
        return ErasedOut(chats=1)

    @router.post("/{conversation_id}/restore", status_code=204)
    async def restore(conversation_id: uuid.UUID, s: ServiceDep) -> None:
        """Back in the list, as it was; what was approved for its session stays ended."""
        await _require(s, conversation_id)
        if not await s.store.restore(conversation_id):
            raise HTTPException(409, "this chat is not in the trash")


#: How long a delete waits for a helper to finish a step it already began (an approved action).
FINISHING_S = 20.0


async def _erase(
    s: ConversationService, request: Request, conversation_id: uuid.UUID | None
) -> list[uuid.UUID]:
    """Chats in the trash, deleted for good with what they kept on disk and the work only they
    started (see Store.erase_trashed). Memories, people, goals and the files in the user's Enzo
    folder stay. Helpers and workflow runs still at work stop first, each after the step it is
    in: nothing is cut off in the middle of an approved action. That can take a while, so only
    the chats in the trash now go, and only if they are still there. Returns those (not the
    helpers' own)."""
    chats = await s.store.trashed_ids(conversation_id)
    await _stop_owned(s, request, chats)
    erased, _loose = await s.store.erase_trashed(chats)
    await s.deleted(erased)  # what waited there went with it, in the helpers' chats too
    gone = [chat for chat in erased if chat in set(chats)]
    stored = s.outputs.root if s.outputs is not None else None
    await remove_pending(s.store, stored=stored, images=s.images, now=datetime.now(UTC))
    if gone:
        log.info("trash.erased", extra={"chats": len(gone)})
    return gone


async def _stop_owned(s: ConversationService, request: Request, chats: list[uuid.UUID]) -> None:
    """Stop ``chats`` and what only they started, and wait for any step their helpers are in to
    finish. A helper may have asked another meanwhile, so it looks again until nothing new is at
    work."""
    flows = getattr(request.app.state, "workflows", None)
    helpers = s.planner if isinstance(s.planner, Subagents) else None
    for _ in range(3):
        owned = await s.store.owned_work(chats)
        for chat in (*chats, *owned.chats):  # first: a turn that ends starts what waits behind it
            await s.drop_waiting(chat)
            s.stop_between_steps(chat)  # also one just taken from the line, not begun yet
        # Also a helper an earlier try stopped: it is closed, but its last step may still run.
        busy = [chat for chat in owned.chats if not await s.finished(chat, 0)]
        if not owned.open_helpers and not owned.open_runs and not busy:
            return
        if flows is not None and owned.open_runs:
            await flows.stop_for_delete(owned.open_runs)
        if helpers is not None:
            await helpers.stop_for_delete(owned.open_helpers)
        for chat in owned.chats:
            if not await s.finished(chat, FINISHING_S):
                log.info("trash.waiting", extra={"chats": len(busy)})
                raise HTTPException(
                    409,
                    "A helper this chat started is still finishing a step it was allowed to "
                    "take. It has stopped and starts nothing new. Try again in a minute.",
                )
    raise HTTPException(409, "Work this chat started keeps starting more. Try again in a minute.")


def _main_chat(router: APIRouter) -> None:
    """The main chat (spec §10.2, ADR 0059): open it, or make another chat the main one."""

    @router.get("/last")
    async def last_conversation(s: ServiceDep) -> dict[str, uuid.UUID]:
        chat_id = await s.store.last_user_chat()
        if chat_id is None:
            raise HTTPException(404, "no previous chat to continue")
        return {"id": chat_id}

    @router.post("/main")
    async def main_chat(s: ServiceDep) -> MainOut:
        """The user's main chat, made the first time it is asked for."""
        return MainOut(id=await s.store.main_chat())

    @router.put("/{conversation_id}/pin", status_code=204)
    async def pin(conversation_id: uuid.UUID, s: ServiceDep) -> None:
        """Make this chat the main one; the one before stays as an ordinary chat."""
        if (await _require(s, conversation_id)).temporary:
            raise HTTPException(409, "A temporary chat can't be your main chat: keep it first.")
        try:
            await s.store.pin(conversation_id)
        except KeyError as exc:  # in the trash
            raise HTTPException(404, "this chat is in the trash") from exc


def _temporary(router: APIRouter) -> None:
    """Temporary chats (ADR 0065): made with ``temporary`` on create; kept here."""

    @router.put("/{conversation_id}/keep", status_code=204)
    async def keep(conversation_id: uuid.UUID, s: ServiceDep) -> None:
        """A temporary chat becomes an ordinary one: listed, found by search, never deleted."""
        await _require(s, conversation_id)
        await s.store.keep(conversation_id)


def _fork(router: APIRouter) -> None:
    @router.post("/{conversation_id}/fork", status_code=201)
    async def fork(conversation_id: uuid.UUID, body: ForkIn, s: ServiceDep) -> ForkOut:
        """A copy of this chat up to a message, to try another way from there (EZ-13)."""
        try:
            forked = await s.fork(conversation_id, body.turns)
        except ConversationNotFoundError as exc:
            raise HTTPException(404, "conversation not found") from exc
        except TurnInProgressError as exc:
            raise HTTPException(
                409, "Enzo is still working in this chat. Stop it, or wait."
            ) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        info = await _require(s, forked)
        return ForkOut(id=forked, title=info.title)


def _login_card(tool: str, arguments: dict[str, Any]) -> LoginCardOut | None:
    card = login_card(tool, arguments)
    return None if card is None else LoginCardOut(**card)


async def _require(s: ConversationService, conversation_id: uuid.UUID) -> ConversationInfo:
    try:
        return await s.require(conversation_id)
    except ConversationNotFoundError as exc:
        raise HTTPException(404, "conversation not found") from exc


async def _guard(
    starting: Awaitable[AsyncIterator[ServiceEvent]],
) -> AsyncIterator[ServiceEvent]:
    """Turn start-up failures into HTTP errors before the stream begins."""
    try:
        stream: AsyncIterator[ServiceEvent] = await starting
    except ConversationNotFoundError as exc:
        raise HTTPException(404, "conversation not found") from exc
    except TurnInProgressError as exc:
        raise HTTPException(
            409, "Enzo is still finishing the last reply in this chat. Stop it, or wait."
        ) from exc
    except NotTheSameMessageError as exc:
        raise HTTPException(409, str(exc)) from exc
    except LineFullError as exc:
        raise HTTPException(429, str(exc)) from exc
    except (CantSeeImagesError, ImageNotFoundError) as exc:
        # Said before sending, and nothing was saved: the message stays with the user (#53).
        raise HTTPException(422, str(exc)) from exc
    return stream


def _known_brain(s: ConversationService, brain: str | None) -> None:
    if brain is not None and brain not in (*s.router.config.brains, *TIERS):
        raise HTTPException(422, f"unknown model or tier {brain!r}")


def _mark_summaries(
    shown: list[dict[str, Any]], history: list[Message], compactions: list[Compaction]
) -> None:
    """Each summary is marked on the first message after the moment it was made (how many turns
    it covers): apps show "older messages were summarized" there."""
    positions = turn_positions(history)
    for c in compactions:
        at = next((i for i, p in enumerate(positions) if p >= (c.made_turn, c.made_offset)), None)
        if at is not None:
            shown[at]["summarized"] = c.turns


def _attach_files(
    shown: list[dict[str, Any]],
    history: list[Message],
    delivery: Delivery | None,
    outside: Outside,
) -> list[dict[str, Any]]:
    """Files a turn made go with its reply, as they did live (ADR 0038)."""
    if delivery is not None:
        for i, files in delivery.per_message(history).items():
            shown[i]["files"] = [f.model_dump(mode="json") for f in files]
    # Cards the turn showed go with its reply the same way (spec §10.3, ADR 0042).
    for i, cards in cards_per_message(history).items():
        shown[i]["cards"] = [c.model_dump(mode="json") for c in cards]
    # And the prices it gave that nothing Enzo read holds (spec §14, ADR 0079).
    for i, prices in unchecked_per_message(history, outside).items():
        shown[i]["unchecked"] = prices
    # The sources of results Enzo never kept, from their stubs (ADR 0080).
    for i, found in per_reply(history, lambda turn: sources_of(turn, {})).items():
        shown[i]["sources"] = [f.model_dump(mode="json") for f in found]
    return shown


def _attach_used(
    shown: list[dict[str, Any]], history: list[Message], used: dict[int, Used]
) -> list[dict[str, Any]]:
    """What recall put in a message's prompt goes with its reply (ADR 0084)."""
    replies = reply_of_message(history)
    for at, found in used.items():
        if at in replies:
            shown[replies[at]]["used"] = found.model_dump(mode="json")
    return shown


#: What the chat says where older messages were summarized, and when that failed (§10.3).
SUMMARIZED = (
    "Older messages were summarized to keep this chat fast. Nothing is deleted: the whole chat "
    "stays here."
)
NOT_SUMMARIZED = "Couldn't summarize older messages this time, so this reply read the whole chat."


class _Ran(Protocol):
    @property
    def call_id(self) -> str: ...
    @property
    def label(self) -> str | None: ...


def step_words(registry: ToolRegistry, ran: Iterable[_Ran]) -> Callable[[ToolCall], str]:
    """Each stored step in plain words, as it read live (#40). Every tool the chat could have
    been offered, ``load_tools`` too (ADR 0040); a step whose tool is gone (a connector removed)
    keeps the words it was saved with, never "Working on a step"."""
    everything = focused(registry, list(registry.toolboxes()))
    kept = {r.call_id: r.label for r in ran if r.label}

    def words(call: ToolCall) -> str:
        now = everything.activity(call)
        return kept.get(call.id, now) if now == GENERIC_ACTIVITY else now

    return words


class _Took(_Ran, Protocol):
    @property
    def latency_ms(self) -> float: ...


def _shown_all(
    history: list[Message], registry: ToolRegistry, ran: Sequence[_Took]
) -> list[dict[str, Any]]:
    label = step_words(registry, ran)
    took = {t.call_id: t.latency_ms for t in ran}
    return [_shown(m, label, took) for m in history]


def _shown(
    message: Message, label: Callable[[ToolCall], str], took: dict[str, float]
) -> dict[str, Any]:
    """A stored message for the chat: each tool call carries its step in plain words (#40)
    and how long it took (#49)."""
    out = message.model_dump(mode="json")
    if joined(message):  # sent while Enzo worked: it did not start a turn (ADR 0117)
        out["joined"] = True
    for part, raw in zip(message.parts, out["parts"], strict=True):
        if isinstance(part, ToolCall):
            raw["label"] = label(part)
            if part.id in took:
                raw["latency_ms"] = took[part.id]
    return out


async def _context_after(
    s: ConversationService, conversation_id: uuid.UUID, event: ServiceEvent
) -> ContextOut | None:
    """With a turn's end, how full the chat now is (EZ-12): it was saved before ``done``."""
    if not isinstance(event, TurnDone):
        return None
    try:
        use = await s.context(conversation_id)
    except ConversationNotFoundError:  # deleted while it ran (a temporary chat's clean-up)
        return None
    return ContextOut.of(use) if use else None


async def _used_after(
    s: ConversationService, conversation_id: uuid.UUID, event: ServiceEvent
) -> Used | None:
    """With a reply's end, what Enzo used for it (ADR 0084): a turn waiting for a yes shows
    it with the reply that ends it."""
    if not isinstance(event, TurnDone) or event.outcome.stop == "approval_pending":
        return None
    try:
        return await s.used_last(conversation_id)
    except ConversationNotFoundError:  # deleted while it ran (a temporary chat's clean-up)
        return None


def _line_event(event: Began | Joined | TakenBack | AlreadyAnswered) -> ServerSentEvent:
    """What became of a message that waited in the line (ADR 0117)."""
    match event:
        case Began(turn=turn, messages=messages, origin=origin, text=text, images=images):
            data = {
                "turn": str(turn),
                "messages": [str(m) for m in messages],
                "origin": origin,
                "text": text,
                "images": list(images),
            }
            return ServerSentEvent(event="began", data=data)
        case Joined(message=message, turn=turn, text=text, images=images):
            data = {
                "message": str(message),
                "turn": str(turn),
                "text": text,
                "images": list(images),
            }
            return ServerSentEvent(event="joined", data=data)
        case TakenBack():
            return ServerSentEvent(event="taken_back", data={})
        case AlreadyAnswered():  # the app reads the chat again
            return ServerSentEvent(event="answered", data={})


def _sse(  # noqa: PLR0911 - one return per event kind
    event: ServiceEvent,
    delivery: Delivery | None = None,
    context: ContextOut | None = None,
    outside: Outside = lambda _name: True,
    unstored: Mapping[str, str] = MappingProxyType({}),
    used: Used | None = None,
) -> ServerSentEvent:
    """Client-facing events. Plain data only: no provider payloads leave the gateway."""
    match event:
        case Began() | Joined() | TakenBack() | AlreadyAnswered():
            return _line_event(event)
        case TextDelta(text=text):
            return ServerSentEvent(event="text", data={"text": text})
        case ToolStarted(call=call, label=label):
            return ServerSentEvent(
                event="tool_started", data={"id": call.id, "tool": call.name, "label": label}
            )
        case ToolFinished(outcome=o, label=label):
            data = {
                "id": o.call.id,
                "tool": o.call.name,
                "label": label,
                "status": o.status,
                "latency_ms": o.latency_ms,
            }
            return ServerSentEvent(event="tool_finished", data=data)
        case ApprovalNeeded(request=r):
            data = {
                "id": r.id,
                "tool": r.tool,
                "arguments": r.arguments if r.shown is None else r.shown,
                "summary": r.summary,
                "detail": r.detail,
                "privacy": list(r.privacy),
                "session": r.session.words if r.session else None,
                "always_asks": r.always,
                "login": login_card(r.tool, r.arguments),
            }
            return ServerSentEvent(event="approval_needed", data=data)
        case SessionApproved(request=r):
            # The step runs without a card: the chat says which session approval covered it.
            words = r.session.words if r.session else ""
            data = {"id": r.call.id, "tool": r.tool, "words": words}
            return ServerSentEvent(event="session_approved", data=data)
        case TurnDone(outcome=o):
            # Calls the user's plan paid for have no per-token cost; the rest are summed.
            costs = [c.cost_usd for c in o.brain_calls if c.billing != "plan"]
            # No call made: nothing was spent (#25). Any unpriced call: unknown, never 0 (§1.3.5).
            cost = None if any(c is None for c in costs) else sum(c or 0 for c in costs)
            # Who answered; when none did, the last one tried, so a failure names its model (#43).
            answered = next((c for c in reversed(o.brain_calls) if c.outcome == "ok"), None) or (
                o.brain_calls[-1] if o.brain_calls else None
            )
            data = {
                "stop": o.stop,
                "text": o.text,
                "steps": o.steps,
                "cost_usd": cost,
                # Which brain replied, shown where the reply appears (spec §1.3.6).
                "brain": answered.brain if answered else None,
                "model": answered.model if answered else None,
                "failure": o.failure,
                # A ChatGPT plan paid for (part of) this reply: apps say so instead of a price.
                "plan": any(c.billing == "plan" for c in o.brain_calls),
                # Tokens, models and time behind the reply (#49).
                "usage": usage_of(o.brain_calls).model_dump(mode="json"),
                # Files the turn made, attached to this reply (ADR 0038). A turn waiting for
                # a yes is not over: its files go with the reply that ends it.
                "files": [
                    f.model_dump(mode="json")
                    for f in (delivery.of_turn(o.messages) if delivery else [])
                ]
                if o.stop != "approval_pending"
                else [],
                # Cards it showed (options, products, an agenda), likewise (ADR 0042).
                "cards": [c.model_dump(mode="json") for c in cards_of_turn(o.messages)]
                if o.stop != "approval_pending"
                else [],
                # Prices the reply gave that nothing Enzo read holds (spec §14, ADR 0079).
                "unchecked": unchecked_of_turn(o.messages, outside)
                if o.stop != "approval_pending"
                else [],
                # Where results Enzo never keeps came from: shown right under the reply,
                # as the service asks (ADR 0080).
                "sources": [
                    f.model_dump(mode="json") for f in sources_of_turn(o.messages, unstored)
                ]
                if o.stop != "approval_pending"
                else [],
                # How full the chat now is, for the apps' meter (EZ-12).
                "context": context.model_dump(mode="json") if context else None,
                # The memories and past chats this reply was written with (ADR 0084).
                "used": used.model_dump(mode="json") if used else None,
            }
            return ServerSentEvent(event="done", data=data)
        case Compacted(turns=turns, failed=failed):
            data = {
                "text": NOT_SUMMARIZED if failed else SUMMARIZED,
                "turns": turns,
                "ok": failed is None,
            }
            return ServerSentEvent(event="compacted", data=data)
        case TurnFailed(message=message):
            return ServerSentEvent(event="error", data={"message": message})
        case BrowserInUse(site=site):
            # "Enzo is using your browser: <site>"; null when the browser closed (ADR 0027).
            return ServerSentEvent(event="browser", data={"site": site})
        case StepSays(call_id=call_id, label=label):
            # A running step's words changed: it waits in line, or its turn came (ADR 0118).
            return ServerSentEvent(event="tool_label", data={"id": call_id, "label": label})
        case ComputerInUse(app=app):
            # "Enzo is using your computer: <app>"; null when it stopped (ADR 0035).
            return ServerSentEvent(event="computer", data={"app": app})
