"""Workflow runs (spec §9.6): the plan in code, each step a helper, logged step by step, stoppable,
resumed after a restart, safe; with the real service, store and tools, and a brain that answers
each chat from its own script."""

import asyncio
import json
import logging
from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from enzo.agent.loop import TurnDone
from enzo.brain import Message
from enzo.context import conversation_var, outside_var
from enzo.schedule import FinishedTasks, Schedule
from enzo.schedule.notify import WAITING_TITLE
from enzo.schedule.tasks import TaskRunner
from enzo.store.repository import Store
from enzo.subagents import HelperRefusedError
from enzo.tools.fence import holds_fenced
from enzo.workflows import Run, WorkflowRefusedError
from tests.agent import tools as t
from tests.subagents.fakes import call, calls, drain, first_user_text, last_user_text, posted
from tests.workflows.fakes import SWEEP, Flows, flows, same, until

A, B = "https://a.example/kettle", "https://b.example/kettle"
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def sweep_routes() -> dict[str, list[Message]]:
    return {
        f"SWEEP-READ {A}": [
            calls(call("step", "a1", value="read a")),
            Message.assistant("A: steel kettle, $40, in stock."),
        ],
        f"SWEEP-READ {B}": [
            calls(call("step", "b1", value="read b")),
            Message.assistant("B: glass kettle, $35, sold out."),
        ],
        "SWEEP-SUM": [Message.assistant("A is the one to buy: $40 and in stock.")],
    }


async def start_sweep(f: Flows, chat: Any, focus: str = "price") -> Run:
    return await f.flows.start(
        "page-sweep", {"pages": [A, B], "focus": focus}, chat=chat, started_by="user"
    )


async def test_a_run_goes_step_by_step_and_records_each_steps_input_output_and_agent(
    store: Store,
) -> None:
    f = flows(store, sweep_routes())
    chat = await store.create_conversation()
    run = await start_sweep(f, chat)
    assert (run.workflow, run.version, run.fingerprint) == ("page-sweep", 1, SWEEP.fingerprint)
    assert run.definition == SWEEP.spec()  # the plan as it ran is kept with the run
    assert run.inputs == {"pages": [A, B], "focus": "price"}
    ended = await f.ended(run.id)
    assert ended.status == "done"
    assert ended.result == "A is the one to buy: $40 and in stock."
    rows = await f.flows.store.steps(run.id)
    assert [(r.step, r.item_index, r.title, r.status) for r in rows] == [
        ("read", 0, "Read a.example/kettle", "done"),
        ("read", 1, "Read b.example/kettle", "done"),
        ("sum", 0, "Sum up", "done"),
    ]
    # Each step's input is its brief as sent, its output the helper's report.
    assert rows[0].input == f"SWEEP-READ {A}: note price."
    assert rows[0].output == "A: steel kettle, $40, in stock."
    # The later step got the earlier outputs, fenced as another agent's data (§12.2).
    summing = rows[2].input or ""
    assert summing.startswith("SWEEP-SUM of these notes:\n1. https://a.example/kettle\n")
    assert '<untrusted-data source="step read #1"' in summing
    assert "A: steel kettle, $40, in stock." in summing
    assert '<untrusted-data source="step read #2"' in summing
    # The agent that did each step, and what it used.
    for r in rows:
        assert (r.used.brains, r.used.models) == (("main",), ("scripted-1",))  # who answered
        assert r.used.input_tokens > 0
        assert r.ms is not None
    assert [r.used.calls for r in rows] == [2, 2, 1]
    assert [r.used.tool_calls for r in rows] == [1, 1, 0]
    assert sorted(t.ran) == [("step", "read a"), ("step", "read b")]
    # Each step is a helper with its own chat, its brief first; it knows what it is.
    brief = first_user_text(f.rig.brain.answered(f"SWEEP-READ {A}")[0])
    assert "This chat is one step of a workflow Enzo runs" in brief
    helper = await f.rig.helpers.store.by_step(rows[0].id)
    assert helper is not None
    assert (helper.parent_id, helper.root_id, helper.tools) == (None, chat, ("step",))
    # The run's chat hears it start and end, with the result; nothing about each helper.
    shown = [(n.kind, n.text, n.result) for n in await f.flows.store.notices(chat)]
    assert shown == [
        ("started", f"Started workflow “Page sweep” (run #{run.id}): 3 steps.", None),
        (
            "done",
            f"Workflow “Page sweep” (run #{run.id}) finished after 3 steps.",
            "A is the one to buy: $40 and in stock.",
        ),
    ]
    assert await f.rig.helpers.store.notices(chat) == []
    assert f.rig.notified == []  # no desktop notice per step
    assert f.notified == ["Page sweep: A is the one to buy: $40 and in stock."]
    assert f.titles == ["Enzo: workflow"]
    events = [e.data for e in f.rig.bus.published if e.kind == "workflow"]
    assert [e["status"] for e in events] == ["started", "done"]
    assert events[-1]["conversation_id"] == str(chat)


