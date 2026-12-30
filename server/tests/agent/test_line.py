"""Every message and job waits in a saved line, and outlives Enzo being killed (ADR 0117)."""

import asyncio
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from enzo.agent.service import (
    ConversationNotFoundError,
    ConversationService,
    ServiceEvent,
    TurnMeta,
)
from enzo.brain import Message, TextPart
from enzo.context import job_var
from enzo.store.repository import Store
from enzo.store.schema import TurnRow
from enzo.store.turns import MAX_WAITING, LineFullError, NotTheSameMessageError
from enzo.tools import ToolRegistry, tool
from tests.agent import tools as t
from tests.agent.test_loop import call, calls, make_router
from tests.subagents.fakes import RoutedBrain

HI = "HELLO"


def one(brain: RoutedBrain, store: Store) -> ConversationService:
    """A gateway's service: one made after another is Enzo started again."""
    return ConversationService(store, make_router(brain), ToolRegistry([t.step, t.send_email]))


def says(*words: str) -> list[Message]:
    return [Message.assistant(w) for w in words]


async def until(*, brain: RoutedBrain, asked: int) -> None:
    async with asyncio.timeout(5):
        while brain.asked[HI] < asked:  # noqa: ASYNC110 - the fake brain has no event for it
            await asyncio.sleep(0.01)


async def killed(svc: ConversationService) -> None:
    """kill -9: whatever runs is gone, and nothing gets to write another word."""
    svc.closing()
    for chat in list(svc._running):
        await svc.cancel(chat)


async def started_again(svc: ConversationService) -> None:
    await svc.recover()
    svc.go_on()
    async with asyncio.timeout(5):
        while svc._running:  # noqa: ASYNC110 - one turn starts the next
            await asyncio.sleep(0.01)


async def chat_of(store: Store, chat: uuid.UUID) -> list[tuple[str, str]]:
    """The chat as the user reads it: who said what (steps left out)."""
    out: list[tuple[str, str]] = []
    for m in await store.history(chat):
        first = m.parts[0]
        if m.role in ("user", "assistant") and isinstance(first, TextPart):
            out.append((m.role, first.text))
    return out


async def rows(store: Store, chat: uuid.UUID) -> list[TurnRow]:
    async with store._sessions() as session:
        found = await session.scalars(
            select(TurnRow).where(TurnRow.conversation_id == chat).order_by(TurnRow.seq)
        )
        return list(found)


async def aged(store: Store, chat: uuid.UUID, by: timedelta) -> None:
    """As if the chat's rows had been waiting for ``by``."""
    async with store._sessions.begin() as session:
        await session.execute(
            update(TurnRow)
            .where(TurnRow.conversation_id == chat)
            .values(created_at=datetime.now(UTC) - by)
        )


def names(heard: Sequence[ServiceEvent]) -> list[str]:
    return [type(e).__name__ for e in heard]


async def test_a_reply_and_what_waits_behind_it_go_on_after_a_kill(store: Store) -> None:
    before = RoutedBrain({HI: says("never heard")})
    before.hold(HI, 1)
    svc = one(before, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=before, asked=1)
    await svc.send(chat, "and this")
    await svc.send(chat, "and that")
    await killed(svc)

    after = RoutedBrain({HI: says("Hello.", "Both done.")})
    again = one(after, store)
    await started_again(again)
    assert await chat_of(store, chat) == [
        ("user", HI),
        ("assistant", "Hello."),
        ("user", "and this\n\nand that"),  # what waited goes as one message (ADR 0060)
        ("assistant", "Both done."),
    ]
    assert [(r.state, r.body, r.crashes) for r in await rows(store, chat)] == [
        ("done", None, 1),
        ("done", None, 0),
        ("done", None, 0),
    ]
    assert not again.busy(chat)
    assert not again._turns  # nothing is held for turns that are over


async def test_a_finished_step_is_not_done_again_after_a_kill(store: Store) -> None:
    t.ran.clear()
    before = RoutedBrain({HI: [calls(call("step", "page 1", "s1"))]})
    before.hold(HI, 2)
    svc = one(before, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=before, asked=2)
    await killed(svc)
    after = RoutedBrain({HI: says("Read it.")})
    await started_again(one(after, store))
    assert t.ran == [("step", "page 1")]
    assert (await chat_of(store, chat))[-1] == ("assistant", "Read it.")


