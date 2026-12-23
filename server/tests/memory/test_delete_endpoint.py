"""Delete in Settings, Memories: the web app calls the same endpoint as ``/forget`` in the terminal.

It must take the memory out of the list, out of Memory.md and out of search, every version of it.
"""

from pathlib import Path

import pytest
from sqlalchemy import text

from enzo.brain.fake import ScriptedBrain
from enzo.memory import Memory
from enzo.store.repository import Store
from tests.gateway.test_api import client
from tests.memory.test_memory import service


@pytest.fixture
def memory(store: Store, tmp_path: Path) -> Memory:
    return Memory(store.engine, tmp_path / "Enzo")


async def test_delete_takes_a_memory_out_of_the_list_the_file_and_search(
    store: Store, memory: Memory
) -> None:
    old = await memory.remember("Saw Dr. Lee about my knee.", kind="fact")
    knee = await memory.remember("Saw Dr. Park about my knee.", kind="fact", replaces=old.id)
    seats = await memory.remember("Prefers aisle seats.", kind="preference")
    assert memory.file is not None
    assert "Dr. Park" in memory.file.read_text()
    async with client(service(store, memory, ScriptedBrain([]))) as c:
        assert (await c.delete(f"/memory/{knee.id}")).status_code == 204
        listed = (await c.get("/memory")).json()["memories"]
        assert [m["id"] for m in listed] == [seats.id]
        # Already gone: a second press (two tabs) says so and changes nothing.
        assert (await c.delete(f"/memory/{knee.id}")).status_code == 404
    body = memory.file.read_text()
    assert "Dr. Park" not in body
    assert "Dr. Lee" not in body
    assert "Prefers aisle seats." in body
    assert await memory.search("knee") == []
    assert await memory.recall("my knee") == []
    async with memory._sessions() as session:  # the older version went too
        left = (await session.execute(text("SELECT text FROM memories"))).scalars().all()
    assert left == ["Prefers aisle seats."]