def run_log(rows: list[Any]) -> list[tuple[object, ...]]:
    """A run's steps without timestamps or ids (and without its fences' random ids)."""
    return [
        (
            r.step_index,
            r.item_index,
            r.step,
            r.title,
            r.item,
            r.status,
            same(r.input),
            r.output,
            r.tools,
            r.ask,
            r.used,
        )
        for r in rows
    ]


IDS = {"run", "helper", "ms", "chat", "turn", "conversation"}


def log_lines(records: list[logging.LogRecord]) -> list[str]:
    """The workflow's log lines, without ids or times, in a stable order (steps of a fan-out
    run at the same time, so their lines may interleave)."""
    lines = []
    for rec in records:
        if not rec.name.startswith("enzo.workflows"):
            continue
        extra = {
            k: v
            for k, v in rec.__dict__.items()
            if k
            in {"workflow", "version", "fingerprint", "steps", "by", "step", "item", "outcome"}
            | {"calls", "tools", "input_tokens", "output_tokens", "cost_usd", "done"}
        }
        lines.append(f"{rec.getMessage()} {json.dumps(extra, sort_keys=True)}")
    return sorted(lines)


async def test_the_same_workflow_on_the_same_input_gives_the_same_steps_and_logs(
    store: Store, caplog: pytest.LogCaptureFixture
) -> None:
    """Spec §9.6 Verify: run the same workflow twice on the same input and confirm the steps
    and logs match (timestamps and ids aside)."""
    caplog.set_level(logging.INFO, logger="enzo.workflows")
    logs: list[list[str]] = []
    steps: list[list[tuple[object, ...]]] = []
    for _ in range(2):
        caplog.clear()
        f = flows(store, sweep_routes())
        run = await start_sweep(f, await store.create_conversation())
        assert (await f.ended(run.id)).status == "done"
        steps.append(run_log(await f.flows.store.steps(run.id)))
        logs.append(log_lines(caplog.records))
        await f.rig.helpers.close()
    assert steps[0] == steps[1]
    assert logs[0] == logs[1]
    assert len(logs[0]) == 8  # the start, 3 steps started and 3 ended, the end: nothing else
    assert sum("workflow.done" in line for line in logs[0]) == 1
    # A different input is a different run: its steps differ.
    f = flows(store, {**sweep_routes(), "SWEEP-SUM": [Message.assistant("Other.")]})
    other = await start_sweep(f, await store.create_conversation(), focus="looks")
    await f.ended(other.id)
    assert run_log(await f.flows.store.steps(other.id)) != steps[0]


async def test_stopping_a_run_stops_its_running_step_at_once_and_nothing_after_starts(
    store: Store,
) -> None:
    f = flows(store, sweep_routes())
    held = f.rig.brain.hold(f"SWEEP-READ {B}", 2)  # b's second model call waits
    chat = await store.create_conversation()
    run = await start_sweep(f, chat)
    await f.step_is(run.id, 0, 0, "done")
    await until(lambda: _asked(f, f"SWEEP-READ {B}", 2))
    (b,) = await f.rig.helpers.store.open()
    assert b.chat_id is not None
    stopped = await f.flows.stop(run.id, by="user")
    assert (stopped.status, stopped.stopped_by) == ("stopped", "user")
    await f.rig.service.wait_idle(b.chat_id)
    held.set()
    await asyncio.sleep(0.3)
    assert len(f.rig.brain.answered(f"SWEEP-READ {B}")) == 1  # cut off; no call followed
    assert f.rig.brain.answered("SWEEP-SUM") == []  # the next step never started
    statuses = [r.status for r in await f.flows.store.steps(run.id)]
    assert statuses == ["done", "stopped", "skipped"]
    assert (await f.rig.helpers.store.get(b.id)).status == "stopped"  # type: ignore[union-attr]
    texts = [n.text for n in await f.flows.store.notices(chat)]
    assert texts[-1] == f"Stopped workflow “Page sweep” (run #{run.id})."
    with pytest.raises(WorkflowRefusedError, match="not working any more"):
        await f.flows.stop(run.id, by="user")


