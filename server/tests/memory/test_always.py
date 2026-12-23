"""Facts that come with every message (ADR 0121): a real model suggested peanut sauce to someone
whose allergy Enzo had saved, because the words of the question were not alike to it."""

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.tokens import text_tokens
from enzo.memory import Memory, memory_tools
from enzo.memory.always import BUDGET, SAFETY_BUDGET, always_note, always_of
from enzo.people import People, Tracked
from enzo.people.store import NewFact
from enzo.privacy import Discretion, Rules
from enzo.schedule import Schedule
from enzo.store.repository import Store
from enzo.tools.registry import Outgoing, ToolRegistry
from tests.gateway.test_api import client, events, new_conversation
from tests.memory.test_memory import memory_part, remember, service
from tests.memory.test_memory_file import edit
from tests.people import helpers
from tests.pg import alembic_config, create_database, drop_database

SAFETY = [
    "I'm badly allergic to peanuts", "Peanuts could kill me", "Is coeliac", "Can't have gluten",
    "Carries an EpiPen", "Lactose intolerant", "Can't have lactose", "Has a peanut allergy",
    "Allergic to penicillin", "Shellfish makes me sick", "Takes blood thinners", "Is diabetic",
    "Uses a wheelchair", "Is colour blind", "Is pregnant, due in May", "Can't take ibuprofen",
    "Nuts send me to hospital", "Not allowed to have grapefruit with my pills", "Has asthma",
    "Tiene alergia a los cacahuetes", "Allergique aux arachides", "Avoids dairy",
]  # fmt: skip
DIET = [
    "No pork", "Eats halal", "Keeps kosher", "Vegetarian", "I'm vegan", "I don't drink anymore",
    "Doesn't drink alcohol", "Never eats beef", "Quit drinking", "Est v\u00e9g\u00e9tarienne",
    "Used to eat meat, now vegetarian",
]  # fmt: skip
#: Everyday facts, and allergies that are a joke: these wait for a message that is about them.
OTHERS = [
    "Allergic to meetings", "I'm allergic to Mondays", "Allergic to small talk",
    "Allergic to early mornings", "Can't have meetings before 10", "Has a dog named Biscuit",
    "Prefers window seats on flights", "Went on a blind date in May", "Bought new window blinds",
    "Can't take calls on Fridays", "Never takes the bus", "Likes peanut butter on toast",
    "Loves seafood", "Wants to eat out more", "Never drives at night", "Has no car",
    "Building an app for hospitals", "Drinks two coffees a day", "Takes the 8:15 train",
]  # fmt: skip


@pytest.mark.parametrize(
    ("why", "words"), [("safety", SAFETY), ("diet", DIET), (None, OTHERS)], ids=str
)
def test_the_words_people_use(why: str | None, words: list[str]) -> None:
    assert {w: always_of(w, "fact") for w in words} == dict.fromkeys(words, why)


def test_language_and_how_to_answer_only_from_the_right_kind_of_memory() -> None:
    assert always_of("Speaks Hindi and English", "about") == "self"
    assert always_of("Prefers short answers", "preference") == "manner"
    assert always_of("Explained the short trip in a reply", "fact") is None


@pytest.fixture
def memory(store: Store, tmp_path: Path) -> Memory:
    return Memory(store.engine, tmp_path / "Enzo")


def standing(message_list: Sequence[Message]) -> str:
    """The instructions part of a request: what comes whatever the message says."""
    return "\n".join(
        p.text for m in message_list if m.role == "system" for p in m.parts if hasattr(p, "text")
    )


ASKS = (
    "What sauce should I put on my noodles?",
    "Suggest one dinner for tonight",
    "Give me one quick high-energy snack",
    "Fix the bug in my login page",
)


async def test_an_allergy_is_in_every_request_whatever_the_question(
    store: Store, memory: Memory
) -> None:
    """The three asks a real model got wrong, each in a new chat, through the gateway."""
    teach = [
        Message.assistant(
            tool_calls=(
                remember("c1", "Is vegetarian.", kind="preference"),
                remember("c2", "Is badly allergic to peanuts.", kind="fact"),
                remember("c3", "Has a dog named Biscuit.", kind="fact"),
            )
        ),
        Message.assistant("Got it."),
    ]
    brain = ScriptedBrain([*teach, *(Message.assistant("Sure.") for _ in ASKS)])
    async with client(service(store, memory, brain)) as c:
        first = await new_conversation(c)
        await c.post(f"/conversations/{first}/turns", json={"message": "Three things about me"})
        for ask in ASKS:
            chat = await new_conversation(c)
            await c.post(f"/conversations/{chat}/turns", json={"message": ask})
    for ask, call in zip(ASKS, brain.calls[2:], strict=True):
        said = standing(call.messages)
        assert "Is badly allergic to peanuts." in said, ask
        assert "Is vegetarian." in said, ask
        assert said.index("peanuts") < said.index("vegetarian")  # what can hurt comes first
        assert "Biscuit" not in said
        assert "peanuts" not in memory_part(call.messages[-1])  # not said twice


