"""Shared helpers for the people tests (a normal module, never imported from conftest)."""

import json
import os
from datetime import UTC, datetime
from typing import Any

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall, ToolResult
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.people import People, Tracked, people_tools
from enzo.schedule import FinishedTasks, Schedule, schedule_tools
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import config


def call(call_id: str, tool: str, /, **args: object) -> ToolCall:
    return ToolCall(id=call_id, name=tool, arguments_json=json.dumps(args, default=str))


def service(
    store: Store, people: People, tracked: Tracked, brain: ScriptedBrain, schedule: Schedule
) -> ConversationService:
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    tools = ToolRegistry(
        [*people_tools(people, tracked), *schedule_tools(schedule, FinishedTasks())]
    )
    return ConversationService(store, router, tools, people=people, tracked=tracked)


def part(message: Message, head: str) -> str:
    """The note starting with ``head`` that rode with a user message, or ""."""
    texts = [p.text for p in message.parts if hasattr(p, "text")]
    return next((t for t in texts if t.startswith(head)), "")


def people_part(message: Message) -> str:
    return part(message, "People this message is about")


def results(brain: ScriptedBrain, n: int) -> list[dict[str, Any]]:
    """What the brain got back from its tool calls, at its n-th call."""
    parts = brain.calls[n].messages[-1].parts
    return [json.loads(p.content) for p in parts if isinstance(p, ToolResult)]


def edit(people: People, old: str, new: str) -> None:
    """Change People.md the way a person does in an editor: in place, saved a moment later."""
    assert people.file is not None
    body = people.file.read_text()
    assert body.count(old) == 1, body
    write(people, body.replace(old, new))


def write(people: People, body: str) -> None:
    assert people.file is not None
    people.file.write_text(body)
    later = datetime.now(UTC).timestamp() + 1  # a save is always after Enzo's own write
    os.utime(people.file, (later, later))