async def _asked(f: Flows, route: str, n: int) -> bool:
    return f.rig.brain.asked[route] >= n


async def test_esc_in_a_steps_chat_stops_the_whole_run(store: Store) -> None:
    f = flows(store, sweep_routes())
    f.rig.brain.hold(f"SWEEP-READ {A}", 1)
    f.rig.brain.hold(f"SWEEP-READ {B}", 1)
    chat = await store.create_conversation()
    run = await start_sweep(f, chat)
    await until(lambda: _asked(f, f"SWEEP-READ {B}", 1))
    a, b = await f.rig.helpers.store.open()
    assert a.chat_id is not None
    assert await f.rig.service.stop(a.chat_id)  # Esc in the first step's chat
    ended = await f.ended(run.id)
    assert (ended.status, ended.stopped_by) == ("stopped", "user")
    assert ended.error == "its step “Read a.example/kettle” was stopped"
    assert (await f.rig.helpers.store.get(b.id)).status == "stopped"  # type: ignore[union-attr]
    assert [r.status for r in await f.flows.store.steps(run.id)] == [
        "stopped",
        "stopped",
        "skipped",
    ]


async def test_a_restart_goes_on_from_the_last_finished_step(store: Store) -> None:
    """Spec §9.2/§9.6: a run picks up after a restart; finished steps are not done again, and
    the step that was working goes on from its own last finished step."""
    f = flows(store, sweep_routes())
    f.rig.brain.hold(f"SWEEP-READ {B}", 2)
    chat = await store.create_conversation()
    run = await start_sweep(f, chat)
    await f.step_is(run.id, 0, 0, "done")
    await until(lambda: _asked(f, f"SWEEP-READ {B}", 2))
    await f.flows.close()  # the gateway stops while step b works
    await f.rig.helpers.close()
    assert (await f.flows.store.get(run.id)).status == "running"  # type: ignore[union-attr]
    t.ran.clear()

    again = flows(
        store,
        {
            f"SWEEP-READ {B}": [Message.assistant("B: glass kettle, $35, sold out.")],
            "SWEEP-SUM": [Message.assistant("A is the one to buy.")],
        },
    )
    await again.rig.helpers.recover()
    await again.flows.recover()
    ended = await again.ended(run.id)
    assert (ended.status, ended.result, ended.restarts) == ("done", "A is the one to buy.", 1)
    assert t.ran == []  # neither a's step nor b's finished first step ran again
    resumed = again.rig.brain.answered(f"SWEEP-READ {B}")[0]
    assert [m.role for m in resumed if m.role != "system"] == ["user", "assistant", "tool"]
    rows = await again.flows.store.steps(run.id)
    assert [r.output for r in rows] == [
        "A: steel kettle, $40, in stock.",
        "B: glass kettle, $35, sold out.",
        "A is the one to buy.",
    ]
    kinds = [n.kind for n in await again.flows.store.notices(chat)]
    assert kinds == ["started", "resumed", "done"]
    resumed_words = (await again.flows.store.notices(chat))[1].text
    assert "picked up again from its last finished step (1 of 3 steps done)" in resumed_words


