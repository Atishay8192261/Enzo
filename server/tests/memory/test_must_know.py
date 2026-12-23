"""An allergy, a diet, a wheelchair: brought whenever they bear on the message (#448)."""

import json
from pathlib import Path

import pytest

from enzo.memory import Memory
from enzo.memory.must_know import MOST, MUST_KNOW
from enzo.semantic import SemanticIndex
from enzo.store.repository import Store
from tests.semantic.embedders import ConceptEmbedder

CASES = json.loads((Path(__file__).parents[1] / "semantic/must_know.json").read_text("utf-8"))


@pytest.fixture
def memory(store: Store) -> Memory:
    return Memory(store.engine, index=SemanticIndex(store.engine, ConceptEmbedder()))


@pytest.mark.parametrize("text", CASES["must_know"])
def test_what_is_dangerous_to_miss(text: str) -> None:
    assert MUST_KNOW.search(text)


@pytest.mark.parametrize("text", CASES["not_must_know"])
def test_what_is_not(text: str) -> None:
    assert not MUST_KNOW.search(text)


async def test_an_allergy_comes_with_a_question_about_food_that_never_names_it(
    memory: Memory,
) -> None:
    allergy = await memory.remember("Has a severe peanut allergy.", kind="about")
    await memory.remember("Has a dog named Biscuit.", kind="about")
    found = await memory.recall("Which restaurant tonight?")
    assert [f.id for f in found] == [allergy.id]


async def test_it_stays_behind_when_the_message_is_about_something_else(memory: Memory) -> None:
    """§3 step 2 verify: an unrelated topic brings no irrelevant memory."""
    await memory.remember("Has a severe peanut allergy.", kind="about")
    assert await memory.recall("Who is my manager?") == []


async def test_it_comes_when_enzo_cannot_tell(memory: Memory, store: Store) -> None:
    allergy = await memory.remember("Has a severe peanut allergy.", kind="about")
    # Hindi: "what should I cook tonight?" The model reads English.
    assert [f.id for f in await memory.recall("आज रात क्या बनाऊँ?")] == [allergy.id]
    waiting = SemanticIndex(store.engine, ConceptEmbedder(ready=False))
    for no_model in (Memory(store.engine), Memory(store.engine, index=waiting)):
        assert [f.id for f in await no_model.recall("What should I cook?")] == [allergy.id]


async def test_it_comes_first_and_once_and_never_when_quiet(memory: Memory) -> None:
    diet = await memory.remember("Is vegetarian.", kind="about")
    place = await memory.remember("Favorite restaurant is Nopa.", kind="preference")
    hidden = await memory.remember("Has diabetes.", kind="about", quiet=True)
    found = [f.id for f in await memory.recall("Which restaurant is good for food?")]
    assert found == [diet.id, place.id]
    assert hidden.id not in found


async def test_only_the_latest_ride_along(memory: Memory) -> None:
    ids = [
        (await memory.remember(f"Allergic to medicine {n}.", kind="about")).id
        for n in range(MOST + 2)
    ]
    found = [f.id for f in await memory.recall("Which restaurant tonight?")]
    assert found[:MOST] == ids[::-1][:MOST]
