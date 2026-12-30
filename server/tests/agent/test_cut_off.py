"""Enzo dies in the middle of a turn (a crash, ``kill -9``, a shutdown): what the user said is kept
(#419), and a step that was running is never called "not run" nor run again by itself (#433)."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Sequence

import pytest
from pydantic import BaseModel, ConfigDict

from enzo.agent.history import INTERRUPTED, MOVED_ON, NOT_STARTED
from enzo.agent.service import ConversationService
from enzo.brain import Message, TextDelta, ToolResult
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import StreamEvent, ToolCall, ToolChoice, ToolSpec
from enzo.brain.provider import BrainProvider
from enzo.store.repository import Store
from enzo.tools import Tool, ToolRegistry
from tests.gateway.test_api import service as plain


def service(
    store: Store, brain: BrainProvider, tools: ToolRegistry | None = None
) -> ConversationService:
    svc = plain(store, {"m-main": brain})
    if tools is not None:
        svc.registry = tools
    return svc


class Pay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: str


class Paid(BaseModel):
    ok: bool = True


class Till:
    """A payment that is made at once and then takes a while to say so."""

    def __init__(self) -> None:
        self.paid: list[str] = []
        self.began = asyncio.Event()
        self.hang = True

    async def pay(self, args: Pay) -> Paid:
        self.paid.append(args.to)
        self.began.set()
        if self.hang:
            await asyncio.sleep(60)
        return Paid()

    def tools(self, *, asks: bool = True) -> ToolRegistry:
        return ToolRegistry(
            [
                Tool(
                    name="pay",
                    description="Pay someone.",
                    params=Pay,
                    returns=Paid,
                    handler=self.pay,
                    requires_approval=asks,
                )
            ]
        )


def calls(*ids: str) -> Message:
    return Message.assistant(
        tool_calls=tuple(
            ToolCall(id=i, name="pay", arguments_json=json.dumps({"to": i})) for i in ids
        )
    )


def results(messages: Sequence[Message]) -> dict[str, dict[str, object]]:
    return {
        p.call_id: json.loads(p.content)
        for m in messages
        for p in m.parts
        if isinstance(p, ToolResult)
    }


async def run(events: AsyncIterator[object]) -> list[object]:
    return [e async for e in events]


async def die_while_paying(
    store: Store, till: Till, *ids: str, no: Sequence[str] = ()
) -> uuid.UUID:
    """The user approves ``ids`` (declines ``no``), the payment is made, and Enzo is gone."""
    svc = service(store, ScriptedBrain([calls(*ids)]), till.tools())
    chat = await store.create_conversation()
    await run(await svc.send(chat, "pay them"))
    for card in await svc.pending_approvals(chat):
        await svc.decide(chat, card.id, approved=card.call_id not in no)
    await svc.resume(chat)
    await asyncio.wait_for(till.began.wait(), 5)
    await svc.cancel(chat)  # as a kill: nothing more is saved
    return chat


@pytest.mark.parametrize("how", ["message", "resume"])
async def test_an_approved_step_cut_off_is_never_run_again_by_itself(
    store: Store, how: str
) -> None:
    till = Till()
    chat = await die_while_paying(store, till, "ann")
    till.hang = False
    brain = ScriptedBrain([Message.assistant("Let me check first.")])
    svc = service(store, brain, till.tools())
    await run(await (svc.send(chat, "did it go?") if how == "message" else svc.resume(chat)))
    assert till.paid == ["ann"]  # once
    told = results(brain.calls[0].messages)["ann"]
    assert told == {"error": "stopped", "message": INTERRUPTED}
    assert results(await store.history(chat))["ann"] == told
    assert await store.started_calls(chat) == set()


async def test_only_what_had_started_may_have_happened(store: Store) -> None:
    till = Till()
    chat = await die_while_paying(store, till, "ann", "bob", no=["bob"])
    brain = ScriptedBrain([Message.assistant("ok")])
    await run(await service(store, brain, till.tools()).send(chat, "and?"))
    told = results(brain.calls[0].messages)
    assert told["ann"]["message"] == INTERRUPTED
    assert told["bob"] == {"error": "not_run", "message": NOT_STARTED}


async def test_a_step_that_never_asked_is_on_record_too(store: Store) -> None:
    till = Till()
    svc = service(store, ScriptedBrain([calls("ann")]), till.tools(asks=False))
    chat = await store.create_conversation()
    await svc.send(chat, "pay ann")
    await asyncio.wait_for(till.began.wait(), 5)
    await svc.cancel(chat)
    brain = ScriptedBrain([Message.assistant("ok")])
    await run(await service(store, brain, till.tools(asks=False)).send(chat, "done?"))
    assert results(brain.calls[0].messages)["ann"]["message"] == INTERRUPTED
    assert till.paid == ["ann"]


async def test_a_step_that_finished_keeps_its_result(store: Store) -> None:
    """Killed after the step, while the answer is written: the step's own result is there."""
    till = Till()
    till.hang = False
    brain = Stuck([calls("ann"), Message.assistant("never said")], after=1)
    svc = service(store, brain, till.tools(asks=False))
    chat = await store.create_conversation()
    await svc.send(chat, "pay ann")
    await asyncio.wait_for(brain.stuck.wait(), 5)
    await svc.cancel(chat)
    assert results(await store.history(chat))["ann"] == {"ok": True}
    assert await store.started_calls(chat) == set()


