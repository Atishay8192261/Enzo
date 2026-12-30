"""Delete forever takes the work only that chat started (Atishay, 2026-12-23: "wipe that too"):
its helpers, with their own chats, and its workflow runs. A helper or run still at work stops
first, each after any step it already began, so an allowed action is never cut off. A workflow
run that a scheduled task started stays, and so does every Library file."""

import asyncio
import uuid
from collections import deque
from datetime import UTC, datetime

import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, insert, select, text

from enzo.brain import Message
from enzo.gateway import conversations
from enzo.store.repository import Store
from enzo.store.schema import LibraryItemRow, WorkflowRunRow, WorkflowStepRow
from enzo.store.turns import Next
from enzo.tools.registry import tool
from tests.subagents.fakes import Rig, call, calls, delegate, drain, rig
from tests.subagents.test_routes import client

WORK = "Read the pages"
BRIEF = "one by one, zircon-42"


class SlowArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SlowOut(BaseModel):
    done: bool


#: This test's events (made in its own loop) and the steps that ran to their end.
events: dict[str, asyncio.Event] = {}
finished: list[str] = []


def _fresh() -> tuple[asyncio.Event, asyncio.Event]:
    events["gate"], events["began"] = asyncio.Event(), asyncio.Event()
    finished.clear()
    return events["gate"], events["began"]


@tool(name="slow_step", description="A step that takes a while.")
async def slow_step(_args: SlowArgs) -> SlowOut:
    events["began"].set()
    await events["gate"].wait()
    finished.append("slow_step")
    return SlowOut(done=True)


async def _count(store: Store, sql: str) -> int:
    async with store.engine.connect() as conn:
        return int((await conn.execute(text(sql))).scalar() or 0)


TABLES = ("messages", "helpers", "helper_notices", "workflow_runs", "workflow_steps")


async def _says(store: Store, words: str) -> list[str]:
    found = []
    async with store.engine.connect() as conn:
        for table in (
            "messages",
            "helpers",
            "helper_notices",
            "workflow_runs",
            "workflow_steps",
            "turns",
        ):
            rows = await conn.execute(text(f"SELECT row_to_json(t)::text FROM {table} t"))  # noqa: S608
            found += [table for (r,) in rows if words in r]
    return found


async def test_a_finished_helper_goes_with_its_chat_and_its_own_chat(store: Store) -> None:
    r = rig(
        store,
        {
            WORK: [Message.assistant("Report: three pages read.")],
            "compare": [
                delegate("d1", "Read pages", f"{WORK} {BRIEF}"),
                Message.assistant("On it."),
                Message.assistant("All read."),
            ],
        },
    )
    chat = await store.create_conversation()
    await drain(await r.service.send(chat, "Read and compare"))
    await r.idle()
    (helper,) = await r.helpers.store.recent()
    assert helper.status == "done"
    assert helper.chat_id is not None
    assert await _says(store, "zircon-42")
    await store.move_to_trash(chat)
    async with client(r) as c:
        gone = await c.delete(f"/conversations/trash/{chat}")
    assert gone.json() == {"chats": 1}  # the user's chat; the helper's own goes with it
    assert await store.conversation(helper.chat_id) is None
    assert await _count(store, "SELECT count(*) FROM helpers") == 0
    assert await _says(store, "zircon-42") == []


async def test_a_helper_in_the_middle_of_a_step_finishes_it_first(store: Store) -> None:
    gate, began = _fresh()
    r = rig(
        store,
        {
            WORK: [calls(call("slow_step", "s1")), Message.assistant("Report.")],
            "compare": [
                delegate("d1", "Read pages", f"{WORK} {BRIEF}"),
                Message.assistant("On it."),
            ],
        },
    )
    r.service.registry.register(slow_step)
    chat = await store.create_conversation()
    await drain(await r.service.send(chat, "Read and compare"))
    await asyncio.wait_for(began.wait(), 5)
    (helper,) = await r.helpers.store.recent()
    await store.move_to_trash(chat)
    async with client(r) as c:
        deleting = asyncio.create_task(c.delete(f"/conversations/trash/{chat}"))
        await asyncio.sleep(0.3)
        assert not deleting.done()  # it waits for the step, it does not cut it off
        assert finished == []
        assert (await r.helpers.store.get(helper.id)).status == "stopped"  # type: ignore[union-attr]
        gate.set()
        done = await asyncio.wait_for(deleting, 10)
    assert done.status_code == 200
    assert finished == ["slow_step"]  # the step ran to its end
    assert r.brain.asked[WORK] == 1  # and nothing started after it
    assert await store.conversation(helper.chat_id) is None  # type: ignore[arg-type]
    assert await _count(store, "SELECT count(*) FROM helpers") == 0


