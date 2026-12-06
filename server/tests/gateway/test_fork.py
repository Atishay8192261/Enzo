"""Over HTTP with real Postgres: fork a chat at a message (EZ-13, ADR 0063).

The fork's next request starts exactly as the original's did at that point (same prefix, so the
provider's cache still applies), a call left open at the cut is closed as "not run", what was
approved for the original's session stays there, and the chat's own discretion rules come along.
"""

import json
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest

from enzo.agent.service import ConversationService
from enzo.brain import Message, TextPart, ToolCall, ToolChoice, ToolSpec
from enzo.brain.config import BrainConfig
from enzo.brain.models import StreamEvent, ToolResult
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.compaction import Compaction, Summary
from enzo.context import conversation_var
from enzo.privacy.rules import Rules
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from enzo.tools.registry import ToolOutcome
from enzo.tools.shell import shell_tools
from enzo.tools.stored import OutputStore
from tests.agent import tools as t
from tests.agent.strict import StrictBrain
from tests.gateway.test_api import client, config, events, new_conversation


class Recording(StrictBrain):
    """A strict scripted brain that keeps every request it was sent."""

    def __init__(self, script: Sequence[Message]) -> None:
        super().__init__(script)
        self.seen: list[list[Message]] = []

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        self.seen.append(list(messages))
        async for event in super().stream(
            messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
        ):
            yield event


def service(
    store: Store, brain: BrainProvider, registry: ToolRegistry, outputs: OutputStore | None = None
) -> ConversationService:
    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    router = Router(config(), build=build, available=lambda _c: True)
    return ConversationService(store, router, registry, outputs=outputs)


def call(cid: str, name: str, **args: str) -> Message:
    return Message.assistant(
        tool_calls=(ToolCall(id=cid, name=name, arguments_json=json.dumps(args)),)
    )


def said(message: Message) -> str:
    return "".join(p.text for p in message.parts if isinstance(p, TextPart))


async def test_a_fork_starts_its_next_request_exactly_as_the_original_did(store: Store) -> None:
    brain = Recording(
        [
            call("f1", "step", value="look"),
            Message.assistant("first answer"),
            Message.assistant("second answer"),
            Message.assistant("third answer"),
            Message.assistant("another way"),
        ]
    )
    svc = service(store, brain, t.registry())
    async with client(svc) as c:
        cid = await new_conversation(c)
        for words in ("one", "two", "three"):
            await c.post(f"/conversations/{cid}/turns", json={"message": words})
        original_third = brain.seen[3]

        r = await c.post(f"/conversations/{cid}/fork", json={"turns": 2})
        assert r.status_code == 201
        fork = r.json()
        assert fork["title"] == "one (fork)"
        shown = (await c.get(f"/conversations/{fork['id']}/messages")).json()
        assert [m["role"] for m in shown] == ["user", "assistant", "tool", "assistant"] * 1 + [
            "user",
            "assistant",
        ]
        # The step keeps its time in the fork (its record was copied with it).
        (step,) = [p for m in shown for p in m["parts"] if p.get("type") == "tool_call"]
        assert step.get("latency_ms") is not None

        got = events(
            (await c.post(f"/conversations/{fork['id']}/turns", json={"message": "three"})).text
        )
        assert got[-1][1]["text"] == "another way"
        # Same prefix: everything before the new message is what the original sent.
        assert brain.seen[4][:-1] == original_third[:-1]
        assert said(brain.seen[4][-1]) == said(original_third[-1])

        # The original is untouched.
        kept = (await c.get(f"/conversations/{cid}/messages")).json()
        assert len(kept) == 8


async def test_a_fork_of_a_chat_waiting_for_approval_closes_the_call_as_not_run(
    store: Store,
) -> None:
    brain = Recording([call("e1", "send_email", value="hi"), Message.assistant("ok, a new start")])
    svc = service(store, brain, t.registry())
    async with client(svc) as c:
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "mail"})).text)
        assert "approval_needed" in [k for k, _ in got]

        fork = (await c.post(f"/conversations/{cid}/fork", json={})).json()["id"]
        assert (await c.get(f"/conversations/{fork}")).json()["pending_approvals"] == []
        last = (await c.get(f"/conversations/{fork}/messages")).json()[-1]
        assert last["role"] == "tool"
        assert '"not_run"' in last["parts"][0]["content"]
        # The fork talks on: its history is valid for the provider (StrictBrain checks it).
        got = events((await c.post(f"/conversations/{fork}/turns", json={"message": "x"})).text)
        assert got[-1][1]["text"] == "ok, a new start"
        assert ("send_email", "hi") not in t.ran

        # The original still waits for its card.
        assert len((await c.get(f"/conversations/{cid}")).json()["pending_approvals"]) == 1


