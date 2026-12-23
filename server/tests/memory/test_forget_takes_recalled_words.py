"""Forgetting a memory takes its words out of the chats it was recalled into (security review,
2026-12-23). Recall rides inside the user's saved message (ADR 0007), so a deleted memory's words
stayed in that row and the model read them again on the chat's next turn. What the user typed
themselves is never changed."""

import json
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select

from enzo.agent.prompt import MemorySnippet, render_memory
from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.adapters import anthropic_brain, openai_brain
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import NativePart, TextPart, ToolResult
from enzo.brain.router import Router
from enzo.memory import Memory, memory_tools
from enzo.store.repository import Store
from enzo.store.schema import MessageRow
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import client, config, new_conversation

#: Words only the memory holds: none of the user's messages below say them (but one, on purpose).
SECRET = "EpiPen-77Q"


@pytest.fixture
def memory(store: Store, tmp_path: Path) -> Memory:
    return Memory(store.engine, tmp_path / "Enzo")


def _service(store: Store, memory: Memory, brain: ScriptedBrain) -> ConversationService:
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    return ConversationService(store, router, ToolRegistry(memory_tools(memory)), memory=memory)


async def _rows_saying(store: Store, words: str) -> list[tuple[str, int]]:
    """(role, part) of every saved message part that holds ``words``."""
    async with store.engine.connect() as conn:
        bodies = (await conn.execute(select(MessageRow.role, MessageRow.body))).all()
    return [
        (role, n)
        for role, body in bodies
        for n, part in enumerate(Message.model_validate(body).parts)
        if isinstance(part, TextPart) and words in part.text
    ]


def _prompt_says(brain: ScriptedBrain, words: str) -> bool:
    return any(
        words in p.text
        for m in brain.calls[-1].messages
        for p in m.parts
        if isinstance(p, TextPart)
    )


async def test_forgotten_words_leave_the_saved_chat_and_the_next_prompt(
    store: Store, memory: Memory
) -> None:
    fact = await memory.remember(
        f"Allergic to penicillin and carries an {SECRET}.", kind="fact", said_by="user"
    )
    brain = ScriptedBrain([Message.assistant("Avoid penicillin.")] * 3)
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        ask = {"message": "Am I allergic to penicillin?"}
        await c.post(f"/conversations/{chat}/turns", json=ask)
        assert _prompt_says(brain, SECRET)  # recalled into the message, and saved with it
        assert await _rows_saying(store, SECRET) == [("user", 2)]
        assert (await c.delete(f"/memory/{fact.id}")).status_code == 204
        assert await _rows_saying(store, SECRET) == []
        await c.post(f"/conversations/{chat}/turns", json={"message": "And ibuprofen?"})
        assert not _prompt_says(brain, SECRET)
        assert _prompt_says(brain, "Am I allergic to penicillin?")  # the user's words stay


async def test_an_older_version_goes_too(store: Store, memory: Memory) -> None:
    """A memory corrected since was recalled in its old words: forgetting the memory forgets
    every version, so those words go from the chats too."""
    old = await memory.remember("Lives in Porto-zz9 near the river.", kind="fact")
    brain = ScriptedBrain([Message.assistant("ok")] * 4)
    async with client(_service(store, memory, brain)) as c:
        first = await new_conversation(c)
        await c.post(f"/conversations/{first}/turns", json={"message": "Where do I live?"})
        new = await memory.remember(
            "Lives in Lisbon-zz9 near the river.", kind="fact", replaces=old.id
        )
        second = await new_conversation(c)
        await c.post(f"/conversations/{second}/turns", json={"message": "Where do I live now?"})
        assert await _rows_saying(store, "Porto-zz9") == [("user", 2)]
        assert await _rows_saying(store, "Lisbon-zz9") == [("user", 2)]
        await memory.forget(new.id)
    assert await _rows_saying(store, "Porto-zz9") == []
    assert await _rows_saying(store, "Lisbon-zz9") == []


async def test_what_the_user_typed_is_never_changed(store: Store, memory: Memory) -> None:
    fact = await memory.remember(
        f"Allergic to penicillin and carries an {SECRET}.", kind="fact", said_by="user"
    )
    brain = ScriptedBrain([Message.assistant("Noted.")] * 2)
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        said = f"I'm allergic to penicillin, so I always carry my {SECRET}."
        await c.post(f"/conversations/{chat}/turns", json={"message": said})
        await memory.forget(fact.id)
    assert await _rows_saying(store, SECRET) == [("user", 0)]  # their own words, untouched


