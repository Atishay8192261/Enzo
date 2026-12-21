"""Memories that another about the same thing outranks (spec §6.2 "reconcile conflicts, and use
the latest decision", §14 "Stale memory: reconcile on read, ask when conflict matters"): marked
in code when they are recalled or searched, so the brain sees which one holds."""

import json
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from enzo.agent.prompt import CONFLICTS, MemorySnippet, fit_recall, render_memory
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.tokens import text_tokens
from enzo.memory import Memory, memory_tools
from enzo.memory.facts import ASK_FIRST, OUTRANKS
from enzo.semantic import SemanticIndex
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import client, new_conversation
from tests.semantic.embedders import ConceptEmbedder
from tests.semantic.test_recall import last_user_parts, service

WINDOW = "Prefers window seats on flights."
AISLE = "Prefers aisle seats on flights now."
HOTEL = "Prefers hotels near the station."


def memory_with(store: Store, tmp_path: Path, *, ready: bool = True) -> Memory:
    index = SemanticIndex(store.engine, ConceptEmbedder(ready=ready))
    return Memory(store.engine, tmp_path / "Enzo", index=index)


async def test_a_recalled_memory_says_which_one_outranks_it(store: Store, tmp_path: Path) -> None:
    """§14 stale memory, end to end: the old seat preference was never replaced; asked about
    seats, the brain gets both, the older one naming the later, and the rule for conflicts."""
    brain = ScriptedBrain([Message.assistant("An aisle seat, as you said last.")])
    svc = service(store, brain, tmp_path)
    assert svc.memory is not None
    window = await svc.memory.remember(WINDOW, kind="preference")
    aisle = await svc.memory.remember(AISLE, kind="preference")
    async with client(svc) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "Which seat on my flight?"})
    (recalled,) = [p for p in last_user_parts(brain) if p.startswith("Relevant memory")]
    assert CONFLICTS in recalled
    lines = {line.split(" ", 2)[1]: line for line in recalled.splitlines()[1:]}
    assert f"outranked by #{aisle.id}, about the same thing" in lines[f"#{window.id}"]
    assert "outranked" not in lines[f"#{aisle.id}"]


async def test_the_latest_of_several_alike_memories_is_named_and_others_are_left_alone(
    store: Store, tmp_path: Path
) -> None:
    index = SemanticIndex(store.engine, ConceptEmbedder())
    memory = Memory(store.engine, tmp_path / "Enzo", index=index)
    first = await memory.remember("Prefers window seats on flights.", kind="preference")
    hotel = await memory.remember(HOTEL, kind="preference")
    second = await memory.remember("Prefers middle seats on flights.", kind="preference")
    third = await memory.remember(AISLE, kind="preference")
    facts = [third, hotel, first, second]  # any order: the dates decide
    assert await memory.outranked(facts) == {first.id: third.id, second.id: third.id}
    assert await memory.outranked([first, hotel]) == {}  # only the memories given count
    # The dates decide, not the numbers: "middle seats" learned last wins.
    moved = replace(second, learned_at=third.learned_at + timedelta(days=1))
    assert await memory.outranked([first, moved, third]) == {
        first.id: second.id,
        third.id: second.id,
    }
    pairs = [(first.id, second.id), (first.id, third.id), (second.id, third.id)]
    assert await index.alike([third.id, hotel.id, first.id, second.id]) == pairs  # each once
    assert await memory.outranked([first]) == {}


async def test_without_the_model_nothing_is_marked(store: Store, tmp_path: Path) -> None:
    """Words alone cannot tell "prefers tea" from "prefers window seats": no guess."""
    memory = memory_with(store, tmp_path, ready=False)
    window = await memory.remember(WINDOW, kind="preference")
    aisle = await memory.remember(AISLE, kind="preference")
    assert await memory.outranked([window, aisle]) == {}
    assert await Memory(store.engine, tmp_path / "Other").outranked([window, aisle]) == {}


