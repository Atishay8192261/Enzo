"""What Enzo used (ADR 0084), over HTTP with real Postgres: the memories and past chats that went
into a reply's prompt are shown with it, live and when the chat is opened again; a memory
forgotten since reads as forgotten, and only what survived the recall budget counts."""

import json
from pathlib import Path
from typing import Any

import httpx2

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.memory import Memory, memory_tools
from enzo.semantic import SemanticIndex, search_tools
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import client, config, events, new_conversation
from tests.semantic.embedders import ConceptEmbedder


def service(
    store: Store, brain: ScriptedBrain, tmp_path: Path, recall_tokens: int | None = None
) -> ConversationService:
    index = SemanticIndex(store.engine, ConceptEmbedder())
    memory = Memory(store.engine, tmp_path / "Enzo", index=index)
    cfg = config()
    if recall_tokens is not None:
        cfg = cfg.model_copy(
            update={"context": cfg.context.model_copy(update={"recall_tokens": recall_tokens})}
        )
    router = Router(cfg, build=lambda _c: brain, available=lambda _c: True)
    tools = ToolRegistry([*memory_tools(memory), *search_tools(index)])
    return ConversationService(store, router, tools, memory=memory, index=index)


def remember(text: str) -> Message:
    args = json.dumps({"text": text, "kind": "preference"})
    return Message.assistant(tool_calls=(ToolCall(id="r1", name="remember", arguments_json=args),))


async def say(c: httpx2.AsyncClient, chat: str, words: str) -> dict[str, Any]:
    r = await c.post(f"/conversations/{chat}/turns", json={"message": words})
    return dict(events(r.text)[-1][1])


async def replies(c: httpx2.AsyncClient, chat: str) -> list[dict[str, Any]]:
    got = (await c.get(f"/conversations/{chat}/messages")).json()
    return [m for m in got if m["role"] == "assistant"]


async def teach_shellfish_and_ramen(c: httpx2.AsyncClient, svc: ConversationService) -> None:
    """A chat that teaches a memory, and another that leaves a past chat about ramen."""
    first = await new_conversation(c)
    await say(c, first, "I can't eat shellfish")
    lunch = await new_conversation(c)
    await say(c, lunch, "Find ramen near work")
    assert svc.index is not None
    await svc.index.sync()


SCRIPT = [
    remember("Allergic to shellfish."),
    Message.assistant("Noted."),
    Message.assistant("Try Ippudo on 4th."),
    Message.assistant("Better not: shrimp is shellfish."),
    Message.assistant("It was Ippudo on 4th."),
    Message.assistant("Capital of Peru is Lima."),
]


async def test_the_memories_and_past_chats_in_the_prompt_are_shown_with_the_reply(
    store: Store, tmp_path: Path
) -> None:
    svc = service(store, ScriptedBrain(SCRIPT), tmp_path)
    async with client(svc) as c:
        await teach_shellfish_and_ramen(c, svc)
        later = await new_conversation(c)
        done = await say(c, later, "Shrimp scampi ok? Which noodle soup spot did you suggest?")
        assert done["used"]["memories"] == ["Allergic to shellfish."]
        assert done["used"]["memory_numbers"] == [1]  # what /forget takes
        # The chat that taught the memory is a past chat too.
        assert sorted(done["used"]["chats"]) == ["Find ramen near work", "I can't eat shellfish"]
        # Opened again, the same words are on the same reply.
        (reply,) = await replies(c, later)
        assert reply["used"] == done["used"]
        # A message nothing was recalled for shows nothing, live and after.
        other = await new_conversation(c)
        done = await say(c, other, "Capital of Peru?")
        assert done["used"] is None
        (reply,) = await replies(c, other)
        assert "used" not in reply