async def test_replies_after_an_edited_message_drop_their_replayed_thinking(
    store: Store, memory: Memory
) -> None:
    """A provider checks that replayed thinking follows the history it was made with. Once a
    message before it is edited, that thinking is dropped from the saved replies after it, so
    the next turn sends a history the provider accepts; the reply's words stay."""
    fact = await memory.remember(f"Carries an {SECRET} for penicillin.", kind="fact")
    thinking = NativePart(provider="anthropic", payload={"content": [{"type": "thinking"}]})
    reply = Message(role="assistant", parts=(thinking, TextPart(text="Avoid penicillin.")))
    brain = ScriptedBrain([reply, Message.assistant("ok")])
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        ask = {"message": "Am I allergic to penicillin?"}
        await c.post(f"/conversations/{chat}/turns", json=ask)
        await memory.forget(fact.id)
    history = await store.history(uuid.UUID(chat))
    assert not any(isinstance(p, NativePart) for m in history for p in m.parts)
    assert any(m.text == "Avoid penicillin." for m in history if m.role == "assistant")


async def test_the_chat_still_goes_to_each_provider_after_the_edit(
    store: Store, memory: Memory
) -> None:
    """A tool loop saved with each provider's native parts (Claude's thinking, OpenAI's
    reasoning items). After the edit, both adapters build the history from the canonical parts:
    no replayed thinking, every tool call still paired with its result, the user's words as
    they typed them, and the forgotten words nowhere."""
    fact = await memory.remember(f"Carries an {SECRET} for penicillin.", kind="fact")
    kept = await memory.remember("Prefers pharmacies open late.", kind="preference")
    recalled = render_memory(
        [
            MemorySnippet(fact.text, "the user said it", date(2026, 12, 1), fact.id),
            MemorySnippet(kept.text, "the user said it", date(2026, 12, 1), kept.id),
        ]
    )
    typed = "Am I allergic to penicillin?"
    call = ToolCall(id="call_1", name="find_pharmacy", arguments_json='{"open": "late"}')
    claude = NativePart(
        provider="anthropic",
        payload={
            "content": [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "tool_use", "id": "call_1", "name": "find_pharmacy", "input": {}},
            ]
        },
    )
    gpt = NativePart(
        provider="openai",
        payload={"output": [{"type": "reasoning", "encrypted_content": "enc", "summary": []}]},
    )
    chat = await store.create_conversation()
    await store.save_turn(
        chat,
        messages=[
            Message(
                role="user",
                parts=(TextPart(text=typed), TextPart(text="[sent now]"), TextPart(text=recalled)),
            ),
            Message(role="assistant", parts=(claude, gpt, call)),
            Message(
                role="tool",
                parts=(
                    ToolResult(
                        call_id="call_1", name="find_pharmacy", content="Late Night Pharmacy"
                    ),
                ),
            ),
            Message(role="assistant", parts=(claude, gpt, TextPart(text="Avoid penicillin."))),
        ],
    )
    await memory.forget(fact.id)
    history = await store.history(chat)
    user = history[0]
    assert [p.text for p in user.parts if isinstance(p, TextPart)][:2] == [typed, "[sent now]"]
    third = user.parts[2]
    assert isinstance(third, TextPart)
    assert kept.text in third.text  # the memory still kept stays in the message
    _system, claude_wire = anthropic_brain.to_wire_messages([Message.system("s"), *history])
    gpt_wire = openai_brain.to_wire_input(history, "openai")
    for wire in (claude_wire, gpt_wire):
        dumped = json.dumps(wire)
        assert SECRET not in dumped
        assert typed in dumped
        assert '"thinking"' not in dumped
        assert '"reasoning"' not in dumped
        assert "Avoid penicillin." in dumped
    uses = [b["id"] for m in claude_wire for b in m["content"] if b.get("type") == "tool_use"]
    results = [
        b["tool_use_id"]
        for m in claude_wire
        for b in m["content"]
        if b.get("type") == "tool_result"
    ]
    assert uses == results == ["call_1"]
    calls = [i["call_id"] for i in gpt_wire if i.get("type") == "function_call"]
    outputs = [i["call_id"] for i in gpt_wire if i.get("type") == "function_call_output"]
    assert calls == outputs == ["call_1"]