async def test_the_brains_search_names_the_memory_that_holds_too(
    store: Store, tmp_path: Path
) -> None:
    memory = memory_with(store, tmp_path)
    window = await memory.remember(WINDOW, kind="preference")
    aisle = await memory.remember(AISLE, kind="preference")
    registry = ToolRegistry(memory_tools(memory))
    args = json.dumps({"query": "seat on a flight"})
    found = await registry.execute(ToolCall(id="s1", name="search_memory", arguments_json=args))
    shown = {m["id"]: m for m in json.loads(found.result.content)["memories"]}
    assert shown[window.id]["outranked_by"] == aisle.id
    assert "outranked_by" not in shown[aisle.id]  # left out, not null: results stay as they were


def test_a_mark_naming_a_memory_cut_for_room_is_dropped() -> None:
    old = MemorySnippet(
        "Fact old " + "x" * 200, "the user said it", date(2026, 11, 1), 1, outranked_by=2
    )
    new = MemorySnippet("Fact new " + "x" * 200, "the user said it", date(2026, 12, 1), 2)
    whole = render_memory([old, new])
    assert CONFLICTS in whole
    assert "outranked by #2, about the same thing" in whole
    (kept,), _ = fit_recall([old, new], [], budget=len(render_memory([old])) // 2)
    assert kept.outranked_by is None
    assert CONFLICTS not in render_memory([kept])
    assert fit_recall([old, new], [], budget=10_000) == ([old, new], [])


async def test_the_users_word_outranks_enzos_guess_whenever_each_was_learned(
    store: Store, tmp_path: Path
) -> None:
    """A memory Enzo inferred is no correction from the user (#166 review): a later guess is
    marked as outranked by what the user said, so both still come with the rule to ask; a
    later guess updates an earlier guess, and a later word from the user updates both."""
    memory = memory_with(store, tmp_path)
    said = await memory.remember(WINDOW, kind="preference")
    guessed = await memory.remember(AISLE, kind="preference", said_by="inferred")
    assert await memory.outranked([said, guessed]) == {guessed.id: said.id}
    regues = await memory.remember(
        "Prefers exit-row seats on flights.", kind="preference", said_by="inferred"
    )
    assert await memory.outranked([guessed, regues]) == {guessed.id: regues.id}  # guess by guess
    assert await memory.outranked([said, guessed, regues]) == {
        guessed.id: said.id,
        regues.id: said.id,
    }
    corrected = await memory.remember("Prefers middle seats on flights.", kind="preference")
    assert await memory.outranked([said, guessed, corrected]) == {
        said.id: corrected.id,
        guessed.id: corrected.id,
    }


def test_the_search_tool_asks_first_too() -> None:
    """A conflict first found by the brain's own search gets the same rule as recall."""
    (search,) = [t for t in memory_tools(Memory.__new__(Memory)) if t.name == "search_memory"]
    assert ASK_FIRST in search.description
    assert ASK_FIRST in CONFLICTS


def test_a_guess_that_outranks_another_is_not_called_the_users_word() -> None:
    """Two guesses pair too (the later wins): the rule says how the ranking works and never
    calls the winner the user's word (#166 review)."""
    (search,) = [t for t in memory_tools(Memory.__new__(Memory)) if t.name == "search_memory"]
    for text in (search.description, CONFLICTS):
        assert OUTRANKS in text
        assert "user's later word" not in text
    assert "still only a guess" in OUTRANKS


def test_a_dangling_mark_takes_no_room_while_recall_is_fitted() -> None:
    """Room is counted for what is sent: a mark naming a memory that is cut costs nothing, so it
    never pushes out another memory that fits without it (#166 review)."""
    fact = "the user said it"
    old = MemorySnippet("Fact old " + "x" * 200, fact, date(2026, 11, 1), 1, outranked_by=3)
    other = MemorySnippet("Fact other " + "x" * 200, fact, date(2026, 11, 2), 2)
    new = MemorySnippet("Fact new " + "x" * 200, fact, date(2026, 12, 1), 3)
    plain = [replace(old, outranked_by=None), other]
    budget = text_tokens(render_memory(plain))
    assert budget < text_tokens(render_memory([old, other]))
    kept, _ = fit_recall([old, other, new], [], budget=budget)
    assert kept == plain
