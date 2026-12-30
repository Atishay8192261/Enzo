"""Conversations end to end: ingest, compose, run the loop, persist (spec §3 steps 1-7).

A turn runs as a background task that outlives the HTTP request: if the client disconnects, the
agent still finishes and the turn is saved (§6.1, §9.2). Clients read events from a queue.
"""

import asyncio
import logging
import re
import time
import uuid
from collections import Counter
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any, Literal, Protocol

from enzo import disk
from enzo.about import About
from enzo.agent.approvals import ApprovalRequest
from enzo.agent.delivery import Delivery
from enzo.agent.grants import Grant, SessionGrants
from enzo.agent.history import close_open_calls, open_calls, repair
from enzo.agent.loop import (
    AgentEvent,
    Progress,
    SessionApproved,
    StopReason,
    ToolFinished,
    ToolStarted,
    TurnDone,
    TurnOutcome,
    run_turn,
)
from enzo.agent.prompt import (
    DocumentHint,
    MemorySnippet,
    PastExcerpt,
    compose_prompt,
    context_part,
    fit_recall,
    render_documents,
    render_past,
)
from enzo.agent.temporary import TEMPORARY_NEVER, TEMPORARY_NOTE
from enzo.agent.unfinished import Starting, Unfinished, settle, unsure_words
from enzo.agent.used import Used, read_back
from enzo.brain.config import TaskKind
from enzo.brain.errors import BrainError
from enzo.brain.models import ImagePart, Message, TextDelta, TextPart, ToolResult
from enzo.brain.router import CallRecord, NoBrainAvailableError, Router, classify
from enzo.brain.tokens import TokenCounter, text_tokens
from enzo.compaction import Compaction, ContextUse, ContextWindow
from enzo.context import (
    BrowserInUse,
    ComputerInUse,
    conversation_var,
    new_turn_id,
    notice_var,
    origin_var,
    request_var,
    said_var,
    timezone_var,
    turn_var,
)
from enzo.goals import Goals, goals_note
from enzo.ideas import Ideas
from enzo.images.store import ImageStore
from enzo.library.store import Library
from enzo.memory import Fact, FileEdits, Memory
from enzo.memory.always import always_note, in_note
from enzo.people import FileEdits as PeopleEdits
from enzo.people import People, Person, Tracked, tracked_note
from enzo.people.recall import SHARE, people_edits_note, people_note
from enzo.persona import Persona
from enzo.privacy import Discretion, rules_note
from enzo.privacy.check import user_words
from enzo.schedule.recurrence import zone
from enzo.semantic import SemanticIndex
from enzo.semantic.tools import where
from enzo.skills import playbook_run, run_note
from enzo.skills.user import Playbooks
from enzo.store.repository import ApprovalError, ConversationInfo, Recalled, Store
from enzo.store.schema import ApprovalRow
from enzo.today import user_today
from enzo.tools.focus import focused, loaded_toolboxes
from enzo.tools.registry import SessionRule, ToolOutcome, ToolRegistry, plain_words
from enzo.tools.stored import OutputStore
from enzo.tools.unstored import is_stub, stub

log = logging.getLogger("enzo.agent.service")

#: Past chats' turns that may ride with one message (each at most ``EXCERPT_CHARS``).
PAST_CHATS = 2
#: Library documents named with a message (names only), at most.
DOCUMENTS = 2
#: Device tag for one-shot script turns (`enzo ask`, ADR 0075): never inherits session grants.
SCRIPT_DEVICE = "cli-ask"
TITLE_CHARS = 120
#: How often the words of a reply being written are kept, so a crash loses no more than this.
SAID_EVERY_S = 1.0

DEFAULT_SYSTEM_PROMPT = (
    resources.files("enzo.agent").joinpath("system_prompt.md").read_text(encoding="utf-8")
)


class ConversationNotFoundError(Exception):
    pass


class TurnInProgressError(Exception):
    """One turn at a time per conversation, so the transcript stays in order."""


class ImageNotFoundError(Exception):
    """A message names an image Enzo does not have (it was never kept, or its file is gone)."""


@dataclass(frozen=True, slots=True)
class TurnMeta:
    """Metadata that arrives with a message (spec §3 step 1)."""

    timezone: str | None = None
    device: str | None = None
    received_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    #: For the brain only, after the context: e.g. what a scheduled run is for.
    note: str | None = None


@dataclass(frozen=True, slots=True)
class TurnFailed:
    """The turn crashed for a reason the loop could not turn into a stop reason."""

    message: str


class TurnHooks(Protocol):
    """Something that lives only as long as a chat's turn (a browser task, ADR 0027)."""

    async def turn_ended(self, conversation_id: uuid.UUID, stop: StopReason | None) -> None:
        """The turn ended (``stop``; None when it crashed). Runs before the client hears so."""

    async def moved_on(self, conversation_id: uuid.UUID) -> None:
        """A new message arrived: whatever the last turn left waiting is over."""

    async def stop(self, conversation_id: uuid.UUID) -> bool:
        """The user pressed Stop. True if something was stopped."""


type ServiceEvent = AgentEvent | TurnFailed | BrowserInUse | ComputerInUse
#: Who wrote a turn's new message: the user, a scheduled task's run (ADR 0022), a helper's brief
#: (the first message of a helper's own chat), a handoff (helpers' reports, ADR 0028) or the
#: user's own message run again after the sign-in it waited for (ADR 0088).
type Origin = Literal["user", "schedule", "brief", "handoff", "watch", "signin"]
_END = object()


@dataclass(frozen=True, slots=True)
class TurnPlan:
    """What a chat's next turn runs with, beyond the usual (a helper's chat, ADR 0028)."""

    #: For the brain only, after the context: e.g. reports that arrived for this chat.
    notes: tuple[str, ...] = ()
    #: Steps the turn may take; None: the service's own limit.
    max_steps: int | None = None
    #: The reports this turn hands to the brain (helper ids), to mark as delivered once it ends.
    carrying: tuple[int, ...] = ()
    #: The only tools the turn may use (a workflow step, ADR 0032); None: every tool.
    tools: tuple[str, ...] | None = None
    #: Tools that always wait for the user's approval in this turn.
    ask: tuple[str, ...] = ()


#: Hears a finished turn: the chat, the user's words, who wrote them and how it ended.
type TurnFinished = Callable[[uuid.UUID, str, str | None, TurnOutcome], None]
#: Something each new message in a chat carries for the brain (workflow runs, ADR 0032).
type NoteSource = Callable[[uuid.UUID], Awaitable[str | None]]
#: A note from the message itself, the chat so far and who wrote it (playbooks, ADR 0050).
type MessageNotes = Callable[[str, Sequence[Message], "Origin"], Awaitable[str | None]]


