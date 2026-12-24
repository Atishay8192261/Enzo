"""Forgetting a person, or one fact about them, takes their lines out of the chats they rode into
(security review, 2026-12-23): the people part of a message is saved with it (ADR 0007), so a
forgotten person's facts stayed there and the model read them again on that chat's next turn.
What the user typed themselves is never changed."""

import asyncio
import json
import uuid
from pathlib import Path

from sqlalchemy import select, text

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextPart, ToolResult
from enzo.brain.router import Router
from enzo.memory import Memory, memory_tools
from enzo.people import People, Tracked, people_tools
from enzo.people.store import NewFact, NewTie
from enzo.people.tools import ForgetParams
from enzo.store.repository import Store
from enzo.store.schema import ApprovalRow, MessageRow
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import client, config, new_conversation

SECRET = "Allergic-to-kiwi-55K"
KEPT = "Loves-hiking-31J"


def _service(store: Store, people: People, brain: ScriptedBrain) -> ConversationService:
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    return ConversationService(store, router, ToolRegistry([]), people=people)


async def _parts_saying(store: Store, words: str) -> list[int]:
    """The part number of every saved user message part that holds ``words``."""
    async with store.engine.connect() as conn:
        bodies = (
            await conn.scalars(select(MessageRow.body).where(MessageRow.role == "user"))
        ).all()
    return [
        n
        for body in bodies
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


async def test_a_forgotten_person_leaves_the_saved_chat_and_the_next_prompt(
    store: Store, people: People
) -> None:
    priya = await people.note(name="Priya", facts=[NewFact("food", SECRET)])
    brain = ScriptedBrain([Message.assistant("ok")] * 3)
    async with client(_service(store, people, brain)) as c:
        chat = await new_conversation(c)
        await c.post(
            f"/conversations/{chat}/turns", json={"message": "What should I cook for Priya?"}
        )
        assert _prompt_says(brain, SECRET)
        assert len(await _parts_saying(store, SECRET)) == 1
        await people.forget(priya.person.id)
        assert await _parts_saying(store, SECRET) == []
        assert await _parts_saying(store, f"#{priya.person.id} Priya") == []
        await c.post(f"/conversations/{chat}/turns", json={"message": "And dessert?"})
        assert not _prompt_says(brain, SECRET)
        assert _prompt_says(brain, "What should I cook for Priya?")  # the user's words stay


async def test_one_forgotten_fact_goes_and_the_rest_of_the_person_stays(
    store: Store, people: People
) -> None:
    priya = await people.note(name="Priya", facts=[NewFact("food", SECRET), NewFact("likes", KEPT)])
    gone = next(f for f in priya.person.facts if f.text == SECRET)
    brain = ScriptedBrain([Message.assistant("ok")] * 2)
    async with client(_service(store, people, brain)) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "Plan a day with Priya"})
        await people.forget(priya.person.id, fact=gone.id)
    assert await _parts_saying(store, SECRET) == []
    assert len(await _parts_saying(store, KEPT)) == 1
    assert len(await _parts_saying(store, f"#{priya.person.id} Priya")) == 1


async def test_a_forgotten_persons_tie_leaves_the_other_persons_record(
    store: Store, people: People
) -> None:
    """Sam's record showed "Priya is Sam's sister": that line goes with Priya; Sam stays."""
    sam = await people.note(name="Sam", facts=[NewFact("likes", KEPT)])
    priya = await people.note(name="Priya", ties=[NewTie("Sam", "sister")])
    brain = ScriptedBrain([Message.assistant("ok")] * 2)
    async with client(_service(store, people, brain)) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "Gift for Sam?"})
        assert len(await _parts_saying(store, "Priya is Sam's sister")) == 1
        await people.forget(priya.person.id)
    assert await _parts_saying(store, "Priya is Sam's sister") == []
    assert len(await _parts_saying(store, KEPT)) == 1
    assert len(await _parts_saying(store, f"#{sam.person.id} Sam")) == 1


async def test_what_the_user_typed_about_them_is_never_changed(
    store: Store, people: People
) -> None:
    priya = await people.note(name="Priya", facts=[NewFact("food", SECRET)])
    brain = ScriptedBrain([Message.assistant("ok")] * 2)
    async with client(_service(store, people, brain)) as c:
        chat = await new_conversation(c)
        said = f"Priya told me she is {SECRET}"
        await c.post(f"/conversations/{chat}/turns", json={"message": said})
        await people.forget(priya.person.id)
    assert await _parts_saying(store, SECRET) == [0]


