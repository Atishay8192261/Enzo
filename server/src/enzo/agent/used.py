"""What Enzo used for a reply (ADR 0084): the memories and past chats recall put in the prompt,
read back as words at the time they are shown, so a memory forgotten since reads as forgotten."""

from pydantic import BaseModel, Field

from enzo.memory.store import Memory
from enzo.store.repository import Recalled, Store


class Used(BaseModel):
    """None: a memory forgotten since (its words are never shown), or a chat with no title."""

    memories: list[str | None]
    chats: list[str | None]
    #: Each memory's number, as ``/forget`` and ``/memory`` take it; None beside a forgotten one.
    memory_numbers: list[int | None] = Field(default_factory=list)


async def read_back(store: Store, memory: Memory | None, recalled: Recalled) -> Used:
    standing = await memory.current(recalled.memories) if memory and recalled.memories else {}
    titles = await store.titles(recalled.chats) if recalled.chats else {}
    return Used(
        memories=[standing[m].text if m in standing else None for m in recalled.memories],
        memory_numbers=[m if m in standing else None for m in recalled.memories],
        # A chat deleted since is not listed: it is gone, and its row with it.
        chats=[titles[c] for c in recalled.chats if c in titles],
    )
