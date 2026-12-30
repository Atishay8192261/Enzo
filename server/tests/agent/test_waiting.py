"""Every window sees the same line, can change what waits, and can follow a running reply."""

import uuid

from enzo.agent.service import Began, Joined
from enzo.brain import TextDelta
from enzo.store.repository import Store
from tests.agent.test_line import HI, chat_of, names, one, says, until
from tests.agent.test_steer import idle, in_step, working
from tests.subagents.fakes import RoutedBrain


async def test_what_waits_can_be_changed_moved_and_taken_back(store: Store) -> None:
    brain = RoutedBrain({HI: says("Hello.", "One.", "Two.")})
    go = brain.hold(HI, 1)
    svc = one(brain, store)
    told: list[uuid.UUID] = []
    svc.on_change = told.append
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=brain, asked=1)
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for turn, text in ((a, "first"), (b, "second"), (c, "third")):
        stream = await svc.send(chat, text, turn=turn, later=True)
    before = len(told)
    await svc.reorder_waiting(chat, [c, a, b])
    assert await svc.change_waiting(chat, a, text="first, changed")
    back = await svc.take_back(chat, c)
    assert back is not None
    assert back.text == "third"
    assert len(told) == before + 3  # every window hears of each
    assert names([e async for e in stream]) == ["TakenBack"]
    assert [w.text for w in await svc.waiting(chat)] == ["first, changed", "second"]
    go.set()
    await idle(svc, chat)
    assert [text for role, text in await chat_of(store, chat) if role == "user"] == [
        HI,
        "first, changed",
        "second",
    ]
    assert await svc.take_back(chat, a) is None  # Enzo has it: nothing to take back
    assert not await svc.change_waiting(chat, a, text="too late")


async def test_another_window_follows_a_reply_and_hears_nothing_twice(store: Store) -> None:
    svc, brain = await working(store, *says("Read it."))
    go = brain.hold(HI, 2)
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    await until(brain=brain, asked=2)
    read = len(await store.history(chat))  # the message, the step and its result
    assert read == 3
    stream = svc.follow(chat, read)
    whole = svc.follow(chat, 0)
    go.set()
    heard = [e async for e in stream]
    assert names(heard)[-1] == "TurnDone"
    assert "ToolFinished" not in names(heard)  # it is in the chat this window read
    began, *all_of_it = [e async for e in whole]
    assert isinstance(began, Began)  # it did not send the message, so it hears what was asked
    assert (began.text, began.origin, began.turn in began.messages) == (HI, "user", True)
    assert "Began" not in names(heard)  # it read the message already
    assert all_of_it == await reading  # nor is the window that sent it told
    # Every word of the reply, once.
    assert [e for e in heard if isinstance(e, TextDelta)] == [
        e for e in all_of_it if isinstance(e, TextDelta)
    ]
    await idle(svc, chat)
    assert names([e async for e in svc.follow(chat, read)]) == ["AlreadyAnswered"]


async def test_a_message_for_later_never_holds_back_one_added_to_the_job(store: Store) -> None:
    """Found in the app: "Joins this job after its current step" was not true behind one that
    was sent for later, and a correction came after the job it was for."""
    svc, brain = await working(store, *says("No museums then.", "In French.", "For Sam."))
    go = brain.hold(HI, 2)
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    french, sam = uuid.uuid4(), uuid.uuid4()
    await svc.send(chat, "the same in French", turn=french, later=True)
    await svc.send(chat, "no museums")
    await svc.send(chat, "for Sam", turn=sam)
    assert [w.text for w in await svc.waiting(chat)] == [
        "no museums",
        "for Sam",
        "the same in French",
    ]
    # Moved behind the one for later, it goes later too: the list is the order they go in.
    await svc.reorder_waiting(chat, [french, sam])
    assert [(w.text, w.later) for w in await svc.waiting(chat)] == [
        ("no museums", False),
        ("the same in French", True),
        ("for Sam", True),
    ]
    await until(brain=brain, asked=2)
    go.set()
    assert "Joined" in names(await reading)
    await idle(svc, chat)
    assert [text for role, text in await chat_of(store, chat) if role == "user"] == [
        HI,
        "no museums",
        "the same in French",
        "for Sam",
    ]


async def test_moving_messages_never_puts_off_one_that_window_had_not_heard_of(
    store: Store,
) -> None:
    """Found in the app: a correction sent from the phone, just as the computer moved what was
    for later, came after the job it was for."""
    svc, brain = await working(store, *says("No museums then.", "Two.", "One."))
    go = brain.hold(HI, 2)
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    first, second = uuid.uuid4(), uuid.uuid4()
    await svc.send(chat, "one for later", turn=first, later=True)
    await svc.send(chat, "two for later", turn=second, later=True)
    await svc.send(chat, "no museums")  # from the phone
    await svc.reorder_waiting(chat, [second, first])  # the computer had not heard of it yet
    await until(brain=brain, asked=2)
    go.set()
    assert "Joined" in names(await reading)
    await idle(svc, chat)
    assert [text for role, text in await chat_of(store, chat) if role == "user"] == [
        HI,
        "no museums",
        "two for later",
        "one for later",
    ]


async def test_a_window_that_read_a_joined_message_does_not_hear_it_again(store: Store) -> None:
    """It would show the same message twice: once from the chat, once from the reply."""
    svc, brain = await working(store, *says("With tea."))
    go = brain.hold(HI, 2)
    chat = await store.create_conversation()
    reading = await in_step(svc, chat)
    await svc.send(chat, "and tea")
    await until(brain=brain, asked=2)
    read = await store.history(chat)
    assert [m.role for m in read] == ["user", "assistant", "tool", "user"]
    late, early = svc.follow(chat, len(read)), svc.follow(chat, 1)
    go.set()
    assert "Joined" not in names([e async for e in late])
    (joined,) = [e async for e in early if isinstance(e, Joined)]
    assert joined.text == "and tea"  # the window has its words even if it never saw it wait
    await reading


async def test_a_late_stop_never_stops_the_next_turn(store: Store) -> None:
    brain = RoutedBrain({HI: says("Hello.", "Next.")})
    first = brain.hold(HI, 1)
    second = brain.hold(HI, 2)
    svc = one(brain, store)
    chat = await store.create_conversation()
    await svc.send(chat, HI)
    await until(brain=brain, asked=1)
    seen = svc.turn(chat)
    await svc.send(chat, "next")
    first.set()
    await until(brain=brain, asked=2)
    assert not await svc.stop(chat, turn=seen)  # pressed in a window that still shows the first
    second.set()
    await idle(svc, chat)
    assert (await chat_of(store, chat))[-1] == ("assistant", "Next.")


async def test_a_taken_back_message_never_joins(store: Store) -> None:
    """Taken back while the step runs: the brain never hears it."""
    svc, brain = await working(store, *says("Read it."))
    chat, mine = await store.create_conversation(), uuid.uuid4()
    reading = await in_step(svc, chat)
    await svc.send(chat, "no, page 2", turn=mine)
    assert await svc.take_back(chat, mine) is not None
    assert "Joined" not in names(await reading)
    assert brain.asked[HI] == 2
    assert await chat_of(store, chat) == [("user", HI), ("assistant", "Read it.")]
