"""Delete forever (ADR 0018): a chat in the trash, or the whole trash, deleted for good.

What only that chat held goes: its messages, steps, search rows, long texts on disk, the images
only it showed and the prompts of pictures Enzo made for it. What the user keeps stays: memories,
the spending ledger, and images another chat still shows. Checked in the database and on disk."""

import asyncio
import logging
import os
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, func, insert, select
from sqlalchemy.exc import IntegrityError

from enzo import backup, logs
from enzo.agent.service import ConversationService
from enzo.agent.temporary import (
    DATABASE_ID,
    FRESH,
    SWEEP_QUIET,
    TEMPORARY_DAYS,
    TemporaryChats,
    sweep_context,
)
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextPart
from enzo.images.store import ImageStore, StoredImage
from enzo.store.repository import Store
from enzo.store.schema import (
    BrainCallRow,
    ChunkRow,
    Conversation,
    InstallationRow,
    MediaGenerationRow,
    MemoryRow,
    MessageRow,
)
from enzo.tools.stored import OutputStore
from tests.gateway.test_api import client, new_conversation, service
from tests.images.pictures import screenshot

#: Words a chat holds that must never reach a log line.
SECRET = "zebra-quartz-71 my plan to leave my job"
REPLY = "violet-anchor-42 noted"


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


