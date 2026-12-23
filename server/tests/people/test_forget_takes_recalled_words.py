"""Forgetting a person, or one fact about them, takes their lines out of the chats they rode into
(security review, 2026-12-23): the people part of a message is saved with it (ADR 0007), so a
forgotten person's facts stayed there and the model read them again on that chat's next turn.
What the user typed themselves is never changed."""

from sqlalchemy import select

from enzo.agent.service import ConversationService
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextPart
from enzo.brain.router import Router
from enzo.people import People
from enzo.people.store import NewFact, NewTie
from enzo.store.repository import Store
from enzo.store.schema import MessageRow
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
