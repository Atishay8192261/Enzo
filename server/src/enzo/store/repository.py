"""The store: transcripts, call ledgers and approval records in Postgres (spec §11.2)."""

import json
import uuid
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from sqlalchemy import (
    ColumnElement,
    String,
    Text,
    cast,
    delete,
    exists,
    func,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import InstrumentedAttribute

from enzo.agent.approvals import ApprovalRequest
from enzo.agent.history import NEVER_ANSWERED, close_open_calls, open_calls
from enzo.agent.unfinished import Card, Starting, Unfinished
from enzo.brain.models import Message, TextPart
from enzo.brain.router import CallRecord
from enzo.compaction import Compaction, Summary
from enzo.images.store import named_in
from enzo.store.schema import (
    ApprovalRow,
    Base,
    BrainCallRow,
    CompactionRow,
    Conversation,
    DiscretionRuleRow,
    HelperRow,
    HookRow,
    JobRow,
    MediaGenerationRow,
    MessageRow,
    PanelRow,
    PendingRemovalRow,
    ReplyRecallRow,
    StartedCallRow,
    ToolCallRow,
    WorkflowRunRow,
    WorkflowStepRow,
)
from enzo.store.turns import Ended, go_on_after, join_turn, keep_turn
from enzo.tools.registry import ToolOutcome
from enzo.tools.stored import IDS

type ConversationKind = Literal["main", "side", "external"]


@dataclass(frozen=True, slots=True)
class Recalled:
    """What recall put in a prompt, by id (ADR 0084): memory numbers and earlier chats."""

    memories: tuple[int, ...] = ()
    chats: tuple[uuid.UUID, ...] = ()


class ApprovalError(Exception):
    """An approval decision that is unknown or would overwrite an earlier decision."""


class ApprovalAlreadyRecordedError(ApprovalError):
    """This exact user decision already exists in the approval ledger."""


@dataclass(frozen=True, slots=True)
class ConversationInfo:
    id: uuid.UUID
    kind: ConversationKind
    title: str | None
    brain: str | None
    created_at: datetime
    #: The user's main chat (ADR 0059).
    pinned: bool = False
    #: Set on a fork: the chat it came from (ADR 0063).
    affinity: str | None = None
    #: Enzo learns nothing from it and deletes it later (ADR 0065).
    temporary: bool = False

    @property
    def routes_as(self) -> str:
        """What the router keeps this chat with one provider by (ADR 0010)."""
        return self.affinity or str(self.id)


@dataclass(frozen=True, slots=True)
class SpentCall:
    """A brain call for the spending view, with the chat it was made in."""

    call: BrainCallRow
    chat: uuid.UUID | None
    title: str | None
    #: The chat was started by Enzo (a scheduled task, a watch, a helper), not by the user.
    by_enzo: bool
    #: The chat is gone or in the trash: never shown by its name again.
    deleted: bool = False
    #: A temporary chat (ADR 0065): what it spent counts, but it is never listed by name.
    temporary: bool = False


@dataclass(frozen=True, slots=True)
class ChatSummary:
    """One chat in the list of past chats (#38)."""

    id: uuid.UUID
    title: str | None
    brain: str | None
    created_at: datetime
    #: When its last message was saved.
    last_active: datetime
    #: The user's messages in it.
    messages: int
    #: The user's main chat (ADR 0059): first in the list, even before its first message.
    pinned: bool = False
    #: When it was moved to the trash (only in the trash list).
    trashed_at: datetime | None = None


#: A chat's title: the first line of its first message, cut to this many characters.
TITLE_CHARS = 60
#: The main chat's name when Enzo makes it.
MAIN_TITLE = "Main chat"
#: Added to a forked chat's title (EZ-13).
FORK_MARK = " (fork)"


def title_from(text: str) -> str | None:
    """The first non-empty line of a message, as one plain line."""
    for line in text.splitlines():
        words = " ".join("".join(c if c.isprintable() else " " for c in line).split())
        if words:
            return words if len(words) <= TITLE_CHARS else f"{words[: TITLE_CHARS - 1]}…"
    return None


#: Every text column that can name a picture by its id, checked before a deleted chat's picture
#: goes (security review, 2026-12-23: one named only in a scheduled task was removed). Each text
#: column is here or in ``NO_PICTURE``: a test fails when a new one is in neither.
PICTURE_TEXT: frozenset[str] = frozenset(
    {
        "approvals.arguments",
        "approvals.detail",
        "approvals.summary",
        "brain_calls.error",
        "chunks.text",
        "compactions.summary",
        "conversations.reply_so_far",
        "conversations.title",
        "discretion_rules.quote",
        "discretion_rules.text",
        "discretion_rules.words",
        "goal_events.basis",
        "goal_events.change",
        "goal_events.evidence",
        "goal_steps.text",
        "goals.title",
        "helper_notices.text",
        "helpers.ask",
        "helpers.brief",
        "helpers.report",
        "helpers.request",
        "helpers.title",
        "hook_events.after",
        "hook_events.before",
        "hook_events.text",
        "hooks.dry_shown",
        "hooks.dry_value",
        "hooks.instruction",
        "hooks.last_error",
        "hooks.shown",
        "hooks.value",
        "ideas.text",
        "ideas.why",
        "job_runs.text",
        "jobs.stop_when",
        "jobs.text",
        "library_items.text",
        "library_items.title",
        "media_generations.error",
        "media_generations.image_id",
        "media_generations.prompt",
        "media_generations.revised_prompt",
        "memories.about",
        "memories.text",
        "messages.body",
        "note_files.text",
        "panels.blocks",
        "panels.prompt",
        "panels.reason",
        "panels.title",
        "people.name",
        "person_aliases.alias",
        "person_facts.text",
        "started_calls.words",
        "tool_calls.arguments_json",
        "tool_calls.label",
        "tool_calls.result",
        "tracked_events.basis",
        "tracked_events.change",
        "tracked_events.detail",
        "tracked_events.evidence",
        "tracked_items.remains",
        "tracked_items.title",
        "turns.body",
        "voice_notes.error",
        "workflow_notices.result",
        "workflow_notices.text",
        "workflow_runs.definition",
        "workflow_runs.error",
        "workflow_runs.inputs",
        "workflow_runs.result",
        "workflow_runs.title",
        "workflow_steps.ask",
        "workflow_steps.input",
        "workflow_steps.item",
        "workflow_steps.output",
        "workflow_steps.title",
    }
)
#: Text columns that never hold a picture's id: ids, kinds, states, names of models and tools,
#: digests, file paths, time zones. ``pending_removals.target`` is the list itself.
NO_PICTURE: frozenset[str] = frozenset(
    {
        *(f"approvals.{c}" for c in ("id", "tool", "call_id", "privacy", "session", "scope")),
        "approvals.granted_by",
        *(
            f"brain_calls.{c}"
            for c in ("brain", "provider", "model", "task", "outcome", "fallback_from")
        ),
        "brain_calls.billing",
        "brain_calls.turn_id",
        *(f"chunks.{c}" for c in ("source", "key", "stored_id", "digest", "model")),
        "compactions.brain",
        "compactions.turn_id",
        *(f"conversations.{c}" for c in ("kind", "brain", "affinity")),
        "discretion_rules.kinds",
        "discretion_rules.turn_id",
        "goal_events.source",
        "goal_events.turn_id",
        *(f"goals.{c}" for c in ("status", "path", "turn_id")),
        "helper_notices.kind",
        *(f"helpers.{c}" for c in ("status", "stopped_by", "turn_id", "tools")),
        *(f"hook_events.{c}" for c in ("kind", "state", "outcome")),
        *(f"hooks.{c}" for c in ("what", "source", "target", "scope", "rule", "match", "status")),
        *(f"hooks.{c}" for c in ("stop_reason", "timezone", "turn_id")),
        *(f"ideas.{c}" for c in ("source", "ask", "status")),
        "job_runs.outcome",
        *(f"jobs.{c}" for c in ("kind", "turn_id", "timezone", "repeat", "status")),
        *(f"library_items.{c}" for c in ("path", "kind", "origin", "file_digest", "file_stamp")),
        "mail_pickups.thread_id",
        *(
            f"media_generations.{c}"
            for c in ("turn_id", "kind", "maker", "provider", "model", "outcome", "path")
        ),
        *(
            f"memories.{c}"
            for c in ("kind", "said_by", "status", "turn_id", "imported_from", "always")
        ),
        "messages.role",
        "messages.origin",
        *(f"note_files.{c}" for c in ("path", "file_stamp", "file_digest")),
        "note_folders.path",
        *(f"panels.{c}" for c in ("icon", "every", "state", "preview_token")),
        "pending_removals.kind",
        "pending_removals.target",
        "people.turn_id",
        "person_aliases.turn_id",
        *(f"person_facts.{c}" for c in ("kind", "said_by", "imported_from", "status", "turn_id")),
        "projects.path",
        "projects.name",
        "started_calls.approval_id",
        "started_calls.call_id",
        *(f"tool_calls.{c}" for c in ("call_id", "tool", "status", "turn_id")),
        "tracked_events.source",
        "tracked_events.turn_id",
        *(f"tracked_items.{c}" for c in ("kind", "status", "path", "turn_id")),
        *(f"turns.{c}" for c in ("origin", "state", "digest")),
        *(f"voice_notes.{c}" for c in ("provider", "model", "outcome")),
        "workflow_notices.kind",
        *(
            f"workflow_runs.{c}"
            for c in ("workflow", "fingerprint", "started_by", "status", "stopped_by", "turn_id")
        ),
        *(f"workflow_steps.{c}" for c in ("step", "status", "tools", "brains", "models")),
    }
)


def _picture_text() -> list[ColumnElement[str]]:
    """``PICTURE_TEXT`` as columns, as text: JSON columns are matched in their text form."""
    out: list[ColumnElement[str]] = []
    for name in sorted(PICTURE_TEXT):
        table, column = name.split(".")
        col = Base.metadata.tables[table].c[column]
        out.append(col if isinstance(col.type, Text | String) else cast(col, Text))
    return out


class Store:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    @classmethod
    def from_url(cls, url: str) -> "Store":
        # The statement's values stay out of its errors: they are logged with their traceback, and
        # a message's words would be in them.
        return cls(create_async_engine(url, pool_pre_ping=True, hide_parameters=True))

    async def close(self) -> None:
        await self.engine.dispose()

    async def create_conversation(
        self,
        kind: ConversationKind = "main",
        title: str | None = None,
        brain: str | None = None,
        *,
        temporary: bool = False,
    ) -> uuid.UUID:
        async with self._sessions.begin() as session:
            row = Conversation(kind=kind, title=title, brain=brain, temporary=temporary)
            session.add(row)
            await session.flush()
            return row.id

    async def conversation(self, conversation_id: uuid.UUID) -> ConversationInfo | None:
        async with self._sessions() as session:
            row = await session.get(Conversation, conversation_id)
        if row is None:
            return None
        kind: ConversationKind = row.kind  # type: ignore[assignment]  # enforced by a CHECK
        return ConversationInfo(
            row.id,
            kind,
            row.title,
            row.brain,
            row.created_at,
            row.pinned,
            row.affinity,
            row.temporary,
        )

    async def last_user_chat(self) -> uuid.UUID | None:
        """The most recently active visible ordinary user chat (EZ-14, ADR 0075): not in the
        trash, not temporary, not external, not a helper, scheduled task or watch chat, and with
        at least one message started by the user."""
        user_messages = func.count(MessageRow.id).filter(
            MessageRow.role == "user", MessageRow.origin == "user"
        )
        last_at = func.max(MessageRow.created_at)
        last_id = func.max(MessageRow.id)
        query = (
            select(Conversation.id)
            .join(MessageRow, MessageRow.conversation_id == Conversation.id)
            .where(
                Conversation.archived_at.is_(None),
                ~Conversation.temporary,
                Conversation.kind.in_(("main", "side")),
                ~exists(select(1).where(HelperRow.chat_id == Conversation.id)),
                ~exists(select(1).where(JobRow.chat_id == Conversation.id)),
                ~exists(select(1).where(HookRow.chat_id == Conversation.id)),
                ~exists(select(1).where(PanelRow.chat_id == Conversation.id)),
            )
            .group_by(Conversation.id)
            .having(user_messages > 0)
            .order_by(last_at.desc(), last_id.desc(), Conversation.id)
            .limit(1)
        )
        async with self._sessions() as session:
            return await session.scalar(query)

    async def chats(self, limit: int = 30, *, main_first: bool = False) -> list[ChatSummary]:
        """Chats with at least one message, most recently active first; the trash is left out.
        ``main_first`` (the apps' list): the main chat comes first, even before its first
        message."""
        last = func.max(MessageRow.created_at)
        users = func.count(MessageRow.id).filter(MessageRow.role == "user")
        shown = func.count(MessageRow.id) > 0
        query = (
            select(Conversation, last, users)
            .outerjoin(MessageRow, MessageRow.conversation_id == Conversation.id)
            .where(Conversation.archived_at.is_(None), ~Conversation.temporary)
            .group_by(Conversation.id)
            .having(or_(shown, Conversation.pinned) if main_first else shown)
            .order_by(
                *([Conversation.pinned.desc()] if main_first else []),
                last.desc().nulls_last(),
                Conversation.id,
            )
            .limit(limit)
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        return [
            ChatSummary(c.id, c.title, c.brain, c.created_at, active or c.created_at, n, c.pinned)
            for c, active, n in rows
        ]

    async def main_chat(self) -> uuid.UUID:
        """The user's main chat (spec §10.2, ADR 0059), made the first time it is asked for, and
        again after the last one went to the trash."""
        for _ in range(2):  # a second caller making it at the same moment: read theirs
            found = await self._main()
            if found is not None:
                return found
            try:
                async with self._sessions.begin() as session:
                    row = Conversation(kind="main", title=MAIN_TITLE, pinned=True)
                    session.add(row)
                    await session.flush()
                    return row.id
            except IntegrityError:
                continue
        msg = "the main chat could not be made"
        raise RuntimeError(msg)

    async def pin(self, conversation_id: uuid.UUID) -> None:
        """Make this chat the main one (the one before stays, as an ordinary chat)."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(Conversation)
                .where(Conversation.pinned, Conversation.archived_at.is_(None))
                .values(pinned=False)
            )
            result = await session.execute(
                update(Conversation)
                .where(
                    Conversation.id == conversation_id,
                    Conversation.archived_at.is_(None),
                    ~Conversation.temporary,  # kept first: a main chat is never deleted
                )
                .values(pinned=True)
            )
            if result.rowcount != 1:  # type: ignore[attr-defined]
                msg = f"no conversation {conversation_id}"
                raise KeyError(msg)  # the transaction rolls back: the old main chat stays

    async def _main(self) -> uuid.UUID | None:
        async with self._sessions() as session:
            found: uuid.UUID | None = await session.scalar(
                select(Conversation.id).where(
                    Conversation.pinned, Conversation.archived_at.is_(None)
                )
            )
            return found

    async def fork(
        self,
        conversation_id: uuid.UUID,
        turns: int | None = None,
        *,
        copy: Callable[[uuid.UUID, set[str]], None] | None = None,
    ) -> uuid.UUID:
        """A new chat holding this one's first ``turns`` turns (all of them when None), exactly as
        stored, so its next request starts with the same prefix (EZ-13, ADR 0063).

        A turn starts at a user-role message, as compaction counts them (``turn_positions``).
        Copied with the messages: the summaries made within them, their steps' records (step
        times) and the chat's own discretion rules (a fork is never less careful). Not copied:
        brain calls (the spending stays where it happened), approvals and session rules (each
        chat asks for itself). Calls left open at the cut are closed as "not run".
        ``copy(fork, ids)`` copies the stored texts the kept messages and summaries point to
        before the commit: if it raises, nothing is saved.
        Raises ``KeyError`` for an unknown chat, ``ValueError`` for ``turns`` out of range.
        """
        async with self._sessions.begin() as session:
            # Locked so a turn cannot be saved half-way through the copy.
            old = await session.get(Conversation, conversation_id, with_for_update=True)
            if old is None:
                msg = f"no conversation {conversation_id}"
                raise KeyError(msg)
            rows = (
                await session.execute(
                    select(MessageRow.seq, MessageRow.role, MessageRow.body)
                    .where(MessageRow.conversation_id == conversation_id)
                    .order_by(MessageRow.seq)
                )
            ).all()
            starts = [r.seq for r in rows if r.role == "user"]
            if turns is not None and not 1 <= turns <= len(starts):
                msg = f"this chat has {len(starts)} turns: pick 1 to {len(starts)}"
                raise ValueError(msg)
            kept = turns if turns is not None else len(starts)
            cut = starts[turns] if turns is not None and turns < len(starts) else None
            copied = [r for r in rows if cut is None or r.seq < cut]
            if not copied:
                msg = "this chat has nothing to fork yet"
                raise ValueError(msg)
            base = old.title or "Chat"
            new = Conversation(
                kind=old.kind,
                title=base if base.endswith(FORK_MARK) else f"{base}{FORK_MARK}",
                brain=old.brain,
                affinity=old.affinity or str(old.id),
                temporary=old.temporary,  # a fork of a temporary chat is temporary too
            )
            session.add(new)
            await session.flush()
            await session.execute(
                insert(MessageRow).from_select(
                    ["conversation_id", "seq", "role", "body", "origin", "created_at"],
                    select(
                        literal(new.id),
                        MessageRow.seq,
                        MessageRow.role,
                        MessageRow.body,
                        MessageRow.origin,
                        MessageRow.created_at,
                    ).where(
                        MessageRow.conversation_id == conversation_id,
                        *([MessageRow.seq < cut] if cut is not None else []),
                    ),
                )
            )
            closing = close_open_calls(
                [Message.model_validate(r.body) for r in copied[-1:]], NEVER_ANSWERED
            )
            if closing is not None:
                session.add(
                    MessageRow(
                        conversation_id=new.id,
                        seq=copied[-1].seq + 1,
                        role=closing.role,
                        body=closing.model_dump(mode="json"),
                    )
                )
            await _copy(
                session,
                CompactionRow,
                new.id,
                CompactionRow.conversation_id == conversation_id,
                CompactionRow.made_turn < kept,
            )
            calls = {
                c.id
                for r in copied
                if r.role == "assistant"
                for c in Message.model_validate(r.body).tool_calls
            }
            await _copy(
                session,
                ToolCallRow,
                new.id,
                ToolCallRow.conversation_id == conversation_id,
                ToolCallRow.call_id.in_(calls),
            )
            await _copy(
                session,
                DiscretionRuleRow,
                new.id,
                DiscretionRuleRow.conversation_id == conversation_id,
            )
            if copy is not None:  # inside the transaction: if it fails, no fork is left
                summaries = await session.scalars(
                    select(CompactionRow.summary).where(
                        CompactionRow.conversation_id == conversation_id,
                        CompactionRow.made_turn < kept,
                    )
                )
                kept_text = json.dumps([r.body for r in copied] + list(summaries))
                copy(new.id, set(IDS.findall(kept_text)))
            return new.id

    async def titles(self, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str | None]:
        """The titles of these chats; a chat in the trash (or gone) is left out."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(Conversation.id, Conversation.title).where(
                    Conversation.id.in_(set(ids)), Conversation.archived_at.is_(None)
                )
            )
            return {row.id: row.title for row in rows}

    async def rename(self, conversation_id: uuid.UUID, title: str) -> None:
        await self._update(conversation_id, title=title)

    async def keep(self, conversation_id: uuid.UUID) -> None:
        """A temporary chat becomes an ordinary one (ADR 0065): listed, found, indexed."""
        await self._update(conversation_id, temporary=False)

    async def touch_temporary(self, conversation_id: uuid.UUID) -> bool:
        """A turn starts in this temporary chat: it is fresh again (ADR 0065). False: it is gone
        (deleted when it expired)."""
        async with self._sessions.begin() as session:
            found = await session.scalar(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(active_at=func.now())
                .returning(Conversation.id)
            )
        return found is not None

    async def delete_temporary(self, before: datetime) -> list[uuid.UUID]:
        """``expire_temporary``'s chats, for callers that keep no images."""
        return (await self.expire_temporary(before))[0]

    async def expire_temporary(self, before: datetime) -> tuple[list[uuid.UUID], set[str]]:
        """Delete the temporary chats with nothing new since ``before`` (ADR 0065): their
        messages, steps, approvals, summaries and search chunks go with them; the spending
        ledger keeps its rows with no chat. Returns their ids, and the images only they held.

        Nothing new: no message, and no turn started (``active_at``, set when the chat is made
        and when a turn is claimed). That one is on the row, so a turn that touches it while this
        runs keeps the chat: Postgres checks a row changed under a DELETE again."""
        last = (
            select(func.max(MessageRow.created_at))
            .where(MessageRow.conversation_id == Conversation.id)
            .scalar_subquery()
        )
        due = (Conversation.temporary, func.greatest(last, Conversation.active_at) < before)
        return await self._erase(*due)

    async def erase_trashed(self, chats: Sequence[uuid.UUID]) -> tuple[list[uuid.UUID], set[str]]:
        """Delete for good those of ``chats`` that are still in the trash (``trashed_ids``, read
        when the user said yes): what ``expire_temporary`` deletes with a chat goes with it, and
        so does the work only it started (``owned_work``: helpers, their own chats, workflow
        runs). Memories, people, goals, scheduled tasks, Library files and the spending ledger
        stay, with no chat. One taken back out of the trash meanwhile, and one moved there since,
        are never touched. Returns every chat that went, the helpers' too, and the images only
        they held. Stop what is still working first (``owned_work``)."""
        if not chats:
            return [], set()
        return await self._erase(trashed=chats)

    async def trashed_ids(self, conversation_id: uuid.UUID | None = None) -> list[uuid.UUID]:
        """The chats in the trash (or this one, if it is there)."""
        due = [Conversation.archived_at.is_not(None), ~Conversation.temporary]
        if conversation_id is not None:
            due.append(Conversation.id == conversation_id)
        async with self._sessions() as session:
            return list(await session.scalars(select(Conversation.id).where(*due)))

    async def owned_work(self, chats: Sequence[uuid.UUID]) -> "Owned":
        """What only these chats started: see ``_owned``."""
        async with self._sessions() as session:
            return await _owned(session, chats)

    async def _erase(
        self,
        *due: ColumnElement[bool] | InstrumentedAttribute[bool],
        trashed: Sequence[uuid.UUID] = (),
    ) -> tuple[list[uuid.UUID], set[str]]:
        """Delete the chats that match ``due``, or those of ``trashed`` still in the trash with
        the work only they started: their messages, steps, approvals, summaries and search chunks
        go with them (the foreign keys cascade); rows that only point at a chat keep their row
        with no chat. Returns their ids, and the images only they held."""
        async with self._sessions.begin() as session:
            owned = None
            if trashed:
                # Held to the end: taking one back out of the trash waits, and then finds it gone.
                still = list(
                    await session.scalars(
                        select(Conversation.id)
                        .where(
                            Conversation.id.in_(trashed),
                            Conversation.archived_at.is_not(None),
                            ~Conversation.temporary,
                        )
                        .with_for_update()
                    )
                )
                owned = await _owned(session, still)
                due = (Conversation.id.in_([*still, *owned.chats]),)
            # Read first: the delete takes the messages with it. A chat a turn keeps is left out
            # below, so what it holds is never counted.
            held = await session.execute(
                select(MessageRow.conversation_id, MessageRow.body).where(
                    MessageRow.conversation_id.in_(select(Conversation.id).where(*due)),
                    cast(MessageRow.body, Text).contains('"type": "image"'),
                )
            )
            named = [(chat, named_in(body)) for chat, body in held]
            # A picture Enzo made for one of them: its prompt is the chat's words, so it goes,
            # and the picture is freed like one the chat was sent; the spending row stays.
            theirs = MediaGenerationRow.conversation_id.in_(select(Conversation.id).where(*due))
            made = await session.execute(
                select(MediaGenerationRow.conversation_id, MediaGenerationRow.image_id).where(
                    theirs, MediaGenerationRow.image_id.is_not(None)
                )
            )
            named += [(chat, {i}) for chat, i in made if i is not None]
            await session.execute(
                update(MediaGenerationRow)
                .where(theirs)
                .values(prompt="", revised_prompt=None, image_id=None)
            )
            if owned is not None:  # before the pictures are checked: they no longer hold any
                await _delete_owned(session, owned)
            gone = list(
                await session.scalars(delete(Conversation).where(*due).returning(Conversation.id))
            )
            mine = {i for chat, ids in named if chat in gone for i in ids}
            loose = {i for i in sorted(mine) if not await self._image_held(session, i)}
            # What is left on disk is listed in this same transaction: a crash before the files
            # go leaves the list, never a file nobody knows about.
            left = [{"kind": "folder", "target": str(chat)} for chat in gone]
            left += [{"kind": "image", "target": i} for i in sorted(loose)]
            if left:
                await session.execute(
                    insert(PendingRemovalRow)
                    .values(left)
                    .on_conflict_do_nothing(
                        index_elements=[PendingRemovalRow.kind, PendingRemovalRow.target]
                    )
                )
            return gone, loose

    async def pending_removals(
        self, now: datetime, limit: int = 1000
    ) -> list[tuple[int, str, str, int]]:
        """Files deleted chats left to remove that are due by ``now``, oldest first: (entry,
        kind, target, attempts). An entry waits after a failed try, and a picture kept again
        recently waits until it is no longer fresh, so a tick checks nothing it need not."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(
                    PendingRemovalRow.id,
                    PendingRemovalRow.kind,
                    PendingRemovalRow.target,
                    PendingRemovalRow.attempts,
                )
                .where(PendingRemovalRow.not_before <= now)
                .order_by(PendingRemovalRow.id)
                .limit(limit)
            )
            return [(n, kind, target, tries) for n, kind, target, tries in rows]

    async def removal_still_needed(self, kind: str, target: str) -> bool:
        """Checked again just before each try: a folder only while its chat is not in this
        database, an image only while nothing here holds it (a chat, a summary, a picture's
        record, a scheduled task, a memory, a helper, a Home panel, a workflow, a note: every
        column in ``PICTURE_TEXT``)."""
        async with self._sessions() as session:
            if kind == "folder":
                try:
                    chat = uuid.UUID(target)
                except ValueError:
                    return False
                found = await session.scalar(select(exists().where(Conversation.id == chat)))
                return not found
            return not await self._image_held(session, target)

    async def removal_done(self, entry: int) -> None:
        async with self._sessions.begin() as session:
            await session.execute(delete(PendingRemovalRow).where(PendingRemovalRow.id == entry))

    async def removal_failed(self, entry: int, retry_at: datetime) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(PendingRemovalRow)
                .where(PendingRemovalRow.id == entry)
                .values(attempts=PendingRemovalRow.attempts + 1, not_before=retry_at)
            )

    async def removal_wait(self, entry: int, until: datetime) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(PendingRemovalRow)
                .where(PendingRemovalRow.id == entry)
                .values(not_before=until)
            )

    @staticmethod
    async def _image_held(session: AsyncSession, found: str) -> bool:
        """Whether anything that stays still names this image: any text column in
        ``PICTURE_TEXT`` (a chat, a summary, a scheduled task, a memory, a helper's request, a
        Home panel, a workflow, a note, ...). Matching the id as text keeps too much, never too
        little (ADR 0065)."""
        held = await session.scalar(
            select(
                or_(*(exists().where(t.contains(found, autoescape=True)) for t in _picture_text()))
            )
        )
        return bool(held)

    async def oldest_temporary(self) -> datetime | None:
        """When the temporary chat changed longest ago last changed; None: there is none."""
        last = func.greatest(func.max(MessageRow.created_at), Conversation.active_at)
        query = (
            select(last)
            .select_from(Conversation)
            .outerjoin(MessageRow, MessageRow.conversation_id == Conversation.id)
            .where(Conversation.temporary)
            .group_by(Conversation.id)
            .order_by(last)
            .limit(1)
        )
        async with self._sessions() as session:
            found: datetime | None = await session.scalar(query)
        return found

    async def move_to_trash(self, conversation_id: uuid.UUID) -> None:
        await self._update(conversation_id, archived_at=datetime.now(UTC))

    async def trash(self, limit: int = 30) -> list[ChatSummary]:
        """Chats in the trash with at least one message, most recently deleted first (ADR 0018).
        Temporary chats are left out: they go on their own (ADR 0065)."""
        last = func.max(MessageRow.created_at)
        users = func.count(MessageRow.id).filter(MessageRow.role == "user")
        query = (
            select(Conversation, last, users)
            .join(MessageRow, MessageRow.conversation_id == Conversation.id)
            .where(Conversation.archived_at.is_not(None), ~Conversation.temporary)
            .group_by(Conversation.id)
            .order_by(Conversation.archived_at.desc(), Conversation.id)
            .limit(limit)
        )
        async with self._sessions() as session:
            rows = (await session.execute(query)).all()
        return [
            ChatSummary(
                c.id, c.title, c.brain, c.created_at, active, n, c.pinned, trashed_at=c.archived_at
            )
            for c, active, n in rows
        ]

    async def restore(self, conversation_id: uuid.UUID) -> bool:
        """Take a chat out of the trash; False if it was not in it."""
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id, Conversation.archived_at.is_not(None))
                .values(archived_at=None)
            )
        return bool(result.rowcount == 1)  # type: ignore[attr-defined]

    async def _update(self, conversation_id: uuid.UUID, **values: object) -> None:
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(Conversation).where(Conversation.id == conversation_id).values(**values)
            )
            if result.rowcount != 1:  # type: ignore[attr-defined]
                msg = f"no conversation {conversation_id}"
                raise KeyError(msg)

    async def set_brain(self, conversation_id: uuid.UUID, brain: str | None) -> None:
        """Store the user's brain choice for this conversation (spec §1.3.6)."""
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(Conversation).where(Conversation.id == conversation_id).values(brain=brain)
            )
            if result.rowcount != 1:  # type: ignore[attr-defined]
                msg = f"no conversation {conversation_id}"
                raise KeyError(msg)

    async def scheduled(self, conversation_id: uuid.UUID) -> set[int]:
        """The positions of messages a scheduled task's run started (not typed by the user)."""
        return {i for i, o in (await self.origins(conversation_id)).items() if o == "schedule"}

    async def origins(self, conversation_id: uuid.UUID) -> dict[int, str]:
        """Messages the user did not type, by position: who wrote each (a scheduled run, a
        watch, a helper's brief, helpers' reports)."""
        async with self._sessions() as session:
            origins = await session.scalars(
                select(MessageRow.origin)
                .where(MessageRow.conversation_id == conversation_id)
                .order_by(MessageRow.seq)
            )
            return {i: origin for i, origin in enumerate(origins) if origin != "user"}

    async def recalls(self, conversation_id: uuid.UUID) -> dict[int, Recalled]:
        """What recall put in the prompt of each message (by its place in the chat), in the
        order it was recalled. Chats deleted since are gone from it."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(ReplyRecallRow.message_seq, ReplyRecallRow.memory_id, ReplyRecallRow.chat_id)
                .where(ReplyRecallRow.conversation_id == conversation_id)
                .order_by(ReplyRecallRow.id)
            )
            memories: dict[int, list[int]] = {}
            chats: dict[int, list[uuid.UUID]] = {}
            for seq, memory, chat in rows:
                if memory is not None:
                    memories.setdefault(seq, []).append(memory)
                if chat is not None:
                    chats.setdefault(seq, []).append(chat)
            return {
                seq: Recalled(tuple(memories.get(seq, ())), tuple(chats.get(seq, ())))
                for seq in sorted(memories.keys() | chats.keys())
            }

    async def last_typed(self, limit: int) -> list[Message]:
        """The messages the user typed most recently saved, in any chat, newest saved first
        (quiet hours read the zone of the one sent last)."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(MessageRow.body)
                .where(MessageRow.role == "user", MessageRow.origin == "user")
                .order_by(MessageRow.created_at.desc(), MessageRow.id.desc())
                .limit(limit)
            )
            return [Message.model_validate(body) for body in rows]

    async def history(self, conversation_id: uuid.UUID) -> list[Message]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(MessageRow.body)
                .where(MessageRow.conversation_id == conversation_id)
                .order_by(MessageRow.seq)
            )
            return [Message.model_validate(body) for body in rows]

    async def save_turn(  # noqa: PLR0913 - keyword-only parts of one turn
        self,
        conversation_id: uuid.UUID,
        *,
        messages: Sequence[Message],
        brain_calls: Sequence[CallRecord] = (),
        tool_outcomes: Sequence[ToolOutcome] = (),
        pending: Sequence[ApprovalRequest] = (),
        job: uuid.UUID | None = None,
        ends: Ended | None = None,
        taken: Collection[uuid.UUID] = (),
        marked: tuple[int, str] | None = None,
        compactions: Sequence[Compaction] = (),
        origin: str = "schedule",
        recalled: tuple[int, Recalled] | None = None,
        starting: Sequence[Starting] = (),
        running: bool = False,
    ) -> int:
        """Persist one turn atomically: all of it or none of it (its summaries included).

        ``marked``: the position (in ``messages``) of a message the user did not type, and who
        wrote it ("schedule", "watch", "brief", "handoff"). A long turn may be saved in several
        parts. ``recalled``: the position of the user's message in ``messages`` and what recall
        put in its prompt. ``starting``: calls about to run, on record before they do; a saved
        result ends their record. ``running``: the turn goes on after this save (ADR 0116).
        ``job``: the turn's row in the line; ``ends``: how it ended, with this save (ADR 0117).
        ``taken``: messages from the line that are among ``messages``: they are ``job``'s now.
        Returns how many messages the chat holds.
        """
        turn_id = str(job) if job is not None else None
        async with self._sessions.begin() as session:
            # Lock the conversation so two turns cannot interleave their message numbers.
            locked = await session.get(Conversation, conversation_id, with_for_update=True)
            if locked is None:
                msg = f"no conversation {conversation_id}"
                raise KeyError(msg)
            if locked.title is None:
                # A new chat is named after its first message (#38); a rename is never undone.
                first = next((m for m in messages if m.role == "user"), None)
                text = (
                    next((p.text for p in first.parts if isinstance(p, TextPart)), "")
                    if first
                    else ""
                )
                locked.title = title_from(text)
            locked.reply_so_far = "" if running else None  # its words so far are in ``messages``
            if any(m.role == "tool" for m in messages):
                await session.execute(
                    delete(StartedCallRow).where(StartedCallRow.conversation_id == conversation_id)
                )
            # No ON CONFLICT: a call already on record as started must never start again.
            session.add_all(
                StartedCallRow(
                    conversation_id=conversation_id,
                    call_id=s.call_id,
                    approval_id=s.approval_id,
                    words=s.words,
                    reads=s.reads,
                )
                for s in starting
            )
            last = await session.scalar(
                select(func.coalesce(func.max(MessageRow.seq), -1)).where(
                    MessageRow.conversation_id == conversation_id
                )
            )
            start = (last if last is not None else -1) + 1
            session.add_all(
                MessageRow(
                    conversation_id=conversation_id,
                    seq=start + i,
                    role=m.role,
                    body=m.model_dump(mode="json"),
                    origin=marked[1] if marked is not None and i == marked[0] else "user",
                )
                for i, m in enumerate(messages)
            )
            if recalled is not None:
                at, used = recalled
                seq = start + at
                session.add_all(
                    ReplyRecallRow(conversation_id=conversation_id, message_seq=seq, memory_id=m)
                    for m in used.memories
                )
                session.add_all(
                    ReplyRecallRow(conversation_id=conversation_id, message_seq=seq, chat_id=c)
                    for c in used.chats
                )
            session.add_all(_brain_call_row(conversation_id, c, turn_id) for c in brain_calls)
            session.add_all(
                CompactionRow(
                    conversation_id=conversation_id,
                    turns=c.turns,
                    made_turn=c.made_turn,
                    made_offset=c.made_offset,
                    summary=c.summary.model_dump(mode="json"),
                    brain=c.brain,
                    tokens_before=c.before,
                    tokens_after=c.after,
                    turn_id=turn_id,
                )
                for c in compactions
            )
            session.add_all(
                ToolCallRow(
                    conversation_id=conversation_id,
                    call_id=o.call.id,
                    tool=o.call.name,
                    arguments_json=o.call.arguments_json,
                    status=o.status,
                    is_error=o.result.is_error,
                    result=o.result.content,
                    latency_ms=o.latency_ms,
                    label=o.label,
                    turn_id=turn_id,
                    # When the call started, not when the turn was saved (#43).
                    created_at=o.started_at,
                )
                for o in tool_outcomes
            )
            if pending:
                await session.execute(
                    insert(ApprovalRow)
                    .values(
                        [
                            {
                                "conversation_id": conversation_id,
                                "id": p.id,
                                "tool": p.tool,
                                "arguments": p.arguments,
                                "call_id": p.call.id,
                                "summary": p.summary,
                                "detail": p.detail,
                                "privacy": list(p.privacy) or None,
                                "session": _rule(p),
                            }
                            for p in pending
                        ]
                    )
                    .on_conflict_do_nothing()
                )
            if job is not None:
                await join_turn(session, job, taken)
                await keep_turn(session, job, ends)
            return start + len(messages)

    async def said_so_far(self, conversation_id: uuid.UUID, text: str) -> None:
        """Keep the words of the reply being written, so they outlive a crash (ADR 0116)."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id, Conversation.reply_so_far.is_not(None))
                .values(reply_so_far=text)
            )

    async def unfinished(self, conversation_id: uuid.UUID) -> Unfinished:
        """What is left of a turn here. (Ask only when no turn runs in this process: one that
        still reads as running was cut.)"""
        async with self._sessions() as session:
            said = await session.scalar(
                select(Conversation.reply_so_far).where(Conversation.id == conversation_id)
            )
            rows = await session.scalars(
                select(StartedCallRow)
                .where(StartedCallRow.conversation_id == conversation_id)
                .order_by(StartedCallRow.started_at, StartedCallRow.call_id)
            )
            started = {
                r.call_id: Starting(r.call_id, r.words, r.approval_id, r.reads) for r in rows
            }
            return Unfinished(said is not None, said or "", started)

    async def cut_off(self) -> list[uuid.UUID]:
        """Chats a turn was running in when Enzo closed, and chats that end in a call the user
        answered, all of it, that never went on (ADR 0116)."""
        async with self._sessions() as session:
            running = list(
                await session.scalars(
                    select(Conversation.id).where(Conversation.reply_so_far.is_not(None))
                )
            )
            answered = await session.scalars(
                select(ApprovalRow.conversation_id)
                .where(
                    ApprovalRow.approved.is_not(None),
                    ApprovalRow.call_id.is_not(None),
                    ~exists(
                        select(1).where(
                            ToolCallRow.conversation_id == ApprovalRow.conversation_id,
                            ToolCallRow.call_id == ApprovalRow.call_id,
                        )
                    ),
                )
                .distinct()
            )
            maybe = [c for c in answered if c not in running]
        for chat in maybe:
            calls = open_calls(await self.history(chat))
            cards = await self.cards(chat)
            if calls and all(c.id not in cards or cards[c.id].approved is not None for c in calls):
                running.append(chat)
        return running

    async def cards(self, conversation_id: uuid.UUID) -> dict[str, Card]:
        """The newest card of each call, by call id."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ApprovalRow)
                .where(
                    ApprovalRow.conversation_id == conversation_id, ApprovalRow.call_id.is_not(None)
                )
                .order_by(ApprovalRow.requested_at)
            )
            return {
                r.call_id: Card(r.approved, r.summary or "an action") for r in rows if r.call_id
            }

    async def decide(
        self,
        conversation_id: uuid.UUID,
        approval_id: str,
        *,
        approved: bool,
        scope: Literal["once", "session"] = "once",
        open_calls: Collection[str] = (),
    ) -> tuple[ApprovalRow, uuid.UUID | None]:
        """Record the user's decision. A decision is final: it is never overwritten.
        ``scope="session"``: approved for this session too (ADR 0049); only a card that
        offered it can be, and only with a yes. ``open_calls``: the calls the chat waits
        with; once each is answered, the turn that goes on is saved with this answer, so it
        needs no app to ask for it (ADR 0117). Returns the decided row, and that turn's id."""
        async with self._sessions.begin() as session:
            # Two cards answered at once: one of them must see that it is the last.
            await session.get(Conversation, conversation_id, with_for_update=True)
            row = await session.get(
                ApprovalRow, (conversation_id, approval_id), with_for_update=True
            )
            if row is None:
                msg = f"no approval request {approval_id} in this conversation"
                raise ApprovalError(msg)
            if row.approved is not None:
                msg = f"approval {approval_id} was already decided"
                if row.approved is approved and (row.scope or "once") == scope:
                    raise ApprovalAlreadyRecordedError(msg)
                raise ApprovalError(msg)
            if scope == "session" and (not approved or "key" not in (row.session or {})):
                msg = "this action asks every time: it cannot be approved for the session"
                raise ApprovalError(msg)
            row.approved = approved
            row.decided_at = datetime.now(UTC)
            row.scope = scope
            await session.flush()
            if row.call_id not in open_calls:
                return row, None
            left = await session.scalar(
                select(func.count()).where(
                    ApprovalRow.conversation_id == conversation_id,
                    ApprovalRow.call_id.in_(open_calls),
                    ApprovalRow.approved.is_(None),
                )
            )
            return row, None if left else await go_on_after(session, conversation_id)

    async def approved_by_rule(
        self, conversation_id: uuid.UUID, request: ApprovalRequest, *, granted_by: str
    ) -> None:
        """Record a call the user's session rule approved without a card (ADR 0049): its own
        row, decided, naming the approval where the user made the rule. A card already
        saved for that call and still unanswered is decided by the rule; one the user
        declined is never overridden: that raises, so the call does not run."""
        now = datetime.now(UTC)
        decision = {"approved": True, "decided_at": now, "scope": "rule", "granted_by": granted_by}
        async with self._sessions.begin() as session:
            recorded = await session.scalar(
                insert(ApprovalRow)
                .values(
                    conversation_id=conversation_id,
                    id=request.id,
                    tool=request.tool,
                    arguments=request.arguments,
                    call_id=request.call.id,
                    summary=request.summary,
                    detail=request.detail,
                    session=_rule(request),
                    approved=True,
                    requested_at=now,
                    decided_at=now,
                    scope="rule",
                    granted_by=granted_by,
                )
                .on_conflict_do_update(
                    index_elements=[ApprovalRow.conversation_id, ApprovalRow.id],
                    set_=decision,
                    where=ApprovalRow.approved.is_(None),
                )
                .returning(ApprovalRow.id)
            )
            if recorded is None:
                row = await session.get(ApprovalRow, (conversation_id, request.id))
                if row is None or not row.approved:
                    msg = f"approval {request.id} was declined: a session rule cannot run it"
                    raise ApprovalError(msg)

    async def decisions(self, conversation_id: uuid.UUID) -> dict[str, bool]:
        """Only recorded decisions count as consent (spec §12.2)."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(ApprovalRow.id, ApprovalRow.approved).where(
                    ApprovalRow.conversation_id == conversation_id,
                    ApprovalRow.approved.is_not(None),
                )
            )
            return {row.id: bool(row.approved) for row in rows}

    async def declined_calls(self, conversation_id: uuid.UUID) -> set[str]:
        """Tool calls the user said no to: they never run, even if they would not ask now."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ApprovalRow.call_id).where(
                    ApprovalRow.conversation_id == conversation_id,
                    ApprovalRow.approved.is_(False),
                    ApprovalRow.call_id.is_not(None),
                )
            )
            return {c for c in rows if c}

    async def pending_approvals(self, conversation_id: uuid.UUID) -> list[ApprovalRow]:
        """Approvals still waiting for the user, oldest first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ApprovalRow)
                .where(
                    ApprovalRow.conversation_id == conversation_id,
                    ApprovalRow.approved.is_(None),
                )
                .order_by(ApprovalRow.requested_at)
            )
            return list(rows)

    async def waiting_approvals(self, limit: int) -> list[ApprovalRow]:
        """Approvals still waiting for the user in any chat outside the trash, newest first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ApprovalRow)
                .join(Conversation, Conversation.id == ApprovalRow.conversation_id)
                .where(ApprovalRow.approved.is_(None), Conversation.archived_at.is_(None))
                .order_by(ApprovalRow.requested_at.desc())
                .limit(limit)
            )
            return list(rows)

    async def drop_pending(self, conversation_id: uuid.UUID) -> int:
        """Forget approvals nobody answered: the user moved on, so they are no longer asked.
        Decided ones stay: they are the record of consent (§12.2)."""
        async with self._sessions.begin() as session:
            result = await session.execute(
                delete(ApprovalRow).where(
                    ApprovalRow.conversation_id == conversation_id,
                    ApprovalRow.approved.is_(None),
                )
            )
            return int(getattr(result, "rowcount", 0) or 0)

    async def user_asks(self, since: datetime, limit: int) -> list[tuple[datetime, str]]:
        """What the user typed (not scheduled runs or helpers' briefs), newest first, with when:
        to see a repeated ask (ADR 0050). Only the words, never the context part."""
        async with self._sessions() as session:
            rows = await session.execute(
                select(MessageRow.created_at, MessageRow.body)
                .join(Conversation, Conversation.id == MessageRow.conversation_id)
                .where(
                    MessageRow.role == "user",
                    MessageRow.origin == "user",
                    MessageRow.created_at >= since,
                    ~Conversation.temporary,  # not remembered (ADR 0065): never a routine
                )
                .order_by(MessageRow.created_at.desc())
                .limit(limit)
            )
            out = []
            for at, body in rows:
                parts = Message.model_validate(body).parts
                text = next((p.text for p in parts if isinstance(p, TextPart)), "")
                if text.strip():
                    out.append((at, text))
            return out

    async def asked_since(self, tool: str, since: datetime) -> bool:
        """A card for ``tool`` was shown at or after ``since`` (decided or not)."""
        async with self._sessions() as session:
            found = await session.scalar(
                select(ApprovalRow.id)
                .where(ApprovalRow.tool == tool, ApprovalRow.requested_at >= since)
                .limit(1)
            )
            return found is not None

    async def add_brain_calls(
        self, conversation_id: uuid.UUID, calls: Sequence[CallRecord], turn_id: str | None
    ) -> None:
        """Calls a tool made while the turn runs, whose own calls are saved with its messages."""
        async with self._sessions.begin() as session:
            session.add_all(_brain_call_row(conversation_id, c, turn_id) for c in calls)

    async def brain_calls(self, conversation_id: uuid.UUID) -> list[BrainCallRow]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(BrainCallRow)
                .where(BrainCallRow.conversation_id == conversation_id)
                .order_by(BrainCallRow.started_at, BrainCallRow.id)
            )
            return list(rows)

    async def calls_between(self, since: datetime, until: datetime) -> list[SpentCall]:
        """Every brain call started in [since, until), in every chat (the spending view)."""
        first_origin = (
            select(MessageRow.origin)
            .where(MessageRow.conversation_id == BrainCallRow.conversation_id)
            .order_by(MessageRow.seq)
            .limit(1)
            .correlate(BrainCallRow)
            .scalar_subquery()
        )
        async with self._sessions() as session:
            rows = await session.execute(
                select(
                    BrainCallRow,
                    Conversation.title,
                    Conversation.archived_at,
                    Conversation.temporary,
                    first_origin,
                )
                .outerjoin(Conversation, Conversation.id == BrainCallRow.conversation_id)
                .where(BrainCallRow.started_at >= since, BrainCallRow.started_at < until)
                .order_by(BrainCallRow.started_at, BrainCallRow.id)
            )
            # A chat in the trash reads as deleted: its name is not shown again (§11.2), but it
            # stays its own chat, so two of them are never ranked as one. A temporary chat keeps
            # its name to itself too (ADR 0065).
            return [
                SpentCall(
                    call,
                    call.conversation_id,
                    None if binned or temporary else title,
                    origin not in (None, "user"),
                    deleted=binned is not None or call.conversation_id is None,
                    temporary=bool(temporary),
                )
                for call, title, binned, temporary, origin in rows
            ]

    async def saves(self, conversation_id: uuid.UUID) -> list[tuple[datetime, bool]]:
        """When each part of the transcript was saved, in order, and whether it holds a user
        message (a new turn) or continues one (a resume after an approval).

        A turn's messages are written in one transaction, so they share its timestamp.
        """
        async with self._sessions() as session:
            rows = await session.execute(
                select(MessageRow.created_at, MessageRow.role)
                .where(MessageRow.conversation_id == conversation_id)
                .order_by(MessageRow.seq)
            )
            saves: list[tuple[datetime, bool]] = []
            for at, role in rows:
                if saves and saves[-1][0] == at:
                    saves[-1] = (at, saves[-1][1] or role == "user")
                else:
                    saves.append((at, role == "user"))
            return saves

    async def message_times(self, conversation_id: uuid.UUID) -> list[datetime]:
        """When each message was saved, in order (a turn's messages share one time)."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(MessageRow.created_at)
                .where(MessageRow.conversation_id == conversation_id)
                .order_by(MessageRow.seq)
            )
            return list(rows)

    async def approvals(self, conversation_id: uuid.UUID) -> list[ApprovalRow]:
        """Every approval asked or given in this chat, oldest first."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ApprovalRow)
                .where(ApprovalRow.conversation_id == conversation_id)
                .order_by(ApprovalRow.requested_at)
            )
            return list(rows)

    async def compactions(self, conversation_id: uuid.UUID) -> list[Compaction]:
        """Every summary of this chat's older turns, oldest first; the last one applies."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(CompactionRow)
                .where(CompactionRow.conversation_id == conversation_id)
                .order_by(CompactionRow.id)
            )
            return [
                Compaction(
                    summary=Summary.model_validate(r.summary),
                    turns=r.turns,
                    made_turn=r.made_turn,
                    made_offset=r.made_offset,
                    brain=r.brain,
                    before=r.tokens_before,
                    after=r.tokens_after,
                )
                for r in rows
            ]

    async def tool_calls(self, conversation_id: uuid.UUID) -> list[ToolCallRow]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(ToolCallRow)
                .where(ToolCallRow.conversation_id == conversation_id)
                .order_by(ToolCallRow.id)
            )
            return list(rows)


async def _copy(
    session: AsyncSession, table: type[Base], chat: uuid.UUID, *where: ColumnElement[bool]
) -> None:
    """Copy ``table``'s rows matching ``where`` to ``chat``: every column but the id."""
    columns = [c.name for c in table.__table__.columns if c.name not in {"id", "conversation_id"}]
    await session.execute(
        insert(table).from_select(
            ["conversation_id", *columns],
            select(literal(chat), *(table.__table__.c[name] for name in columns)).where(*where),
        )
    )