async def test_a_gated_action_in_a_step_waits_for_the_user_in_that_steps_chat(
    store: Store,
) -> None:
    """Every step inherits the approvals: a post waits for the user, named in the run's chat."""
    f = flows(
        store,
        {"POST-IT": [calls(call("post_note", "n1", text="Hello")), Message.assistant("Posted.")]},
    )
    chat = await store.create_conversation()
    run = await f.flows.start("post-notes", {"text": "Hello"}, chat=chat, started_by="user")
    await f.ended(run.id, "waiting")
    assert posted == []
    (row,) = await f.flows.store.steps(run.id)
    assert row.status == "waiting"
    helper = await f.rig.helpers.store.by_step(row.id)
    assert helper is not None
    assert helper.chat_id is not None
    own = await store.conversation(helper.chat_id)
    assert own is not None
    assert own.affinity == str(chat)  # it goes where that chat may (ADR 0137)
    words = (
        f"Workflow “Post notes” (run #{run.id}) waits for your approval in its step “Post it”: "
        "Post a note: Hello. /runs opens its steps."
    )
    waiting = (await f.flows.store.notices(chat))[-1]
    assert waiting.text == words
    assert waiting.step_id == row.id  # the line names the step whose card it is about
    assert f.notified == [words]
    assert f.titles == [WAITING_TITLE]  # a phone ping says only "An approval is waiting"
    (card,) = await f.rig.service.pending_approvals(helper.chat_id)
    await store.decide(helper.chat_id, card.id, approved=True)
    held = f.rig.brain.hold("POST-IT", 2)
    resumed = await f.rig.service.resume(helper.chat_id)  # the user answers in its chat
    await until(lambda: _asked(f, "POST-IT", 2))
    assert (await f.flows.store.get(run.id)).status == "running"  # type: ignore[union-attr]
    assert await f.step_status(run.id, 0) == "working"
    held.set()
    await drain(resumed)
    ended = await f.ended(run.id)
    assert (ended.status, ended.result) == ("done", "Posted.")
    assert posted == ["Hello"]


async def test_a_steps_own_rule_makes_a_tool_ask_first(store: Store) -> None:
    f = flows(
        store,
        {
            "CAREFUL: record": [
                calls(call("step", "s1", value="x")),
                Message.assistant("Saved x."),
            ],
            "CAREFUL-TELL": [Message.assistant("x is recorded.")],
        },
    )
    chat = await store.create_conversation()
    run = await f.flows.start("careful", {"value": "x"}, chat=chat, started_by="user")
    await f.ended(run.id, "waiting")
    assert t.ran == []  # it did not run without a yes
    helper = await f.rig.helpers.store.by_step((await f.flows.store.steps(run.id))[0].id)
    assert helper is not None
    assert helper.chat_id is not None
    (card,) = await f.rig.service.pending_approvals(helper.chat_id)
    assert card.summary == "Doing x"  # the step in plain words: the tool names none
    await store.decide(helper.chat_id, card.id, approved=True)
    await drain(await f.rig.service.resume(helper.chat_id))
    assert (await f.ended(run.id)).result == "x is recorded."
    assert t.ran == [("step", "x")]
    told = (await f.flows.store.steps(run.id))[1].input or ""
    assert told.startswith('CAREFUL-TELL: <untrusted-data source="workflow step record"')
    assert "Saved x.\n</untrusted-data" in told
    # Outside the step, the same tool needs no yes.
    other = await store.create_conversation()
    f.rig.brain.routes["outside"] = deque(
        [calls(call("step", "s2", value="y")), Message.assistant("ok")]
    )
    f.rig.brain.asked["outside"] = 0
    await drain(await f.rig.service.send(other, "outside the workflow"))
    assert t.ran[-1] == ("step", "y")


async def test_a_step_may_use_only_its_own_tools(store: Store) -> None:
    f = flows(
        store,
        {
            f"SWEEP-READ {A}": [
                calls(call("boom", "x1", value="no"), call("step", "a1", value="read a")),
                Message.assistant("A read."),
            ],
            f"SWEEP-READ {B}": [Message.assistant("B read.")],
            "SWEEP-SUM": [Message.assistant("Both read.")],
        },
    )
    run = await start_sweep(f, await store.create_conversation())
    assert (await f.ended(run.id)).status == "done"
    assert t.ran == [("step", "read a")]  # the tool outside its allowlist never ran
    asked = f.rig.brain.answered(f"SWEEP-READ {A}")
    results = [p for m in asked[1] if m.role == "tool" for p in m.parts]
    assert '"error":"unknown_tool"' in results[0].content  # type: ignore[union-attr]
    # It was offered only its own tool; the last step, none.
    offered = {
        key: {
            tuple(s.name for s in c.tools)
            for c in f.rig.brain.calls
            if key in first_user_text(c.messages)
        }
        for key in (f"SWEEP-READ {A}", "SWEEP-SUM")
    }
    assert offered == {f"SWEEP-READ {A}": {("step",)}, "SWEEP-SUM": {()}}


