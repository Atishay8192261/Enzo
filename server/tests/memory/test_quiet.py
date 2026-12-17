"""Quiet memories (ADR 0094, R3-01): kept and found by search, never brought up unasked."""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from enzo.brain import ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.memory import Memory, MemoryRefusedError, memory_tools
from enzo.store.repository import Store
from enzo.store.schema import MemoryRow
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import client
from tests.memory.test_memory import remember, service
from tests.memory.test_memory_file import edit


@pytest.fixture
def memory(store: Store, tmp_path: Path) -> Memory:
    return Memory(store.engine, tmp_path / "Enzo")


async def test_recall_leaves_a_quiet_memory_out_but_search_finds_it(memory: Memory) -> None:
    await memory.remember("Saw Dr. Lee about my knee.", kind="fact", quiet=True)
    await memory.remember("Knee brace is blue.", kind="fact")
    assert [f.text for f in await memory.recall("my knee")] == ["Knee brace is blue."]
    found = await memory.search("my knee")
    assert {f.text: f.quiet for f in found} == {
        "Saw Dr. Lee about my knee.": True,
        "Knee brace is blue.": False,
    }


async def test_set_quiet_changes_the_row_in_place(store: Store, memory: Memory) -> None:
    saved = await memory.remember("Owes Sam nothing now.", kind="fact")
    changed = await memory.set_quiet(saved.id, True)
    assert (changed.id, changed.quiet, changed.edited_by_hand) == (saved.id, True, False)
    async with memory._sessions() as session:
        rows = list(await session.scalars(select(MemoryRow)))
    assert [(r.id, r.status, r.replaces, r.quiet) for r in rows] == [
        (saved.id, "active", None, True)
    ]
    assert await memory.recall("Sam") == []
    assert (await memory.set_quiet(saved.id, False)).quiet is False
    assert [f.id for f in await memory.recall("Sam")] == [saved.id]


async def test_set_quiet_on_an_unknown_memory_is_refused(memory: Memory) -> None:
    with pytest.raises(MemoryRefusedError):
        await memory.set_quiet(99, True)


async def test_a_correction_keeps_the_quiet_of_the_memory_it_replaces(memory: Memory) -> None:
    old = await memory.remember("Saw Dr. Lee about my knee.", kind="fact", quiet=True)
    new = await memory.remember("Saw Dr. Park about my knee.", kind="fact", replaces=old.id)
    assert new.quiet is True
    assert await memory.recall("my knee") == []


async def test_memory_md_shows_quiet_and_a_hand_toggle_changes_it_in_place(
    memory: Memory,
) -> None:
    saved = await memory.remember("Saw Dr. Lee about my knee.", kind="fact", quiet=True)
    assert memory.file is not None
    body = memory.file.read_text()
    assert f"; quiet; #{saved.id})_" in body
    edit(memory, "; quiet;", ";")  # the user deletes the word
    (loud,) = await memory.all()
    assert (loud.id, loud.quiet, loud.edited_by_hand) == (saved.id, False, False)
    edit(memory, f"; #{saved.id})_", f"; quiet; #{saved.id})_")
    (quiet,) = await memory.all()
    assert (quiet.id, quiet.quiet, quiet.edited_by_hand) == (saved.id, True, False)
    assert "quiet" in memory.file.read_text()


async def test_a_line_changed_by_hand_with_quiet_stays_quiet(memory: Memory) -> None:
    await memory.remember("Saw Dr. Lee about my knee.", kind="fact", quiet=True)
    edit(memory, "Saw Dr. Lee", "Saw Dr. Park")
    (fact,) = await memory.all()
    assert (fact.text, fact.quiet) == ("Saw Dr. Park about my knee.", True)


async def test_the_brain_can_remember_quietly_and_search_labels_it(memory: Memory) -> None:
    registry = ToolRegistry(memory_tools(memory))
    saved = await registry.execute(remember("c1", "Settled the debt with Sam.", quiet=True))
    assert saved.status == "ok"
    listed = await registry.execute(ToolCall(id="c2", name="search_memory", arguments_json="{}"))
    (found,) = json.loads(listed.result.content)["memories"]
    assert found["quiet"] is True
    (tool,) = [t for t in memory_tools(memory) if t.name == "search_memory"]
    assert "do not mention it otherwise" in tool.description


async def test_the_quiet_endpoint(store: Store, memory: Memory) -> None:
    saved = await memory.remember("Prefers window seats.", kind="preference")
    async with client(service(store, memory, ScriptedBrain([]))) as c:
        (item,) = (await c.get("/memory")).json()["memories"]
        assert item["quiet"] is False
        put = await c.put(f"/memory/{saved.id}/quiet", json={"quiet": True})
        assert put.status_code == 200
        assert (put.json()["id"], put.json()["quiet"]) == (saved.id, True)
        assert (await c.get("/memory")).json()["memories"][0]["quiet"] is True
        assert (await c.put("/memory/99/quiet", json={"quiet": True})).status_code == 404
        assert (await c.put(f"/memory/{saved.id}/quiet", json={"quiet": "yes"})).status_code == 422
