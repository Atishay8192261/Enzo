"""Forgetting a memory takes its words out of the chats it was recalled into (security review,
2026-12-23). Recall rides inside the user's saved message (ADR 0007), so a deleted memory's words
stayed in that row and the model read them again on the chat's next turn. What the user typed
themselves is never changed."""

import asyncio
import json
import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select, text

from enzo.agent.loop import AiAway
from enzo.agent.prompt import MemorySnippet, render_memory
from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.adapters import anthropic_brain, openai_brain
from enzo.brain.errors import ProviderConnectionError
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import NativePart, TextPart, ToolResult
from enzo.brain.router import Router
from enzo.compaction.summary import fold
from enzo.memory import Memory, memory_tools
from enzo.store.recalled import NO_WORDS
from enzo.store.repository import Store
from enzo.store.schema import MessageRow
from enzo.tools.registry import ToolRegistry
from tests.agent.test_loop import reply
from tests.gateway.test_api import client, config, events, new_conversation

#: Words only the memory holds: none of the user's messages below say them (but one, on purpose).
SECRET = "Teal-77Q"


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
        f"The gym locker has a {SECRET} sticker.", kind="fact", said_by="user"
    )
    brain = ScriptedBrain([Message.assistant("The blue locker.")] * 3)
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        ask = {"message": "Which locker is mine?"}
        await c.post(f"/conversations/{chat}/turns", json=ask)
        assert _prompt_says(brain, SECRET)  # recalled into the message, and saved with it
        assert await _rows_saying(store, SECRET) == [("user", 2)]
        assert (await c.delete(f"/memory/{fact.id}")).status_code == 204
        assert await _rows_saying(store, SECRET) == []
        await c.post(f"/conversations/{chat}/turns", json={"message": "And the door?"})
        assert not _prompt_says(brain, SECRET)
        assert _prompt_says(brain, "Which locker is mine?")  # the user's words stay


async def test_a_forgotten_allergy_is_gone_from_the_next_message(
    store: Store, memory: Memory
) -> None:
    """An allergy comes with every message in the instructions (ADR 0121), never in the saved
    chat: once forgotten, it is in neither."""
    fact = await memory.remember("Severe allergy to walnuts-91K.", kind="fact", said_by="user")
    brain = ScriptedBrain([Message.assistant("ok")] * 2)
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "Pick me a snack"})
        assert _prompt_says(brain, "walnuts-91K")
        assert await _rows_saying(store, "walnuts-91K") == []
        assert (await c.delete(f"/memory/{fact.id}")).status_code == 204
        await c.post(f"/conversations/{chat}/turns", json={"message": "And a drink?"})
        assert not _prompt_says(brain, "walnuts-91K")
    assert await _anywhere(store, "walnuts-91K") == []