def _brain_call_row(conversation_id: uuid.UUID, c: CallRecord, turn_id: str | None) -> BrainCallRow:
    return BrainCallRow(
        conversation_id=conversation_id,
        turn_id=turn_id,
        brain=c.brain,
        provider=c.provider,
        model=c.model,
        task=c.task,
        attempt=c.attempt,
        started_at=c.started_at,
        latency_ms=c.latency_ms,
        outcome=c.outcome,
        input_tokens=c.input_tokens,
        output_tokens=c.output_tokens,
        cached_input_tokens=c.cached_input_tokens,
        cache_write_input_tokens=c.cache_write_input_tokens,
        # Decimal from the float's shortest repr keeps the exact digits we computed.
        cost_usd=None if c.cost_usd is None else Decimal(repr(c.cost_usd)),
        error=c.error,
        fallback_from=c.fallback_from,
        billing=c.billing,
        api_cost_usd=None if c.api_cost_usd is None else Decimal(repr(c.api_cost_usd)),
    )


def _rule(request: ApprovalRequest) -> dict[str, str] | None:
    """The card's session choice: the rule it offers, or why it always asks."""
    rule = request.session
    if rule is not None:
        return {"key": rule.key, "words": rule.words}
    return {"always": request.always} if request.always else None


@dataclass(frozen=True, slots=True)
class Owned:
    """Work that only the chats being deleted started (Atishay, 2026-12-23: "wipe that too")."""

    #: Helpers (with the helpers they started), and their own working chats.
    helpers: tuple[int, ...] = ()
    chats: tuple[uuid.UUID, ...] = ()
    #: Workflow runs started from those chats (not by a scheduled task).
    runs: tuple[int, ...] = ()
    #: Of those, the ones still working or waiting: stopped before the delete.
    open_helpers: tuple[int, ...] = ()
    open_runs: tuple[int, ...] = ()


