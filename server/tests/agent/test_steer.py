"""What the user sends while Enzo works reaches the work after its current step (ADR 0117)."""

import asyncio
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select, update

from enzo.agent.service import ConversationService, Joined, ServiceEvent, TurnMeta
from enzo.agent.unfinished import Unfinished, settle
from enzo.brain import Message, TextPart
from enzo.brain.models import ToolResult
from enzo.context import origin_var, request_var, said_var
from enzo.skills.user import Playbooks
from enzo.steer import STEER_NOTE, joined, turn_starts
from enzo.store.repository import Store
from enzo.store.schema import MessageRow
from enzo.tools import ToolRegistry, tool
from tests.agent import tools as t
from tests.agent.test_line import HI, chat_of, killed, names, one, rows, says, started_again, until
from tests.agent.test_loop import call, calls, make_router
from tests.subagents.fakes import RoutedBrain


async def working(store: Store, *after: Message) -> tuple[ConversationService, RoutedBrain]:
    """Enzo is in the middle of a step (0.1 s) of a job, and says ``after`` next."""
    t.ran.clear()
    brain = RoutedBrain({HI: [calls(call("step", "page 1")), *after]})
    return one(brain, store), brain


async def in_step(
    svc: ConversationService, chat: uuid.UUID, ask: str = HI
) -> "asyncio.Task[list[ServiceEvent]]":
    stream = await svc.send(chat, ask, TurnMeta(device="web"))

    async def read() -> list[ServiceEvent]:
        return [e async for e in stream]

    task = asyncio.create_task(read())
    async with asyncio.timeout(5):
        while not t.ran:  # noqa: ASYNC110 - the tool records that it ran
            await asyncio.sleep(0.005)
    return task


async def idle(svc: ConversationService, chat: uuid.UUID) -> None:
    async with asyncio.timeout(5):
        while svc.busy(chat):  # noqa: ASYNC110 - one turn starts the next
            await asyncio.sleep(0.01)


async def test_a_correction_reaches_the_job_after_its_step(store: Store) -> None:
    svc, brain = await working(store, *says("Page 2 it is."))
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    mine = uuid.uuid4()
    heard = [e async for e in await svc.send(chat, "no, page 2", turn=mine)]
    all_of_it = await reading
    assert heard == [e for e in all_of_it if isinstance(e, Joined)]  # both are told it got there
    assert names(all_of_it)[:4] == ["ToolStarted", "ToolFinished", "Joined", "TextDelta"]
    asked = brain.seen[-1][1]
    assert [m.role for m in asked if m.role != "system"] == ["user", "assistant", "tool", "user"]
    said = " ".join(p.text for p in asked[-1].parts if isinstance(p, TextPart))
    assert said.startswith("no, page 2 ")
    assert "this is what they want now" in said
    assert await chat_of(store, chat) == [
        ("user", HI),
        ("user", "no, page 2"),
        ("assistant", "Page 2 it is."),
    ]
    first, second = await rows(store, chat)
    assert (second.id, second.state, second.joined_to, second.body) == (
        mine,
        "done",
        first.id,
        None,
    )


async def test_messages_sent_quickly_go_in_together_and_in_order(store: Store) -> None:
    svc, brain = await working(store, *says("Both."))
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    await svc.send(chat, "one")
    await svc.send(chat, "two")
    await reading
    asked = [m.parts[0] for m in brain.seen[-1][1] if joined(m)]
    assert [p.text for p in asked if isinstance(p, TextPart)] == ["one", "two"]
    await idle(svc, chat)
    assert brain.asked[HI] == 2


async def test_send_later_waits_for_the_end_and_is_a_job_of_its_own(store: Store) -> None:
    svc, brain = await working(store, *says("Read it.", "Then that.", "And this."))
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    await svc.send(chat, "then do that", later=True)
    await svc.send(chat, "and this", later=True)
    await reading
    await idle(svc, chat)
    assert await chat_of(store, chat) == [
        ("user", HI),
        ("assistant", "Read it."),
        ("user", "then do that"),
        ("assistant", "Then that."),
        ("user", "and this"),
        ("assistant", "And this."),
    ]
    assert not any(joined(m) for m in await store.history(chat))
    assert brain.asked[HI] == 4


async def test_sent_while_the_answer_is_written_it_is_the_next_turn(store: Store) -> None:
    svc, brain = await working(store, *says("Read it.", "Shorter."))
    go = brain.hold(HI, 2)
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    await until(brain=brain, asked=2)
    await svc.send(chat, "shorter")
    go.set()
    assert "Joined" not in names(await reading)
    await idle(svc, chat)
    assert (await chat_of(store, chat))[-2:] == [("user", "shorter"), ("assistant", "Shorter.")]


async def test_after_a_kill_a_joined_message_is_used_once(store: Store) -> None:
    svc, brain = await working(store)
    brain.hold(HI, 2)
    chat = await store.create_conversation()
    await in_step(svc, chat)
    await svc.send(chat, "no, page 2")
    await until(brain=brain, asked=2)  # taken, and the brain has not answered yet
    await killed(svc)
    after = RoutedBrain({HI: says("Page 2 it is.")})
    await started_again(one(after, store))
    asked = [p.text for m in after.seen[0][1] for p in m.parts[:1] if isinstance(p, TextPart)]
    assert asked.count("no, page 2") == 1
    assert (await chat_of(store, chat))[-2:] == [
        ("user", "no, page 2"),
        ("assistant", "Page 2 it is."),
    ]
    assert after.asked[HI] == 1
    assert t.ran == [("step", "page 1")]