async def test_a_card_left_unanswered_is_still_not_run(store: Store) -> None:
    till = Till()
    chat = await store.create_conversation()
    first = service(store, ScriptedBrain([calls("ann")]), till.tools())
    await run(await first.send(chat, "pay ann"))
    brain = ScriptedBrain([Message.assistant("ok")])
    await run(await service(store, brain, till.tools()).send(chat, "never mind"))
    assert results(brain.calls[0].messages)["ann"] == {"error": "not_run", "message": MOVED_ON}
    assert till.paid == []


async def test_nothing_runs_when_its_start_cannot_be_saved(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    till = Till()
    svc = service(store, ScriptedBrain([calls("ann")]), till.tools(asks=False))
    chat = await store.create_conversation()
    real = store.save_turn

    async def full_disk(*args: object, **kwargs: object) -> None:
        if kwargs.get("started"):
            msg = "no space left"
            raise OSError(msg)
        await real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(store, "save_turn", full_disk)
    events = await run(await svc.send(chat, "pay ann"))
    assert type(events[-1]).__name__ == "TurnFailed"
    assert till.paid == []


class Stuck(ScriptedBrain):
    """Answers ``after`` times, then says a few words and hangs."""

    def __init__(self, script: Sequence[Message], *, after: int = 0) -> None:
        super().__init__(script)
        self.after = after
        self.stuck = asyncio.Event()

    async def stream(
        self,
        messages: Sequence[Message],
        *,
        tools: Sequence[ToolSpec] = (),
        tool_choice: ToolChoice = "auto",
        max_output_tokens: int,
    ) -> AsyncIterator[StreamEvent]:
        if len(self.calls) < self.after:
            async for event in super().stream(
                messages, tools=tools, tool_choice=tool_choice, max_output_tokens=max_output_tokens
            ):
                yield event
            return
        yield TextDelta(text="Half an ans")
        self.stuck.set()
        await asyncio.sleep(60)


async def started(store: Store, text: str) -> tuple[ConversationService, uuid.UUID]:
    brain = Stuck([Message.assistant("never said")])
    svc = service(store, brain)
    chat = await store.create_conversation()
    await svc.send(chat, text)
    await asyncio.wait_for(brain.stuck.wait(), 5)
    return svc, chat


async def test_the_message_is_kept_when_enzo_is_killed_mid_reply(store: Store) -> None:
    svc, chat = await started(store, "plan my trip")
    await svc.cancel(chat)
    assert [(m.role, m.text.split("[sent")[0].strip()) for m in await store.history(chat)] == [
        ("user", "plan my trip")
    ]


async def test_a_shutdown_keeps_what_was_already_written(store: Store) -> None:
    svc, chat = await started(store, "plan my trip")
    await svc.close()
    assert not svc.working()
    history = await store.history(chat)
    assert [m.role for m in history] == ["user", "assistant"]
    assert history[-1].text == "Half an ans"
