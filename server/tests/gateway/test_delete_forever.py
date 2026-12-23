"""Delete forever (ADR 0018): a chat in the trash, or the whole trash, deleted for good.

What only that chat held goes: its messages, steps, search rows, long texts on disk, the images
only it showed and the prompts of pictures Enzo made for it. What the user keeps stays: memories,
the spending ledger, and images another chat still shows. Checked in the database and on disk."""

import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, insert, select

from enzo.agent.service import ConversationService
from enzo.agent.temporary import FRESH, TEMPORARY_DAYS, TemporaryChats
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextPart
from enzo.images.store import ImageStore, StoredImage
from enzo.store.repository import Store
from enzo.store.schema import (
    BrainCallRow,
    ChunkRow,
    Conversation,
    MediaGenerationRow,
    MemoryRow,
    MessageRow,
)
from enzo.tools.stored import OutputStore
from tests.gateway.test_api import client, new_conversation, service
from tests.images.pictures import screenshot


def _showing(*kept: StoredImage) -> Message:
    return Message(role="user", parts=(TextPart(text="look"), *(k.part() for k in kept)))


def _with_disk(store: Store, tmp_path: Path) -> tuple[ConversationService, ImageStore, Path]:
    svc = service(store, {"m-main": ScriptedBrain([Message.assistant("ok")] * 20)})
    images = ImageStore(tmp_path / "images")
    svc.images = images
    svc.outputs = OutputStore(
        tmp_path / "context", tool_inline_chars=10, paste_inline_chars=10, excerpt_chars=10
    )
    return svc, images, tmp_path / "context"


def _old(images: ImageStore, root: Path) -> None:
    """Kept long enough ago that nothing is about to send them (a fresh one is left alone)."""
    then = (datetime.now(UTC) - FRESH - timedelta(hours=1)).timestamp()
    for name in os.listdir(root):
        os.utime(root / name, (then, then))


async def _count(store: Store, table: type[MessageRow] | type[ChunkRow], chat: uuid.UUID) -> int:
    query = select(func.count()).select_from(table).where(table.conversation_id == chat)
    async with store.engine.connect() as conn:
        n = await conn.scalar(query)
    return int(n or 0)


async def _held_by(store: Store, chat: uuid.UUID, made: StoredImage) -> None:
    """What a chat leaves behind besides its transcript: a memory, a search row, a model call
    and a picture Enzo made for it."""
    now = datetime.now(UTC)
    async with store.engine.begin() as conn:
        await conn.execute(
            insert(MemoryRow).values(
                text="Atie likes window seats",
                kind="preference",
                said_by="user",
                conversation_id=chat,
            )
        )
        await conn.execute(
            insert(ChunkRow).values(
                source="turn",
                key=f"turn:{chat}:0",
                part=0,
                text="look at this",
                digest="d",
                happened_at=now,
                conversation_id=chat,
            )
        )
        await conn.execute(
            insert(BrainCallRow).values(
                conversation_id=chat,
                brain="b",
                provider="p",
                model="m",
                task="streaming",
                attempt=1,
                started_at=now,
                latency_ms=1,
                outcome="ok",
                input_tokens=1,
                output_tokens=1,
                cached_input_tokens=0,
                cache_write_input_tokens=0,
            )
        )
        await conn.execute(
            insert(MediaGenerationRow).values(
                conversation_id=chat,
                kind="image",
                maker="m",
                provider="p",
                model="m",
                prompt="my sister's wedding dress",
                started_at=now,
                latency_ms=1,
                outcome="made",
                image_id=made.id,
            )
        )