async def _anywhere(store: Store, words: str) -> list[str]:
    """Every saved place that still says ``words``: messages (any part), steps and cards."""
    found = []
    async with store.engine.connect() as conn:
        for table in ("messages", "tool_calls", "approvals"):
            rows = await conn.execute(text(f"SELECT row_to_json(t)::text FROM {table} t"))  # noqa: S608
            found += [f"{table}: {r}" for (r,) in rows if words in r]
    return found


def _call(call_id: str, tool: str, **args: object) -> ToolCall:
    return ToolCall(id=call_id, name=tool, arguments_json=json.dumps(args))


def _with_tools(
    store: Store,
    people: People,
    tracked: Tracked,
    brain: ScriptedBrain,
    memory: Memory | None = None,
) -> ConversationService:
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    tools = [*people_tools(people, tracked), *(memory_tools(memory) if memory else [])]
    return ConversationService(store, router, ToolRegistry(tools), people=people, memory=memory)


async def test_a_fact_whose_own_words_hold_a_mark_stays(store: Store, people: People) -> None:
    """Only the mark Enzo writes after a fact counts: a fact whose own text says "(#12; you
    said, …" is not fact #12, and stays when #12 is forgotten."""
    priya = await people.note(name="Priya", facts=[NewFact("food", SECRET)])
    (gone,) = priya.person.facts
    sly = f"note (#{gone.id}; you said, 1 Jan 2026) {KEPT}"
    await people.note(person=priya.person.id, facts=[NewFact("other", sly)])
    brain = ScriptedBrain([Message.assistant("ok")])
    async with client(_service(store, people, brain)) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "Lunch with Priya?"})
    await people.forget(priya.person.id, fact=gone.id)
    assert await _parts_saying(store, SECRET) == []
    assert len(await _parts_saying(store, KEPT)) == 1


async def test_people_tool_results_and_the_call_lose_the_words_and_stay_paired(
    store: Store, people: People, tracked: Tracked
) -> None:
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(
                    _call(
                        "c1", "note_person", name="Priya", facts=[{"kind": "food", "text": SECRET}]
                    ),
                )
            ),
            Message.assistant("Noted."),
            Message.assistant(tool_calls=(_call("c2", "find_people", query="Priya"),)),
            Message.assistant("Found her."),
        ]
    )
    async with client(_with_tools(store, people, tracked, brain)) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "Remember Priya's food"})
        await c.post(f"/conversations/{chat}/turns", json={"message": "Who is Priya?"})
        assert await _anywhere(store, SECRET)
        (priya,) = await people.all()
        await people.forget(priya.id)
        assert await _anywhere(store, SECRET) == []
        history = await store.history(uuid.UUID(chat))
        calls = [p.id for m in history for p in m.parts if isinstance(p, ToolCall)]
        results = [p.call_id for m in history for p in m.parts if isinstance(p, ToolResult)]
        assert calls == results == ["c1", "c2"]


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


async def test_a_person_forgotten_during_a_slow_reply_leaves_its_save(
    store: Store, people: People, tracked: Tracked
) -> None:
    priya = await people.note(name="Priya", facts=[NewFact("food", SECRET)])
    brain = Slow(
        [
            Message.assistant(tool_calls=(_call("c1", "find_people", query="Priya"),)),
            Message.assistant("Cook her something."),
        ],
        slow=2,
    )
    async with client(_with_tools(store, people, tracked, brain)) as c:
        chat = await new_conversation(c)
        turn = asyncio.create_task(
            c.post(
                f"/conversations/{chat}/turns", json={"message": "What should I cook for Priya?"}
            )
        )
        await asyncio.wait_for(brain.asked.wait(), 10)
        await asyncio.wait_for(people.forget(priya.person.id), 5)  # never waits for the model
        brain.go.set()
        await turn
    assert await _anywhere(store, SECRET) == []
    assert await _parts_saying(store, "What should I cook for Priya?") == [0]