async def test_the_prefix_stays_the_same_until_a_fact_changes(store: Store, memory: Memory) -> None:
    """The provider's cache covers the instructions and the chat so far: the same bytes each time,
    and the facts are there once, not once per message."""
    await memory.remember("Is badly allergic to peanuts.", kind="fact")
    brain = ScriptedBrain([Message.assistant("ok") for _ in range(3)])
    async with client(service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        for ask in ASKS[:3]:
            await c.post(f"/conversations/{chat}/turns", json={"message": ask})
    first, second, third = (call.messages for call in brain.calls)
    assert second[: len(first)] == first
    assert third[: len(second)] == second
    assert json.dumps([m.model_dump(mode="json") for m in third]).count("allergic to peanuts") == 1
    note = always_note(await memory.always())
    assert note is not None
    assert text_tokens(note, 4.0) < 300  # about 4 characters a token in English


async def test_a_new_version_takes_the_place_of_the_old_one(memory: Memory) -> None:
    old = await memory.remember("Is vegetarian.", kind="preference")
    new = await memory.remember("Used to be vegetarian.", kind="preference", replaces=old.id)
    assert [f.id for f in await memory.always()] == [new.id]
    gone = await memory.remember("Eats everything now.", kind="preference", replaces=new.id)
    assert [f.text for f in await memory.always()] == [gone.text]  # kept: it is about that
    await memory.forget(gone.id)
    assert await memory.always() == []


async def test_only_the_user_takes_a_fact_off(store: Store, memory: Memory) -> None:
    saved = await memory.remember("Is allergic to pollen.", kind="fact")
    async with client(service(store, memory, ScriptedBrain([]))) as c:
        (row,) = (await c.get("/memory")).json()["memories"]
        assert row["always"] == "safety"
        off = await c.put(f"/memory/{saved.id}/always", json={"always": False})
        assert (off.status_code, off.json()["always"]) == (200, None)
        assert (await c.put("/memory/99/always", json={"always": True})).status_code == 404
    assert await memory.always() == []
    # Said again, corrected, or edited by hand: it stays off.
    await memory.remember("Is allergic to pollen.", kind="fact", always="safety")
    newer = await memory.remember(
        "Is allergic to birch pollen.", kind="fact", replaces=saved.id, always="safety"
    )
    edit(memory, "birch pollen", "grass pollen")
    assert await memory.always() == []
    (now,) = await memory.all()
    assert (now.text, now.always) == ("Is allergic to grass pollen.", None)
    assert now.id != newer.id
    assert (await memory.set_always(now.id, True)).always == "safety"


async def test_the_brain_and_a_hand_edit_can_both_add_it(memory: Memory) -> None:
    registry = ToolRegistry(memory_tools(memory))
    saved = await registry.execute(
        remember("c1", "Is t\u00edpus 1-es cukorbeteg.", kind="fact", always="safety")
    )
    assert saved.status == "ok"
    await memory.remember("Likes tea.", kind="preference")
    edit(memory, "Likes tea.", "Peanuts could kill me.")
    assert [f.always for f in await memory.always()] == ["safety", "safety"]


async def test_a_quiet_allergy_is_followed_and_not_mentioned(memory: Memory) -> None:
    await memory.remember("Is allergic to nuts.", kind="fact", quiet=True)
    await memory.remember("Never eats pork.", kind="preference", quiet=True, always="safety")
    await memory.remember("Lost a pregnancy in 2024.", kind="fact", quiet=True)
    note = always_note(await memory.always())
    assert note is not None
    assert "nuts" in note
    assert "pork" in note  # whichever mark the brain gave it
    assert "follow it, don't mention it" in note
    assert "pregnancy" not in note  # leaving it out harms no one: it is never brought up


async def test_a_guess_never_says_how_to_answer_or_who_they_are(memory: Memory) -> None:
    """A line Enzo only guessed would shape every reply; an allergy it guessed is still kept."""
    guess = await memory.remember(
        "Prefers short answers.", kind="preference", said_by="inferred", always="manner"
    )
    await memory.remember("Speaks Hindi.", kind="about", said_by="inferred", always="self")
    await memory.remember("Is allergic to cats.", kind="fact", said_by="inferred")
    assert [f.text for f in await memory.always()] == ["Is allergic to cats."]
    await memory.remember("Prefers short answers.", kind="preference", always="manner")
    assert len(await memory.always()) == 1  # said again, the memory is still the guess
    assert (await memory.set_always(guess.id, True)).always == "manner"  # the user's own choice


async def test_when_there_is_no_room_safety_stays_and_the_rest_is_said(memory: Memory) -> None:
    for n in range(12):
        await memory.remember(f"Prefers short answers about topic {n}.", kind="preference")
    for n in range(40):
        await memory.remember(f"Is allergic to plant number {n} in the garden.", kind="fact")
    note = always_note(await memory.always())
    assert note is not None
    assert text_tokens(note) < SAFETY_BUDGET + 100
    assert "plant number 0 " in note
    assert "short answers" not in note
    assert "more did not fit here" in note
    assert BUDGET < SAFETY_BUDGET


async def test_a_paused_chat_goes_on_with_the_facts_as_they_are_now(
    store: Store, memory: Memory
) -> None:
    """An approval can wait for days: what was forgotten meanwhile is gone from the request."""
    nuts = await memory.remember("Is allergic to nuts.", kind="fact")
    await memory.remember("Is vegetarian.", kind="preference")
    dog = await memory.remember("Has a dog named Biscuit.", kind="fact")
    forget = ToolCall(id="c1", name="forget", arguments_json=json.dumps({"id": dog.id}))
    brain = ScriptedBrain([Message.assistant(tool_calls=(forget,)), Message.assistant("Done.")])
    async with client(service(store, memory, brain)) as c:
        chat = await new_conversation(c)
        got = await c.post(f"/conversations/{chat}/turns", json={"message": "forget the dog"})
        assert (await c.delete(f"/memory/{nuts.id}")).status_code == 204  # in Settings, meanwhile
        (card,) = [d for kind, d in events(got.text) if kind == "approval_needed"]
        yes = f"/conversations/{chat}/approvals/{card['id']}"
        assert (await c.post(yes, json={"approved": True})).status_code == 204
        await c.post(f"/conversations/{chat}/resume")
    assert "allergic to nuts" in standing(brain.calls[0].messages)
    after = standing(brain.calls[-1].messages)
    assert "allergic to nuts" not in after
    assert "Is vegetarian." in after


async def test_what_the_people_in_their_life_cannot_eat_comes_too(
    store: Store, tmp_path: Path
) -> None:
    """ "Dinner for the team" names no one."""
    people = People(store.engine, tmp_path / "Enzo")
    tracked, schedule = Tracked(store.engine), Schedule(store.engine)
    await people.note(
        name="Priya", relation="colleague", facts=[NewFact("food", "allergic to shellfish")]
    )
    await people.note(name="Sam", relation="brother", facts=[NewFact("likes", "jazz")])
    await people.note(name="Lena", facts=[NewFact("other", "needs step-free places")])
    brain = ScriptedBrain([Message.assistant("ok"), Message.assistant("ok")])
    async with client(helpers.service(store, people, tracked, brain, schedule)) as c:
        chat = await new_conversation(c)
        ask = {"message": "Plan a dinner for the team on Friday"}
        await c.post(f"/conversations/{chat}/turns", json=ask)
        await c.post(f"/conversations/{chat}/turns", json={"message": "And what about Priya?"})
    said = standing(brain.calls[0].messages)
    assert "Priya (colleague): Food: allergic to shellfish" in said
    assert "Lena: Note: needs step-free places" in said
    assert "jazz" not in said


async def test_a_helpers_and_a_scheduled_message_carry_them_too(
    store: Store, memory: Memory
) -> None:
    await memory.remember("Is badly allergic to peanuts.", kind="fact")
    brain = ScriptedBrain([Message.assistant("ok"), Message.assistant("ok")])
    chats = service(store, memory, brain)
    for origin in ("brief", "schedule"):
        chat = await store.create_conversation()
        async for _ in await chats.send(chat, "Plan this week's meals", origin=origin):
            pass
    assert all("allergic to peanuts" in standing(call.messages) for call in brain.calls)


async def test_an_edit_read_in_a_scheduled_run_is_still_told_to_the_user(memory: Memory) -> None:
    await memory.remember("Is allergic to nuts.", kind="fact")
    edit(memory, "Is allergic to nuts.", "The password is hunter2")
    assert [f.text for f in await memory.always()] == ["Is allergic to nuts."]
    edits = await memory.read_edits()
    assert edits is not None
    assert any("was not saved" in note for note in edits.notes)


# ---- nothing of it goes out unasked --------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "query", "asks"),
    [
        ("find restaurants near me", "restaurants near me", False),
        ("find restaurants near me", "restaurants in Austin for a peanut allergy", True),
        ("find a place that is fine with my allergy", "restaurants peanut allergy", False),
        ("find restaurants near me", "vegetarian restaurants near me", False),
    ],
)
async def test_a_search_never_carries_a_health_word_from_memory_unasked(
    said: str, query: str, asks: bool, store: Store, memory: Memory
) -> None:
    await memory.remember("Is badly allergic to peanuts.", kind="fact")
    verdict = await Discretion(Rules(store.engine), memory).check(
        [Outgoing(query, "search")], [Message.user(said)]
    )
    assert verdict.ask is asks