async def test_files_that_will_not_go_are_logged_and_the_reply_is_still_true(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Security review: the chat is gone from the database, so a folder that can't be removed
    (a full or read-only disk) is logged, by count only, never with the chat's words."""
    svc, _images, context = _with_disk(store, tmp_path)

    def stuck(path: object, *, onexc: Callable[..., object] | None = None, **_: object) -> None:
        assert onexc is not None  # errors are counted, never ignored
        onexc(os.unlink, path, PermissionError("read-only"))

    async with client(svc) as c:
        chat = uuid.UUID(await new_conversation(c))
        await store.save_turn(chat, messages=[Message.user(SECRET), Message.assistant("ok")])
        (context / str(chat)).mkdir(parents=True)
        (context / str(chat) / "s_0000000000000000.txt").write_text(SECRET)
        assert (await c.delete(f"/conversations/{chat}")).status_code == 204
        monkeypatch.setattr("enzo.agent.temporary.shutil.rmtree", stuck)
        with caplog.at_level(logging.INFO, logger="enzo"):
            r = await c.delete(f"/conversations/trash/{chat}")
    assert r.status_code == 200, r.text
    assert r.json() == {"chats": 1}  # it is gone: the folder is cleared at the next start
    assert await store.conversation(chat) is None
    left = [x for x in caplog.records if x.getMessage() == "chats.files_left"]
    assert len(left) == 1
    assert left[0].levelno == logging.WARNING
    assert getattr(left[0], "files", 0) == 1
    assert not [x for x in caplog.records if SECRET in str(x.__dict__)]


async def test_the_next_start_removes_only_folders_whose_chat_is_gone(
    store: Store, tmp_path: Path
) -> None:
    """Security review: the sweep never removes the folder of an open chat, one in the trash,
    a temporary one, or one being made while it runs."""
    now = datetime.now(UTC)
    open_chat, trashed, temporary = (
        await store.create_conversation(),
        await store.create_conversation(),
        await store.create_conversation(temporary=True),
    )
    await store.move_to_trash(trashed)
    gone, recent_gone = uuid.uuid4(), uuid.uuid4()
    old = (now - SWEEP_QUIET - timedelta(minutes=5)).timestamp()
    for chat in (open_chat, trashed, temporary, gone, recent_gone):
        folder = tmp_path / str(chat)
        folder.mkdir()
        (folder / "s_0000000000000000.txt").write_text("text")
        if chat != recent_gone:
            os.utime(folder / "s_0000000000000000.txt", (old, old))
            os.utime(folder, (old, old))
    (tmp_path / "not-a-chat").mkdir()  # never a candidate: not named as a chat
    os.utime(tmp_path / "not-a-chat", (old, old))
    elsewhere = tmp_path.parent / f"{tmp_path.name}-outside"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("keep")
    (tmp_path / str(uuid.uuid4())).symlink_to(elsewhere)  # a link is never followed

    made: list[uuid.UUID] = []
    real = store.existing_chats

    async def while_a_chat_is_made(ids: list[uuid.UUID]) -> set[uuid.UUID]:
        """A chat is made, with its first long text, between the listing and the question."""
        new = await store.create_conversation()
        (tmp_path / str(new)).mkdir()
        made.append(new)
        return await real(ids)

    await _same_database(store, tmp_path)
    store.existing_chats = while_a_chat_is_made  # type: ignore[method-assign]
    try:
        await TemporaryChats(store, tmp_path).recover(now)  # what a start does
        swept = await sweep_context(store, tmp_path, now)
    finally:
        store.existing_chats = real  # type: ignore[method-assign]
    assert not (tmp_path / str(gone)).exists()
    for stays in (open_chat, trashed, temporary, recent_gone, *made):
        assert (tmp_path / str(stays)).exists(), stays
    assert (tmp_path / "not-a-chat").exists()
    assert (elsewhere / "keep.txt").exists()
    assert swept == 0  # the second pass finds nothing more


async def _same_database(store: Store, stored: Path) -> None:
    """The folder and the database say they belong together, as after a normal first start."""
    (stored / DATABASE_ID).write_text(str(await store.database_id()))


def _orphan(stored: Path, now: datetime) -> Path:
    """A long-text folder whose chat is not in this database, unchanged for a while."""
    folder = stored / str(uuid.uuid4())
    folder.mkdir(parents=True)
    (folder / "s_0000000000000000.txt").write_text("text")
    old = (now - SWEEP_QUIET - timedelta(minutes=5)).timestamp()
    os.utime(folder / "s_0000000000000000.txt", (old, old))
    os.utime(folder, (old, old))
    return folder


async def test_the_sweep_never_runs_against_another_database(store: Store, tmp_path: Path) -> None:
    """Security review: Enzo started on another database (or a new, empty one) must not take
    the folders of chats that live in the first one. The folder keeps the id of its database."""
    now = datetime.now(UTC)
    await store.create_conversation()  # this database has chats: not the empty case
    other = uuid.uuid4()
    (tmp_path / DATABASE_ID).write_text(str(other))
    live_elsewhere = _orphan(tmp_path, now)
    assert await sweep_context(store, tmp_path, now) == 0
    assert live_elsewhere.exists()
    assert (tmp_path / DATABASE_ID).read_text() == str(other)  # never rewritten to match


async def test_the_sweep_never_runs_on_a_database_with_no_chats(
    store: Store, tmp_path: Path
) -> None:
    now = datetime.now(UTC)
    await _same_database(store, tmp_path)
    folder = _orphan(tmp_path, now)
    assert await sweep_context(store, tmp_path, now) == 0
    assert folder.exists()


async def test_the_first_start_after_the_update_only_marks_the_folder(
    store: Store, tmp_path: Path
) -> None:
    """No id file yet, and every chat folder is this database's: this start marks the folder
    and sweeps nothing; a later start sweeps a folder whose chat has gone since."""
    now = datetime.now(UTC)
    live = await store.create_conversation()
    (tmp_path / str(live)).mkdir()
    assert await sweep_context(store, tmp_path, now) == 0
    assert (tmp_path / DATABASE_ID).read_text() == str(await store.database_id())
    folder = _orphan(tmp_path, now)  # a chat deleted forever whose folder would not go
    assert await sweep_context(store, tmp_path, now) == 1
    assert not folder.exists()
    assert (tmp_path / str(live)).exists()


async def test_an_unmarked_folder_beside_another_database_is_never_marked_or_swept(
    store: Store, tmp_path: Path
) -> None:
    """Security review: the first start after the update may be on another database. A folder
    holding chats that database doesn't know is not marked as its own, so no start sweeps it."""
    now = datetime.now(UTC)
    await store.create_conversation()  # another database, with chats of its own
    live_elsewhere = _orphan(tmp_path, now)  # a live chat of the first database
    for _start in range(3):
        assert await sweep_context(store, tmp_path, now) == 0
    assert live_elsewhere.exists()
    assert not (tmp_path / DATABASE_ID).exists()


async def test_a_database_with_no_id_next_to_a_marked_folder_is_not_swept(
    store: Store, tmp_path: Path
) -> None:
    """A database from before the update (a restored old backup, or another one) beside a
    folder marked by a newer one: they are not known to belong together, so nothing goes."""
    now = datetime.now(UTC)
    await store.create_conversation()
    marked = uuid.uuid4()
    (tmp_path / DATABASE_ID).write_text(str(marked))
    async with store.engine.begin() as conn:
        await conn.execute(delete(InstallationRow))
    folder = _orphan(tmp_path, now)
    assert await sweep_context(store, tmp_path, now) == 0
    assert folder.exists()
    assert (tmp_path / DATABASE_ID).read_text() == str(marked)


async def test_a_restored_backup_keeps_its_folder_and_database_together(
    store: Store, tmp_path: Path
) -> None:
    """A backup holds the database (with its id) and the folder (with the same id file): after
    a restore they still match, and a folder only an erased chat had still goes."""
    now = datetime.now(UTC)
    await store.create_conversation()
    await _same_database(store, tmp_path)
    saved = (tmp_path / DATABASE_ID).read_text()
    (tmp_path / DATABASE_ID).unlink()  # the restore puts the backup's file back
    (tmp_path / DATABASE_ID).write_text(saved)
    folder = _orphan(tmp_path, now)
    assert await sweep_context(store, tmp_path, now) == 1
    assert not folder.exists()


async def test_a_database_failure_halfway_deletes_nothing(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review: the database work is one transaction and the files go only after it
    commits, so a failure in the middle leaves the chat, its rows and its files as they were."""
    svc, images, context = _with_disk(store, tmp_path)
    only, made = (images.keep(screenshot(40 + n, 30), source="pasted") for n in range(2))
    _old(images, tmp_path / "images")
    async with client(svc) as c:
        chat = uuid.UUID(await new_conversation(c))
        await store.save_turn(chat, messages=[_showing(only), Message.assistant("ok")])
        await _held_by(store, chat, made)
        (context / str(chat)).mkdir(parents=True)
        assert (await c.delete(f"/conversations/{chat}")).status_code == 204

        async def broken(*_: object) -> bool:
            raise RuntimeError("the database went away")

        # After the pictures' prompts are blanked and the chat's rows are deleted, before commit.
        monkeypatch.setattr(Store, "_image_held", staticmethod(broken))
        with pytest.raises(RuntimeError, match="went away"):
            await c.delete(f"/conversations/trash/{chat}")
        monkeypatch.undo()
        trash = {x["id"] for x in (await c.get("/conversations/trash")).json()}
        assert str(chat) in trash  # still in the trash, to restore or delete again
    assert await store.conversation(chat) is not None
    assert await _count(store, MessageRow, chat) == 2
    assert await _count(store, ChunkRow, chat) == 1
    async with store.engine.connect() as conn:
        picture = (
            await conn.execute(select(MediaGenerationRow.prompt, MediaGenerationRow.image_id))
        ).one()
    assert tuple(picture) == ("my sister's wedding dress", made.id)
    assert (context / str(chat)).exists()
    assert images.get(only.id) is not None
    assert images.get(made.id) is not None


async def test_a_database_error_never_carries_a_chats_words(store: Store) -> None:
    """Enzo's logs hold no chat text: an error from the database is logged with its traceback,
    and by default SQLAlchemy writes the statement's values into it."""
    missing = uuid.uuid4()  # no such chat: the insert breaks its foreign key
    row = {"conversation_id": missing, "seq": 0, "role": "user"}
    with pytest.raises(IntegrityError) as caught:
        async with store.engine.begin() as conn:
            await conn.execute(
                insert(MessageRow).values(**row, body=Message.user(SECRET).model_dump(mode="json"))
            )
    assert SECRET not in str(caught.value)
    assert "hidden due to hide_parameters" in str(caught.value)


async def test_enzos_log_file_holds_no_chat_text(store: Store, tmp_path: Path) -> None:
    """A chat's turn, its trash and its deletion forever, logged the way an installed Enzo logs:
    none of its words are in the file."""
    file = tmp_path / "logs" / "enzo.log"
    logs.configure(file=file, stream=None)
    try:
        svc = service(store, {"m-main": ScriptedBrain([Message.assistant(REPLY)] * 3)})
        async with client(svc) as c:
            chat = await new_conversation(c)
            r = await c.post(f"/conversations/{chat}/turns", json={"message": SECRET})
            assert r.status_code == 200, r.text
            assert REPLY in r.text
            await c.patch(f"/conversations/{chat}", json={"title": SECRET})
            await c.get("/conversations/search", params={"q": SECRET})  # words in an address
            assert (await c.delete(f"/conversations/{chat}")).status_code == 204
            assert (await c.delete(f"/conversations/trash/{chat}")).status_code == 200
        # The HTTP server's own line for a request with words in its address.
        logging.getLogger("uvicorn.access").info(
            '%s - "%s %s HTTP/%s" %d',
            "127.0.0.1:5000",
            "GET",
            f"/conversations/search?q={SECRET}",
            "1.1",
            200,
        )
    finally:
        logs.configure(file=None, stream=None)
    written = file.read_text()
    assert '"path": "/conversations/search"' in written
    assert "trash.erased" in written  # the file is the one Enzo wrote to
    assert SECRET not in written
    assert REPLY not in written


async def test_the_database_id_alone_does_not_make_a_database_look_used(
    store: Store, database_url: str
) -> None:
    """A restore asks before replacing saved things. The id row is not one of them, so a fresh
    Enzo that only started once still takes a backup without a question."""
    await store.database_id()
    assert not await asyncio.to_thread(backup._any_rows, database_url)


async def test_a_new_install_marks_its_folder_at_its_first_start(
    store: Store, tmp_path: Path
) -> None:
    """The folder is marked by the database that first used it, even before any long text."""
    stored = tmp_path / "context"
    await TemporaryChats(store, stored).recover(datetime.now(UTC))
    assert (stored / DATABASE_ID).read_text() == str(await store.database_id())
