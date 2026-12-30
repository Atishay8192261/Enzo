"""Over HTTP with real Postgres: "Approve for this session" (ADR 0049).

The same command in the same folder runs without a card once approved for the session; a risky
command (git push) still asks and cannot be approved for the session; a revoke makes it ask
again; each call the rule lets through is on record, naming the card that made the rule.
"""

import asyncio
import json
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainConfig
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.store.repository import Store
from enzo.store.schema import ApprovalRow
from enzo.tools import SessionRule, Tool, ToolRegistry
from enzo.tools.shell import shell_tools
from tests.agent.strict import StrictBrain
from tests.gateway.test_api import client, config, events, new_conversation


def run(cid: str, command: str, **more: bool) -> Message:
    args = json.dumps({"command": command, **more})
    return Message.assistant(
        tool_calls=(ToolCall(id=cid, name="run_command", arguments_json=args),)
    )


def service(store: Store, brain: BrainProvider, workspace: Path) -> ConversationService:
    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    router = Router(config(), build=build, available=lambda _c: True)
    return ConversationService(store, router, ToolRegistry(shell_tools(workspace)))


def kinds(got: Sequence[tuple[str, dict[str, Any]]]) -> list[str]:
    return [k for k, _ in got if k != "text"]


async def test_approve_for_this_session_covers_the_same_command_only(
    store: Store, tmp_path: Path
) -> None:
    script = [
        run("s1", "echo hi"),
        Message.assistant("ran it"),
        run("s2", "echo hi"),
        Message.assistant("ran it again"),
        run("s3", "git push"),  # told that a push runs outside the sandbox only
        run("s3b", "git push", outside_sandbox=True),
        Message.assistant("did not push"),
        run("s4", "echo bye"),
        run("s5", "echo hi"),
        Message.assistant("asked again"),
    ]
    brain = StrictBrain(script)
    async with client(service(store, brain, tmp_path)) as c:
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "a"})).text)
        (card,) = [d for k, d in got if k == "approval_needed"]
        assert card["session"] == f"echo hi in {tmp_path}"
        r = await c.post(
            f"/conversations/{cid}/approvals/{card['id']}",
            json={"approved": True, "scope": "session"},
        )
        assert r.status_code == 204
        done = events((await c.post(f"/conversations/{cid}/resume")).text)
        assert done[-1][1]["text"] == "ran it"
        (rule,) = (await c.get(f"/conversations/{cid}/session-approvals")).json()
        assert rule["words"] == f"echo hi in {tmp_path}"

        # The same command again: no card, and the chat says which approval covered it.
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "b"})).text)
        assert kinds(got) == ["session_approved", "tool_started", "tool_finished", "done"]
        assert got[0][1]["words"] == f"echo hi in {tmp_path}"
        assert got[-1][1]["text"] == "ran it again"

        # git push always asks, and it cannot be approved for the session.
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "c"})).text)
        (push,) = [d for k, d in got if k == "approval_needed"]
        assert push["session"] is None
        assert push["always_asks"] == "runs outside the sandbox"
        r = await c.post(
            f"/conversations/{cid}/approvals/{push['id']}",
            json={"approved": True, "scope": "session"},
        )
        assert r.status_code == 409
        await c.post(f"/conversations/{cid}/approvals/{push['id']}", json={"approved": False})
        await c.post(f"/conversations/{cid}/resume")

        # Another command is another kind: it asks.
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "d"})).text)
        assert "approval_needed" in kinds(got)

        # Revoked: the same command asks again.
        r = await c.delete(f"/conversations/{cid}/session-approvals/{rule['id']}")
        assert r.status_code == 204
        assert (await c.get(f"/conversations/{cid}/session-approvals")).json() == []
        endpoint = f"/conversations/{cid}/approvals/{card['id']}"
        retry = await c.post(endpoint, json={"approved": True, "scope": "session"})
        assert retry.status_code == 204
        assert (await c.get(f"/conversations/{cid}/session-approvals")).json() == []
        conflict = await c.post(endpoint, json={"approved": True, "scope": "once"})
        assert conflict.status_code == 409
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "e"})).text)
        assert "approval_needed" in kinds(got)
        assert "session_approved" not in kinds(got)

    async with store._sessions() as session:
        rows = {
            r.call_id: r
            for r in await session.scalars(
                select(ApprovalRow).where(ApprovalRow.conversation_id == uuid.UUID(cid))
            )
        }
    assert (rows["s1"].scope, rows["s1"].approved) == ("session", True)
    # The call the rule let through has its own record, naming the card that made the rule.
    assert (rows["s2"].scope, rows["s2"].granted_by, rows["s2"].approved) == (
        "rule",
        rows["s1"].id,
        True,
    )
    assert rows["s2"].id != rows["s1"].id  # ADR 0014: one approval per request
    assert (rows["s3b"].scope, rows["s3b"].approved, rows["s3b"].session) == (
        "once",
        False,
        {"always": "runs outside the sandbox"},
    )