class TurnPlanner(Protocol):
    """Shapes each turn of a chat and hears how it ended (helpers, ADR 0028)."""

    async def plan(self, conversation_id: uuid.UUID, *, message: bool) -> TurnPlan:
        """``message``: the turn starts with a new message (else it resumes a paused one)."""

    async def step_saved(self, conversation_id: uuid.UUID) -> None:
        """A turn saved a finished step (open apps may show it)."""

    async def turn_done(
        self, conversation_id: uuid.UUID, plan: TurnPlan, outcome: TurnOutcome | None
    ) -> None:
        """The turn is over and the chat is free again (``outcome`` None: it crashed)."""


@dataclass(slots=True)
class _Saved:
    """How much of a running turn is saved already (it is saved step by step when planned)."""

    messages: int
    calls: int = 0
    tools: int = 0
    compactions: int = 0
    #: The new message's position in the prompt, and who wrote it, until it is saved.
    marked: tuple[int, Origin] | None = None
    #: The same for what recall put in that message's prompt (ADR 0084).
    recalled: tuple[int, Recalled] | None = None


class _Said:
    """The words of a reply as they stream, kept about once a second (ADR 0116)."""

    def __init__(self, store: Store, conversation_id: uuid.UUID) -> None:
        self._store = store
        self._chat = conversation_id
        self._words: list[str] = []
        self._next = time.monotonic() + SAID_EVERY_S

    async def more(self, text: str) -> None:
        self._words.append(text)
        if time.monotonic() >= self._next:
            await self.keep()

    async def keep(self) -> None:
        if not self._words:
            return
        try:
            await self._store.said_so_far(self._chat, "".join(self._words))
        except Exception:  # the reply goes on; its end saves everything
            log.exception("turn.said_failed")
        self._next = time.monotonic() + SAID_EVERY_S

    def saved(self) -> None:
        """What was said so far is in a saved message now."""
        self._words.clear()