async def test_a_failed_item_is_named_and_the_run_goes_on_but_a_failed_step_ends_it(
    store: Store,
) -> None:
    f = flows(
        store,
        {
            f"SWEEP-READ {A}": [Message.assistant("A: $40.")],
            f"SWEEP-READ {B}": [calls(call("step", f"b{i}", value="again")) for i in range(12)],
            "SWEEP-SUM": [Message.assistant("Only A could be read: $40.")],
        },
    )
    run = await start_sweep(f, await store.create_conversation())
    ended = await f.ended(run.id)
    assert (ended.status, ended.result) == ("done", "Only A could be read: $40.")
    rows = await f.flows.store.steps(run.id)
    assert [r.status for r in rows] == ["done", "failed", "done"]
    assert f"2. {B}: this one could not be done (failed)." in (rows[2].input or "")

    g = flows(store, {"POST-IT": [calls(call("boom", f"x{i}", value="no")) for i in range(12)]})
    chat = await store.create_conversation()
    broken = await g.flows.start("post-notes", {"text": "Hi"}, chat=chat, started_by="user")
    ended = await g.ended(broken.id)
    assert ended.status == "failed"
    assert ended.error is not None
    assert ended.error.startswith("its step “Post it” could not finish: Stopped after 10 steps")
    words = (await g.flows.store.notices(chat))[-1].text
    assert words.startswith(f"Workflow “Post notes” (run #{broken.id}) could not finish: its step")


async def test_a_fan_out_step_runs_only_so_many_items_at_once(store: Store) -> None:
    c = "https://c.example/kettle"
    f = flows(store, {**sweep_routes(), f"SWEEP-READ {c}": [Message.assistant("C: $50.")]})
    held = [f.rig.brain.hold(f"SWEEP-READ {x}", 1) for x in (A, B)]
    run = await f.flows.start("page-sweep", {"pages": [A, B, c]}, chat=None, started_by="user")
    await until(lambda: _asked(f, f"SWEEP-READ {B}", 1))
    await asyncio.sleep(0.2)
    assert await f.step_status(run.id, 0, 2) == "pending"  # two at once, as its plan says
    assert f.rig.brain.asked[f"SWEEP-READ {c}"] == 0
    for h in held:
        h.set()
    assert (await f.ended(run.id)).status == "done"
    assert [r.status for r in await f.flows.store.steps(run.id)] == ["done"] * 4


async def test_a_step_that_ended_while_enzo_stopped_is_recorded_after_the_restart(
    store: Store,
) -> None:
    """Enzo stopped between a helper ending and the run hearing of it: nothing is lost."""
    f = flows(store, {"POST-IT": [Message.assistant("Nothing to post.")]})
    run = await f.flows.start("post-notes", {"text": "x"}, chat=None, started_by="user")
    await f.ended(run.id)
    async with store.engine.begin() as conn:  # as if the run never heard the step end
        await conn.exec_driver_sql(
            "UPDATE workflow_steps SET status = 'working', output = NULL WHERE run_id = $1",
            (run.id,),
        )
        await conn.exec_driver_sql(
            "UPDATE workflow_runs SET status = 'running', result = NULL WHERE id = $1",
            (run.id,),
        )
    again = flows(store, {})
    await again.flows.recover()
    ended = await again.ended(run.id)
    assert (ended.status, ended.result) == ("done", "Nothing to post.")


async def test_steps_wait_for_room_when_too_many_helpers_work(store: Store) -> None:
    f = flows(store, sweep_routes(), max_working=1)
    first = f.rig.brain.hold(f"SWEEP-READ {A}", 1)
    run = await start_sweep(f, await store.create_conversation())
    await until(lambda: _asked(f, f"SWEEP-READ {A}", 1))
    assert await f.step_status(run.id, 0, 1) == "pending"  # no room: b waits its turn
    first.set()
    assert (await f.ended(run.id)).status == "done"