async def test_a_step_cut_in_the_middle_is_not_repeated_on_its_own(store: Store) -> None:
    t.ran.clear()
    before = RoutedBrain({HI: [calls(call("step", "press Buy", "s1"))]})
    svc = one(before, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    async with asyncio.timeout(5):
        while not t.ran:  # noqa: ASYNC110 - the tool records that it ran
            await asyncio.sleep(0.005)
    await killed(svc)
    after = RoutedBrain({HI: []})
    await started_again(one(after, store))
    assert after.asked[HI] == 0
    assert t.ran == [("step", "press Buy")]
    assert "cut off" in (await chat_of(store, chat))[-1][1]
    assert [r.state for r in await rows(store, chat)] == ["failed"]


async def test_a_look_cut_in_the_middle_is_simply_done_again(store: Store) -> None:
    """Reading twice changes nothing, so the turn goes on by itself (ADR 0116 #3)."""
    looked = list[str]()

    @tool(name="look", description="Look.", activity=t.doing, reads=True)
    async def look(args: t.Args) -> t.Out:
        looked.append(args.value)
        await asyncio.sleep(0 if len(looked) > 1 else 60)
        return t.Out(value="page 1 says hello")

    def started(brain: RoutedBrain) -> ConversationService:
        return ConversationService(store, make_router(brain), ToolRegistry([look]))

    svc = started(RoutedBrain({HI: [calls(call("look", "page 1", "s1"))]}))
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    async with asyncio.timeout(5):
        while not looked:  # noqa: ASYNC110 - the tool records that it ran
            await asyncio.sleep(0.005)
    await killed(svc)
    after = RoutedBrain({HI: [calls(call("look", "page 1", "s2")), *says("It says hello.")]})
    await started_again(started(after))
    assert looked == ["page 1", "page 1"]
    assert await chat_of(store, chat) == [("user", HI), ("assistant", "It says hello.")]


async def test_a_turn_cut_by_two_crashes_stops_and_says_so(store: Store) -> None:
    chat = await store.create_conversation()
    for n in range(2):
        brain = RoutedBrain({HI: says("never heard")})
        brain.hold(HI, 1)
        svc = one(brain, store)
        if n == 0:
            await svc.send(chat, HI)
        else:
            await svc.recover()
            svc.go_on()
        await until(brain=brain, asked=1)
        await killed(svc)
    last = RoutedBrain({HI: []})
    await started_again(one(last, store))
    assert last.asked[HI] == 0
    said = await chat_of(store, chat)
    assert said[0] == ("user", HI)
    assert "cut off" in said[1][1]


async def test_closing_enzo_is_no_crash(store: Store) -> None:
    chat = await store.create_conversation()
    for n in range(3):  # more often than a crash may
        brain = RoutedBrain({HI: says("never heard")})
        brain.hold(HI, 1)
        svc = one(brain, store)
        if n == 0:
            await svc.send(chat, HI)
        else:
            await svc.recover()
            svc.go_on()
        await until(brain=brain, asked=1)
        await svc.close()
    assert [(r.state, r.crashes) for r in await rows(store, chat)] == [("waiting", 0)]
    await started_again(one(RoutedBrain({HI: says("Hello.")}), store))
    assert await chat_of(store, chat) == [("user", HI), ("assistant", "Hello.")]


async def test_a_message_sent_twice_with_its_id_runs_once(store: Store) -> None:
    brain = RoutedBrain({HI: says("Hello.")})
    go = brain.hold(HI, 1)
    svc = one(brain, store)
    chat, mine = await store.create_conversation(), uuid.uuid4()

    async def read() -> list[ServiceEvent]:
        return [e async for e in await svc.send(chat, HI, turn=mine)]

    first, second = asyncio.create_task(read()), asyncio.create_task(read())
    await until(brain=brain, asked=1)
    late = asyncio.create_task(read())
    await asyncio.sleep(0.05)
    go.set()
    heard = names(await first)
    assert heard[-1] == "TurnDone"
    assert names(await second) == names(await late) == heard  # each hears all of it
    assert names(await read()) == ["AlreadyAnswered"]
    assert await chat_of(store, chat) == [("user", HI), ("assistant", "Hello.")]
    assert brain.asked[HI] == 1


async def test_a_message_sent_again_after_a_restart_is_still_the_same_one(store: Store) -> None:
    brain = RoutedBrain({HI: says("never heard")})
    brain.hold(HI, 1)
    svc = one(brain, store)
    chat, mine = await store.create_conversation(), uuid.uuid4()
    await svc.send(chat, HI, turn=mine)
    await until(brain=brain, asked=1)
    await killed(svc)
    after = RoutedBrain({HI: says("Hello.")})
    go = after.hold(HI, 1)
    again = one(after, store)
    await again.recover()
    again.go_on()
    stream = await again.send(chat, HI, turn=mine)
    go.set()
    assert (names([e async for e in stream]))[-1] == "TurnDone"
    assert await chat_of(store, chat) == [("user", HI), ("assistant", "Hello.")]


async def test_an_id_never_opens_another_message_or_chat(store: Store) -> None:
    brain = RoutedBrain({HI: says("Hello.")})
    svc = one(brain, store)
    chat, other, mine = (
        await store.create_conversation(),
        await store.create_conversation(),
        uuid.uuid4(),
    )
    async for _ in await svc.send(chat, HI, turn=mine):
        pass
    with pytest.raises(NotTheSameMessageError):
        await svc.send(chat, f"{HI} there", turn=mine)
    with pytest.raises(NotTheSameMessageError):
        await svc.send(other, HI, turn=mine)
    assert await store.history(other) == []


async def test_what_waited_for_over_a_day_is_not_answered_but_stays(store: Store) -> None:
    brain = RoutedBrain({HI: says("never heard")})
    brain.hold(HI, 1)
    svc = one(brain, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=brain, asked=1)
    await svc.send(chat, "and buy it")
    await killed(svc)
    await aged(store, chat, timedelta(days=1, minutes=1))
    last = RoutedBrain({HI: []})
    await started_again(one(last, store))
    assert last.asked[HI] == 0
    said = await chat_of(store, chat)
    assert [text for role, text in said if role == "user"] == [HI, "and buy it"]
    assert [role for role, _ in said] == ["user", "assistant"] * 2


async def test_the_brain_hears_that_a_message_waited(store: Store) -> None:
    brain = RoutedBrain({HI: says("never heard")})
    svc = one(brain, store)
    svc.closing()  # killed before it started
    chat = await store.create_conversation()
    await svc.send(chat, HI, TurnMeta(timezone="Asia/Tokyo", device="web"))
    await aged(store, chat, timedelta(hours=9))
    after = RoutedBrain({HI: says("Hello.")})
    await started_again(one(after, store))
    asked = " ".join(p.text for p in after.seen[0][1][-1].parts if isinstance(p, TextPart))
    assert "could start on this message only now" in asked
    assert "timezone: Asia/Tokyo; device: web" in asked  # what came with it is kept too


async def test_what_was_sent_before_a_card_waits_for_its_answer(store: Store) -> None:
    t.ran.clear()
    brain = RoutedBrain(
        {HI: [calls(call("send_email", "Bo", "e1")), *says("Sent.", "And that too.")]}
    )
    first = brain.hold(HI, 1)
    svc = one(brain, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=brain, asked=1)
    waits = await svc.send(chat, "and that")
    first.set()
    await svc.wait_idle(chat)
    await asyncio.sleep(0.05)
    (card,) = await svc.pending_approvals(chat)  # still open: nothing ran over it
    assert brain.asked[HI] == 1
    await svc.decide(chat, card.id, approved=True)
    async for _ in await svc.resume(chat):
        pass
    assert (names([e async for e in waits]))[-1] == "TurnDone"
    assert t.ran == [("send_email", "Bo")]
    assert [text for role, text in await chat_of(store, chat) if role == "user"] == [HI, "and that"]


async def test_a_message_sent_over_an_open_card_moves_on(store: Store) -> None:
    t.ran.clear()
    brain = RoutedBrain({HI: [calls(call("send_email", "Bo", "e1")), *says("Fine.")]})
    svc = one(brain, store)
    chat = await store.create_conversation()
    async for _ in await svc.send(chat, HI):
        pass
    assert len(await svc.pending_approvals(chat)) == 1
    async for _ in await svc.send(chat, "never mind"):
        pass
    assert await svc.pending_approvals(chat) == []
    assert t.ran == []


async def test_a_yes_outlives_a_kill_and_runs_its_step_once(store: Store) -> None:
    t.ran.clear()
    svc = one(RoutedBrain({HI: [calls(call("send_email", "Bo", "e1"))]}), store)
    chat = await store.create_conversation()
    async for _ in await svc.send(chat, HI):
        pass
    (card,) = await svc.pending_approvals(chat)
    svc.closing()  # killed before it went on
    await svc.decide(chat, card.id, approved=True)
    await started_again(one(RoutedBrain({HI: says("Sent.")}), store))
    assert t.ran == [("send_email", "Bo")]
    assert (await chat_of(store, chat))[-1] == ("assistant", "Sent.")


async def test_a_yes_goes_on_with_no_app_open(store: Store) -> None:
    """Regression: the app asked for the next step after the yes; closed by then, nothing ran,
    and the card was gone."""
    t.ran.clear()
    two = [calls(call("send_email", "Bo", "e1"), call("send_email", "Al", "e2")), *says("Sent.")]
    svc = one(RoutedBrain({HI: two}), store)
    chat = await store.create_conversation()
    async for _ in await svc.send(chat, HI):
        pass
    first, second = await svc.pending_approvals(chat)
    await svc.decide(chat, first.id, approved=True)
    assert not svc.busy(chat)  # the other card still waits
    await svc.decide(chat, second.id, approved=False)
    async with asyncio.timeout(5):
        while svc.busy(chat):  # noqa: ASYNC110 - one turn starts the next
            await asyncio.sleep(0.01)
    assert t.ran == [("send_email", "Bo")]
    # An app that asks for it only now gets the same turn, not another one.
    assert names([e async for e in await svc.resume(chat)])[-1] == "TurnDone"
    assert (await chat_of(store, chat))[-1] == ("assistant", "Sent.")
    assert [r.origin for r in await rows(store, chat)] == ["user", "answer"]


async def test_two_cards_answered_at_once_make_one_turn(store: Store) -> None:
    t.ran.clear()
    two = [calls(call("send_email", "Bo", "e1"), call("send_email", "Al", "e2")), *says("Sent.")]
    svc = one(RoutedBrain({HI: two}), store)
    chat = await store.create_conversation()
    async for _ in await svc.send(chat, HI):
        pass
    cards = await svc.pending_approvals(chat)
    await asyncio.gather(*(svc.decide(chat, c.id, approved=True) for c in cards))
    assert names([e async for e in await svc.resume(chat)])[-1] == "TurnDone"
    assert sorted(t.ran) == [("send_email", "Al"), ("send_email", "Bo")]
    assert [r.origin for r in await rows(store, chat)] == ["user", "answer"]


async def test_an_old_yes_is_not_acted_on_after_a_restart(store: Store) -> None:
    t.ran.clear()
    svc = one(RoutedBrain({HI: [calls(call("send_email", "Bo", "e1"))]}), store)
    chat = await store.create_conversation()
    async for _ in await svc.send(chat, HI):
        pass
    (card,) = await svc.pending_approvals(chat)
    svc.closing()
    await svc.decide(chat, card.id, approved=True)
    await aged(store, chat, timedelta(minutes=11))
    after = RoutedBrain({HI: says("Shall I still send it?")})
    await started_again(one(after, store))
    assert t.ran == []
    assert (await chat_of(store, chat))[-1] == ("assistant", "Shall I still send it?")


async def test_too_much_waiting_is_refused_out_loud(store: Store) -> None:
    brain = RoutedBrain({HI: says("Hello.", "All of it.")})
    go = brain.hold(HI, 1)
    svc = one(brain, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=brain, asked=1)
    for n in range(MAX_WAITING):
        await svc.send(chat, f"m{n}")
    with pytest.raises(LineFullError, match="20 messages already wait"):
        await svc.send(chat, "one too many")
    go.set()
    async with asyncio.timeout(5):
        while svc.busy(chat):  # noqa: ASYNC110 - one turn starts the next
            await asyncio.sleep(0.01)
    assert (await chat_of(store, chat))[2][1].split("\n\n") == [f"m{n}" for n in range(MAX_WAITING)]


async def test_a_script_and_the_person_are_never_one_message(store: Store) -> None:
    """What a script sends never runs on what the person approved for the session (ADR 0075)."""
    brain = RoutedBrain({HI: says("Hello.", "One.", "Two.")})
    go = brain.hold(HI, 1)
    svc = one(brain, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI, TurnMeta(device="web"))
    await until(brain=brain, asked=1)
    await svc.send(chat, "typed", TurnMeta(device="web"))
    await svc.send(chat, "scripted", TurnMeta(device="cli-ask"))
    go.set()
    async with asyncio.timeout(5):
        while svc.busy(chat):  # noqa: ASYNC110 - one turn starts the next
            await asyncio.sleep(0.01)
    assert [text for role, text in await chat_of(store, chat) if role == "user"] == [
        HI,
        "typed",
        "scripted",
    ]


async def test_a_turn_that_cannot_start_leaves_its_message_in_the_chat(store: Store) -> None:
    svc = one(RoutedBrain({HI: says("never heard")}), store)

    async def broken(*_: object) -> list[object]:
        msg = "no index"
        raise RuntimeError(msg)

    svc._documents = broken  # type: ignore[assignment,method-assign]
    chat = await store.create_conversation()
    assert names([e async for e in await svc.send(chat, HI)]) == ["TurnFailed"]
    said = await chat_of(store, chat)
    assert said[0] == ("user", HI)
    assert "Send it again" in said[1][1]
    assert [(r.state, r.body) for r in await rows(store, chat)] == [("failed", None)]


async def test_a_turn_that_waited_runs_in_the_context_it_was_asked_for_in(store: Store) -> None:
    """A scheduled run that waits behind another turn still knows which task it is."""
    seen: list[int | None] = []

    async def look(_chat: uuid.UUID) -> None:
        seen.append(job_var.get())

    brain = RoutedBrain({HI: says("Hello.", "Ran.", "Hi again.")})
    go = brain.hold(HI, 1)
    svc = one(brain, store)
    svc.add_notes(look)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=brain, asked=1)
    token = job_var.set(7)
    await svc.send(chat, "the task", origin="schedule")
    job_var.reset(token)
    await svc.send(chat, "mine")
    go.set()
    async with asyncio.timeout(5):
        while svc.busy(chat):  # noqa: ASYNC110 - one turn starts the next
            await asyncio.sleep(0.01)
    assert seen == [None, None, 7]  # the person's own message goes before Enzo's work


