"""Approval cards never show Enzo's own pins (§10.3: no internal words), live or reopened, while
the stored approval keeps them: they are part of what was approved (§12.2)."""

import json
import uuid

from pydantic import BaseModel, ConfigDict
from pydantic.json_schema import SkipJsonSchema

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.coding.tools import CommitParams, EditParams
from enzo.store.repository import Store
from enzo.tools import Prepared, ToolRegistry, tool
from enzo.tools.registry import shown_arguments
from tests.agent.test_loop import make_router
from tests.gateway.test_api import client, events, new_conversation


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    #: Pinned by prepare: the file as the card showed it.
    seen: SkipJsonSchema[str | None] = None


class Edited(BaseModel):
    path: str


async def pin(args: Edit) -> Prepared[Edit]:
    return Prepared(args.model_copy(update={"seen": "sha256:abc"}), detail="+ one line")


@tool(name="edit_code", description="Edit.", requires_approval=True, prepare=pin)
async def edit_code(args: Edit) -> Edited:
    return Edited(path=args.path)


async def test_cards_hide_internal_pins_and_the_record_keeps_them(store: Store) -> None:
    call = ToolCall(id="e1", name="edit_code", arguments_json=json.dumps({"path": "app.py"}))
    brain = ScriptedBrain([Message.assistant(tool_calls=(call,))])
    svc = ConversationService(store, make_router(brain), ToolRegistry([edit_code]))
    async with client(svc) as c:
        chat = await new_conversation(c)
        got = events((await c.post(f"/conversations/{chat}/turns", json={"message": "go"})).text)
        (live,) = [d for k, d in got if k == "approval_needed"]
        (reopened,) = (await c.get(f"/conversations/{chat}")).json()["pending_approvals"]
    assert live["arguments"] == {"path": "app.py"}
    assert reopened["arguments"] == {"path": "app.py"}
    (row,) = await store.pending_approvals(uuid.UUID(chat))
    assert row.arguments == {"path": "app.py", "seen": "sha256:abc"}


def test_a_code_edit_and_a_commit_card_hide_the_file_pin() -> None:
    edit = {"project": "app", "path": "a.py", "old_text": "x", "new_text": "y", "seen": "h"}
    assert "seen" not in shown_arguments(EditParams, edit)
    assert shown_arguments(EditParams, edit)["new_text"] == "y"
    commit = {"project": "app", "message": "m", "files": ["a.py"], "seen": "h"}
    assert shown_arguments(CommitParams, commit) == {k: v for k, v in commit.items() if k != "seen"}