#: A helper (working, waiting) or a run (running, waiting) still at work.
_AT_WORK = ("working", "running", "waiting")


async def _owned(session: AsyncSession, chats: Sequence[uuid.UUID]) -> Owned:
    """The helpers and workflow runs only ``chats`` started, with their own chats.

    A workflow run started from one of them goes, unless a scheduled task started it. A helper
    goes when the chat that asked for it, or the user's chat at its top, goes, and so do the
    helpers it asked in turn; it stays when another chat still asks for it or its workflow run
    stays. A Library file that a helper made stays, as one its chat made does. What stays keeps
    its row, with no chat (the foreign keys set it to nothing)."""
    deleting = set(chats)
    helpers = {
        h.id: h
        for h in await session.scalars(
            select(HelperRow).where(
                or_(HelperRow.root_id.in_(deleting), HelperRow.parent_id.in_(deleting))
            )
        )
    }
    runs = {
        r.id: r
        for r in await session.scalars(
            select(WorkflowRunRow).where(
                WorkflowRunRow.conversation_id.in_(deleting),
                WorkflowRunRow.started_by != "schedule",
            )
        )
    }
    steps = (
        {
            st.id: st.run_id
            for st in await session.scalars(
                select(WorkflowStepRow).where(WorkflowStepRow.run_id.in_(sorted(runs)))
            )
        }
        if runs
        else {}
    )
    while True:  # helpers asked by the helpers found, until no new one turns up
        mine = sorted(helpers)
        more = (
            list(
                await session.scalars(
                    select(HelperRow).where(
                        or_(
                            HelperRow.coordinator_id.in_(mine),
                            HelperRow.step_id.in_(sorted(steps)),
                        ),
                        HelperRow.id.not_in(mine),
                    )
                )
            )
            if mine or steps
            else []
        )
        if not more:
            break
        helpers |= {h.id: h for h in more}
    while True:  # what something else still uses stays, and so does what hangs on it
        dropping = deleting | {h.chat_id for h in helpers.values() if h.chat_id is not None}
        kept = [
            h.id
            for h in helpers.values()
            if (h.parent_id is not None and h.parent_id not in dropping)
            or (h.step_id is not None and h.step_id not in steps)
        ]
        if not kept:
            break
        for h in kept:
            helpers.pop(h)
    return Owned(
        helpers=tuple(sorted(helpers)),
        chats=tuple(sorted(h.chat_id for h in helpers.values() if h.chat_id is not None)),
        runs=tuple(sorted(runs)),
        open_helpers=tuple(sorted(h.id for h in helpers.values() if h.status in _AT_WORK)),
        open_runs=tuple(sorted(r.id for r in runs.values() if r.status in _AT_WORK)),
    )


async def _delete_owned(session: AsyncSession, owned: Owned) -> None:
    """The helpers and runs go (their notices and steps cascade); their chats go with the rest."""
    if owned.helpers:
        await session.execute(delete(HelperRow).where(HelperRow.id.in_(owned.helpers)))
    if owned.runs:
        await session.execute(delete(WorkflowRunRow).where(WorkflowRunRow.id.in_(owned.runs)))
