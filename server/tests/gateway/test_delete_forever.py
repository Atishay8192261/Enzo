"""Delete forever (ADR 0018): a chat in the trash, or the whole trash, deleted for good.

What only that chat held goes: its messages, steps, search rows, long texts on disk, the images
only it showed and the prompts of pictures Enzo made for it. What the user keeps stays: memories,
the spending ledger, and images another chat still shows. Checked in the database and on disk."""

import asyncio
import logging
import os
import shutil
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import JSON, String, Text, delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from enzo import backup, logs
from enzo.agent.service import ConversationService
from enzo.agent.temporary import (
    FRESH,
    RETRY_FIRST,
    TEMPORARY_DAYS,
    TemporaryChats,
    remove_pending,
)
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextPart
from enzo.images.store import ImageStore, StoredImage
from enzo.store.repository import NO_PICTURE, PICTURE_TEXT, Store
from enzo.store.schema import (
    Base,
    BrainCallRow,
    ChunkRow,
    Conversation,
    HelperRow,
    JobRow,
    MediaGenerationRow,
    MemoryRow,
    MessageRow,
    PanelRow,
    PendingRemovalRow,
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
    assert await _pending(store) == []  # everything listed with the delete is gone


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
    assert await _pending(store) == [("folder", str(chat), 1)]  # tried again at the next start


async def _pending(store: Store) -> list[tuple[str, str, int]]:
    async with store.engine.connect() as conn:
        rows = await conn.execute(
            select(
                PendingRemovalRow.kind, PendingRemovalRow.target, PendingRemovalRow.attempts
            ).order_by(PendingRemovalRow.id)
        )
        return [(kind, target, attempts) for kind, target, attempts in rows]


def _folder(stored: Path, chat: uuid.UUID) -> Path:
    folder = stored / str(chat)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "s_0000000000000000.txt").write_text("text")
    return folder


async def _trashed_chat(store: Store, images: ImageStore, root: Path) -> tuple[uuid.UUID, str]:
    """A chat in the trash with an image only it shows; the image kept long enough ago."""
    only = images.keep(screenshot(47, 30), source="pasted")
    _old(images, root)
    chat = await store.create_conversation()
    await store.save_turn(chat, messages=[_showing(only), Message.assistant("ok")])
    await store.move_to_trash(chat)
    return chat, only.id


async def test_a_crash_after_the_commit_leaves_a_list_the_next_start_finishes(
    store: Store, tmp_path: Path
) -> None:
    """Security review: the files to remove are listed in the delete's own transaction, so
    Enzo stopping between the commit and the removal leaves the list, and the next start
    finishes it."""
    images, stored = ImageStore(tmp_path / "images"), tmp_path / "context"
    chat, image = await _trashed_chat(store, images, tmp_path / "images")
    folder = _folder(stored, chat)
    gone, _loose = await store.erase_trashed([chat])  # committed; the process "stops" here
    assert gone == [chat]
    assert {(k, t) for k, t, _n in await _pending(store)} == {
        ("folder", str(chat)),
        ("image", image),
    }
    assert folder.exists()
    await TemporaryChats(store, stored, images=images).recover(datetime.now(UTC))  # next start
    assert not folder.exists()
    assert images.get(image) is None
    assert await _pending(store) == []