async def test_what_was_approved_for_a_session_stays_with_its_own_chat(
    store: Store, tmp_path: Path
) -> None:
    brain = Recording(
        [
            call("s1", "run_command", command="echo hi"),
            Message.assistant("ran it"),
            call("s2", "run_command", command="echo hi"),
        ]
    )
    svc = service(store, brain, ToolRegistry(shell_tools(tmp_path)))
    async with client(svc) as c:
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "a"})).text)
        (card,) = [d for k, d in got if k == "approval_needed"]
        await c.post(
            f"/conversations/{cid}/approvals/{card['id']}",
            json={"approved": True, "scope": "session"},
        )
        await c.post(f"/conversations/{cid}/resume")
        assert len((await c.get(f"/conversations/{cid}/session-approvals")).json()) == 1

        fork = (await c.post(f"/conversations/{cid}/fork", json={})).json()["id"]
        assert (await c.get(f"/conversations/{fork}/session-approvals")).json() == []
        got = events((await c.post(f"/conversations/{fork}/turns", json={"message": "b"})).text)
        assert "approval_needed" in [k for k, _ in got]
        assert "session_approved" not in [k for k, _ in got]


async def test_the_chats_own_discretion_rules_come_with_the_fork(store: Store) -> None:
    rules = Rules(store.engine)
    brain = Recording([Message.assistant("noted")])
    svc = service(store, brain, t.registry())
    async with client(svc) as c:
        cid = await new_conversation(c)
        await c.post(f"/conversations/{cid}/turns", json={"message": "keep my health quiet"})
        here = await rules.add(
            "Don't mention my health in this chat",
            kinds=["health"],
            words=["fork-test-health"],
            conversation_id=uuid.UUID(cid),
            quote="keep my health quiet",
        )
        fork = uuid.UUID((await c.post(f"/conversations/{cid}/fork", json={})).json()["id"])
    texts = [r.text for r in await rules.applying(fork)]
    assert here.text in texts
    # The original keeps its own; removing one never touches the other.
    await rules.remove(here.id)
    assert here.text in [r.text for r in await rules.applying(fork)]


async def test_summaries_and_steps_of_the_kept_turns_only(store: Store) -> None:
    cid = await store.create_conversation()
    summary = Summary(turns=1, story=("Turn 1: hello.",))

    def compaction(made_turn: int) -> Compaction:
        return Compaction(summary, 1, made_turn, 0, "main", 100, 10)

    def outcome(call_id: str) -> ToolOutcome:
        c = ToolCall(id=call_id, name="step", arguments_json="{}")
        return ToolOutcome(c, ToolResult(call_id=call_id, name="step", content="ok"), "ok", 5.0)

    def turn(n: int) -> list[Message]:
        c = ToolCall(id=f"c{n}", name="step", arguments_json="{}")
        return [
            Message.user(f"turn {n}"),
            Message.assistant(tool_calls=(c,)),
            Message.tool(ToolResult(call_id=f"c{n}", name="step", content="ok")),
            Message.assistant(f"done {n}"),
        ]

    for n in range(3):
        await store.save_turn(
            cid,
            messages=turn(n),
            tool_outcomes=[outcome(f"c{n}")],
            compactions=[compaction(n)] if n else [],
            origin="user",
        )
    fork = await store.fork(cid, 2)
    assert await store.history(fork) == (await store.history(cid))[:8]
    assert [c.made_turn for c in await store.compactions(fork)] == [1]
    assert [r.call_id for r in await store.tool_calls(fork)] == ["c0", "c1"]
    assert len(await store.history(cid)) == 12


async def test_stored_texts_go_with_the_fork(store: Store, tmp_path: Path) -> None:
    outputs = OutputStore(tmp_path, tool_inline_chars=10, paste_inline_chars=10, excerpt_chars=5)
    svc = service(store, Recording([Message.assistant("ok")]), t.registry(), outputs)
    async with client(svc) as c:
        cid = await new_conversation(c)
        await c.post(f"/conversations/{cid}/turns", json={"message": "a"})
        token = conversation_var.set(cid)
        try:
            kept = outputs.keep("a long page " * 50, source="page", untrusted=True)
        finally:
            conversation_var.reset(token)
        fork = (await c.post(f"/conversations/{cid}/fork", json={})).json()["id"]
    token = conversation_var.set(fork)
    try:
        assert outputs.text(kept.id) == "a long page " * 50
    finally:
        conversation_var.reset(token)
    assert (tmp_path / fork).stat().st_mode & 0o777 == 0o700


async def test_a_fork_is_refused_while_enzo_works_and_for_a_bad_point(store: Store) -> None:
    brain = Recording([Message.assistant("one")])
    svc = service(store, brain, t.registry())
    async with client(svc) as c:
        missing = await c.post(f"/conversations/{uuid.uuid4()}/fork", json={})
        assert missing.status_code == 404
        cid = await new_conversation(c)
        empty = await c.post(f"/conversations/{cid}/fork", json={})
        assert empty.status_code == 422
        await c.post(f"/conversations/{cid}/turns", json={"message": "a"})
        for turns in (0, 2):
            r = await c.post(f"/conversations/{cid}/fork", json={"turns": turns})
            assert r.status_code == 422, turns
        svc._claimed.add(uuid.UUID(cid))  # a turn is starting here
        try:
            busy = await c.post(f"/conversations/{cid}/fork", json={})
        finally:
            svc._claimed.discard(uuid.UUID(cid))
        assert busy.status_code == 409
        again = (await c.post(f"/conversations/{cid}/fork", json={})).json()
        twice = await c.post(f"/conversations/{again['id']}/fork", json={})
        assert twice.json()["title"] == again["title"] == "a (fork)"
    # The store refuses a bad point itself, not only the route's model (other callers to come).
    with pytest.raises(ValueError, match="pick 1 to 1"):
        await store.fork(uuid.UUID(cid), 0)
