"""Over HTTP: a command that waits in line says so on its own step (ADR 0118)."""

import asyncio
import json
from pathlib import Path

from enzo.agent.service import ConversationService
from enzo.boxes.line import Line
from enzo.boxes.manager import Boxes
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainConfig
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from enzo.tools.shell import shell_tools
from tests.agent.strict import StrictBrain
from tests.gateway.test_api import client, config, events, new_conversation


async def test_a_command_that_waits_in_line_says_so_until_it_runs(
    store: Store, tmp_path: Path
) -> None:
    looked = asyncio.Event()  # someone is in line

    def low() -> bool:
        looked.set()
        return False

    line = Line(1, low=low)
    call = ToolCall(id="c1", name="run_command", arguments_json=json.dumps({"command": "echo hi"}))
    brain = StrictBrain([Message.assistant(tool_calls=(call,)), Message.assistant("ran it")])

    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    svc = ConversationService(
        store,
        Router(config(), build=build, available=lambda _c: True),
        ToolRegistry(shell_tools(tmp_path, boxes=Boxes(line=line))),
    )
    async with client(svc) as c:
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "a"})).text)
        (card,) = [d for k, d in got if k == "approval_needed"]
        await c.post(f"/conversations/{cid}/approvals/{card['id']}", json={"approved": True})

        async with line.place(lambda _: None):  # another chat's command has the only place
            looked.clear()
            resumed = asyncio.create_task(c.post(f"/conversations/{cid}/resume"))
            async with asyncio.timeout(10):
                await looked.wait()
        got = events((await resumed).text)

    runs = "Running a command: echo hi"
    assert [(k, d["id"], d["label"]) for k, d in got if k.startswith("tool_")] == [
        ("tool_started", "c1", runs),
        ("tool_label", "c1", f"{runs} (waits for a free place: number 1 in line)"),
        ("tool_label", "c1", runs),
        ("tool_finished", "c1", runs),
    ]
    assert got[-1][1]["text"] == "ran it"
