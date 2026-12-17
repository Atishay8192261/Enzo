"""Spec §6.2 "Verify" and §11.2: what Enzo remembers survives a restart, in the database and in
the readable Memory.md."""

from pathlib import Path

from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.memory import Memory
from enzo.store.repository import Store
from tests.gateway.test_api import client, new_conversation
from tests.memory.test_memory import memory_part, remember, service

FACT = "Prefers window seats on flights."


async def test_a_remembered_fact_is_recalled_and_in_memory_md_after_a_restart(
    store: Store, tmp_path: Path
) -> None:
    folder = tmp_path / "Enzo"
    first = ScriptedBrain(
        [Message.assistant(tool_calls=(remember("c1", FACT),)), Message.assistant("Noted.")]
    )
    async with client(service(store, Memory(store.engine, folder), first)) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "I like window seats"})
    assert FACT in (folder / "Memory.md").read_text()

    # A restart: new memory, service and app on the same database and folder; the old are gone.
    second = ScriptedBrain([Message.assistant("A window seat, then.")])
    restarted = Memory(store.engine, folder)
    async with client(service(store, restarted, second)) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": "Book my flight seat"})
    assert f"#1 {FACT}" in memory_part(second.calls[0].messages[-1])
    assert FACT in (folder / "Memory.md").read_text()
    assert [f.text for f in await restarted.all()] == [FACT]