async def test_a_library_file_and_a_scheduled_run_stay_and_the_helper_goes(store: Store) -> None:
    """A helper that made a Library file goes like the chat that asked for it: the file stays,
    with no chat. A workflow run a scheduled task started stays; a run the chat started goes,
    with its steps."""
    r = rig(
        store,
        {
            WORK: [Message.assistant("Report: three pages read.")],
            "compare": [
                delegate("d1", "Read pages", f"{WORK} {BRIEF}"),
                Message.assistant("On it."),
                Message.assistant("All read."),
            ],
        },
    )
    chat = await store.create_conversation()
    await drain(await r.service.send(chat, "Read and compare"))
    await r.idle()
    (helper,) = await r.helpers.store.recent()
    now = datetime.now(UTC)
    async with store.engine.begin() as conn:
        await conn.execute(
            insert(LibraryItemRow).values(
                path="Library/pages.md",
                title="Pages",
                kind="document",
                origin="marked",
                conversation_id=helper.chat_id,
            )
        )
        runs = []
        for by in ("user", "schedule"):
            run = await conn.execute(
                insert(WorkflowRunRow)
                .values(
                    workflow="compare-products",
                    title=f"Compare ({by})",
                    version=1,
                    fingerprint="f",
                    definition={},
                    inputs={"note": "basalt-17"},
                    conversation_id=chat,
                    started_by=by,
                    status="done",
                    created_at=now,
                )
                .returning(WorkflowRunRow.id)
            )
            run_id = run.scalar_one()
            runs.append(run_id)
            await conn.execute(
                insert(WorkflowStepRow).values(
                    run_id=run_id,
                    step_index=0,
                    item_index=0,
                    step="read",
                    title="Read",
                    status="done",
                    output="basalt-17",
                    tools=[],
                    ask=[],
                )
            )
    await store.move_to_trash(chat)
    async with client(r) as c:
        assert (await c.delete(f"/conversations/trash/{chat}")).status_code == 200
    assert await store.conversation(chat) is None
    assert await r.helpers.store.get(helper.id) is None
    assert await store.conversation(helper.chat_id) is None  # type: ignore[arg-type]
    assert await _says(store, "zircon-42") == []
    async with store.engine.connect() as conn:
        files = (
            await conn.execute(select(LibraryItemRow.path, LibraryItemRow.conversation_id))
        ).all()
        left = (await conn.execute(select(WorkflowRunRow.started_by))).scalars().all()
        steps = (await conn.execute(select(func.count()).select_from(WorkflowStepRow))).scalar()
    assert files == [("Library/pages.md", None)]
    assert left == ["schedule"]
    assert steps == 1  # the scheduled run's step; the chat's run took its own


async def test_a_helper_another_chat_asked_for_stays(store: Store) -> None:
    """Only what the deleted chat started goes: another chat's helper is never touched."""
    r = rig(
        store,
        {
            WORK: [Message.assistant("Report: done.")],
            "compare": [
                delegate("d1", "Read pages", f"{WORK} {BRIEF}"),
                Message.assistant("On it."),
                Message.assistant("All read."),
            ],
        },
    )
    other = await store.create_conversation()
    await drain(await r.service.send(other, "Read and compare"))
    await r.idle()
    deleted = await store.create_conversation()
    await store.save_turn(deleted, messages=[Message.user("hi"), Message.assistant("hello")])
    await store.move_to_trash(deleted)
    async with client(r) as c:
        assert (await c.delete(f"/conversations/trash/{deleted}")).status_code == 200
    (helper,) = await r.helpers.store.recent()
    assert helper.root_id == other
    assert await store.conversation(helper.chat_id) is not None  # type: ignore[arg-type]
    assert await _count(store, "SELECT count(*) FROM helpers") == 1


