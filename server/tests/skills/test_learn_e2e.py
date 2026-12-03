"""End to end over HTTP (ADR 0050): the third similar ask brings the suggestion to the brain, the
user approves the exact file on a card, and the next ask follows the new playbook."""

import json
from pathlib import Path

from enzo.agent.service import ConversationService
from enzo.brain import Message, TextPart, ToolCall, ToolResult
from enzo.brain.config import BrainConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.skills import skill_tools
from enzo.skills.learn import Coach
from enzo.skills.user import Playbooks, playbook_tools
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from tests.gateway.test_api import client, config, events, new_conversation

BOOK = """title: Weekly grommetize report
when: the user asks for the weekly grommetize report
---
## Steps
1. Gather the week's grommetize numbers.

## Check before saying it is done
- The numbers cover Monday to Sunday.

## Present
- One short table.
"""


def said(message: Message) -> str:
    return " ".join(p.text for p in message.parts if isinstance(p, TextPart))


async def test_three_similar_asks_then_a_saved_playbook_that_is_used(
    store: Store, tmp_path: Path
) -> None:
    save = ToolCall(
        id="pb1",
        name="save_playbook",
        arguments_json=json.dumps({"name": "grommetize-report", "content": BOOK}),
    )
    use = ToolCall(
        id="pb2", name="use_skill", arguments_json=json.dumps({"name": "grommetize-report"})
    )
    brain = ScriptedBrain(
        [
            Message.assistant("Here is the grommetize report."),
            Message.assistant("Here is the grommetize report again."),
            Message.assistant("Here it is. Want me to save these steps as a playbook?"),
            Message.assistant(tool_calls=(save,)),
            Message.assistant("Saved."),
            Message.assistant(tool_calls=(use,)),
            Message.assistant("Done, following your playbook."),
        ]
    )

    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    books = Playbooks(tmp_path / "config" / "skills")
    registry = ToolRegistry(skill_tools())
    registry.register(playbook_tools(books, registry)[0])
    service = ConversationService(
        store, Router(config(), build=build, available=lambda _c: True), registry
    )
    service.playbooks = books
    service.add_message_notes(Coach(store, books, registry).note)
    async with client(service) as c:
        cid = await new_conversation(c)
        for text in (
            "make the weekly grommetize report",
            "make me the weekly grommetize report",
            "weekly grommetize report please",
        ):
            await c.post(f"/conversations/{cid}/turns", json={"message": text})
        assert "offer to save the steps as a playbook" not in said(brain.calls[1].messages[-1])
        third = said(brain.calls[2].messages[-1])
        assert "3 times" in third
        assert "make the weekly grommetize report" in third

        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "yes"})).text)
        (card,) = [d for k, d in got if k == "approval_needed"]
        assert card["summary"] == "Save a new playbook “Weekly grommetize report”"
        assert "+1. Gather the week's grommetize numbers." in card["detail"]
        assert card["session"] is None
        assert card["always_asks"] == "it changes your playbooks"
        assert not books.folder.exists()
        await c.post(f"/conversations/{cid}/approvals/{card['id']}", json={"approved": True})
        await c.post(f"/conversations/{cid}/resume")
        assert (books.folder / "grommetize-report.md").read_text() == BOOK

        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "report"})).text)
        assert got[-1][1]["text"] == "Done, following your playbook."
        offered = next(t for t in brain.calls[-2].tools if t.name == "use_skill")
        assert "grommetize-report" in offered.parameters["properties"]["name"]["enum"]
        loaded = json.loads(
            next(
                p.content
                for m in brain.calls[-1].messages
                for p in m.parts
                if isinstance(p, ToolResult) and p.call_id == "pb2"
            )
        )
        assert loaded["steps"].startswith("## Steps\n1. Gather the week's grommetize numbers.")