async def test_killed_before_it_was_taken_it_still_waits(store: Store) -> None:
    svc, _brain = await working(store)
    chat = await store.create_conversation()
    await in_step(svc, chat)
    await svc.send(chat, "no, page 2")
    await killed(svc)
    after = RoutedBrain({HI: says("Page 2 it is.")})
    await started_again(one(after, store))
    said = await chat_of(store, chat)
    assert [text for role, text in said if role == "user"] == [HI, "no, page 2"]
    assert said[-1] == ("assistant", "Page 2 it is.")


async def test_nothing_approved_starts_after_a_stop(store: Store) -> None:
    t.ran.clear()
    brain = RoutedBrain({HI: [calls(call("send_email", "Bo")), *says("Sent.")]})
    svc = one(brain, store)
    chat = await store.create_conversation()
    async for _ in await svc.send(chat, HI):
        pass
    (card,) = await svc.pending_approvals(chat)
    await svc.decide(chat, card.id, approved=True)  # its turn is about to start
    assert await svc.stop(chat)
    await idle(svc, chat)
    assert t.ran == []
    (result,) = [p for m in await store.history(chat) for p in m.parts if isinstance(p, ToolResult)]
    assert "before this step started" in result.content
    assert brain.asked[HI] == 1


async def test_what_waits_goes_at_once_after_a_stop(store: Store) -> None:
    """ "Stop and send": the answer being written stays as far as it got."""
    svc, brain = await working(store, *says("Read it.", "Shorter."))
    brain.hold(HI, 2)
    chat = await store.create_conversation()
    await in_step(svc, chat)
    await until(brain=brain, asked=2)
    await svc.send(chat, "shorter")
    await svc.stop(chat)
    await idle(svc, chat)
    assert (await chat_of(store, chat))[-2:] == [("user", "shorter"), ("assistant", "Read it.")]


@pytest.mark.parametrize("message", ["/book-a-table", "scripted"])
async def test_a_playbook_or_a_script_never_joins(
    store: Store, tmp_path: Path, message: str
) -> None:
    svc, _brain = await working(store, *says("Read it.", "Next."))
    svc.playbooks = Playbooks(tmp_path)
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    device = "cli-ask" if message == "scripted" else "web"
    await svc.send(chat, message, TurnMeta(device=device))
    assert "Joined" not in names(await reading)
    await idle(svc, chat)
    assert (await chat_of(store, chat))[-2:] == [("user", message), ("assistant", "Next.")]


async def test_a_joined_message_is_part_of_its_turn(store: Store) -> None:
    """What the turn read, made and showed before the message still counts as this turn's."""
    svc, _brain = await working(store, *says("Page 2 it is."))
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    await svc.send(chat, "no, page 2")
    await reading
    assert turn_starts(await store.history(chat)) == [0]


async def test_a_step_after_it_knows_both_messages_and_whose_turn_it_is(store: Store) -> None:
    """A helper handed work then hears the correction too, and a helper's turn stays its own
    after a restart: what only the user's turns may do stays closed to it."""
    t.ran.clear()
    seen: list[tuple[str | None, str | None, str | None]] = []

    @tool(name="peek", description="Peek.", activity=t.doing, reads=True)
    async def peek(args: t.Args) -> t.Out:
        seen.append((origin_var.get(), said_var.get(), request_var.get()))
        return t.Out(value="ok")

    def started(brain: RoutedBrain) -> ConversationService:
        return ConversationService(store, make_router(brain), ToolRegistry([t.step, peek]))

    look = calls(call("peek", "it", "p1"))
    brain = RoutedBrain({HI: [calls(call("step", "page 1")), look]})
    brain.hold(HI, 3)
    svc = started(brain)
    chat = await store.create_conversation()
    await in_step(svc, chat)
    await svc.send(chat, "no, page 2")
    await until(brain=brain, asked=3)
    assert seen == [("user", f"{HI}\n\nno, page 2", f"{HI}\n\nno, page 2")]
    await killed(svc)

    async with store._sessions.begin() as session:  # as if a helper's brief had started it
        first = select(func.min(MessageRow.id)).where(MessageRow.conversation_id == chat)
        await session.execute(
            update(MessageRow)
            .where(MessageRow.id == first.scalar_subquery())
            .values(origin="brief")
        )
    after = RoutedBrain({HI: [calls(call("peek", "again", "p2")), *says("Done.")]})
    await started_again(started(after))
    assert seen[1][0] == "brief"


def test_a_cut_turn_that_had_worked_is_not_sent_again_because_a_message_joined() -> None:
    asked = Message.user("Order milk")
    more = Message(
        role="user",
        parts=(TextPart(text="and eggs"), TextPart(text=f"[sent now] {STEER_NOTE}")),
    )
    done = Message.tool(ToolResult(call_id="c1", name="step", content="ordered"))
    history = [asked, calls(call("step", "milk")), done, more]
    left = Unfinished(running=True, said="", started={})
    said = settle(history, left, {}, goes_on=False).messages[-1]
    assert "say “go on” instead of sending it again" in said.text