async def test_a_memory_and_a_person_deleted_at_once_over_the_same_chats(
    store: Store, people: People, tracked: Tracked, tmp_path: Path
) -> None:
    """Two deletes at the same moment, each with its own lock, over chats that recalled both:
    they take turns in the database and both finish."""
    memory = Memory(store.engine, tmp_path / "Enzo")
    fact = await memory.remember("Priya cooks paneer-61Z on Fridays.", kind="fact")
    priya = await people.note(name="Priya", facts=[NewFact("food", SECRET)])
    brain = ScriptedBrain([Message.assistant("ok")] * 3)
    async with client(_with_tools(store, people, tracked, brain, memory)) as c:
        for _ in range(3):
            chat = await new_conversation(c)
            await c.post(f"/conversations/{chat}/turns", json={"message": "Priya cooks Fridays?"})
    assert await _anywhere(store, SECRET)
    assert await _anywhere(store, "paneer-61Z")
    await asyncio.wait_for(
        asyncio.gather(memory.forget(fact.id), people.forget(priya.person.id)), 20
    )
    assert await _anywhere(store, SECRET) == []
    assert await _anywhere(store, "paneer-61Z") == []


async def _cards(store: Store, chat: uuid.UUID, *cards: tuple[str, dict[str, object], str]) -> None:
    async with store.engine.begin() as conn:
        for card_id, args, summary in cards:
            await conn.execute(
                ApprovalRow.__table__.insert().values(  # type: ignore[attr-defined]
                    id=card_id,
                    conversation_id=chat,
                    tool="note_person",
                    arguments=args,
                    summary=summary,
                    detail=summary,
                )
            )


async def _summaries(store: Store) -> dict[str, str | None]:
    async with store.engine.connect() as conn:
        rows = await conn.execute(select(ApprovalRow.id, ApprovalRow.summary))
        return {row.id: row.summary for row in rows}


async def test_a_deleted_name_goes_only_as_a_whole_word(store: Store, people: People) -> None:
    """Security, 2026-12-23: "Al" must not turn "Alps" into "[forgotten]ps"."""
    al = await people.note(name="Al", facts=[NewFact("other", "skis every winter")])
    chat = await store.create_conversation()
    await _cards(store, chat, ("a1", {"person": al.person.id}, "Note about Al: he skis the Alps"))
    await people.forget(al.person.id)
    assert (await _summaries(store))["a1"] == "Note about [forgotten]: he skis the Alps"


async def test_only_the_deleted_persons_own_cards_change(store: Store, people: People) -> None:
    """A waiting card is changed only when it names the deleted person by number: one for
    someone else, or one that names a person only by a name, keeps its words."""
    al = await people.note(name="Al", facts=[NewFact("other", "skis every winter")])
    bea = await people.note(name="Bea", facts=[NewFact("other", "met Al at work")])
    chat = await store.create_conversation()
    await _cards(
        store,
        chat,
        ("mine", {"person": al.person.id}, "Note about Al"),
        ("other", {"person": bea.person.id}, "Bea met Al at work"),
        ("by-name", {"person": "Al"}, "Note about Al"),
    )
    await people.forget(al.person.id)
    assert await _summaries(store) == {
        "mine": "Note about [forgotten]",
        "other": "Bea met Al at work",
        "by-name": "Note about Al",
    }


async def test_the_card_that_asked_to_forget_someone_by_name_loses_their_words_too(
    store: Store, people: People
) -> None:
    """The card lists everything known about them, and the model often gives a name, not a
    number. Without the number on the card, all of it stayed there after the yes."""
    await people.note(name="Tamsin", facts=[NewFact("likes", "collects typewriters")])
    tools = people_tools(people, Tracked(store.engine))
    (forget,) = [t for t in tools if t.name == "forget_person"]
    assert forget.prepare is not None
    asked = await forget.prepare(ForgetParams(person="Tamsin"))
    assert asked.summary is not None
    assert "collects typewriters" in asked.summary
    chat = await store.create_conversation()
    async with store.engine.begin() as conn:
        await conn.execute(
            ApprovalRow.__table__.insert().values(  # type: ignore[attr-defined]
                id="a1",
                conversation_id=chat,
                tool="forget_person",
                arguments=asked.args.model_dump(mode="json"),
                summary=asked.summary,
            )
        )
    await people.forget("Tamsin")
    summary = (await _summaries(store))["a1"]
    assert summary is not None
    assert "typewriters" not in summary
    assert "Tamsin" not in summary