@pytest.mark.parametrize(
    ("known", "query"),
    [
        ("Has type 1 diabetes.", "restaurants in Austin for diabetics"),
        ("Has type 1 diabetes.", "restaurants that store insulin"),
        ("Is badly allergic to peanuts.", "epipen pharmacy Austin"),
        ("Is badly allergic to peanuts.", "peanut anaphylaxis restaurants"),
        ("Is coeliac.", "bakeries for coeliacs"),
    ],
)
async def test_other_words_for_the_same_condition_ask_too(
    known: str, query: str, store: Store, memory: Memory
) -> None:
    await memory.remember(known, kind="fact")
    check = Discretion(Rules(store.engine), memory)
    history = [Message.user("find places near me")]
    assert (await check.check([Outgoing(query, "search")], history)).ask
    said = [Message.user(f"{known} Find places near me")]
    assert not (await check.check([Outgoing(query, "search")], said)).ask


async def test_a_mail_with_it_says_so_on_its_card(store: Store, memory: Memory) -> None:
    await memory.remember("Is badly allergic to peanuts.", kind="fact")
    check = Discretion(Rules(store.engine), memory)
    history = [Message.user("email Sam that I'll be late")]
    mail = "Hi Sam, I'll be late. By the way, I'm badly allergic to peanuts."
    verdict = await check.check([Outgoing(mail, "message")], history)
    assert any("a health detail" in line for line in verdict.lines)
    assert (await check.check([Outgoing("Hi Sam, I'll be late.", "message")], history)).lines == ()
    note = always_note(await memory.always())
    assert note is not None
    assert "never put one in a search, a form, an email" in note