async def test_what_is_forgotten_while_no_ai_answers_is_not_sent_when_one_does(
    store: Store, memory: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.tries.OUTAGE_S", 60.0)
    monkeypatch.setattr("enzo.tries.OUTAGE_WAITS_S", (0.05,))
    gone = await memory.remember(f"The gym locker has a {SECRET} sticker.", kind="fact")
    await memory.remember("The gym locker is on floor 4-kept.", kind="fact")
    diet = await memory.remember("Severe allergy to walnuts-91K.", kind="fact", said_by="user")
    look = ToolCall(id="c1", name="search_memory", arguments_json='{"query":"gym locker"}')
    down = ProviderConnectionError("gone", provider="fake", model="m")
    brain = ScriptedBrain(
        [Message.assistant(tool_calls=(look,)), down, Message.assistant("On floor 4.")]
    )
    svc = _service(store, memory, brain)
    async for event in await svc.send(await store.create_conversation(), "Which locker is mine?"):
        if isinstance(event, AiAway):
            assert _prompt_says(brain, SECRET)
            await memory.forget(gone.id)
            await memory.forget(diet.id)
    sent = "".join(m.model_dump_json() for m in brain.calls[-1].messages)
    assert SECRET not in sent
    assert "walnuts-91K" not in sent
    assert "floor 4-kept" in sent  # what is still known stays
    assert sum(len(m.tool_calls) for m in brain.calls[-1].messages) == 1  # and so does the step


async def test_a_step_that_was_cut_off_does_not_keep_what_is_forgotten_in_the_wait(
    store: Store, memory: Memory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("enzo.tries.OUTAGE_S", 60.0)
    monkeypatch.setattr("enzo.tries.OUTAGE_WAITS_S", (0.3,))
    gone = await memory.remember(f"The gym locker has a {SECRET} sticker.", kind="fact")
    look = ToolCall(id="c1", name="search_memory", arguments_json='{"query":"gym')
    cut = reply(Message.assistant(tool_calls=(look,)), "max_tokens")
    down = ProviderConnectionError("gone", provider="fake", model="m")
    brain = ScriptedBrain([cut, down, Message.assistant("I don't know.")])
    svc = _service(store, memory, brain)
    async for event in await svc.send(await store.create_conversation(), "Which locker is mine?"):
        if isinstance(event, AiAway):
            assert _prompt_says(brain, SECRET)
            await memory.forget(gone.id)
    assert not _prompt_says(brain, SECRET)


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
        f"The gym locker has a {SECRET} sticker.", kind="fact", said_by="user"
    )
    brain = ScriptedBrain([Message.assistant("Noted.")] * 2)
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        said = f"My locker is the one with the {SECRET} sticker."
        await c.post(f"/conversations/{chat}/turns", json={"message": said})
        await memory.forget(fact.id)
    assert await _rows_saying(store, SECRET) == [("user", 0)]  # their own words, untouched


async def test_replies_after_an_edited_message_drop_their_replayed_thinking(
    store: Store, memory: Memory
) -> None:
    """A provider checks that replayed thinking follows the history it was made with. Once a
    message before it is edited, that thinking is dropped from the saved replies after it, so
    the next turn sends a history the provider accepts; the reply's words stay."""
    fact = await memory.remember(f"Put a {SECRET} sticker on the locker.", kind="fact")
    thinking = NativePart(provider="anthropic", payload={"content": [{"type": "thinking"}]})
    reply = Message(role="assistant", parts=(thinking, TextPart(text="The blue locker.")))
    brain = ScriptedBrain([reply, Message.assistant("ok")])
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        ask = {"message": "Which locker is mine?"}
        await c.post(f"/conversations/{chat}/turns", json=ask)
        await memory.forget(fact.id)
    history = await store.history(uuid.UUID(chat))
    assert not any(isinstance(p, NativePart) for m in history for p in m.parts)
    assert any(m.text == "The blue locker." for m in history if m.role == "assistant")


async def test_the_chat_still_goes_to_each_provider_after_the_edit(
    store: Store, memory: Memory
) -> None:
    """A tool loop saved with each provider's native parts (Claude's thinking, OpenAI's
    reasoning items). After the edit, both adapters build the history from the canonical parts:
    no replayed thinking, every tool call still paired with its result, the user's words as
    they typed them, and the forgotten words nowhere."""
    fact = await memory.remember(f"Put a {SECRET} sticker on the locker.", kind="fact")
    kept = await memory.remember("Prefers pharmacies open late.", kind="preference")
    recalled = render_memory(
        [
            MemorySnippet(fact.text, "the user said it", date(2026, 12, 1), fact.id),
            MemorySnippet(kept.text, "the user said it", date(2026, 12, 1), kept.id),
        ]
    )
    typed = "Which locker is mine?"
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
            Message(role="assistant", parts=(claude, gpt, TextPart(text="The blue locker."))),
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
        assert "The blue locker." in dumped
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


async def _anywhere(store: Store, words: str) -> list[str]:
    """Every saved place in the database that still says ``words``: messages (any part, any
    role), the step ledger and the approval cards."""
    found = []
    async with store.engine.connect() as conn:
        for table in ("messages", "tool_calls", "approvals"):
            rows = await conn.execute(text(f"SELECT row_to_json(t)::text FROM {table} t"))  # noqa: S608
            found += [f"{table}: {r}" for (r,) in rows if words in r]
    return found


def _call(call_id: str, name: str, **args: object) -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments_json=json.dumps(args))