class ConversationService:
    def __init__(  # noqa: PLR0913 - what a conversation draws on, all but three keyword-only
        self,
        store: Store,
        router: Router,
        registry: ToolRegistry,
        *,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        developer: str | None = None,
        memory: Memory | None = None,
        goals: Goals | None = None,
        people: People | None = None,
        tracked: Tracked | None = None,
        index: SemanticIndex | None = None,
        max_steps: int = 16,
        outputs: OutputStore | None = None,
        hooks: Sequence[TurnHooks] = (),
        discretion: Discretion | None = None,
        images: ImageStore | None = None,
        workspace: Path | None = None,
    ) -> None:
        self.store = store
        self.router = router
        self.registry = registry
        self.memory = memory
        self.goals = goals
        #: The people in the user's life, and what is tracked with them (ADR 0036).
        self.people = people
        self.tracked = tracked
        #: What is sent out is checked for private details; the user's rules (ADR 0029).
        self.discretion = discretion
        #: Past chats by meaning (spec §6.3): a few that a new message is about ride with it.
        self.index = index
        #: Long texts kept as files out of the context (pastes, older turns' long parts).
        self.outputs = outputs
        #: Images the user attaches and tools take, kept with provenance (ADR 0033).
        self.images = images
        #: Files a turn makes go with its reply (ADR 0038); None: no Enzo folder here.
        self.delivery = Delivery(registry, workspace) if workspace is not None else None
        #: What the user keeps (ADR 0042); set by the gateway, which owns it.
        self.library: Library | None = None
        #: The user's playbooks over the built-in ones (ADR 0050); set by the gateway.
        self.playbooks: Playbooks | None = None
        #: Things to do some day, the user's and Enzo's (ADR 0059); set by the gateway.
        self.ideas: Ideas | None = None
        #: The user's standing instructions (ADR 0061); set by the gateway.
        self.about: About | None = None
        #: Enzo's character and the name the user gave it (ADR 0081); set by the gateway.
        self.persona: Persona | None = None
        #: Learns each brain's real prompt sizes across chats (ADR 0024).
        self.counter = TokenCounter(router.config)
        #: Shapes turns and hears how they ended (helpers, ADR 0028); set once both exist.
        self.planner: TurnPlanner | None = None
        self._system = system_prompt
        #: Facts about this install the brain needs, such as where the user's Enzo folder is.
        self._developer = developer
        self._max_steps = max_steps
        self._hooks = tuple(hooks)
        self._running: dict[uuid.UUID, asyncio.Task[None]] = {}
        #: Every turn's task until it is done: also one whose chat is free already, while how it
        #: ended is written down (a helper's report, a scheduled run's result).
        self._turns: dict[asyncio.Task[None], uuid.UUID] = {}
        self._stops: dict[uuid.UUID, asyncio.Event] = {}
        #: Steps running now, by chat, and the chats to stop once their running steps end.
        self._acting: dict[uuid.UUID, int] = {}
        self._gentle: set[uuid.UUID] = set()
        #: The words each running turn is saying (ADR 0116).
        self._saying: dict[uuid.UUID, _Said] = {}
        #: Chats a new turn is being set up for (claimed, not started yet).
        self._claimed: set[uuid.UUID] = set()
        #: Chats whose running turn Enzo started on its own (no one is waiting for its reply).
        self._background: set[uuid.UUID] = set()
        #: Chats where a user's message waits for such a turn to end.
        self._waiting: Counter[uuid.UUID] = Counter()
        self._note_sources: tuple[NoteSource, ...] = ()
        #: Told how each turn ended, with the user's words and who wrote them (ADR 0088).
        self._finished: tuple[TurnFinished, ...] = ()
        self._message_notes: tuple[MessageNotes, ...] = ()
        #: What the user approved for this session, per chat (ADR 0049): gone on a restart.
        self.grants = SessionGrants()
        #: The developer message each chat's turn started with: a resume continues under the
        #: same instructions and prefix (ADR 0061); an edit applies from the next message.
        self._developer_at: dict[uuid.UUID, str | None] = {}
        #: Per chat: results that may never be kept (ADR 0080), by call id, held only while
        #: their turn lasts (an approval wait included), so a resume answers with them.
        self._live: dict[uuid.UUID, dict[str, ToolResult]] = {}

    async def _always_now(self) -> str | None:
        """The facts that hold in every chat (ADR 0121): in the instructions part of every
        request, so they are there whatever the message is about, in a helper's and a scheduled
        run too, once however long the chat is, and gone the moment one is forgotten."""
        facts = await self.memory.always() if self.memory else []
        if facts:  # which ones, never their words
            log.info("memory.always", extra={"memories": [f.id for f in facts]})
        return always_note(facts, await self.people.safety() if self.people else ())

    def _developer_now(self) -> str | None:
        """Facts about this install, Enzo's persona (ADR 0081), then the user's standing
        instructions (ADR 0061), as they read now: the same bytes on every call until the user
        changes them. About you comes last, so it wins on style."""
        persona = self.persona.note() if self.persona else None
        about = self.about.note() if self.about else None
        parts = [p for p in (self._developer, persona, about) if p]
        return "\n\n".join(parts) or None

    def add_hook(self, hook: TurnHooks) -> None:
        self._hooks = (*self._hooks, hook)

    def add_finished(self, listener: "TurnFinished") -> None:
        """``listener`` hears each finished turn (not one that crashed or was stopped midway)."""
        self._finished = (*self._finished, listener)

    def add_message_notes(self, source: MessageNotes) -> None:
        """``source`` reads each new message (and the chat before it) and may add a note."""
        self._message_notes = (*self._message_notes, source)

    def add_notes(self, source: NoteSource) -> None:
        """``source`` adds a note for the brain to each new message in a chat."""
        self._note_sources = (*self._note_sources, source)

    async def require(self, conversation_id: uuid.UUID) -> ConversationInfo:
        info = await self.store.conversation(conversation_id)
        if info is None:
            raise ConversationNotFoundError(str(conversation_id))
        return info

    async def used(self, conversation_id: uuid.UUID) -> dict[int, Used]:
        """What recall put in each message's prompt, by the message's place in the chat."""
        recalls = await self.store.recalls(conversation_id)
        return {seq: await read_back(self.store, self.memory, r) for seq, r in recalls.items()}

    async def used_last(self, conversation_id: uuid.UUID) -> Used | None:
        """The same for the last message the user sent: what the reply now ending used."""
        history = await self.store.history(conversation_id)
        last = max((i for i, m in enumerate(history) if m.role == "user"), default=None)
        recalled = (await self.store.recalls(conversation_id)).get(-1 if last is None else last)
        return await read_back(self.store, self.memory, recalled) if recalled else None

    async def context(self, conversation_id: uuid.UUID) -> ContextUse | None:
        """How full this chat's prompt is before its next message (EZ-12), counted the way
        a turn counts it; None when no model account is connected to route it to."""
        info = await self.require(conversation_id)
        summaries = await self.store.compactions(conversation_id)
        prompt = compose_prompt(
            system=self._system,
            # What the next message sends (``_send``).
            developer=_joined(self._developer_now(), await self._always_now()),
            memory=(),
            history=repair(await self.store.history(conversation_id)),
            user_message=None,
        )
        tools = self._tools_for(TurnPlan(), info)
        window = ContextWindow(
            self.router,
            self.counter,
            record=summaries[-1] if summaries else None,
            store=self.outputs.reading() if self.outputs else None,  # a look writes nothing
            tools=tools.all(),
        )
        try:
            sees = self.router.can_see(
                "streaming",
                override=info.brain,
                affinity=info.routes_as,
                vision=any(m.images for m in prompt),
            )
            # The tools the compaction check counts: those the whole chat loaded (``_ask_brain``).
            specs = focused(tools, loaded_toolboxes(prompt)).specs(vision=sees)
            return window.use(
                prompt,
                specs,
                task="streaming",
                override=info.brain,
                affinity=info.routes_as,
                reply=self.router.config.context.reply_tokens,
            )
        except (BrainError, KeyError):  # nothing connected, or a picked brain since removed
            return None

    async def send(
        self,
        conversation_id: uuid.UUID,
        text: str,
        meta: TurnMeta | None = None,
        *,
        origin: Origin = "user",
        background: bool = False,
        images: Sequence[str] = (),
    ) -> AsyncGenerator[ServiceEvent]:
        """Start a turn for a new user message; returns its event stream.

        If an approval is still open, the user has moved on: its calls are closed as "not run" and
        the open approval is dropped, so nothing runs unasked and the history stays valid (#39).

        ``background``: Enzo starts this turn on its own (a helper's work, a report arriving).
        The user's own message is never refused because of one: it waits for it to end, then
        goes (the chat stays free to talk, ADR 0028).
        ``images``: ids of kept images the user attached. If no brain this chat may use can see
        them, the router's ``CantSeeImagesError`` says so before anything is saved or sent.
        """
        info = await self._claim(conversation_id, wait=origin == "user")
        self._live.pop(conversation_id, None)  # a new turn: the last one's results go
        try:
            await self._settle_cut(conversation_id)
            attached = self._attached(images)
            if attached:
                self._check_sees(info, text)
            return await self._send(
                info, text, meta, origin, background=background, attached=attached
            )
        finally:
            self._claimed.discard(conversation_id)

    async def _move_on(self, conversation_id: uuid.UUID, history: list[Message]) -> Message | None:
        """The user wrote instead of answering a card: its calls are closed as not run."""
        if not open_calls(history):
            return None
        cards = await self.store.cards(conversation_id)
        closing = close_open_calls(history, agreed={c for c in cards if cards[c].approved})
        if closing is not None:
            history.append(closing)
        dropped = await self.store.drop_pending(conversation_id)
        log.info("moved on", extra={"conversation": str(conversation_id), "dropped": dropped})
        return closing

    async def _send(
        self,
        info: ConversationInfo,
        text: str,
        meta: TurnMeta | None,
        origin: Origin,
        *,
        background: bool,
        attached: Sequence[ImagePart] = (),
    ) -> AsyncGenerator[ServiceEvent]:
        conversation_id = info.id
        for hook in self._hooks:
            await hook.moved_on(conversation_id)
        history = await self.store.history(conversation_id)
        closing = await self._move_on(conversation_id, history)
        meta = meta or TurnMeta()
        # "/weekly-review …" runs that playbook: its steps come with the message (ADR 0060).
        ran = playbook_run(text, self.playbooks.skills()) if self.playbooks else None
        if ran is not None and origin == "user":
            meta = replace(meta, note=" ".join(n for n in (meta.note, run_note(ran)) if n))
        user = _user_message(text, meta, attached)
        # Spec §3 step 2: what Enzo remembers that this message is about. (The chat is set for
        # this request too, so the recall's log line names it.)
        conversation_var.set(str(conversation_id))
        # Tools that deal in times (reminders) read the user's zone from the turn.
        timezone_var.set(meta.timezone)
        # A helper handed work in this turn gets the user's own words with its brief.
        request_var.set(text if origin in ("user", "schedule", "signin") else None)
        origin_var.set(origin)
        # The user may have edited Memory.md by hand: their edits count before anything is
        # recalled (spec §11.2, §11.3), and the brain hears what was not saved, to tell them.
        edits = await self.memory.read_edits() if self.memory else None
        recalled = await self.memory.recall(text) if self.memory else []
        # A recalled memory that another about the same thing outranks says so (§6.2, §14).
        holds = await self.memory.outranked(recalled) if self.memory else {}
        past = await self._past_chats(text, conversation_id)
        documents = await self._documents(text)
        # The people this message names come with it too (People.md edits read first), within
        # a share of the recall budget; memories and past chats fit in what is left.
        budget = self.router.config.context.recall_tokens
        plan = await self._plan(conversation_id, message=True)
        people_edits, named = await self._people(text, origin, plan)
        people_block = people_note(named, int(budget * SHARE)) if named else None
        # What comes with every message is in the instructions already: not said twice.
        always = await self._always_now()
        memory, past = fit_recall(
            [_snippet(f, holds.get(f.id)) for f in recalled if not in_note(f, always)],
            past,
            budget - (text_tokens(people_block) if people_block else 0),
        )
        notes = [
            *([edits_note(edits)] if edits else []),
            *([people_edits_note(people_edits)] if people_edits else []),
            *([people_block] if people_block else []),
        ]
        if self.goals:  # active goals come with every message (spec §3 step 2, §6.4)
            notes += [n for n in (await self.goals.check_file(),) if n]
            block = goals_note(await self.goals.open(), user_today())
            notes += [block] if block else []
        if self.tracked:  # open tracked items too: closed without being asked (spec §6.4)
            items = tracked_note(await self.tracked.open(), user_today())
            notes += [items] if items else []
        notes += [render_past(past)] if past else []
        notes += [render_documents(documents)] if documents else []
        if self.discretion:  # the user's discretion rules come with every message (§12.5)
            rules = rules_note(await self.discretion.rules.applying(conversation_id))
            notes += [rules] if rules else []
        notes += plan.notes
        for source in self._note_sources:
            noted = await source(conversation_id)
            notes += [noted] if noted else []
        notes += await self._read_message(info, text, history, origin)
        self._developer_at[conversation_id] = developer = self._developer_now()
        prompt = compose_prompt(
            system=self._system,
            developer=_joined(developer, always),
            memory=memory,
            history=repair(history),
            user_message=user,
            notes=notes,
        )
        saved_from = len(prompt) - (2 if closing is not None else 1)
        # A message the user did not type is marked as such: the apps show a scheduled run or a
        # helper's brief for what it is. (The brain sees a user message; its note says who wrote
        # it.)
        marked: tuple[int, Origin] | None = (len(prompt) - 1, origin) if origin != "user" else None
        # What really went into the prompt, after the budget cut: that is what the user is shown.
        return self._start(
            info,
            prompt,
            first_new=saved_from,
            plan=plan,
            marked=marked,
            background=background,
            recalled=(len(prompt) - 1, _recalled(memory, past, recalled, always)),
        )

    async def _read_message(
        self, info: ConversationInfo, text: str, history: list[Message], origin: Origin
    ) -> list[str]:
        """Notes from what reads each new message (the coach). A temporary chat gets none: its
        note says Enzo won't remember it, and no suggestion comes of it (ADR 0065)."""
        if info.temporary:
            return [TEMPORARY_NOTE]
        notes = []
        for read in self._message_notes:
            noted = await read(text, history, origin)
            notes += [noted] if noted else []
        return notes

    async def _people(
        self, text: str, origin: Origin, plan: TurnPlan
    ) -> tuple[PeopleEdits | None, list[Person]]:
        """People.md edits and the people a new message is about, only where they help (ADR
        0040): the user's own message, and a helper's brief, with the people it names. A
        scheduled run, a watch, a report coming back or a workflow step carries no one (nobody
        asked about anyone), and leaves the note about hand edits for the user's next message."""
        if self.people is None:
            return None, []
        if origin == "user":
            return await self.people.read_edits(), await self.people.recall(text)
        if origin == "brief" and plan.tools is None:
            return None, await self.people.recall(text, names_only=True)
        return None, []

    def _attached(self, ids: Sequence[str]) -> list[ImagePart]:
        parts: list[ImagePart] = []
        for found in dict.fromkeys(ids):
            stored = self.images.get(found) if self.images else None
            if stored is None:
                msg = "That image is no longer available. Attach it again."
                raise ImageNotFoundError(msg)
            parts.append(stored.part())
        return parts

    def _check_sees(self, info: ConversationInfo, text: str) -> None:
        """Say before sending when no brain this chat may use can see images (issue #53)."""
        task, _ = classify(self.router.config, [Message.user(text or " ")])
        try:
            self.router.plan(
                task, override=info.brain, affinity=info.routes_as, quiet=True, vision=True
            )
        except NoBrainAvailableError:
            return  # nothing connected at all: the turn says so in its usual words

    async def _past_chats(self, text: str, conversation_id: uuid.UUID) -> list[PastExcerpt]:
        """Turns of other chats this message is about, by meaning only (spec §6.3)."""
        if self.index is None or not self.index.by_meaning:
            return []
        hits = await self.index.find(
            text,
            sources={"turn"},
            limit=PAST_CHATS,
            mode="recall",
            chat=conversation_id,
            other_chats_only=True,
            by_meaning_only=True,
        )
        return [PastExcerpt(h.text, where(h), h.conversation_id) for h in hits]

    async def _documents(self, text: str) -> list[DocumentHint]:
        """Library documents this message is about, by meaning only, named but never quoted:
        their words are outside content (ADR 0047)."""
        if self.index is None or not self.index.by_meaning:
            return []
        hits = await self.index.find(
            text,
            sources={"library"},
            limit=DOCUMENTS * 4,
            mode="recall",
            by_meaning_only=True,
            outside=True,
        )
        hints: dict[int, DocumentHint] = {}
        for h in hits:
            if h.library_id is None or h.shelf is None or h.library_id in hints:
                continue
            title = plain_words(h.shelf.title, TITLE_CHARS)
            hints[h.library_id] = DocumentHint(title, h.shelf.path, h.shelf.location)
        return list(hints.values())[:DOCUMENTS]

    async def resume(
        self, conversation_id: uuid.UUID, *, background: bool = False
    ) -> AsyncGenerator[ServiceEvent]:
        """Continue a paused turn (after an approval decision or an interruption)."""
        info = await self._claim(conversation_id, wait=False)
        try:
            await self._settle_cut(conversation_id, goes_on=True)
            stored = await self.store.history(conversation_id)
            # Who wrote the message this turn answers, as when it started (ADR 0042).
            last = max((i for i, m in enumerate(stored) if m.role == "user"), default=None)
            origins = await self.store.origins(conversation_id)
            origin_var.set(origins.get(last, "user") if last is not None else None)
            # And in the user's zone, as when it started: an approved tool runs now (PR #103).
            timezone_var.set(_zone_of(stored[last]) if last is not None else None)
            history = repair(self._restored(conversation_id, stored))
            # After a restart the snapshot is gone: the instructions as they read now.
            at = self._developer_at
            developer = at[conversation_id] if conversation_id in at else self._developer_now()
            prompt = compose_prompt(
                system=self._system,
                # Never from before: a fact forgotten while the turn waited is gone.
                developer=_joined(developer, await self._always_now()),
                memory=[],
                history=history,
                user_message=None,
            )
            plan = await self._plan(conversation_id, message=False)
            return self._start(
                info, prompt, first_new=len(prompt), plan=plan, background=background
            )
        finally:
            self._claimed.discard(conversation_id)

    async def recover(self, picked_up: Collection[uuid.UUID] = ()) -> dict[uuid.UUID, str]:
        """At a start: settle every turn that was going when Enzo closed (ADR 0116), before
        anything else runs. ``picked_up``: chats whose turn someone goes on with (helpers).
        Returns, by chat, what to tell the user of actions nobody knows the end of."""
        unsure: dict[uuid.UUID, str] = {}
        for chat in await self.store.cut_off():
            try:
                left = await self.store.unfinished(chat)
                if found := await self._settle(chat, left, goes_on=chat in picked_up):
                    unsure[chat] = unsure_words(found)
            except Exception:  # one chat must never keep Enzo from starting
                log.exception("turn.recover_failed", extra={"conversation": str(chat)})
        return unsure

    async def _settle_cut(self, conversation_id: uuid.UUID, *, goes_on: bool = False) -> None:
        """The same for one chat, when its last turn broke off and Enzo did not close (its save
        failed). The chat is claimed: no turn runs here."""
        left = await self.store.unfinished(conversation_id)
        if left.running or left.started:
            await self._settle(conversation_id, left, goes_on=goes_on)

    async def _settle_failed(self, conversation_id: uuid.UUID) -> None:
        """The same as soon as a turn breaks off, so the chat says what is not known."""
        try:
            await self._settle_cut(conversation_id)
        except Exception:  # what broke the turn may be the database: the next message settles it
            log.exception("turn.settle_failed")

    async def _settle(
        self, conversation_id: uuid.UUID, left: Unfinished, *, goes_on: bool
    ) -> tuple[str, ...]:
        settled = settle(
            await self.store.history(conversation_id),
            left,
            await self.store.cards(conversation_id),
            goes_on=goes_on,
        )
        await self.store.save_turn(
            conversation_id, messages=settled.messages, tool_outcomes=settled.outcomes
        )
        log.warning(
            "turn.cut_off",
            extra={
                "conversation": str(conversation_id),
                "started": len(left.started),
                "unsure": len(settled.unsure),
            },
        )
        return settled.unsure

    async def fork(self, conversation_id: uuid.UUID, turns: int | None = None) -> uuid.UUID:
        """A new chat that starts as this one did up to ``turns`` turns (EZ-13, ADR 0063).
        Never while a turn runs or waits here: the copy would miss its end."""
        await self.require(conversation_id)
        if self.busy(conversation_id):
            raise TurnInProgressError(str(conversation_id))
        outputs, made = self.outputs, list[uuid.UUID]()

        def copy(to: uuid.UUID, ids: set[str]) -> None:
            made.append(to)  # first: a copy cut short is removed too
            if outputs:
                outputs.copy_chat(conversation_id, to, ids)

        await self._settle_cut(conversation_id)
        try:
            forked = await self.store.fork(conversation_id, turns, copy=copy)
        except BaseException:  # the fork was not saved (a full disk): neither are its texts
            for to in made:
                if outputs:
                    outputs.drop_chat(to)
            raise
        log.info("chat.forked", extra={"conversation": str(conversation_id), "fork": str(forked)})
        return forked

    async def stop(self, conversation_id: uuid.UUID) -> bool:
        """Ask the running turn to stop (#46), and end what it left running (the browser).
        What already streamed is kept. False: nothing was running."""
        stop = self._stops.get(conversation_id)
        if stop is not None:
            stop.set()
        stopped = [await hook.stop(conversation_id) for hook in self._hooks]
        return stop is not None or any(stopped)

    def stop_between_steps(self, conversation_id: uuid.UUID) -> bool:
        """Stop the running turn, but never in the middle of a step: a step that already started
        (an approved action) finishes, and the turn stops before anything else starts. False:
        nothing was running."""
        stop = self._stops.get(conversation_id)
        if stop is None:
            return False
        if self._acting.get(conversation_id):
            self._gentle.add(conversation_id)
        else:
            stop.set()
        return True

    async def finished(self, conversation_id: uuid.UUID, within: float) -> bool:
        """Whether nothing goes on in the chat, waiting up to ``within`` seconds: its turn has
        ended, and how it ended is written down."""
        tasks = {task for task, chat in self._turns.items() if chat == conversation_id}
        if not tasks:
            return True
        _, going_on = await asyncio.wait(tasks, timeout=within)
        return not going_on

    async def cancel(self, conversation_id: uuid.UUID) -> None:
        """End a running turn on the spot, saving nothing more (the gateway is shutting down).
        What it saved step by step stays, so it can pick up from there after a restart."""
        task = self._running.get(conversation_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def close(self) -> None:
        """Shutting down: turns end where they are, with every word said so far kept, and the
        next start settles them (``recover``). One that had ended is written down to its end.
        Whoever closes sets the limit: cut by it, the log names the chats it did not get to."""
        chats = set(self._turns.values())
        try:
            for words in list(self._saying.values()):
                await words.keep()
            for chat in list(self._running):
                await self.cancel(chat)
            await asyncio.gather(*self._turns, return_exceptions=True)
        except asyncio.CancelledError:
            log.error("turn.not_saved", extra={"conversations": sorted(map(str, chats))})
            raise

    def running(self, conversation_id: uuid.UUID) -> bool:
        return conversation_id in self._running or conversation_id in self._claimed

    def working(self) -> int:
        """In how many chats a turn runs (a reply, a scheduled run, a helper) or a message waits
        to start one: while any does, it is not a time to stop."""
        waiting = {chat for chat, n in self._waiting.items() if n > 0}
        return len(self._running.keys() | self._claimed | waiting)

    def busy(self, conversation_id: uuid.UUID) -> bool:
        """A turn runs, or the user's message waits to start one: Enzo starts nothing here."""
        return self.running(conversation_id) or self._waiting[conversation_id] > 0

    async def pending_approvals(self, conversation_id: uuid.UUID) -> list[ApprovalRow]:
        """Approvals waiting for the user right now: open ones for the calls the chat ends with.
        Older unanswered rows (from before #39 was fixed) are not shown."""
        history = await self.store.history(conversation_id)
        waiting = {c.id for c in open_calls(history)}
        rows = await self.store.pending_approvals(conversation_id)
        return [r for r in rows if r.call_id in waiting]

    async def decide(
        self,
        conversation_id: uuid.UUID,
        approval_id: str,
        *,
        approved: bool,
        session: bool = False,
    ) -> Grant | None:
        """Record the user's answer to a card. ``session``: "Approve for this session" (ADR
        0049): the same kind of action in this chat runs without a card from now on, until
        revoked, the chat is deleted or the gateway stops. Returns that rule.
        Raises ``ApprovalError`` for an unknown or decided card, or one that asks every time."""
        row = await self.store.decide(
            conversation_id, approval_id, approved=approved, scope="session" if session else "once"
        )
        if not session or row.session is None or "key" not in row.session:
            return None
        rule = SessionRule(key=row.session["key"], words=row.session["words"])
        return self.grants.add(conversation_id, rule, tool=row.tool, approval=row.id)

    async def wait_idle(self, conversation_id: uuid.UUID) -> None:
        task = self._running.get(conversation_id)
        if task is not None:
            await asyncio.shield(task)

    async def _claim(self, conversation_id: uuid.UUID, *, wait: bool) -> ConversationInfo:
        """Reserve the chat for one new turn, before anything else awaits: two messages sent at
        the same moment must never both start a turn (the second gets TurnInProgressError).
        ``wait``: a turn Enzo started on its own is waited for instead."""
        info = await self.require(conversation_id)
        while (
            wait
            and conversation_id in self._background
            and (task := self._running.get(conversation_id)) is not None
        ):
            self._waiting[conversation_id] += 1
            try:
                await asyncio.wait({task})
            finally:
                self._waiting[conversation_id] -= 1
        if self.running(conversation_id):
            raise TurnInProgressError(str(conversation_id))
        self._claimed.add(conversation_id)
        # A temporary chat is fresh again before its reply starts, so expiry never deletes it
        # under the reply (ADR 0065); if it expired a moment ago, it is gone. Whatever stops
        # this (gone, a database error, a cancel) frees the chat again.
        try:
            if info.temporary and not await self.store.touch_temporary(conversation_id):
                raise ConversationNotFoundError(str(conversation_id))
        except BaseException:
            self._claimed.discard(conversation_id)
            raise
        return info

    async def _plan(self, conversation_id: uuid.UUID, *, message: bool) -> TurnPlan:
        if self.planner is None:
            return TurnPlan()
        return await self.planner.plan(conversation_id, message=message)

    def _start(
        self,
        info: ConversationInfo,
        prompt: list[Message],
        *,
        first_new: int,
        plan: TurnPlan,
        marked: tuple[int, Origin] | None = None,
        background: bool = False,
        recalled: tuple[int, Recalled] | None = None,
    ) -> AsyncGenerator[ServiceEvent]:
        queue: asyncio.Queue[ServiceEvent | object] = asyncio.Queue()
        stop = asyncio.Event()
        saved = _Saved(messages=first_new, marked=marked, recalled=recalled)
        task = asyncio.create_task(self._drive(info, prompt, saved, queue, stop, plan))
        self._running[info.id] = task
        self._turns[task] = info.id
        task.add_done_callback(lambda done: self._turns.pop(done, None))
        self._stops[info.id] = stop
        if background:
            self._background.add(info.id)
        task.add_done_callback(lambda done: self._release(info.id, done))
        return _drain(queue)

    def _acted(self, conversation_id: uuid.UUID, event: object) -> None:
        """Count the steps running now; a gentle stop waits for the last to finish."""
        if isinstance(event, ToolStarted):
            self._acting[conversation_id] = self._acting.get(conversation_id, 0) + 1
        elif isinstance(event, ToolFinished):
            left = max(self._acting.get(conversation_id, 0) - 1, 0)
            self._acting[conversation_id] = left
            if (
                not left
                and conversation_id in self._gentle
                and (stop := self._stops.get(conversation_id))
            ):
                stop.set()

    def _release(self, conversation_id: uuid.UUID, task: "asyncio.Task[Any] | None") -> None:
        """The turn is over: the chat is free (a newer turn's entry is never touched)."""
        if task is not None and self._running.get(conversation_id) is task:
            self._running.pop(conversation_id, None)
            self._stops.pop(conversation_id, None)
            self._saying.pop(conversation_id, None)
            self._background.discard(conversation_id)
            self._acting.pop(conversation_id, None)
            self._gentle.discard(conversation_id)

    async def _drive(
        self,
        info: ConversationInfo,
        prompt: list[Message],
        saved: _Saved,
        queue: asyncio.Queue[ServiceEvent | object],
        stop: asyncio.Event,
        plan: TurnPlan,
    ) -> None:
        # Every log line of this run, and its ledger rows, carry these (#48).
        turn_id = new_turn_id()
        conversation_var.set(str(info.id))
        turn_var.set(turn_id)
        # A discretion rule is saved only from the user's own words in this message (ADR 0029).
        said = next(reversed(list(user_words(prompt))), None)
        said_var.set(said)
        # Tools tell the chat what they are doing outside it (the browser sign, ADR 0027).
        notice_var.set(queue.put_nowait)
        began = time.perf_counter()
        done: TurnOutcome | None = None
        try:
            window = await self._window(info.id)
            task = self._classified(prompt, resume=saved.messages == len(prompt))
            # The message is kept before any work starts (ADR 0116).
            await self._save(info.id, saved, prompt, turn_id=turn_id, running=True)
            words = self._saying[info.id] = _Said(self.store, info.id)

            async def keep(progress: Progress, starting: Sequence[Starting] = ()) -> None:
                await self._save(
                    info.id,
                    saved,
                    progress.messages,
                    calls=progress.brain_calls,
                    tools=progress.tool_outcomes,
                    compactions=window.made,
                    turn_id=turn_id,
                    starting=starting,
                    running=True,
                )
                words.saved()

            async def checkpoint(progress: Progress) -> None:
                """A step finished: keep it, so a crash loses no more than the next one."""
                try:
                    await keep(progress)
                    if self.planner is not None:
                        await self.planner.step_saved(info.id)
                except Exception:  # the turn goes on; its end saves everything
                    log.exception("turn.checkpoint_failed")

            async for event in run_turn(
                self.router,
                self._tools_for(plan, info),
                prompt,
                task=task,
                decisions=await self.store.decisions(info.id),
                override=info.brain,
                affinity=info.routes_as,
                max_steps=plan.max_steps or self._max_steps,
                max_output_tokens=self.router.config.context.reply_tokens,
                stop=stop,
                window=window,
                privacy=self.discretion,
                declined=await self.store.declined_calls(info.id),
                checkpoint=checkpoint,
                before_calls=keep,  # if it fails, nothing runs
                granted=None
                if _turn_device(prompt) == SCRIPT_DEVICE
                else self.grants.keys(info.id),
            ):
                await self._on_record(info.id, event)  # a call a session rule lets through
                if isinstance(event, TextDelta):
                    await words.more(event.text)
                if isinstance(event, TurnDone):
                    # Persist, and end what the turn had running, before telling the client.
                    o = event.outcome
                    await self._save(
                        info.id,
                        saved,
                        o.messages,
                        calls=o.brain_calls,
                        tools=o.tool_outcomes,
                        compactions=window.made,
                        pending=o.pending,
                        turn_id=turn_id,
                    )
                    _log_end(o, began)
                    done = o
                    await self._ended(info.id, o.stop, o, said or "")
                queue.put_nowait(event)
        except Exception as exc:  # report, never leave the client hanging
            log.exception("turn.failed", extra={"ms": round((time.perf_counter() - began) * 1000)})
            queue.put_nowait(
                TurnFailed(disk.FULL if disk.is_full(exc) else f"{type(exc).__name__}: {exc}")
            )
            await self._settle_failed(info.id)
            raise
        finally:
            if done is None:  # crashed or cancelled: nothing it started may outlive it
                await self._ended(info.id, None)
            queue.put_nowait(_END)
            # The chat is free before the planner hears: it may start the next turn here.
            self._release(info.id, asyncio.current_task())
            if self.planner is not None:
                try:
                    await self.planner.turn_done(info.id, plan, done)
                except Exception:  # a planner must never break the turn that ended
                    log.exception("turn planner failed")

    def _classified(self, prompt: list[Message], *, resume: bool) -> TaskKind:
        task, why = classify(self.router.config, prompt)
        log.info(
            "turn.start",
            extra={"task": task, "why": why, "messages": len(prompt), "resume": resume},
        )
        return task

    async def _window(self, conversation_id: uuid.UUID) -> ContextWindow:
        summaries = await self.store.compactions(conversation_id)
        return ContextWindow(
            self.router,
            self.counter,
            record=summaries[-1] if summaries else None,
            store=self.outputs,
            tools=self.registry.all(),
        )

    async def _on_record(self, conversation_id: uuid.UUID, event: AgentEvent) -> None:
        """A call the user's session rule lets through is on record before it runs (ADR 0049).
        Every event also counts the steps running now (``stop_between_steps``)."""
        self._acted(conversation_id, event)
        if not isinstance(event, SessionApproved):
            return
        request = event.request
        rule = request.session
        grant = self.grants.get(conversation_id, rule.key) if rule else None
        if grant is None:  # the loop only lets a call through on a rule this chat holds
            msg = "a call ran on a session rule this chat does not hold"
            raise ApprovalError(msg)
        await self.store.approved_by_rule(conversation_id, request, granted_by=grant.approval)
        log.info(
            "approval.session_used",
            extra={"grant": grant.id, "tool": request.tool, "approval": request.id},
        )

    def _tools_for(self, plan: TurnPlan, info: ConversationInfo) -> ToolRegistry:
        """A workflow step may use only its own tools (ADR 0032): any other call never runs. A
        temporary chat is never offered a tool that keeps something from it (ADR 0065)."""
        tools = (
            self.registry if plan.tools is None else self.registry.only(plan.tools, ask=plan.ask)
        )
        if info.kind == "external":
            tools = tools.without({"search_notes"})
        return tools.without(TEMPORARY_NEVER) if info.temporary else tools

    async def _ended(
        self,
        conversation_id: uuid.UUID,
        stop: StopReason | None,
        outcome: TurnOutcome | None = None,
        said: str = "",
    ) -> None:
        if stop != "approval_pending":  # the turn is over: what it was not to keep goes
            self._live.pop(conversation_id, None)
        for hook in self._hooks:
            try:
                await hook.turn_ended(conversation_id, stop)
            except Exception:  # a hook must never keep the turn from ending
                log.exception("turn hook failed")
        if outcome is None:
            return
        for listener in self._finished:
            try:
                listener(conversation_id, said, origin_var.get(), outcome)
            except Exception:  # a listener must never keep the turn from ending
                log.exception("turn listener failed")

    async def _save(  # noqa: PLR0913 - one save's parts, keyword-only
        self,
        conversation_id: uuid.UUID,
        saved: _Saved,
        messages: Sequence[Message],
        *,
        calls: Sequence[CallRecord] = (),
        tools: Sequence[ToolOutcome] = (),
        compactions: Sequence[Compaction] = (),
        pending: Sequence[ApprovalRequest] = (),
        starting: Sequence[Starting] = (),
        running: bool = False,
        turn_id: str,
    ) -> None:
        """Save what is new since this turn's last save. ``running``: the turn goes on."""
        marked, used = saved.marked, saved.recalled
        new = len(messages) - saved.messages
        await self.store.save_turn(
            conversation_id,
            messages=[self._kept(conversation_id, m) for m in messages[saved.messages :]],
            brain_calls=calls[saved.calls :],
            tool_outcomes=[self._kept_outcome(o) for o in tools[saved.tools :]],
            pending=pending,
            turn_id=turn_id,
            # Which saved message someone other than the user wrote (counted within this save).
            marked=None if marked is None else (marked[0] - saved.messages, marked[1]),
            recalled=None if used is None else (used[0] - saved.messages, used[1]),
            compactions=compactions[saved.compactions :],
            starting=starting,
            running=running,
        )
        saved.messages, saved.calls, saved.tools = len(messages), len(calls), len(tools)
        saved.compactions, saved.marked, saved.recalled = len(compactions), None, None
        if self.memory is not None:  # a memory forgotten while this turn ran leaves its save
            await self.memory.tidy(conversation_id, new)
        if self.people is not None:  # and so does a person or fact forgotten meanwhile
            await self.people.tidy(conversation_id, new)
        if self.index is not None and not running:  # searchable once it is whole
            self.index.wake()

    def unstored(self) -> Mapping[str, str]:
        """Tools whose results are never kept: every one the registry ever held, so a connector
        removed mid-turn still has its results left out."""
        return self.registry.unstored()

    def _kept(self, conversation_id: uuid.UUID, message: Message) -> Message:
        """``message`` as it is saved: a result that may never be kept becomes its stub, and
        the whole of it stays in memory for this turn (ADR 0080)."""
        labels = self.unstored()
        parts = list(message.parts)
        for i, part in enumerate(parts):
            if isinstance(part, ToolResult) and part.name in labels and _content(part):
                self._live.setdefault(conversation_id, {})[part.call_id] = part
                parts[i] = stub(part, labels[part.name])
        return (
            message
            if parts == list(message.parts)
            else message.model_copy(update={"parts": tuple(parts)})
        )

    def _kept_outcome(self, outcome: ToolOutcome) -> ToolOutcome:
        """The ledger keeps a stub too: the call, its status and time, never the result."""
        label = self.unstored().get(outcome.call.name)
        if label is None or not _content(outcome.result):
            return outcome
        return replace(outcome, result=stub(outcome.result, label))

    def _restored(self, conversation_id: uuid.UUID, stored: list[Message]) -> list[Message]:
        """A paused turn's saved messages with the results held in memory put back: the brain
        goes on with exactly what it saw (after a restart, it sees the stub)."""
        live = self._live.get(conversation_id)
        if not live:
            return stored
        out: list[Message] = []
        for m in stored:
            parts = tuple(
                live.get(p.call_id, p) if isinstance(p, ToolResult) and is_stub(p) else p
                for p in m.parts
            )
            out.append(m if parts == m.parts else m.model_copy(update={"parts": parts}))
        return out


def _content(result: ToolResult) -> bool:
    """A result that holds the service's content: not a stub, not an error (its words)."""
    return not result.is_error and not is_stub(result)


def _log_end(outcome: TurnOutcome, began: float) -> None:
    for request in outcome.pending:
        log.info("approval.wait", extra={"tool": request.tool, "approval": request.id})
    log.info(
        "turn.end",
        extra={
            "stop": outcome.stop,
            "steps": outcome.steps,
            "calls": len(outcome.brain_calls),
            "tools": len(outcome.tool_outcomes),
            "ms": round((time.perf_counter() - began) * 1000),
            **({"failure": outcome.failure} if outcome.failure else {}),
        },
    )


async def _drain(queue: "asyncio.Queue[ServiceEvent | object]") -> AsyncGenerator[ServiceEvent]:
    while (item := await queue.get()) is not _END:
        yield item  # type: ignore[misc]  # everything but the sentinel is a ServiceEvent


def edits_note(edits: FileEdits) -> str:
    """What the brain is told about the user's hand edits of Memory.md, to pass on."""
    counts = ((edits.changed, "changed"), (edits.added, "added"), (edits.removed, "removed"))
    done = [f"{n} {what}" for n, what in counts if n]
    note = "Memory.md was edited by hand since the last message"
    if done:
        note += f" ({', '.join(done)}): the memory that comes with this message is current."
    else:
        note += "."
    if edits.notes:
        notes = " ".join(n.removeprefix("> ") for n in edits.notes)
        note += (
            f" Enzo's notes on it: {notes} In your reply, tell the user plainly what was not "
            "saved and why."
        )
    return note


def _joined(*parts: str | None) -> str | None:
    return "\n\n".join(p for p in parts if p) or None


def _recalled(
    memory: Sequence[MemorySnippet],
    past: Sequence[PastExcerpt],
    about: Sequence[Fact] = (),
    always: str | None = None,
) -> Recalled:
    """The memories and chats left in the prompt, by id (ADR 0084): also those the message was
    ``about`` that come with every message anyway."""
    standing = [f.id for f in about if in_note(f, always)]
    return Recalled(
        (*standing, *(m.id for m in memory if m.id is not None)),
        tuple(dict.fromkeys(e.conversation_id for e in past if e.conversation_id)),
    )


def _snippet(fact: Fact, outranked_by: int | None = None) -> MemorySnippet:
    if fact.edited_by_hand:
        who = "the user edited it by hand in Memory.md"
    elif fact.imported_from:  # ADR 0064
        who = f"imported from {fact.imported_from} (another assistant's words; the user ticked it)"
    else:
        who = "the user said it" if fact.said_by == "user" else "Enzo inferred it"
    where = f" in “{fact.chat}”" if fact.chat else ""
    text = f"{fact.about}: {fact.text}" if fact.about else fact.text
    return MemorySnippet(text, f"{who}{where}", fact.learned_at.date(), fact.id, outranked_by)


_ZONE = re.compile(r"; timezone: ([^;\]]+); device: ")
_SENT = re.compile(r"\[sent ([^;\]]+); timezone: ")
_DEVICE = re.compile(r"^\[sent [^;\]]+; timezone: [^;\]]+; device: ([^;\]]+)\](?: |$)")
#: How many recently saved messages are weighed: turns that overlap are a handful at most.
_RECENT = 20


async def typed_zone(store: Store) -> str | None:
    """The zone the user's newest message was sent from (quiet hours, ADR 0071). A turn is
    saved when its reply ends, so a long reply can save an older message after a newer one:
    the one sent last counts, and among the same send time the one saved last."""
    newest: tuple[datetime, int, Message] | None = None
    for n, message in enumerate(await store.last_typed(_RECENT)):
        sent = _sent_at(message)
        if sent is not None and (newest is None or (sent, -n) > newest[:2]):
            newest = (sent, -n, message)
    return _zone_of(newest[2]) if newest is not None else None


def _sent_at(message: Message) -> datetime | None:
    """When a user message was received, read back from its context (`_user_message`)."""
    context = context_part(message)
    found = _SENT.search(context) if context is not None else None
    try:
        return datetime.fromisoformat(found.group(1)) if found else None
    except ValueError:
        return None


def _zone_of(message: Message) -> str | None:
    """The zone a user message was sent from, read back from its context (`_user_message`)."""
    context = context_part(message)
    found = _ZONE.search(context) if context is not None else None
    return found.group(1) if found and found.group(1) != "unknown" else None


def _turn_device(prompt: Sequence[Message]) -> str | None:
    last_user = next((m for m in reversed(prompt) if m.role == "user"), None)
    context = context_part(last_user) if last_user is not None else None
    found = _DEVICE.match(context) if context is not None else None
    return found.group(1) if found and found.group(1) != "unknown" else None


def _safe_meta(value: str | None) -> str:
    cleaned = re.sub(r"[;\[\]]", " ", value).strip() if value else ""
    return cleaned or "unknown"


def _user_message(text: str, meta: TurnMeta, images: Sequence[ImagePart] = ()) -> Message:
    """The message plus its context, kept in the user's turn so the cached prefix stays stable.
    The user's words come first, then their images, then the context. The time is in the user's
    zone, with its offset: in UTC, "tomorrow" at 20:30 in California read as a day too late."""
    when = meta.received_at.astimezone(zone(meta.timezone)).isoformat(timespec="seconds")
    context = (
        f"[sent {when}; timezone: {_safe_meta(meta.timezone)}; device: {_safe_meta(meta.device)}]"
    )
    if meta.note:
        context += f" {meta.note}"
    return Message(role="user", parts=(TextPart(text=text), *images, TextPart(text=context)))
