"""Taking a deleted record's words out of the chats it reached (security review, 2026-12-23).

What recall adds to a message rides inside the user's saved message, as parts after their own
words (ADR 0007), so the chat's history stays append-only. A record also reaches a chat through
the tools that read or write it (``remember``, ``search_memory``): their results, the call's
arguments, the step's label and its approval card. When the record is deleted, its words go from
all of those, in the same transaction, or the model would read them again on the chat's next
turn. The user's own words (a user message's first part) are never changed, and a tool call keeps
its result: only the words in them become ``[forgotten]``.

A provider can check that replayed thinking follows the history it was made with, so Enzo's
replies from the first edited message on lose their saved provider-native parts (Claude's
thinking, OpenAI's reasoning items); their words and tool calls stay, and every adapter builds a
message from those. A reply that was only thinking gets a short placeholder instead, since an
empty reply is refused.

Enzo's own words are left as they are: a reply, the search index built from it and a chat's
summary can still say what a deleted record said (the delete question and the privacy notes say
so). Two deletes at once take turns (a transaction-wide advisory lock), and each locks its rows
in id order, so they never wait on each other in a circle."""

import json
import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from enzo.brain.models import Message, NativePart, Part, TextPart, ToolCall, ToolResult
from enzo.store.schema import ApprovalRow, MessageRow, ToolCallRow

#: What a deleted record's words become where a tool call or its result held them.
FORGOTTEN = "[forgotten]"
#: A reply that was only thinking, once its thinking is dropped.
NO_WORDS = "(This reply had no words.)"
#: The advisory lock every taking-out holds until its transaction ends ("words" in ASCII).
LOCK = 0x776F726473

type Calls = dict[uuid.UUID, set[str]]


@dataclass(frozen=True, slots=True)
class Gone:
    """What was deleted, and where its words can be in a saved chat."""

    #: How the recall part that lists such records starts.
    heading: str
    #: Text that a message holding one of the records contains (to find them cheaply).
    marks: Collection[str]
    #: A record line (``- …``) that goes whole, with the indented lines under it.
    record: Callable[[str], bool]
    #: An indented line that goes from a record that stays (one fact of a person).
    inside: Callable[[str], bool] | None = None
    #: Tools whose results name these records by number, and the numbers.
    tools: Collection[str] = ()
    ids: Collection[int] = ()
    #: Tools whose call's own arguments hold the words (``remember``): emptied with the result.
    arguments_of: Collection[str] = ()
    #: Keys in results and arguments that hold the words.
    fields: Collection[str] = ("text", "about")
    #: The records' words, where known: taken out of a step's card and label too.
    texts: Collection[str] = ()
    #: Only these chats (a save just made); None: every chat.
    chats: Collection[uuid.UUID] | None = None


async def take_out(session: AsyncSession, gone: Gone) -> int:
    """Take ``gone`` out of saved chats; how many messages changed."""
    await session.execute(select(func.pg_advisory_xact_lock(LOCK)))
    edited: dict[uuid.UUID, int] = {}
    texts = set(gone.texts)
    changed = await _recall_parts(session, gone, edited)
    results, answered = await _tool_results(session, gone, edited, texts)
    changed += results + await _tool_calls(session, gone, answered, edited)
    await _ledger(session, gone, answered, texts)
    for chat in sorted(edited):
        await _drop_replayed(session, chat, edited[chat])
    await session.flush()
    return changed


def _in_chats(gone: Gone) -> list[Any]:
    return [] if gone.chats is None else [MessageRow.conversation_id.in_(sorted(gone.chats))]


async def _recall_parts(session: AsyncSession, gone: Gone, edited: dict[uuid.UUID, int]) -> int:
    if not gone.marks:
        return 0
    found = await session.scalars(
        select(MessageRow)
        .where(
            MessageRow.role == "user",
            or_(*(cast(MessageRow.body, Text).contains(m, autoescape=True) for m in gone.marks)),
            *_in_chats(gone),
        )
        .order_by(MessageRow.id)
        .with_for_update()
    )
    changed = 0
    for row in found:
        message = Message.model_validate(row.body)
        if not message.parts:
            continue
        parts = (message.parts[0], *_without(message.parts[1:], gone))
        if parts != message.parts:
            _put(row, message, parts, edited)
            changed += 1
    return changed


def _without(parts: Sequence[Part], gone: Gone) -> list[Part]:
    out: list[Part] = []
    for part in parts:
        if not (isinstance(part, TextPart) and part.text.startswith(gone.heading)):
            out.append(part)
            continue
        lines = part.text.split("\n")
        kept: list[str] = []
        skipping = False
        for line in lines:
            if line.startswith("- "):
                skipping = gone.record(line)
            elif not line.startswith("  "):
                skipping = False
            if skipping or (line.startswith("  ") and gone.inside and gone.inside(line)):
                continue
            kept.append(line)
        if kept == lines:
            out.append(part)
        elif any(line.startswith("- ") for line in kept):
            out.append(TextPart(text="\n".join(kept)))
    return out


async def _tool_results(
    session: AsyncSession, gone: Gone, edited: dict[uuid.UUID, int], texts: set[str]
) -> tuple[int, Calls]:
    """Results of ``gone.tools`` that name a deleted record: its words become ``[forgotten]``.
    How many messages changed, and by chat the calls they answered."""
    answered: Calls = {}
    if not gone.tools or not gone.ids:
        return 0, answered
    found = await session.scalars(
        select(MessageRow)
        .where(
            MessageRow.role == "tool",
            or_(*(cast(MessageRow.body, Text).contains(f'"name": "{t}"') for t in gone.tools)),
            *_in_chats(gone),
        )
        .order_by(MessageRow.id)
        .with_for_update()
    )
    changed = 0
    for row in found:
        message = Message.model_validate(row.body)
        parts: list[Part] = []
        for part in message.parts:
            if isinstance(part, ToolResult) and part.name in gone.tools:
                content = _scrub_result(part.content, gone, texts)
                if content is not None:
                    answered.setdefault(row.conversation_id, set()).add(part.call_id)
                    parts.append(part.model_copy(update={"content": content}))
                    continue
            parts.append(part)
        if tuple(parts) != message.parts:
            _put(row, message, tuple(parts), edited)
            changed += 1
    return changed, answered