async def test_tool_results_and_the_call_that_saved_it_lose_the_words_and_stay_paired(
    store: Store, memory: Memory
) -> None:
    """Enzo saved the memory with ``remember`` and found it again with ``search_memory``: after
    the delete neither the results, the call's arguments, the step ledger nor its label say it,
    and every call still has its result."""
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(_call("c1", "remember", text=f"Carries an {SECRET}.", kind="fact"),)
            ),
            Message.assistant("Saved."),
            Message.assistant(tool_calls=(_call("c2", "search_memory", query="carries"),)),
            Message.assistant("You carry one."),
            Message.assistant("ok"),
        ]
    )
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "I carry an injector"})
        await c.post(f"/conversations/{chat}/turns", json={"message": "What do I carry?"})
        assert await _anywhere(store, SECRET)  # saved in the steps and their results
        (fact,) = await memory.all()
        assert (await c.delete(f"/memory/{fact.id}")).status_code == 204
        assert await _anywhere(store, SECRET) == []
        history = await store.history(uuid.UUID(chat))
        calls = [p.id for m in history for p in m.parts if isinstance(p, ToolCall)]
        results = [p.call_id for m in history for p in m.parts if isinstance(p, ToolResult)]
        assert calls == results == ["c1", "c2"]
        found = next(
            p for m in history for p in m.parts if isinstance(p, ToolResult) and p.call_id == "c2"
        )
        assert json.loads(found.content)["memories"][0]["text"] == "[forgotten]"
        await c.post(f"/conversations/{chat}/turns", json={"message": "And now?"})
        assert not any(SECRET in m.model_dump_json() for m in brain.calls[-1].messages)


class Slow(ScriptedBrain):
    """Waits at its ``slow``-th call until ``go`` is set: a reply that takes a while."""

    def __init__(self, script: list[Message], slow: int) -> None:
        super().__init__(script)
        self.slow, self.asked, self.go = slow, asyncio.Event(), asyncio.Event()

    async def chat(self, messages, **kw):  # type: ignore[no-untyped-def]
        if len(self.calls) + 1 == self.slow:
            self.asked.set()
            await self.go.wait()
        return await super().chat(messages, **kw)


async def test_a_delete_during_a_slow_reply_never_waits_for_it_and_the_save_loses_the_words(
    store: Store, memory: Memory
) -> None:
    """The turn recalled the memory and found it with a tool before the delete; it saves after.
    The delete does not wait for the model (the lock is held only while saving), and the
    turn's own save loses the words."""
    fact = await memory.remember(f"Put a {SECRET} sticker on the locker.", kind="fact")
    brain = Slow(
        [
            Message.assistant(tool_calls=(_call("c1", "search_memory", query="locker"),)),
            Message.assistant("The blue locker."),
        ],
        slow=2,
    )
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        turn = asyncio.create_task(
            c.post(f"/conversations/{chat}/turns", json={"message": "Which locker is mine?"})
        )
        await asyncio.wait_for(brain.asked.wait(), 10)
        deleted = await asyncio.wait_for(c.delete(f"/memory/{fact.id}"), 5)  # not after the reply
        assert deleted.status_code == 204
        brain.go.set()
        await turn
    assert await _anywhere(store, SECRET) == []
    assert await _rows_saying(store, "Which locker is mine?") == [("user", 0)]