async def test_a_step_that_keeps_going_leaves_the_chat_in_the_trash_until_it_ends(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step longer than the delete waits: the delete answers 409 and deletes nothing; the
    helper has stopped all the same, and a later delete finishes the job."""
    gate, began = _fresh()
    monkeypatch.setattr(conversations, "FINISHING_S", 0.2)
    r = rig(
        store,
        {
            WORK: [calls(call("slow_step", "s1")), Message.assistant("Report.")],
            "compare": [
                delegate("d1", "Read pages", f"{WORK} {BRIEF}"),
                Message.assistant("On it."),
            ],
        },
    )
    r.service.registry.register(slow_step)
    chat = await store.create_conversation()
    await drain(await r.service.send(chat, "Read and compare"))
    await asyncio.wait_for(began.wait(), 5)
    (helper,) = await r.helpers.store.recent()
    await store.move_to_trash(chat)
    async with client(r) as c:
        first = await c.delete(f"/conversations/trash/{chat}")
        assert first.status_code == 409
        assert "still finishing a step" in first.json()["detail"]
        assert await store.conversation(chat) is not None  # nothing deleted
        assert (await r.helpers.store.get(helper.id)).status == "stopped"  # type: ignore[union-attr]
        again = await c.delete(f"/conversations/trash/{chat}")
        assert again.status_code == 409  # pressed again at once: the step still runs
        assert await store.conversation(helper.chat_id) is not None  # type: ignore[arg-type]
        gate.set()
        assert await r.service.finished(helper.chat_id, 5)  # type: ignore[arg-type]
        assert (await c.delete(f"/conversations/trash/{chat}")).status_code == 200
    assert finished == ["slow_step"]
    assert await _says(store, "zircon-42") == []


async def test_only_the_chats_in_the_trash_at_the_press_go_and_only_if_still_there(
    store: Store,
) -> None:
    """While Empty trash waits for a helper's step, one chat is moved to the trash and one is
    taken back out: nobody said yes to deleting either."""
    gate, began = _fresh()
    r = rig(
        store,
        {
            WORK: [calls(call("slow_step", "s1")), Message.assistant("Report.")],
            "compare": [
                delegate("d1", "Read pages", f"{WORK} {BRIEF}"),
                Message.assistant("On it."),
            ],
        },
    )
    r.service.registry.register(slow_step)
    chat, late, back = [await store.create_conversation() for _ in range(3)]
    await drain(await r.service.send(chat, "Read and compare"))
    await asyncio.wait_for(began.wait(), 5)
    await store.move_to_trash(chat)
    await store.move_to_trash(back)
    async with client(r) as c:
        emptying = asyncio.create_task(c.delete("/conversations/trash"))
        await asyncio.sleep(0.3)
        assert not emptying.done()
        await store.move_to_trash(late)
        await store.restore(back)
        gate.set()
        done = await asyncio.wait_for(emptying, 10)
    assert done.json() == {"chats": 1}
    assert await store.conversation(chat) is None
    assert await store.trashed_ids() == [late]
    assert await store.conversation(back) is not None


async def test_a_delete_waits_until_how_the_turn_ended_is_written_down(store: Store) -> None:
    """The chat is free a moment before its end is saved: a delete in between would find the
    helper's report still on its way (ADR 0116)."""
    service = rig(store, {}).helpers.service
    chat, saved = await store.create_conversation(), asyncio.Event()
    ending = asyncio.create_task(saved.wait())
    service._tasks[ending] = chat  # type: ignore[index]
    free, over = not service.running(chat), await service.finished(chat, 0.05)
    saved.set()
    assert (free, over) == (True, False)
    assert await service.finished(chat, 1)


async def _asleep(store: Store) -> int:
    return await _count(store, "SELECT count(*) FROM turns WHERE state = 'waiting'")


async def _helper_with_a_message_waiting(store: Store) -> tuple[Rig, uuid.UUID, uuid.UUID]:
    """A chat in the trash whose helper is in the middle of a step, and what the user sent into
    the helper's own chat waits for the end of that work (ADR 0117)."""
    _, began = _fresh()
    r = rig(
        store,
        {
            WORK: [
                calls(call("slow_step", "s1")),
                Message.assistant("Report."),
                calls(call("slow_step", "s2")),
                Message.assistant("Again."),
            ],
            "compare": [
                delegate("d1", "Read pages", f"{WORK} {BRIEF}"),
                Message.assistant("On it."),
            ],
        },
    )
    r.service.registry.register(slow_step)
    chat = await store.create_conversation()
    await drain(await r.service.send(chat, "Read and compare"))
    await asyncio.wait_for(began.wait(), 5)
    (helper,) = await r.helpers.store.recent()
    assert helper.chat_id is not None
    await r.service.send(helper.chat_id, "and read zircon-42 again", later=True)
    assert await _asleep(store) == 1
    await store.move_to_trash(chat)
    return r, chat, helper.chat_id


async def test_what_waits_in_a_helpers_chat_never_starts_after_the_delete(store: Store) -> None:
    r, chat, theirs = await _helper_with_a_message_waiting(store)
    async with client(r) as c:
        deleting = asyncio.create_task(c.delete(f"/conversations/trash/{chat}"))
        await asyncio.sleep(0.3)
        assert not deleting.done()
        events["gate"].set()
        assert (await asyncio.wait_for(deleting, 10)).status_code == 200
    await asyncio.sleep(0.2)
    assert (finished, r.brain.asked[WORK]) == (["slow_step"], 1)
    assert await _count(store, "SELECT count(*) FROM turns") == 0
    assert await _says(store, "zircon-42") == []
    assert not r.service.busy(theirs)
    assert await r.service.finished(theirs, 1)


async def test_it_does_not_start_either_when_the_delete_has_to_be_tried_again(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first try gives up while the step still runs, and says that nothing new starts."""
    monkeypatch.setattr(conversations, "FINISHING_S", 0.1)
    r, chat, theirs = await _helper_with_a_message_waiting(store)
    async with client(r) as c:
        assert (await c.delete(f"/conversations/trash/{chat}")).status_code == 409
        assert await _asleep(store) == 0  # so a restart does not start it either
        events["gate"].set()
        assert await r.service.finished(theirs, 5)
        await asyncio.sleep(0.2)
        assert (finished, r.brain.asked[WORK]) == (["slow_step"], 1)
        assert (await c.delete(f"/conversations/trash/{chat}")).status_code == 200
    assert await _says(store, "zircon-42") == []


async def test_what_waits_in_the_deleted_chat_itself_never_starts(store: Store) -> None:
    _, began = _fresh()
    script = [calls(call("slow_step", "s1")), calls(call("slow_step", "s2"))]
    r = rig(store, {"compare": [*script, Message.assistant("Done.")]})
    r.service.registry.register(slow_step)
    chat = await store.create_conversation()
    reading = asyncio.create_task(drain(await r.service.send(chat, "Read and compare")))
    await asyncio.wait_for(began.wait(), 5)
    waiting = await r.service.send(chat, "and zircon-42", later=True)
    await store.move_to_trash(chat)
    async with client(r) as c:
        assert (await c.delete(f"/conversations/trash/{chat}")).status_code == 200
    events["gate"].set()
    heard = [type(e).__name__ for e in [e async for e in waiting]]
    await asyncio.wait_for(reading, 5)
    await asyncio.sleep(0.2)
    assert heard == ["TurnFailed"]  # "This chat was deleted."
    assert r.brain.asked["compare"] == 1
    assert await _count(store, "SELECT count(*) FROM turns") == 0
    assert not r.service.busy(chat)


@tool(name="act", description="Does something.")
async def act(_args: SlowArgs) -> SlowOut:
    finished.append("act")
    return SlowOut(done=True)


@tool(name="hold", description="Another step that takes a while.")
async def hold(_args: SlowArgs) -> SlowOut:
    events["held"].set()
    await events["let_go"].wait()
    finished.append("hold")
    return SlowOut(done=True)


ACTS = [calls(call("act", "a1")), Message.assistant("Acted.")]


async def _both_at_work(store: Store) -> tuple[Rig, uuid.UUID]:
    """A chat in the trash and its helper, each in the middle of a step, and a message that waits
    in the chat's own line."""
    _, began = _fresh()
    events["held"], events["let_go"] = asyncio.Event(), asyncio.Event()
    own = [delegate("d1", "Read pages", f"{WORK} {BRIEF}"), calls(call("hold", "h1"))]
    r = rig(
        store,
        {
            WORK: [calls(call("slow_step", "s1")), Message.assistant("Report.")],
            "compare": [*own, *ACTS],
        },
    )
    r.service.registry.register(slow_step)
    r.service.registry.register(act)
    r.service.registry.register(hold)
    chat = await store.create_conversation()
    await r.service.send(chat, "Read and compare")
    await asyncio.wait_for(began.wait(), 5)
    await asyncio.wait_for(events["held"].wait(), 5)
    await r.service.send(chat, "and act on zircon-42", later=True)
    await store.move_to_trash(chat)
    return r, chat


async def test_the_chats_own_line_does_not_go_on_while_a_helper_finishes(store: Store) -> None:
    r, chat = await _both_at_work(store)
    async with client(r) as c:
        deleting = asyncio.create_task(c.delete(f"/conversations/trash/{chat}"))
        await asyncio.sleep(0.3)
        events["let_go"].set()
        await asyncio.sleep(0.5)
        assert not deleting.done()  # the helper's step still runs
        assert finished == ["hold"]  # the chat's own step ended, and nothing came after it
        events["gate"].set()
        assert (await asyncio.wait_for(deleting, 10)).status_code == 200
    assert finished == ["hold", "slow_step"]
    assert await _says(store, "zircon-42") == []


async def test_after_a_refused_delete_a_restart_does_not_start_it(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(conversations, "FINISHING_S", 0.1)
    r, chat = await _both_at_work(store)
    async with client(r) as c:
        assert (await c.delete(f"/conversations/trash/{chat}")).status_code == 409
    assert await _asleep(store) == 0
    r.service.closing()
    for busy in list(r.service._running):
        await r.service.cancel(busy)
    again = rig(store, {"compare": ACTS, WORK: ACTS})
    again.service.registry.register(act)
    unsure = await again.service.recover(await again.helpers.chats())
    await again.helpers.recover(unsure)
    again.service.go_on()
    await asyncio.sleep(0.5)
    assert "act" not in finished


@pytest.mark.parametrize("whose", ["helper", "chat"])
async def test_a_message_just_taken_from_the_line_does_nothing_once_deleted(
    store: Store, whose: str
) -> None:
    """The delete comes after the line gave the message out, and before its turn began."""
    _fresh()
    r = rig(
        store,
        {
            WORK: [Message.assistant("Report."), *ACTS],
            "compare": [
                delegate("d1", "Read pages", f"{WORK} {BRIEF}"),
                Message.assistant("On it."),
                Message.assistant("All read."),
                *ACTS,
            ],
        },
    )
    r.service.registry.register(act)
    chat = await store.create_conversation()
    await drain(await r.service.send(chat, "Read and compare"))
    await r.idle()
    (helper,) = await r.helpers.store.recent()
    assert helper.chat_id is not None
    to = helper.chat_id if whose == "helper" else chat
    taken, go, take = asyncio.Event(), asyncio.Event(), r.service.line.start_next

    async def slowly(where: uuid.UUID, card: datetime | None = None) -> Next:
        found = await take(where, card)
        if where == to and found.job is not None:
            taken.set()
            await go.wait()
        return found

    r.service.line.start_next = slowly  # type: ignore[method-assign, assignment]
    await r.service.send(to, "and act")
    await asyncio.wait_for(taken.wait(), 5)
    await store.move_to_trash(chat)
    async with client(r) as c:
        deleting = asyncio.create_task(c.delete(f"/conversations/trash/{chat}"))
        await asyncio.sleep(0.3)
        go.set()
        assert (await asyncio.wait_for(deleting, 10)).status_code == 200
    await asyncio.sleep(0.2)
    assert finished == []
    assert await _count(store, "SELECT count(*) FROM turns WHERE state <> 'done'") == 0


async def test_another_chat_keeps_what_waits_in_it(store: Store) -> None:
    """Also one in the trash: only the chat that is deleted loses its line."""
    r, chat = await _both_at_work(store)
    r.brain.routes["other"] = deque([calls(call("hold", "h2")), *ACTS, *ACTS])
    r.brain.asked["other"] = 0
    others = [await store.create_conversation() for _ in range(2)]
    for other in others:
        events["held"].clear()
        await r.service.send(other, "other work")
        await asyncio.wait_for(events["held"].wait(), 5)
        r.brain.routes["other"].appendleft(calls(call("hold", "h2")))
        await r.service.send(other, "and act on it", later=True)
    await store.move_to_trash(others[1])
    assert await _asleep(store) == 3
    events["gate"].set()
    async with client(r) as c:
        done = await asyncio.wait_for(c.delete(f"/conversations/trash/{chat}"), 10)
    assert done.status_code == 200
    assert await _asleep(store) == 2
    assert all([await store.conversation(other) for other in others])
    assert all(r.service.running(other) for other in others)  # their own work was not stopped
