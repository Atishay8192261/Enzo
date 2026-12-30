"""A step that saved a memory or a person and then lost its answer (Enzo was cut off, or it was too
slow) has a result that names no record (ADR 0116). Forgetting the record still takes its words out
of that step: its arguments, its label, its card, and the note that says Enzo was cut off."""

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.memory import Memory, memory_tools
from enzo.people import People, Tracked, people_tools
from enzo.people.store import NewFact
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.agent.test_loop import make_router

SECRET = "Likes-zebras-77Q"
OTHER = "Likes-otters-31J"


class Saved:
    """Runs the real save, then never answers: what a crash right after it looks like."""

    def __init__(self, save: Callable[..., Awaitable[Any]]) -> None:
        self.save, self.done = save, asyncio.Event()

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        await self.save(*args, **kwargs)
        self.done.set()
        await asyncio.Event().wait()


def _call(name: str, args: dict[str, object], call_id: str = "c1") -> Message:
    made = ToolCall(id=call_id, name=name, arguments_json=json.dumps(args))
    return Message.assistant(tool_calls=(made,))


def _service(store: Store, tools: ToolRegistry, *script: Message) -> ConversationService:
    return ConversationService(store, make_router(ScriptedBrain(list(script))), tools)


async def _say(service: ConversationService, chat: uuid.UUID, words: str) -> None:
    async for _ in await service.send(chat, words):
        pass


async def _cut_after(saved: Saved, store: Store, tools: ToolRegistry, call: Message) -> uuid.UUID:
    """A chat whose step saved and was cut off, as the next start leaves it."""
    chat = await store.create_conversation()
    first = _service(store, tools, call)
    turn = asyncio.create_task(_say(first, chat, "Keep that in mind"))
    await asyncio.wait_for(saved.done.wait(), 10)
    await first.cancel(chat)
    await turn
    await _service(store, tools).recover()
    return chat


async def _saying(store: Store, words: str) -> list[str]:
    """Where a saved chat still holds ``words``."""
    async with store.engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT role, body::text FROM messages UNION ALL "
                "SELECT 'step', concat(label, arguments_json, result) FROM tool_calls UNION ALL "
                "SELECT 'card', concat(summary, detail, arguments::text) FROM approvals"
            )
        )
        return sorted(where for where, body in rows if words in body)


@pytest.fixture
def people(store: Store, tmp_path: Path) -> People:
    return People(store.engine, tmp_path / "Enzo")


@pytest.fixture
def memory(store: Store, tmp_path: Path) -> Memory:
    return Memory(store.engine, tmp_path / "Enzo")


async def test_a_memory_whose_step_was_cut_off_is_forgotten_in_the_chat_too(
    store: Store, memory: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = Saved(memory.remember)
    monkeypatch.setattr(memory, "remember", saved)
    call = _call("remember", {"text": SECRET, "kind": "fact"})
    chat = await _cut_after(saved, store, ToolRegistry(memory_tools(memory)), call)
    (fact,) = await memory.all()
    assert await _saying(store, SECRET) == ["assistant", "assistant", "step"]
    await memory.forget(fact.id)
    assert await _saying(store, SECRET) == []
    last = (await store.history(chat))[-1]
    assert "Enzo was cut off while it was doing this: “[forgotten]”" in last.text


async def test_a_memory_saved_by_a_step_that_was_too_slow_is_forgotten_too(
    store: Store, memory: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(memory, "remember", Saved(memory.remember))
    tools = [replace(t, timeout_s=0.5) if t.name == "remember" else t for t in memory_tools(memory)]
    call = _call("remember", {"text": SECRET, "kind": "fact"})
    chat = await store.create_conversation()
    service = _service(store, ToolRegistry(tools), call, Message.assistant("Not sure it's kept."))
    await _say(service, chat, "Keep that in mind")
    (fact,) = await memory.all()
    assert await _saying(store, SECRET) == ["assistant", "step"]
    await memory.forget(fact.id)
    assert await _saying(store, SECRET) == []


async def test_another_memorys_cut_step_keeps_its_words(
    store: Store, memory: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = await memory.remember(SECRET, kind="fact")
    saved = Saved(memory.remember)
    monkeypatch.setattr(memory, "remember", saved)
    call = _call("remember", {"text": OTHER, "kind": "fact"})
    await _cut_after(saved, store, ToolRegistry(memory_tools(memory)), call)
    before = await _saying(store, OTHER)
    assert before
    await memory.forget(gone.id)
    assert await _saying(store, OTHER) == before


@pytest.fixture
async def priya(store: Store, people: People, monkeypatch: pytest.MonkeyPatch) -> int:
    """Priya, kept by a step that was cut off."""
    saved = Saved(people.note)
    monkeypatch.setattr(people, "note", saved)
    args: dict[str, object] = {
        "name": "Priya-zz9",
        "relation": "sister",
        "birthday": "1990-06-02",
        "facts": [{"kind": "likes", "text": SECRET}],
    }
    tools = ToolRegistry(people_tools(people, Tracked(store.engine)))
    await _cut_after(saved, store, tools, _call("note_person", args))
    (person,) = await people.find(None)
    return person.id


async def test_a_person_whose_step_was_cut_off_is_forgotten_in_the_chat_too(
    store: Store, people: People, priya: int
) -> None:
    assert await _saying(store, SECRET)
    await people.forget(priya)
    assert await _saying(store, SECRET) == []
    assert await _saying(store, "Priya-zz9") == []


async def test_someone_else_with_the_same_name_keeps_theirs(
    store: Store, people: People, priya: int
) -> None:
    before = await _saying(store, "Priya-zz9")
    async with store.engine.begin() as conn:  # a namesake, whom the cut step was not about
        other = await conn.scalar(
            text("INSERT INTO people (name) VALUES ('Priya-zz9') RETURNING id")
        )
    assert other is not None
    await people.forget(other)
    assert await _saying(store, "Priya-zz9") == before


@pytest.mark.parametrize("words", [SECRET, "1990-06-02"])
async def test_one_forgotten_fact_leaves_the_cut_step_and_the_rest_stays(
    store: Store, people: People, priya: int, words: str
) -> None:
    (person,) = await people.find(None)
    kind = "likes" if words == SECRET else "birthday"
    (fact,) = [f for f in person.facts if f.kind == kind]
    assert await _saying(store, words)
    await people.forget(priya, fact=fact.id)
    assert await _saying(store, words) == []
    assert await _saying(store, "sister")
    assert await _saying(store, "Priya-zz9")


async def test_a_call_that_never_made_sense_does_not_stop_a_forget(
    store: Store, memory: Memory, people: People
) -> None:
    """A model's malformed call is a failed step too."""
    tools = ToolRegistry([*memory_tools(memory), *people_tools(people, Tracked(store.engine))])
    odd: list[dict[str, object]] = [
        {"name": "Priya-zz9", "facts": "not a list", "ties": [3, None], "aliases": {"a": [1]}},
        {"person": ["x"], "facts": [["y"]]},
    ]
    script = [_call("note_person", args, f"c{n}") for n, args in enumerate(odd)]
    script += [_call("remember", {"text": ["no"]}, "c8"), Message.assistant("Sorry.")]
    await _say(_service(store, tools, *script), await store.create_conversation(), "Keep that")
    noted = await people.note(name="Priya-zz9", facts=[NewFact("likes", SECRET)])
    fact = await memory.remember(SECRET, kind="fact")
    await memory.forget(fact.id)
    await people.forget(noted.person.id)
    assert await people.find(None) == []
