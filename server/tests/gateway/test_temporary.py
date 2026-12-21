"""Temporary chats over HTTP with real Postgres (EZ-09, ADR 0065).

Enzo learns nothing from one (no tool that keeps something is offered, the coach is not asked),
never finds it again (not listed, never indexed), and deletes it days after its last message;
"keep" makes it an ordinary chat.
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, insert, select, update

from enzo.agent.service import ConversationNotFoundError, Origin
from enzo.agent.temporary import TEMPORARY_DAYS, TEMPORARY_NOTE, TemporaryChats
from enzo.brain import Message, ToolChoice, ToolSpec
from enzo.brain.models import ImagePart, StreamEvent, TextPart, ToolCall, ToolResult
from enzo.context import conversation_var
from enzo.images.store import ImageStore, StoredImage, named_in
from enzo.library.hook import KeepDelivered
from enzo.memory import Memory
from enzo.memory.tools import memory_tools
from enzo.semantic import SemanticIndex
from enzo.store.repository import Store
from enzo.store.schema import (
    BrainCallRow,
    CompactionRow,
    Conversation,
    MediaGenerationRow,
    MessageRow,
)
from enzo.tools import ToolRegistry
from enzo.tools.stored import OutputStore
from tests.agent import tools as t
from tests.gateway.test_api import client, new_conversation
from tests.gateway.test_fork import Recording, call, said, service
from tests.images.pictures import screenshot
from tests.semantic.embedders import ConceptEmbedder


class Offered(Recording):
    """A recording brain that also keeps the tool names each request offered."""

    def __init__(self, script: Sequence[Message]) -> None:
        super().__init__(script)
        self.offered: list[set[str]] = []

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        self.offered.append({s.name for s in tools})
        async for event in super().stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            yield event


@pytest.fixture
def memory(store: Store, tmp_path: Path) -> Memory:
    return Memory(store.engine, tmp_path / "Enzo")


async def temporary(c: object) -> str:
    made = await c.post("/conversations", json={"temporary": True})  # type: ignore[attr-defined]
    assert made.status_code == 201
    assert made.json()["temporary"] is True
    return str(made.json()["id"])


async def test_nothing_is_remembered_and_the_coach_is_not_asked(
    store: Store, memory: Memory
) -> None:
    brain = Offered(
        [
            call("c1", "remember", text="Likes oolong tea", kind="preference"),
            Message.assistant("I can't remember things in a temporary chat."),
            Message.assistant("ok"),
        ]
    )
    svc = service(store, brain, ToolRegistry([*memory_tools(memory), t.step]))
    coached: list[str] = []

    async def coach(text: str, _history: Sequence[Message], _origin: Origin) -> str | None:
        coached.append(text)
        return "Suggest a playbook."

    svc.add_message_notes(coach)
    async with client(svc) as c:
        cid = await temporary(c)
        await c.post(f"/conversations/{cid}/turns", json={"message": "remember I like tea"})
        normal = await new_conversation(c)
        await c.post(f"/conversations/{normal}/turns", json={"message": "hi"})
    assert await memory.all() == []  # the brain's call to remember never ran
    asked, _answered, other = brain.offered
    assert "remember" not in asked
    assert "search_memory" in asked  # reading still works
    assert "step" in asked
    assert "remember" in other  # an ordinary chat is offered it
    first = brain.seen[0][-1]
    assert TEMPORARY_NOTE in said(first)
    assert "Suggest a playbook." not in said(first)
    assert coached == ["hi"]  # only the ordinary chat's message was read by the coach
    assert TEMPORARY_NOTE not in said(brain.seen[2][-1])


async def test_it_is_not_listed_cannot_be_main_and_keep_makes_it_ordinary(store: Store) -> None:
    svc = service(store, Recording([Message.assistant("ok")] * 3), t.registry())
    async with client(svc) as c:
        cid = await temporary(c)
        await c.post(f"/conversations/{cid}/turns", json={"message": "a gift idea"})
        listed = {x["id"] for x in (await c.get("/conversations")).json()}
        assert cid not in listed
        assert uuid.UUID(cid) not in {x.id for x in await store.chats(100)}  # chat tools too
        pinned = await c.put(f"/conversations/{cid}/pin")
        assert pinned.status_code == 409
        fork = (await c.post(f"/conversations/{cid}/fork", json={})).json()["id"]
        assert (await c.get(f"/conversations/{fork}")).json()["temporary"] is True
        assert (await c.put(f"/conversations/{cid}/keep")).status_code == 204
        got = (await c.get(f"/conversations/{cid}")).json()
        assert got["temporary"] is False
        assert cid in {x["id"] for x in (await c.get("/conversations")).json()}
        assert (await c.put(f"/conversations/{cid}/pin")).status_code == 204


async def test_search_never_finds_it_until_it_is_kept(store: Store, tmp_path: Path) -> None:
    stored = OutputStore(
        tmp_path / "context", tool_inline_chars=10, paste_inline_chars=5_000, excerpt_chars=5
    )
    index = SemanticIndex(store.engine, ConceptEmbedder(), stored=stored.root)
    chat = await store.create_conversation(temporary=True)
    await store.save_turn(
        chat, messages=[Message.user("Ramen near the office?"), Message.assistant("Menya Rui.")]
    )
    token = conversation_var.set(str(chat))
    try:
        stored.keep("a long ramen review " * 20, source="page", untrusted=True)
    finally:
        conversation_var.reset(token)
    await index.sync()
    for mode in ("search", "recall"):
        hits = await index.find("ramen noodles", sources={"turn", "stored"}, limit=5, mode=mode)
        assert hits == [], mode  # by meaning and by words
    await store.keep(chat)
    await index.sync()
    hits = await index.find("ramen noodles", sources={"turn", "stored"}, limit=5, mode="search")
    assert {h.conversation_id for h in hits} == {chat}
    assert {h.source for h in hits} == {"turn", "stored"}


async def test_it_is_deleted_days_after_its_last_message(store: Store, tmp_path: Path) -> None:
    now = datetime(2031, 3, 10, 12, tzinfo=UTC)
    old, recent, ordinary = (
        await store.create_conversation(temporary=True),
        await store.create_conversation(temporary=True),
        await store.create_conversation(),
    )
    for chat in (old, recent, ordinary):
        await store.save_turn(chat, messages=[Message.user("hi"), Message.assistant("hello")])
    ages = {old: TEMPORARY_DAYS + 1, recent: TEMPORARY_DAYS - 1, ordinary: 400}
    async with store.engine.begin() as conn:
        for chat, days in ages.items():
            at = now - timedelta(days=days)
            await conn.execute(
                update(MessageRow).where(MessageRow.conversation_id == chat).values(created_at=at)
            )
            await conn.execute(
                update(Conversation)
                .where(Conversation.id == chat)
                .values(created_at=at, active_at=at)
            )
        await conn.execute(
            insert(BrainCallRow).values(
                conversation_id=old,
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
    folder = tmp_path / str(old)
    folder.mkdir()
    (folder / "s_0000000000000000.txt").write_text("kept text")
    worker = TemporaryChats(store, tmp_path)
    assert await worker.next_due() == now - timedelta(days=1)  # the old one is overdue
    await worker.tick(now)
    assert await store.conversation(old) is None
    assert await store.conversation(recent) is not None  # a day left
    assert await store.conversation(ordinary) is not None  # never: it is not temporary
    assert not folder.exists()
    async with store.engine.connect() as conn:
        left = await conn.scalar(
            select(func.count()).select_from(MessageRow).where(MessageRow.conversation_id == old)
        )
        spent = await conn.scalar(
            select(func.count()).select_from(BrainCallRow).where(BrainCallRow.model == "m")
        )
    assert left == 0
    assert spent == 1  # the spending stays, with no chat
    assert await worker.next_due() == now + timedelta(days=1)  # the recent one, in a day


async def test_files_a_temporary_chat_makes_are_not_kept_in_the_library(store: Store) -> None:
    class Kept:
        def __init__(self) -> None:
            self.chats: list[uuid.UUID] = []

        async def delivered(self, chat: uuid.UUID, paths: list[str]) -> None:
            self.chats.append(chat)

    class OneFile:
        def of_turn(self, _history: list[Message]) -> list[SimpleNamespace]:
            return [SimpleNamespace(path="Documents/plan.docx")]

    kept = Kept()
    hook = KeepDelivered(kept, OneFile(), store)  # type: ignore[arg-type]
    temp, normal = (
        await store.create_conversation(temporary=True),
        await store.create_conversation(),
    )
    await hook.turn_ended(temp, "final_answer")
    await hook.turn_ended(normal, "final_answer")
    assert kept.chats == [normal]


class Held(Recording):
    """A recording brain whose reply waits until ``go`` is set."""

    def __init__(self, script: Sequence[Message]) -> None:
        super().__init__(script)
        self.asked = asyncio.Event()
        self.go = asyncio.Event()

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        self.asked.set()
        await self.go.wait()
        async for event in super().stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            yield event


async def aged(store: Store, chat: uuid.UUID, days: int) -> None:
    """Make ``chat`` look as if nothing happened in it for ``days`` days."""
    at = datetime.now(UTC) - timedelta(days=days)
    async with store.engine.begin() as conn:
        await conn.execute(
            update(MessageRow).where(MessageRow.conversation_id == chat).values(created_at=at)
        )
        await conn.execute(
            update(Conversation).where(Conversation.id == chat).values(created_at=at, active_at=at)
        )


async def test_a_reply_on_its_way_keeps_the_chat(store: Store) -> None:
    """A message sent just before the deadline: the chat is not deleted under the reply."""
    chat = await store.create_conversation(temporary=True)
    await store.save_turn(chat, messages=[Message.user("hi"), Message.assistant("hello")])
    await aged(store, chat, TEMPORARY_DAYS + 1)
    brain = Held([Message.assistant("still here")])
    svc = service(store, brain, t.registry())
    stream = await svc.send(chat, "one more thing")
    drained = asyncio.create_task(_drain(stream))
    await asyncio.wait_for(brain.asked.wait(), 5)
    await TemporaryChats(store, None).tick(datetime.now(UTC))  # the deadline passes mid-reply
    brain.go.set()
    await asyncio.wait_for(drained, 5)
    await svc.wait_idle(chat)
    assert await store.conversation(chat) is not None
    assert [said(m) for m in await store.history(chat)][-1] == "still here"
    # Kept for the full time again from this turn on.
    assert await TemporaryChats(store, None).next_due() is not None
    await TemporaryChats(store, None).tick(datetime.now(UTC) + timedelta(days=TEMPORARY_DAYS - 1))
    assert await store.conversation(chat) is not None


async def test_a_fresh_fork_of_an_old_temporary_chat_is_fresh(store: Store) -> None:
    """The fork copies old messages, times and all: it still gets its full days."""
    chat = await store.create_conversation(temporary=True)
    for text in ("first", "second"):
        await store.save_turn(chat, messages=[Message.user(text), Message.assistant("ok")])
    await aged(store, chat, TEMPORARY_DAYS + 1)
    fork = await store.fork(chat, 1)
    await TemporaryChats(store, None).tick(datetime.now(UTC))
    assert await store.conversation(chat) is None  # the old one goes
    assert await store.conversation(fork) is not None
    worker = TemporaryChats(store, None)
    due = await worker.next_due()
    assert due is not None
    assert due > datetime.now(UTC) + timedelta(days=TEMPORARY_DAYS - 1)


async def _drain(stream: AsyncIterator[object]) -> None:
    async for _ in stream:
        pass


async def test_a_turn_for_a_chat_that_just_expired_is_refused(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expiry won the race: the chat was read just before it was deleted. The turn is refused
    as not found, and the chat is not left claimed."""
    chat = await store.create_conversation(temporary=True)
    stale = await store.conversation(chat)
    assert chat in await store.delete_temporary(datetime.now(UTC) + timedelta(days=1))
    assert await store.touch_temporary(chat) is False

    async def read_before_the_delete(_id: uuid.UUID) -> object:
        return stale

    monkeypatch.setattr(store, "conversation", read_before_the_delete)
    svc = service(store, Recording([]), t.registry())
    with pytest.raises(ConversationNotFoundError):
        await svc.send(chat, "hello?")
    assert not svc.busy(chat)