async def test_a_memory_forgotten_since_reads_as_forgotten_never_its_old_words(
    store: Store, tmp_path: Path
) -> None:
    svc = service(store, ScriptedBrain(SCRIPT), tmp_path)
    assert svc.memory is not None
    async with client(svc) as c:
        await teach_shellfish_and_ramen(c, svc)
        later = await new_conversation(c)
        await say(c, later, "Shrimp scampi ok?")
        await svc.memory.forget(1)
        (reply,) = await replies(c, later)
        assert reply["used"]["memories"] == [None]
        assert reply["used"]["memory_numbers"] == [None]  # nothing left to act on
        assert "Allergic" not in json.dumps(reply["used"])


async def test_a_chat_deleted_since_is_no_longer_listed(store: Store, tmp_path: Path) -> None:
    svc = service(store, ScriptedBrain(SCRIPT), tmp_path)
    async with client(svc) as c:
        await teach_shellfish_and_ramen(c, svc)
        later = await new_conversation(c)
        await say(c, later, "Which noodle soup spot did you suggest?")
        (lunch,) = [x for x in await store.chats(10) if x.title == "Find ramen near work"]
        assert (await c.delete(f"/conversations/{lunch.id}")).status_code in (200, 204)
        (reply,) = await replies(c, later)
        assert reply["used"]["chats"] == []


async def test_only_what_fits_the_recall_budget_is_counted(store: Store, tmp_path: Path) -> None:
    svc = service(store, ScriptedBrain(SCRIPT), tmp_path)
    async with client(svc) as c:
        await teach_shellfish_and_ramen(c, svc)
        await _only_when_it_fits(c)
        full = await say(
            c,
            await new_conversation(c),
            "Shrimp scampi ok? Which noodle soup spot did you suggest?",
        )
        assert full["used"]["chats"] != []
    # Past chats go first when the budget is short (spec §5.2): they are not listed.
    short = service(store, ScriptedBrain(SCRIPT[2:]), tmp_path, recall_tokens=250)
    assert short.index is not None
    await short.index.sync()
    async with client(short) as c:
        done = await say(
            c,
            await new_conversation(c),
            "Shrimp scampi ok? Which noodle soup spot did you suggest?",
        )
        assert done["used"]["memories"] == ["Allergic to shellfish."]
        assert done["used"]["chats"] == []


async def test_each_reply_of_a_long_chat_carries_its_own_message_s_recall(
    store: Store, tmp_path: Path
) -> None:
    svc = service(store, ScriptedBrain(SCRIPT), tmp_path)
    async with client(svc) as c:
        await teach_shellfish_and_ramen(c, svc)
        later = await new_conversation(c)
        await say(c, later, "Capital of Peru?")
        await say(c, later, "Shrimp scampi ok?")
        await say(c, later, "And the capital of Chile?")
        first, second, third = await replies(c, later)
        assert "used" not in first
        assert second["used"]["memories"] == ["Allergic to shellfish."]
        assert "used" not in third


async def test_a_budget_too_small_for_anything_counts_nothing(store: Store, tmp_path: Path) -> None:
    svc = service(store, ScriptedBrain(SCRIPT), tmp_path)
    async with client(svc) as c:
        await teach_shellfish_and_ramen(c, svc)
        await _only_when_it_fits(c)
    none = service(store, ScriptedBrain(SCRIPT[2:]), tmp_path, recall_tokens=10)
    assert none.index is not None
    await none.index.sync()
    async with client(none) as c:
        chat = await new_conversation(c)
        done = await say(c, chat, "Shrimp scampi ok? Which noodle soup spot did you suggest?")
        assert done["used"] is None
        (reply,) = await replies(c, chat)
        assert "used" not in reply


async def _only_when_it_fits(c: httpx2.AsyncClient) -> None:
    """An allergy comes with every message, outside the recall budget (ADR 0121): taken off, it is
    recalled like any other memory."""
    (allergy,) = (await c.get("/memory")).json()["memories"]
    done = await c.put(f"/memory/{allergy['id']}/always", json={"always": False})
    assert done.status_code == 200