async def test_delete_forever_takes_only_what_that_chat_held(store: Store, tmp_path: Path) -> None:
    svc, images, context = _with_disk(store, tmp_path)
    only, shared, made = (images.keep(screenshot(40 + n, 30), source="pasted") for n in range(3))
    _old(images, tmp_path / "images")
    async with client(svc) as c:
        gone, other, kept = [uuid.UUID(await new_conversation(c)) for _ in range(3)]
        await store.save_turn(gone, messages=[_showing(only, shared), Message.assistant("ok")])
        await store.save_turn(other, messages=[Message.user("other"), Message.assistant("ok")])
        await store.save_turn(kept, messages=[_showing(shared), Message.assistant("ok")])
        await _held_by(store, gone, made)
        (context / str(gone)).mkdir(parents=True)
        (context / str(gone) / "s_0000000000000000.txt").write_text("a long paste")
        for chat in (gone, other):
            assert (await c.delete(f"/conversations/{chat}")).status_code == 204

        not_trashed = await c.delete(f"/conversations/trash/{kept}")
        assert not_trashed.status_code == 404, not_trashed.text
        assert (await c.delete(f"/conversations/trash/{uuid.uuid4()}")).status_code == 404
        assert await store.conversation(kept) is not None

        r = await c.delete(f"/conversations/trash/{gone}")
        assert r.status_code == 200, r.text
        assert r.json() == {"chats": 1}
        trash = {x["id"] for x in (await c.get("/conversations/trash")).json()}
        assert trash == {str(other)}
        assert (await c.delete(f"/conversations/trash/{gone}")).status_code == 404

    assert await store.conversation(gone) is None
    assert await store.conversation(other) is not None  # still in the trash
    assert await _count(store, MessageRow, gone) == 0
    assert await _count(store, ChunkRow, gone) == 0
    async with store.engine.connect() as conn:
        chunks = await conn.scalar(
            select(func.count()).select_from(ChunkRow).where(ChunkRow.key.contains(str(gone)))
        )
        memory = (await conn.execute(select(MemoryRow.text, MemoryRow.conversation_id))).one()
        spent = await conn.scalar(select(func.count()).select_from(BrainCallRow))
        picture = (
            await conn.execute(select(MediaGenerationRow.prompt, MediaGenerationRow.image_id))
        ).one()
        left = await conn.scalar(select(func.count()).select_from(Conversation))
    assert chunks == 0
    assert tuple(memory) == ("Atie likes window seats", None)  # memories stay
    assert spent == 1  # the spending ledger stays, with no chat
    assert tuple(picture) == ("", None)  # the prompt was the chat's words
    assert left == 2
    assert not (context / str(gone)).exists()
    assert images.get(only.id) is None
    assert images.get(made.id) is None
    assert not [n for n in os.listdir(tmp_path / "images") if n.startswith((only.id, made.id))]
    assert images.get(shared.id) is not None  # another chat still shows it


async def test_empty_trash_deletes_every_trashed_chat_and_nothing_else(
    store: Store, tmp_path: Path
) -> None:
    svc, _images, context = _with_disk(store, tmp_path)
    async with client(svc) as c:
        first, second, kept = [uuid.UUID(await new_conversation(c)) for _ in range(3)]
        for chat in (first, second, kept):
            await store.save_turn(chat, messages=[Message.user("hi"), Message.assistant("ok")])
            (context / str(chat)).mkdir(parents=True)
        for chat in (first, second):
            assert (await c.delete(f"/conversations/{chat}")).status_code == 204

        r = await c.delete("/conversations/trash")
        assert r.status_code == 200, r.text
        assert r.json() == {"chats": 2}
        assert (await c.get("/conversations/trash")).json() == []
        again = await c.delete("/conversations/trash")
        assert again.json() == {"chats": 0}  # an empty trash is not an error

    assert await store.conversation(first) is None
    assert await store.conversation(second) is None
    assert await store.conversation(kept) is not None
    assert await _count(store, MessageRow, kept) == 2
    assert not (context / str(first)).exists()
    assert not (context / str(second)).exists()
    assert (context / str(kept)).exists()


async def test_a_temporary_chat_takes_the_pictures_enzo_made_for_it(
    store: Store, tmp_path: Path
) -> None:
    """The same leftovers go when a temporary chat ends (ADR 0065): a picture Enzo made for it
    was kept forever before, with its prompt."""
    images = ImageStore(tmp_path)
    made = images.keep(screenshot(41, 30), source="generated")
    _old(images, tmp_path)
    chat = await store.create_conversation(temporary=True)
    await store.save_turn(chat, messages=[Message.user("draw"), Message.assistant("ok")])
    await _held_by(store, chat, made)
    later = datetime.now(UTC) + timedelta(days=TEMPORARY_DAYS + 1)
    await TemporaryChats(store, None, images=images).tick(later)
    assert await store.conversation(chat) is None
    assert images.get(made.id) is None
    async with store.engine.connect() as conn:
        prompt = await conn.scalar(select(MediaGenerationRow.prompt))
    assert prompt == ""