async def test_a_turn_that_hears_nothing_ends_and_frees_its_chat(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Long enough for a slow computer to save the turn, and still shorter than the step.
    monkeypatch.setattr("enzo.agent.service.QUIET_S", 0.5)
    monkeypatch.setattr(t, "STEP_S", 0.8)
    t.ran.clear()
    brain = RoutedBrain({HI: [calls(call("step", "slow")), *says("never heard", "Yes?")]})
    brain.hold(HI, 2)
    svc = one(brain, store)
    chat = await store.create_conversation()
    async with asyncio.timeout(5):
        heard = [e async for e in await svc.send(chat, HI)]
    # The step took longer than that and was left alone; the brain after it was not.
    assert names(heard) == ["ToolStarted", "ToolFinished", "TurnFailed"]
    assert "Nothing came for" in getattr(heard[-1], "message", "")
    assert "cut off" in (await chat_of(store, chat))[-1][1]
    monkeypatch.undo()
    assert names([e async for e in await svc.send(chat, "still there?")])[-1] == "TurnDone"


async def test_a_temporary_chat_leaves_no_row(store: Store) -> None:
    svc = one(RoutedBrain({HI: says("Hello.")}), store)
    chat = await store.create_conversation(temporary=True)
    async for _ in await svc.send(chat, HI):
        pass
    assert await rows(store, chat) == []


async def test_a_chat_deleted_while_a_message_waits_takes_it_along(store: Store) -> None:
    brain = RoutedBrain({HI: says("Hello.")})
    go = brain.hold(HI, 1)
    svc = one(brain, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=brain, asked=1)
    waits = await svc.send(chat, "and that")
    await store.move_to_trash(chat)
    gone, _pictures = await store.erase_trashed(chat)
    await svc.deleted(gone)
    async with asyncio.timeout(5):
        assert names([e async for e in waits]) == ["TurnFailed"]  # its window hears so
    assert not svc.busy(chat)
    go.set()
    assert await rows(store, chat) == []
    with pytest.raises(ConversationNotFoundError):
        await svc.send(chat, "still there?")
    assert not svc._turns


def test_a_waiting_messages_words_stay_out_of_logs() -> None:
    from enzo.store.turns import Asked  # noqa: PLC0415

    assert "secret" not in repr(Asked("secret", note="secret"))
