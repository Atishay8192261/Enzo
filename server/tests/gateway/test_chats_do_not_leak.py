"""Spec §3 step 1 "Verify": two chats are separate; what is said in one never reaches the other."""

from pathlib import Path

from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.memory import Memory
from enzo.store.repository import Store
from tests.gateway.test_api import client, new_conversation
from tests.memory.test_memory import service

WORD = "zephyrquill"


async def test_a_word_said_in_one_chat_never_reaches_the_brain_in_another(
    store: Store, tmp_path: Path
) -> None:
    brain = ScriptedBrain(
        [
            Message.assistant("Noted."),
            Message.assistant("Sunny."),
            Message.assistant("Still sunny."),
        ]
    )
    memory = Memory(store.engine, tmp_path / "Enzo")  # recall is on; nothing was remembered
    async with client(service(store, memory, brain)) as c:
        a = await new_conversation(c)
        await c.post(f"/conversations/{a}/turns", json={"message": f"My cat is {WORD}"})
        b = await new_conversation(c)
        await c.post(f"/conversations/{b}/turns", json={"message": "What is the weather?"})
        await c.post(f"/conversations/{b}/turns", json={"message": "And tomorrow?"})
    assert len(brain.calls) == 3

    def everything(call_index: int) -> str:
        call = brain.calls[call_index]
        return "".join(m.model_dump_json() for m in call.messages) + "".join(
            t.model_dump_json() for t in call.tools
        )

    assert WORD in everything(0)  # the word did go to the brain for chat A
    for index in (1, 2):
        assert WORD not in everything(index)