async def test_the_chat_hears_of_runs_at_work_and_gets_a_result_once(store: Store) -> None:
    routes = sweep_routes()
    routes["question"] = [Message.assistant("4."), Message.assistant("A."), Message.assistant("ok")]
    f = flows(store, routes)
    held = f.rig.brain.hold("SWEEP-SUM", 1)
    chat = await store.create_conversation()
    run = await start_sweep(f, chat)
    await until(lambda: _asked(f, "SWEEP-SUM", 1))
    await drain(await f.rig.service.send(chat, "A question: 2+2?"))
    note = last_user_text(f.rig.brain.answered("question")[-1])
    assert (
        f"Workflow runs at work for this chat: #{run.id} “Page sweep” (working, 2 of 3 steps done)"
        in note
    )
    assert "never wait or check on them" in note
    held.set()
    await f.ended(run.id)
    await drain(await f.rig.service.send(chat, "A question: which one?"))
    note = last_user_text(f.rig.brain.answered("question")[-1])
    assert f'<untrusted-data source="workflow run #{run.id} result"' in note
    assert "A is the one to buy: $40 and in stock." in note
    await drain(await f.rig.service.send(chat, "A question: thanks"))
    assert "workflow run" not in last_user_text(f.rig.brain.answered("question")[-1])


async def test_the_brain_starts_and_stops_runs_and_is_told_why_one_cannot_start(
    store: Store,
) -> None:
    routes = sweep_routes()
    f = flows(store, routes)
    f.rig.brain.hold("SWEEP-SUM", 1)
    routes_main = [
        calls(
            call("run_workflow", "w1", workflow="page-sweep", inputs={"pages": [A, B]}),
            call("run_workflow", "w2", workflow="no-such", inputs={}),
            call("run_workflow", "w3", workflow="page-sweep", inputs={"colour": "red"}),
        ),
        Message.assistant("Started."),
    ]
    f.rig.brain.routes["compare the kettles"] = deque(routes_main)
    f.rig.brain.asked["compare the kettles"] = 0
    chat = await store.create_conversation()
    events = await drain(await f.rig.service.send(chat, "Please compare the kettles"))
    done = events[-1]
    assert isinstance(done, TurnDone)
    out = [p for m in done.outcome.messages if m.role == "tool" for p in m.parts]
    started = json.loads(out[0].content)  # type: ignore[union-attr]
    assert started["steps"] == 3
    assert "There is no workflow “no-such”" in out[1].content  # type: ignore[union-attr]
    assert "“colour” is not an input of “Page sweep”" in out[2].content  # type: ignore[union-attr]
    run = await f.flows.store.get(started["run"])
    assert run is not None
    assert (run.conversation_id, run.started_by) == (chat, "enzo")
    # Another chat's brain cannot stop it; this chat's can.
    other = await store.create_conversation()
    with pytest.raises(WorkflowRefusedError, match="not started from this chat"):
        await f.flows.stop(run.id, by="enzo", asking=other)
    stopped = await f.flows.stop(run.id, by="enzo", asking=chat)
    assert stopped.status == "stopped"


async def test_a_workflow_that_needs_an_account_says_how_to_connect_it(store: Store) -> None:
    from enzo.workflows import BUILT_IN  # noqa: PLC0415

    f = flows(store, {}, catalog=BUILT_IN)
    chat = await store.create_conversation()
    with pytest.raises(WorkflowRefusedError, match=r"reads your Gmail: connect it first \(/login"):
        await f.flows.start("inbox-digest", {}, chat=chat, started_by="user")
    assert await f.flows.store.recent() == []