async def test_a_removal_that_fails_twice_then_works_is_kept_until_it_does(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A temporary chat's clean-up too: a folder that won't go is logged and keeps its entry,
    and a later try removes it."""
    stored = tmp_path / "context"
    chat = await store.create_conversation(temporary=True)
    await store.save_turn(chat, messages=[Message.user("hi"), Message.assistant("ok")])
    folder = _folder(stored, chat)
    real = shutil.rmtree
    tries = {"n": 0}

    def flaky(path: object, *, onexc: Callable[..., object] | None = None, **kw: object) -> None:
        tries["n"] += 1
        if tries["n"] <= 2:
            assert onexc is not None
            onexc(os.unlink, path, PermissionError("read-only"))
            return
        real(path, onexc=onexc)  # type: ignore[call-overload]

    monkeypatch.setattr("enzo.agent.temporary.shutil.rmtree", flaky)
    worker = TemporaryChats(store, stored)
    later = datetime.now(UTC) + timedelta(days=TEMPORARY_DAYS + 1)
    await worker.tick(later)
    assert await store.conversation(chat) is None
    assert await _pending(store) == [("folder", str(chat), 1)]
    assert folder.exists()
    await worker.tick(later)  # the next tick: not due yet, so not tried
    assert tries["n"] == 1
    later += RETRY_FIRST
    await worker.recover(later)  # a start, once it is due
    assert await _pending(store) == [("folder", str(chat), 2)]
    await worker.tick(later + RETRY_FIRST)  # the second wait is twice as long
    assert tries["n"] == 2
    await worker.tick(later + 2 * RETRY_FIRST)  # the third try works
    assert not folder.exists()
    assert await _pending(store) == []


async def test_only_listed_folders_ever_go(store: Store, tmp_path: Path) -> None:
    """Security review: a start never guesses whose folder is whose. On a copied database, on
    another one or on an empty one, a folder of a live chat that database doesn't know is not on
    its list and stays; so does a leftover from before this version. A failed delete's folder
    still goes, because it is listed."""
    stored = tmp_path / "context"
    live_elsewhere = _folder(stored, uuid.uuid4())  # a live chat of the database it came from
    old_leftover = _folder(stored, uuid.uuid4())  # left before deletes were listed
    worker = TemporaryChats(store, stored)
    await worker.recover(datetime.now(UTC))  # an empty database: nothing on its list
    assert live_elsewhere.exists()
    assert old_leftover.exists()
    await store.create_conversation()  # a database with chats of its own (a copy, another)
    deleted = await store.create_conversation()
    await store.move_to_trash(deleted)
    failed = _folder(stored, deleted)
    async with store.engine.begin() as conn:  # erased while its folder would not go
        await conn.execute(delete(Conversation).where(Conversation.id == deleted))
        await conn.execute(
            insert(PendingRemovalRow).values(kind="folder", target=str(deleted), attempts=1)
        )
    for _start in range(2):
        await worker.recover(datetime.now(UTC))
    assert not failed.exists()
    assert live_elsewhere.exists()
    assert old_leftover.exists()
    assert await _pending(store) == []


async def test_a_listed_file_something_holds_again_is_kept(store: Store, tmp_path: Path) -> None:
    """Checked again before each try: a chat that is back (a restored backup) keeps its folder,
    and an image a Home panel now shows keeps its file. Their entries go."""
    images, stored = ImageStore(tmp_path / "images"), tmp_path / "context"
    back = await store.create_conversation()
    folder = _folder(stored, back)
    shown = images.keep(screenshot(48, 30), source="pasted")
    _old(images, tmp_path / "images")
    async with store.engine.begin() as conn:
        await conn.execute(
            insert(PendingRemovalRow).values(
                [{"kind": "folder", "target": str(back)}, {"kind": "image", "target": shown.id}]
            )
        )
        await conn.execute(
            insert(PanelRow).values(
                title="Moodboard",
                icon="image",
                prompt="p",
                blocks=[{"type": "image", "id": shown.id}],
            )
        )
    await remove_pending(store, stored=stored, images=images, now=datetime.now(UTC))
    assert folder.exists()
    assert images.get(shown.id) is not None
    assert await _pending(store) == []


async def test_a_restore_sees_a_fresh_database_as_empty_and_asks_when_the_list_has_rows(
    store: Store, database_url: str
) -> None:
    """The list has no row until a delete, so a fresh database still looks unused to a restore.
    A database whose list holds rows has had chats: the restore asks before replacing it."""
    assert not await asyncio.to_thread(backup._any_rows, database_url)
    async with store.engine.begin() as conn:
        await conn.execute(
            insert(PendingRemovalRow).values(kind="folder", target=str(uuid.uuid4()))
        )
    assert await asyncio.to_thread(backup._any_rows, database_url)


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
    assert await _pending(store) == []  # the list rolled back with the rest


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


def _text_columns() -> set[str]:
    """Every column of the schema that holds text or JSON: where a picture's id could be."""
    return {
        f"{t.name}.{c.name}"
        for t in Base.metadata.tables.values()
        for c in t.columns
        if isinstance(c.type, Text | String | JSON)
    }


def test_every_text_column_is_checked_for_pictures_or_said_not_to_hold_one() -> None:
    """Security review: a picture named only in a scheduled task was removed with a chat. A new
    text column has to be added to PICTURE_TEXT (checked) or NO_PICTURE (it never holds one)."""
    columns = _text_columns()
    assert not PICTURE_TEXT & NO_PICTURE
    assert sorted(columns - PICTURE_TEXT - NO_PICTURE) == []  # a new column: decide which
    assert sorted((PICTURE_TEXT | NO_PICTURE) - columns) == []  # a name that no longer exists


@pytest.mark.parametrize("where", ["scheduled task", "helper's request", "memory"])
async def test_a_picture_named_only_in_what_stays_is_kept(
    store: Store, tmp_path: Path, where: str
) -> None:
    """Security review: a scheduled task, a helper's request or a memory that names a picture
    keeps it when the chat that showed it is deleted forever."""
    images = ImageStore(tmp_path / "images")
    chat, image = await _trashed_chat(store, images, tmp_path / "images")
    words = f"send the chart {image} to Sam"
    row = {
        "scheduled task": JobRow(
            kind="reminder", text=words, timezone="UTC", first_at=datetime.now(UTC)
        ),
        "helper's request": HelperRow(depth=1, title="Chart", brief="b", request=words),
        "memory": MemoryRow(text=words, kind="fact", said_by="user"),
    }[where]
    async with AsyncSession(store.engine) as session, session.begin():
        session.add(row)
    erased, loose = await store.erase_trashed([chat])
    assert erased == [chat]
    assert loose == set()  # held, so not even listed
    await remove_pending(store, stored=None, images=images, now=datetime.now(UTC))
    assert images.get(image) is not None
    assert [p for p in await _pending(store) if p[0] == "image"] == []


async def test_a_fresh_picture_is_not_searched_for_on_every_tick(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review: a picture kept again recently waits until it is no longer fresh. The
    ticks before then do not search all chat text for it (counted, not timed)."""
    images = ImageStore(tmp_path / "images")
    chat = await store.create_conversation()
    fresh = images.keep(screenshot(46, 30), source="pasted")  # kept just now
    await store.save_turn(chat, messages=[_showing(fresh), Message.assistant("ok")])
    await store.move_to_trash(chat)
    real = store.removal_still_needed
    checks = [0]

    async def counted(kind: str, target: str) -> bool:
        checks[0] += kind == "image"  # the costly one: a search of all text for the id
        return await real(kind, target)

    monkeypatch.setattr(store, "removal_still_needed", counted)
    await store.erase_trashed([chat])
    now = datetime.now(UTC)
    for minute in range(0, 24 * 60, 30):  # a day of ticks (every 30 minutes here)
        await remove_pending(store, stored=None, images=images, now=now + timedelta(minutes=minute))
    assert checks[0] == 0
    assert images.get(fresh.id) is not None  # still fresh: it may be about to be sent
    await remove_pending(store, stored=None, images=images, now=now + FRESH + timedelta(minutes=1))
    assert checks[0] == 1
    assert images.get(fresh.id) is None
    assert [p for p in await _pending(store) if p[0] == "image"] == []