async def _tool_calls(
    session: AsyncSession, gone: Gone, answered: Calls, edited: dict[uuid.UUID, int]
) -> int:
    """The calls of ``gone.arguments_of`` those results answered lose the words they carried."""
    changed = 0
    for chat in sorted(answered):
        rows = await session.scalars(
            select(MessageRow)
            .where(MessageRow.conversation_id == chat, MessageRow.role == "assistant")
            .order_by(MessageRow.id)
            .with_for_update()
        )
        for row in rows:
            message = Message.model_validate(row.body)
            parts: list[Part] = []
            for part in message.parts:
                if (
                    isinstance(part, ToolCall)
                    and part.id in answered[chat]
                    and part.name in gone.arguments_of
                    and (args := _scrub_arguments(part.arguments_json, gone)) is not None
                ):
                    parts.append(part.model_copy(update={"arguments_json": args}))
                    continue
                parts.append(part)
            if tuple(parts) != message.parts:
                _put(row, message, tuple(parts), edited)
                changed += 1
    return changed


async def _ledger(session: AsyncSession, gone: Gone, answered: Calls, texts: set[str]) -> None:
    """The step ledger (what ``enzo trace`` and a reopened chat show) and the approval cards."""
    if not gone.tools:
        return
    if answered:
        steps = await session.scalars(
            select(ToolCallRow)
            .where(
                ToolCallRow.tool.in_(sorted(gone.tools)),
                ToolCallRow.conversation_id.in_(sorted(answered)),
            )
            .order_by(ToolCallRow.id)
            .with_for_update()
        )
        for step in steps:
            if step.call_id not in answered.get(step.conversation_id, set()):
                continue
            result = _scrub_result(step.result, gone, texts)
            if result is not None:
                step.result = result
            if step.tool in gone.arguments_of:
                args = _scrub_arguments(step.arguments_json, gone)
                if args is not None:
                    step.arguments_json = args
            step.label = None  # the step's words under the reply; its tool's name stays
    if not texts:
        return
    cards = await session.scalars(
        select(ApprovalRow)
        .where(ApprovalRow.tool.in_(sorted(gone.tools)))
        .order_by(ApprovalRow.id)
        .with_for_update()
    )
    for card in cards:
        card.summary = _replaced(card.summary, texts)
        card.detail = _replaced(card.detail, texts)
        if any(card.arguments.get(k) in texts for k in gone.fields):
            card.arguments = {
                k: FORGOTTEN if k in gone.fields and v in texts else v
                for k, v in card.arguments.items()
            }


def _replaced(words: str | None, texts: set[str]) -> str | None:
    if words is None:
        return None
    for text in sorted(texts, key=len, reverse=True):
        if text:
            words = words.replace(text, FORGOTTEN)
    return words


def _scrub_result(content: str, gone: Gone, texts: set[str]) -> str | None:
    """``content`` with each deleted record's words as ``[forgotten]``; None: it names none.
    The words found are added to ``texts`` (for the card and label of the same step)."""
    try:
        data = json.loads(content)
    except ValueError:
        return None
    ids = set(gone.ids)
    hit = False

    def walk(value: object) -> object:
        nonlocal hit
        if isinstance(value, list):
            return [walk(v) for v in value]
        if not isinstance(value, dict):
            return value
        if value.get("id") in ids:  # a deleted record, as the tool showed it
            hit = True
            texts.update(v for k, v in value.items() if k in gone.fields and isinstance(v, str))
            return {
                k: FORGOTTEN if k in gone.fields and isinstance(v, str) else walk(v)
                for k, v in value.items()
            }
        return {k: walk(v) for k, v in value.items()}

    out = walk(data)
    return json.dumps(out, ensure_ascii=False) if hit else None


def _scrub_arguments(arguments_json: str, gone: Gone) -> str | None:
    try:
        args = json.loads(arguments_json)
    except ValueError:
        return None
    if not isinstance(args, dict) or not any(isinstance(args.get(k), str) for k in gone.fields):
        return None
    return json.dumps(
        {k: FORGOTTEN if k in gone.fields and isinstance(v, str) else v for k, v in args.items()},
        ensure_ascii=False,
    )


def _put(
    row: MessageRow, message: Message, parts: tuple[Part, ...], edited: dict[uuid.UUID, int]
) -> None:
    row.body = message.model_copy(update={"parts": parts}).model_dump(mode="json")
    edited[row.conversation_id] = min(row.seq, edited.get(row.conversation_id, row.seq))


async def _drop_replayed(session: AsyncSession, chat: uuid.UUID, start: int) -> None:
    """Enzo's replies from ``start`` on lose their provider-native parts."""
    replies = await session.scalars(
        select(MessageRow)
        .where(
            MessageRow.conversation_id == chat,
            MessageRow.seq >= start,
            MessageRow.role == "assistant",
        )
        .order_by(MessageRow.id)
        .with_for_update()
    )
    for row in replies:
        message = Message.model_validate(row.body)
        kept = tuple(p for p in message.parts if not isinstance(p, NativePart))
        if len(kept) == len(message.parts):
            continue
        row.body = message.model_copy(
            update={"parts": kept or (TextPart(text=NO_WORDS),)}  # only thinking: never empty
        ).model_dump(mode="json")