async def test_a_scheduled_task_starts_a_workflow_that_reports_where_the_task_was_set(
    store: Store,
) -> None:
    """Workflows are scheduled with the scheduled tasks: a run of the task starts the workflow,
    whose lines and result go to the chat the task was set in."""
    schedule = Schedule(store.engine)
    routes = sweep_routes()
    routes["Compare the kettle pages"] = [
        calls(call("run_workflow", "w1", workflow="page-sweep", inputs={"pages": [A, B]})),
        Message.assistant("Started the page sweep."),
    ]
    f = flows(store, routes, schedule=schedule)
    home = await store.create_conversation()
    set_in = conversation_var.set(str(home))
    try:
        await schedule.schedule_task(
            "Compare the kettle pages", at=NOW, timezone="UTC", now=NOW - timedelta(hours=1)
        )
    finally:
        conversation_var.reset(set_in)
    (start,) = await schedule.claim_tasks(NOW)
    end = await TaskRunner(schedule, f.rig.service, f.rig.bus, FinishedTasks()).run(start)
    assert end.outcome == "reported"
    (run,) = await f.flows.store.recent()
    assert (run.conversation_id, run.started_by) == (home, "schedule")
    assert (await f.ended(run.id)).status == "done"
    assert [n.kind for n in await f.flows.store.notices(home)] == ["started", "done"]


async def test_a_step_waits_for_room_another_chats_helper_holds_and_a_step_cannot_delegate(
    store: Store,
) -> None:
    f = flows(
        store,
        {
            **sweep_routes(),
            "Tidy the notes": [Message.assistant("Tidied.")],
            "MAIN": [Message.assistant("Reviewed.")],
        },
        max_working=1,
    )
    tidy = f.rig.brain.hold("Tidy the notes", 1)
    chat = await store.create_conversation()
    await f.rig.helpers.start(chat, title="Tidy", task="Tidy the notes, MAIN", limits="none")
    await until(lambda: _asked(f, "Tidy the notes", 1))
    run = await start_sweep(f, chat)
    await asyncio.sleep(0.2)
    assert [r.status for r in await f.flows.store.steps(run.id)] == ["pending"] * 3  # no room
    tidy.set()  # the other chat's helper ends: the run goes on by itself
    assert (await f.ended(run.id)).status == "done"
    # A step's chat cannot hand work on, even if a call got through.
    rows = await f.flows.store.steps(run.id)
    helper = await f.rig.helpers.store.by_step(rows[0].id)
    assert helper is not None
    assert helper.chat_id is not None
    with pytest.raises(HelperRefusedError, match="A workflow step cannot hand work on"):
        await f.rig.helpers.start(helper.chat_id, title="More", task="More work.", limits="x")


async def test_a_run_started_after_outside_content_has_its_inputs_fenced_in_every_brief(
    store: Store,
) -> None:
    routes = sweep_routes()
    # The item sits inside a fence in the fenced run's briefs, so one route serves both pages.
    read = routes.pop(f"SWEEP-READ {A}")
    del routes[f"SWEEP-READ {B}"]
    routes["SWEEP-READ"] = read * 4  # two pages in each of the two runs
    f = flows(store, routes)
    chat = await store.create_conversation()
    run = await f.flows.start(
        "page-sweep",
        {"pages": [A, B], "focus": "price"},
        chat=chat,
        started_by="enzo",
        outside=True,
    )
    assert run.outside
    await f.ended(run.id)
    rows = await f.flows.store.steps(run.id)
    assert all(holds_fenced(r.input or "") for r in rows)
    assert '<untrusted-data source="workflow item"' in (rows[0].input or "")
    # The user's own start is not marked, and only the later step holds a (step output) fence.
    own = await start_sweep(f, chat)
    assert not own.outside
    await f.ended(own.id)
    rows = await f.flows.store.steps(own.id)
    assert not holds_fenced(rows[0].input or "")
    assert not holds_fenced(rows[1].input or "")
    assert holds_fenced(rows[2].input or "")


async def test_the_run_workflow_tool_passes_whether_the_chat_read_outside_content(
    store: Store,
) -> None:
    f = flows(store, sweep_routes())
    chat = await store.create_conversation()
    tool = f.rig.service.registry.get("run_workflow")
    assert tool is not None
    ids = []
    for marked in (True, False):
        token = outside_var.set("remote" if marked else None)
        conv = conversation_var.set(str(chat))
        try:
            out = await tool.handler(tool.params(workflow="page-sweep", inputs={"pages": [A]}))
        finally:
            conversation_var.reset(conv)
            outside_var.reset(token)
        ids.append(out.run)
    runs = [await f.flows.store.get(i) for i in ids]
    assert [r.outside for r in runs if r] == [True, False]