async def test_a_failed_refresh_never_leaves_the_chat_busy(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The database fails (or the request is cancelled) while the chat is made fresh: the chat
    is free again, never stuck as if a reply were running."""
    chat = await store.create_conversation(temporary=True)

    async def broken(_id: uuid.UUID) -> bool:
        raise OSError("the database went away")

    monkeypatch.setattr(store, "touch_temporary", broken)
    svc = service(store, Recording([]), t.registry())
    with pytest.raises(OSError, match="went away"):
        await svc.send(chat, "hello?")
    assert not svc.busy(chat)


async def _aged(store: Store, chat: uuid.UUID, at: datetime) -> None:
    async with store.engine.begin() as conn:
        await conn.execute(
            update(MessageRow).where(MessageRow.conversation_id == chat).values(created_at=at)
        )
        await conn.execute(
            update(Conversation).where(Conversation.id == chat).values(created_at=at, active_at=at)
        )


def _showing(*kept: StoredImage) -> Message:
    return Message(role="user", parts=(TextPart(text="look"), *(k.part() for k in kept)))


async def test_its_images_go_with_it_unless_another_chat_holds_them(
    store: Store, tmp_path: Path
) -> None:
    """ADR 0065: an image only an expired temporary chat held is deleted with it, with every
    brain's copy; one another chat names (its messages, its summary, a picture Enzo made) stays,
    and so does one attached again a moment ago (it may be about to be sent)."""
    now = datetime.now(UTC)
    images = ImageStore(tmp_path)
    only, shared, recent_too, summed, made, again = (
        images.keep(screenshot(40 + n, 30), source="pasted") for n in range(6)
    )
    week_ago = (now - timedelta(days=TEMPORARY_DAYS + 1)).timestamp()
    for name in os.listdir(tmp_path):
        os.utime(tmp_path / name, (week_ago, week_ago))
    copy = tmp_path / f"{only.id}-20x15.png"
    copy.write_bytes(b"a brain's copy")
    old, recent, ordinary = (
        await store.create_conversation(temporary=True),
        await store.create_conversation(temporary=True),
        await store.create_conversation(),
    )
    await store.save_turn(old, messages=[_showing(only, shared, recent_too, summed, made, again)])
    await store.save_turn(recent, messages=[_showing(recent_too)])
    await store.save_turn(ordinary, messages=[_showing(shared)])
    await _aged(store, old, now - timedelta(days=TEMPORARY_DAYS + 1))
    await _aged(store, recent, now - timedelta(days=1))
    await _aged(store, ordinary, now - timedelta(days=400))
    async with store.engine.begin() as conn:
        await conn.execute(
            insert(CompactionRow).values(
                conversation_id=ordinary,
                turns=1,
                made_turn=1,
                made_offset=0,
                summary={"images": [{"id": summed.id, "what": "a chart"}]},
                brain="b",
                tokens_before=1,
                tokens_after=1,
            )
        )
        await conn.execute(
            insert(MediaGenerationRow).values(
                kind="image",
                maker="m",
                provider="p",
                model="m",
                prompt="a cat",
                started_at=now,
                latency_ms=1,
                outcome="made",
                image_id=made.id,
            )
        )
    images.keep(screenshot(45, 30), source="file")  # ``again``, attached anew just now
    await TemporaryChats(store, None, images=images).tick(now)
    assert await store.conversation(old) is None
    assert images.get(only.id) is None
    assert not [n for n in os.listdir(tmp_path) if n.startswith(only.id)]  # and the brain's copy
    for stays in (shared, recent_too, summed, made, again):
        assert images.get(stays.id) is not None, stays
        assert (tmp_path / f"{stays.id}.png").exists()


async def test_no_image_store_deletes_only_the_chat(store: Store, tmp_path: Path) -> None:
    images = ImageStore(tmp_path)
    kept = images.keep(screenshot(40, 30), source="pasted")
    chat = await store.create_conversation(temporary=True)
    await store.save_turn(chat, messages=[_showing(kept)])
    now = datetime.now(UTC)
    await _aged(store, chat, now - timedelta(days=TEMPORARY_DAYS + 1))
    await TemporaryChats(store, None).tick(now)
    assert await store.conversation(chat) is None
    assert images.get(kept.id) is not None


def test_the_images_a_message_names_are_found_in_tool_results_too() -> None:
    a, b = (f"img_{n:016x}" for n in (1, 2))
    shown = ImagePart(id=a, media_type="image/png", width=1, height=1)
    result = ToolResult(
        call_id="c",
        name="screenshot",
        content="done",
        images=(ImagePart(id=b, media_type="image/png", width=1, height=1),),
    )
    asked = Message.assistant(
        tool_calls=(ToolCall(id="c", name="screenshot", arguments_json="{}"),)
    )
    assert named_in(Message(role="user", parts=(shown,)).model_dump(mode="json")) == {a}
    assert named_in(Message(role="tool", parts=(result,)).model_dump(mode="json")) == {b}
    assert named_in(asked.model_dump(mode="json")) == set()
    assert named_in({"type": "image", "id": "not-an-id"}) == set()