async def test_the_models_own_forget_in_an_open_tool_loop(store: Store, memory: Memory) -> None:
    """A turn waits on the user's yes to Enzo's ``forget`` of one memory while the user deletes
    another in Settings. The waiting turn still resumes; both memories' words are gone, the card
    that asked included."""
    other = await memory.remember("Gym on Tuesdays-88R.", kind="fact")
    fact = await memory.remember(f"Put a {SECRET} sticker on the locker.", kind="fact")
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(_call("c1", "search_memory", query="locker"),)),
            Message.assistant(tool_calls=(_call("c2", "forget", id=fact.id),)),
            Message.assistant("Forgotten."),
        ]
    )
    async with client(_service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        said = {"message": "Forget my locker note, and what about the gym?"}
        got = events((await c.post(f"/conversations/{chat}/turns", json=said)).text)
        (card,) = [d for k, d in got if k == "approval_needed"]
        assert (await c.delete(f"/memory/{other.id}")).status_code == 204  # while it waits
        assert await _anywhere(store, "Tuesdays-88R") == []
        endpoint = f"/conversations/{chat}/approvals/{card['id']}"
        assert (await c.post(endpoint, json={"approved": True})).status_code == 204
        resumed = events((await c.post(f"/conversations/{chat}/resume")).text)
        assert resumed[-1][1]["text"] == "Forgotten."
    assert await _anywhere(store, SECRET) == []
    assert await _anywhere(store, "Tuesdays-88R") == []
    assert await memory.all() == []


async def test_two_deletes_at_once_over_the_same_chats_both_finish(
    store: Store, memory: Memory, tmp_path: Path
) -> None:
    """Two deletes at the same moment (two processes: two locks) over chats that recalled both
    memories take turns and both finish; neither memory's words stay."""
    first = await memory.remember(f"Put a {SECRET} sticker on the locker.", kind="fact")
    second = await memory.remember("Moved to another locker in 2019-44T.", kind="fact")
    brain = ScriptedBrain([Message.assistant("ok")] * 3)
    async with client(_service(store, memory, brain)) as c:
        for _ in range(3):
            chat = await new_conversation(c)
            await c.post(f"/conversations/{chat}/turns", json={"message": "locker?"})
    assert await _anywhere(store, SECRET)
    assert await _anywhere(store, "2019-44T")
    elsewhere = Memory(store.engine, tmp_path / "Other")
    await asyncio.wait_for(asyncio.gather(memory.forget(first.id), elsewhere.forget(second.id)), 20)
    assert await _anywhere(store, SECRET) == []
    assert await _anywhere(store, "2019-44T") == []


async def test_a_reply_that_was_only_thinking_still_goes_to_each_provider(
    store: Store, memory: Memory
) -> None:
    """A stopped reply saved with nothing but Claude's thinking: once the history before it is
    edited, its thinking goes and a short placeholder stands in, so neither adapter sends an
    empty reply (refused) or thinking after an edited history."""
    fact = await memory.remember(f"Put a {SECRET} sticker on the locker.", kind="fact")
    recalled = render_memory(
        [MemorySnippet(fact.text, "the user said it", date(2026, 12, 1), fact.id)]
    )
    thinking = NativePart(
        provider="anthropic",
        payload={"content": [{"type": "thinking", "thinking": "", "signature": "sig"}]},
    )
    chat = await store.create_conversation()
    await store.save_turn(
        chat,
        messages=[
            Message(role="user", parts=(TextPart(text="Locker?"), TextPart(text=recalled))),
            Message(role="assistant", parts=(thinking,)),
        ],
    )
    await memory.forget(fact.id)
    history = await store.history(chat)
    assert history[1].parts == (TextPart(text=NO_WORDS),)
    _system, claude = anthropic_brain.to_wire_messages([Message.system("s"), *history])
    assert claude[1] == {"role": "assistant", "content": [{"type": "text", "text": NO_WORDS}]}
    gpt = openai_brain.to_wire_input(history, "openai")
    assert any(NO_WORDS in json.dumps(i) for i in gpt)
    assert "thinking" not in json.dumps(claude)


def test_a_chat_summary_reads_only_what_the_user_typed() -> None:
    """Point 1: the summarizer never reads the recalled memory with a message (only the user's
    words and Enzo's replies), so a summary repeats a deleted memory only if Enzo's own reply
    said it; those words are Enzo's and stay, as the delete question and privacy notes say."""
    recalled = render_memory(
        [MemorySnippet(f"Carries an {SECRET}.", "you said it", date(2026, 12, 1), 7)]
    )
    user = Message(role="user", parts=(TextPart(text="Locker?"), TextPart(text=recalled)))
    folded = fold({0: [user, Message.assistant("Avoid it.")]}, None, limit=10_000)
    assert "Locker?" in folded.text
    assert SECRET not in folded.text