async def test_a_deleted_chat_ends_its_session_approvals(store: Store, tmp_path: Path) -> None:
    brain = StrictBrain([run("d1", "echo hi"), Message.assistant("ok")])
    svc = service(store, brain, tmp_path)
    async with client(svc) as c:
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "a"})).text)
        (card,) = [d for k, d in got if k == "approval_needed"]
        await c.post(
            f"/conversations/{cid}/approvals/{card['id']}",
            json={"approved": True, "scope": "session"},
        )
        assert len(svc.grants.of(uuid.UUID(cid))) == 1
        assert (await c.delete(f"/conversations/{cid}")).status_code == 204
        assert svc.grants.of(uuid.UUID(cid)) == []


async def test_session_needs_a_yes(store: Store, tmp_path: Path) -> None:
    brain = StrictBrain([run("n1", "echo hi")])
    async with client(service(store, brain, tmp_path)) as c:
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "a"})).text)
        (card,) = [d for k, d in got if k == "approval_needed"]
        r = await c.post(
            f"/conversations/{cid}/approvals/{card['id']}",
            json={"approved": False, "scope": "session"},
        )
        assert r.status_code == 409


async def test_a_rule_decides_the_other_card_of_the_same_reply(
    store: Store, tmp_path: Path
) -> None:
    """Two cards of one kind in one reply: approving the first for the session decides the second
    on record too, not left pending (Devin on PR #96)."""
    args = json.dumps({"command": "echo hi"})
    both = Message.assistant(
        tool_calls=(
            ToolCall(id="b1", name="run_command", arguments_json=args),
            ToolCall(id="b2", name="run_command", arguments_json=args),
        )
    )
    brain = StrictBrain([both, Message.assistant("ran both")])
    async with client(service(store, brain, tmp_path)) as c:
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "a"})).text)
        first, _second = [d for k, d in got if k == "approval_needed"]
        await c.post(
            f"/conversations/{cid}/approvals/{first['id']}",
            json={"approved": True, "scope": "session"},
        )
        done = events((await c.post(f"/conversations/{cid}/resume")).text)
        assert done[-1][1]["text"] == "ran both"
    chat = uuid.UUID(cid)
    assert await store.pending_approvals(chat) == []
    async with store._sessions() as session:
        rows = {
            r.call_id: r
            for r in await session.scalars(
                select(ApprovalRow).where(ApprovalRow.conversation_id == chat)
            )
        }
    assert (rows["b2"].scope, rows["b2"].approved, rows["b2"].granted_by) == (
        "rule",
        True,
        rows["b1"].id,
    )


class Note(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


class Saved(BaseModel):
    done: bool


@pytest.mark.parametrize("covered", [True, False], ids=["a session rule", "a connector"])
async def test_a_step_that_may_have_gone_through_asks_again_even_in_an_approved_session(
    store: Store, covered: bool
) -> None:
    """ "It may have gone through" is not the user's yes to a second try (PR 459)."""
    slow = True
    saved: list[str] = []

    async def save(params: Note) -> Saved:
        saved.append(params.text)
        if slow:
            await asyncio.sleep(5)
        return Saved(done=True)

    keep = Tool(
        "keep_note",
        "Keep a note.",
        Note,
        Saved,
        save,
        requires_approval=True,
        timeout_s=0.05,
        always_asks=None if covered else "it changes something in your account",
        session=(lambda _p: SessionRule("notes", "keeping notes")) if covered else None,
    )

    def note(cid: str, text: str) -> Message:
        args = json.dumps({"text": text})
        return Message.assistant(
            tool_calls=(ToolCall(id=cid, name="keep_note", arguments_json=args),)
        )

    brain = StrictBrain(
        [
            note("n1", "rent"),
            note("n2", "rent"),  # at once, on its own
            Message.assistant("it may be there"),
            note("n3", "the rent"),  # a turn later, in other words
            Message.assistant("kept"),
            note("n4", "milk"),
            Message.assistant("kept that too"),
        ]
    )
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    svc = ConversationService(store, router, ToolRegistry([keep]))
    async with client(svc) as c:
        cid = await new_conversation(c)

        async def turn(path: str, **body: Any) -> list[dict[str, Any]]:
            got = events((await c.post(f"/conversations/{cid}/{path}", **body)).text)
            return [d for k, d in got if k == "approval_needed"]

        async def answer(card: dict[str, Any], **said: Any) -> None:
            r = await c.post(f"/conversations/{cid}/approvals/{card['id']}", json=said)
            assert r.status_code == 204

        (first,) = await turn("turns", json={"message": "keep it"})
        scope = {"scope": "session"} if covered else {}
        await answer(first, approved=True, **scope)

        (again,) = await turn("resume")
        assert saved == ["rent"]  # not a second time without a yes
        assert again["session"] is None
        await answer(again, approved=False)
        assert await turn("resume") == []

        (later,) = await turn("turns", json={"message": "well?"})
        assert saved == ["rent"]
        slow = False
        await answer(later, approved=True)
        assert await turn("resume") == []
        assert saved == ["rent", "the rent"]

        # It worked: the session's rule holds again. A connector's change always asks.
        cards = await turn("turns", json={"message": "and milk"})
        assert len(cards) == (0 if covered else 1)