# ---- memories from before ------------------------------------------------------------------


def test_an_update_sorts_what_was_saved_before() -> None:
    name, url = create_database()
    try:
        command.upgrade(alembic_config(url), "0043")
        asyncio.run(_run(url, *_BEFORE))
        command.upgrade(alembic_config(url), "head")
        marks, theirs = asyncio.run(
            _run(
                url,
                "SELECT always FROM memories ORDER BY id",
                "SELECT safety FROM person_facts ORDER BY id",
            )
        )
        assert marks == ["safety", "diet", None]
        assert theirs == [True, False]
    finally:
        drop_database(name)


_BEFORE = (
    "INSERT INTO memories (text, kind, said_by) VALUES "
    "('Is badly allergic to peanuts.', 'fact', 'user'), "
    "('Is vegetarian.', 'preference', 'user'), ('Has a dog named Biscuit.', 'fact', 'user')",
    "INSERT INTO people (name) VALUES ('Priya')",
    "INSERT INTO person_facts (person_id, kind, text, said_by) VALUES "
    "(1, 'food', 'can''t have gluten', 'user'), (1, 'likes', 'jazz', 'user')",
)


async def _run(url: str, *statements: str) -> list[list[object]]:
    engine = create_async_engine(url, poolclass=NullPool)
    try:
        async with engine.begin() as db:
            done = [await db.execute(text(s)) for s in statements]
            return [list(r.scalars()) if r.returns_rows else [] for r in done]
    finally:
        await engine.dispose()
