"""Taking a deleted record's words out of the chats it was recalled into (security review,
2026-12-23).

What recall adds to a message rides inside the user's saved message, as parts after their own
words (ADR 0007), so the chat's history stays append-only. When the record is deleted, its lines
go from those parts too, in the same transaction, or the model would read them again on the
chat's next turn. The user's own words (the first part) are never changed.

A provider can check that replayed thinking follows the history it was made with, so Enzo's
replies after an edited message lose their saved provider-native parts (thinking blocks); their
words and tool calls stay, and every adapter builds a message from those."""

import uuid
from collections.abc import Callable, Collection, Sequence

from sqlalchemy import Text, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from enzo.brain.models import Message, NativePart, Part, TextPart
from enzo.store.schema import MessageRow


async def take_out_recalled(
    session: AsyncSession,
    *,
    heading: str,
    marks: Collection[str],
    gone: Callable[[str], bool],
    gone_inside: Callable[[str], bool] | None = None,
) -> int:
    """Take a deleted record out of the recall parts that start with ``heading``, in every user
    message that holds one of ``marks``. A record is a line starting ``- `` and the indented
    lines under it: ``gone`` says which records go whole, and ``gone_inside`` which indented
    lines go from a record that stays (a person's fact). A part left with no record goes whole.
    Returns how many messages changed."""
    if not marks:
        return 0
    found = await session.scalars(
        select(MessageRow)
        .where(
            MessageRow.role == "user",
            or_(*(cast(MessageRow.body, Text).contains(m, autoescape=True) for m in marks)),
        )
        .with_for_update()
    )
    edited: dict[uuid.UUID, int] = {}
    changed = 0
    for row in found:
        message = Message.model_validate(row.body)
        if not message.parts:
            continue
        parts = (message.parts[0], *_without(message.parts[1:], heading, gone, gone_inside))
        if parts != message.parts:
            row.body = message.model_copy(update={"parts": parts}).model_dump(mode="json")
            edited[row.conversation_id] = min(row.seq, edited.get(row.conversation_id, row.seq))
            changed += 1
    for chat, seq in edited.items():
        await _drop_replayed(session, chat, seq)
    await session.flush()
    return changed


def _without(
    parts: Sequence[Part],
    heading: str,
    gone: Callable[[str], bool],
    gone_inside: Callable[[str], bool] | None,
) -> list[Part]:
    out: list[Part] = []
    for part in parts:
        if not (isinstance(part, TextPart) and part.text.startswith(heading)):
            out.append(part)
            continue
        lines = part.text.split("\n")
        kept: list[str] = []
        skipping = False
        for line in lines:
            if line.startswith("- "):
                skipping = gone(line)
            elif not line.startswith("  "):
                skipping = False
            if skipping or (line.startswith("  ") and gone_inside and gone_inside(line)):
                continue
            kept.append(line)
        if kept == lines:
            out.append(part)
        elif any(line.startswith("- ") for line in kept):
            out.append(TextPart(text="\n".join(kept)))
    return out


async def _drop_replayed(session: AsyncSession, chat: uuid.UUID, after: int) -> None:
    replies = await session.scalars(
        select(MessageRow)
        .where(
            MessageRow.conversation_id == chat,
            MessageRow.seq > after,
            MessageRow.role == "assistant",
        )
        .with_for_update()
    )
    for row in replies:
        message = Message.model_validate(row.body)
        kept = tuple(p for p in message.parts if not isinstance(p, NativePart))
        if kept and len(kept) != len(message.parts):
            row.body = message.model_copy(update={"parts": kept}).model_dump(mode="json")
