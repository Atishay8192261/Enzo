"""Scheduled tasks (spec §9.3): approved once with their exact plan, run as full Enzo turns in
their own chat, reported where they were set, quiet until a watch's end, and stopped by their
stop condition, by repeated failure or by cancelling."""

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from enzo.agent.service import ConversationService
from enzo.brain import Message, ProviderConnectionError, RateLimitError, ToolCall, ToolResult
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import BrainResponse, NativePart, Usage
from enzo.brain.router import Router
from enzo.context import job_var
from enzo.schedule import Background, Bus, FinishedTasks, Runner, Schedule, schedule_tools
from enzo.schedule.store import Outcome, ScheduleRefusedError, TaskStart
from enzo.schedule.tasks import TaskRunner, first_line, judge, run_note
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.agent import tools as t
from tests.gateway.test_api import client, config, events, new_conversation

LA = ZoneInfo("America/Los_Angeles")
NOW = datetime(2026, 11, 20, 17, 0, tzinfo=UTC)  # Fri 20 Nov, 09:00 in Los Angeles


def la(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=LA)


@pytest.fixture
def schedule(store: Store) -> Schedule:
    return Schedule(store.engine)


async def task(schedule: Schedule, text: str = "Check the weather", **more: object) -> int:
    made = await schedule.schedule_task(
        text,
        at=la(21, 8),
        timezone="America/Los_Angeles",
        now=NOW,
        **more,  # type: ignore[arg-type]
    )
    return made.id


# The store: each run once, never on top of the last, and an end it cannot run past.


async def test_a_repeating_task_must_end(schedule: Schedule) -> None:
    with pytest.raises(ScheduleRefusedError, match="A repeating task needs an end"):
        await task(schedule, repeat="daily")
    with pytest.raises(ScheduleRefusedError, match="never keeps those"):
        await task(schedule, "Log in with password: hunter2")
    with pytest.raises(ScheduleRefusedError, match="never keeps those"):  # reminders too (§11.2)
        await schedule.remind(
            "My PIN is 4321", at=la(21, 8), timezone="America/Los_Angeles", now=NOW
        )
    await task(schedule, repeat="daily", max_runs=3)
    await task(schedule, repeat="weekly", ends_on=la(30, 0).date())


async def test_a_run_never_starts_on_top_of_the_last(schedule: Schedule) -> None:
    tid = await task(schedule, repeat="hourly", max_runs=5)
    (first,) = await schedule.claim_tasks(la(21, 8))
    assert (first.job.id, first.run, first.late) == (tid, 1, False)
    assert await schedule.claim_tasks(la(21, 9, 30)) == []  # run 1 is still going
    await schedule.finish_run(tid, due_at=first.due_at, late=False, outcome="reported", summary="x")
    (second,) = await schedule.claim_tasks(la(21, 9, 30))
    assert second.run == 2
    assert second.due_at == la(21, 9)  # the slot it missed while busy, now


async def test_three_failures_in_a_row_stop_a_task(schedule: Schedule) -> None:
    tid = await task(schedule, repeat="hourly", max_runs=10)
    ends = []
    for hour in (8, 9, 10):
        (start,) = await schedule.claim_tasks(la(21, hour))
        ends.append(
            await schedule.finish_run(
                tid, due_at=start.due_at, late=False, outcome="failed", summary="no account"
            )
        )
    assert [e.stopped for e in ends] == [False, False, True]
    assert await schedule.active() == []


async def test_a_success_resets_the_failure_count(schedule: Schedule) -> None:
    tid = await task(schedule, repeat="hourly", max_runs=10)
    runs: list[tuple[int, Outcome]] = [
        (8, "failed"),
        (9, "failed"),
        (10, "reported"),
        (11, "failed"),
    ]
    for hour, outcome in runs:
        (start,) = await schedule.claim_tasks(la(21, hour))
        end = await schedule.finish_run(
            tid, due_at=start.due_at, late=False, outcome=outcome, summary="x"
        )
    assert not end.stopped


async def test_a_run_cut_short_by_a_restart_is_recorded_and_the_next_runs(
    schedule: Schedule, store: Store
) -> None:
    tid = await task(schedule, repeat="hourly", max_runs=5)
    await schedule.claim_tasks(la(21, 8))  # running when the gateway died
    restarted = Schedule(store.engine)
    (ended,) = await restarted.recover(la(21, 8, 30))
    assert (ended.job.id, ended.outcome) == (tid, "failed")
    (again,) = await restarted.claim_tasks(la(21, 9))
    assert again.run == 2


async def test_a_run_cut_short_says_what_is_not_known(schedule: Schedule, store: Store) -> None:
    tid = await task(schedule)
    chat = await store.create_conversation()
    await schedule.set_chat(tid, chat)
    await schedule.claim_tasks(la(21, 8))
    words = "Enzo was cut off while it was doing this: “Send it”."
    (ended,) = await Schedule(store.engine).recover(la(21, 8, 30), {chat: words})
    async with store.engine.connect() as conn:
        said = await conn.scalar(
            text("SELECT text FROM job_runs WHERE id = :i"), {"i": ended.run_id}
        )
    assert said == words


async def test_a_last_run_cut_short_does_not_promise_another(
    schedule: Schedule, store: Store
) -> None:
    await task(schedule)
    await schedule.claim_tasks(la(21, 8))
    (ended,) = await Schedule(store.engine).recover(la(21, 8, 30))
    async with store.engine.connect() as conn:
        said = await conn.scalar(
            text("SELECT text FROM job_runs WHERE id = :i"), {"i": ended.run_id}
        )
    assert said == "Enzo stopped while this run was going, and it was the last one."


# Judging a run, and what the brain is told.


def test_what_the_brain_is_told_about_a_run() -> None:
    job = _job(stop_when="a table for two is free on Friday", max_runs=12, repeat="hourly")
    note = run_note(job, TaskStart(job, la(21, 8), late=True, run=3))
    assert note.startswith("Scheduled task #7, run 3 of at most 12, set by the user on Fri 20 Nov.")
    assert "The task is done when: a table for two is free on Friday" in note
    assert "call finish_task" in note
    assert "This run is late: it was due Sat 08:00" in note


def test_how_a_run_is_judged() -> None:
    plain, watch = _job(), _job(stop_when="it rains")
    assert judge(plain, _done("final_answer", "## Sunny, 21°C\nmore"), None) == (
        "reported",
        "Sunny, 21°C",
    )
    assert judge(watch, _done("final_answer", "Not yet: dry all week."), None) == (
        "quiet",
        "Not yet: dry all week.",
    )
    assert judge(watch, _done("final_answer", "Rain at 3pm."), "rain forecast")[0] == "finished"
    assert judge(plain, _done("approval_pending", ""), None)[0] == "needs_approval"
    assert judge(plain, _done("brain_failure", "No model account"), None) == (
        "failed",
        "No model account",
    )
    assert judge(plain, None, None)[0] == "failed"
    assert first_line("\n\n- **Rain** at 3pm\n") == "Rain at 3pm"
    assert first_line("1. `Bus 12` leaves at 5") == "Bus 12 leaves at 5"
    assert first_line("*Note:* it is 5 * 3") == "*Note:* it is 5 * 3"  # single stars stay


# End to end: approved in a chat, run in its own chat, reported back.


def runner_for(store: Store, brain: ScriptedBrain, schedule: Schedule) -> tuple:  # type: ignore[type-arg]
    shown: list[str] = []

    async def notify(_title: str, body: str) -> bool:
        shown.append(body)
        return True

    finished = FinishedTasks()
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    registry = ToolRegistry([*schedule_tools(schedule, finished), *t.registry()._tools.values()])
    svc = ConversationService(store, router, registry)
    bus = Bus()
    runner = Runner(schedule, bus)
    tasks = TaskRunner(schedule, svc, bus, finished, notify=notify, busy_retry_s=0.01)
    runner.connect(tasks.start, lambda: tasks.running > 0)
    return svc, runner, tasks, bus, shown


def plan(**args: object) -> ToolCall:
    at = (datetime.now(UTC) + timedelta(days=1)).astimezone(LA).replace(second=0, microsecond=0)
    body = {
        "instruction": "Check the weather in Austin",
        "at": at.replace(tzinfo=None).isoformat(),
        **args,
    }
    return ToolCall(id="p1", name="schedule_task", arguments_json=json.dumps(body))


@pytest.mark.parametrize(
    ("wrong", "why"),
    [({"repeat": "daily"}, "needs an end"), ({"at": "2020-01-01T07:30:00"}, "time has passed")],
)
async def test_no_card_for_a_task_that_cannot_be_set(
    store: Store, schedule: Schedule, wrong: dict[str, object], why: str
) -> None:
    """The user said yes to a card, and only then was the task refused."""
    brain = ScriptedBrain(
        [Message.assistant(tool_calls=(plan(**wrong),)), Message.assistant("Until when?")]
    )
    svc, runner, _tasks, bus, _shown = runner_for(store, brain, schedule)
    async with client(svc, background=Background(schedule, bus, runner)) as c:
        cid = await new_conversation(c)
        got = events(
            (await c.post(f"/conversations/{cid}/turns", json={"message": "every day"})).text
        )
    assert "approval_needed" not in [kind for kind, _ in got]
    (result,) = [p for p in brain.calls[-1].messages[-1].parts if isinstance(p, ToolResult)]
    assert result.is_error
    assert why in result.content


async def test_a_task_the_user_said_no_to_is_not_asked_again_this_turn(
    store: Store, schedule: Schedule
) -> None:
    """The check before the card must not make the same card come back after a no."""
    again = plan(repeat="daily", times=3).model_copy(update={"id": "p2"})
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(plan(repeat="daily", times=3),)),
            Message.assistant(tool_calls=(again,)),
            Message.assistant("I did not set it."),
        ]
    )
    svc, runner, _tasks, bus, _shown = runner_for(store, brain, schedule)
    async with client(svc, background=Background(schedule, bus, runner)) as c:
        cid = await new_conversation(c)
        got = events((await c.post(f"/conversations/{cid}/turns", json={"message": "daily"})).text)
        card = dict(got)["approval_needed"]
        await c.post(f"/conversations/{cid}/approvals/{card['id']}", json={"approved": False})
        after = events((await c.post(f"/conversations/{cid}/resume")).text)
    assert "approval_needed" not in [kind for kind, _ in after]
    assert after[-1][1]["text"] == "I did not set it."
    assert await schedule.active() == []


async def test_approved_once_run_in_its_own_chat_and_reported_where_it_was_set(
    store: Store, schedule: Schedule
) -> None:
    """Spec §9.3 Verify: it runs once, reports once, and stops at its stop condition."""
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(plan(),)),
            Message.assistant("Scheduled for tomorrow at that time."),
            Message.assistant("Sunny tomorrow, 21°C. No rain."),  # the run itself
        ]
    )
    svc, runner, tasks, bus, shown = runner_for(store, brain, schedule)
    async with client(svc, background=Background(schedule, bus, runner)) as c:
        cid = await new_conversation(c)
        got = events(
            (
                await c.post(
                    f"/conversations/{cid}/turns",
                    json={
                        "message": "check the weather tomorrow",
                        "timezone": "America/Los_Angeles",
                    },
                )
            ).text
        )
        (card,) = [d for k, d in got if k == "approval_needed"]
        assert card["summary"].startswith("Schedule a task, once, ")
        assert card["summary"].endswith(": Check the weather in Austin")
        assert await schedule.active() == []  # nothing is scheduled before the user approves
        await c.post(f"/conversations/{cid}/approvals/{card['id']}", json={"approved": True})
        events((await c.post(f"/conversations/{cid}/resume")).text)
        (job,) = (await c.get("/scheduled")).json()["scheduled"]
        assert (job["kind"], job["conversation_id"]) == ("task", cid)

        (start,) = await schedule.claim_tasks(datetime.fromisoformat(job["next_at"]))
        end = await tasks.run(start)
        assert (end.outcome, end.stopped) == ("reported", True)  # once: that was its run
        assert shown == [
            "Check the weather in Austin: Sunny tomorrow, 21°C. No rain. That was its last run."
        ]

        (notice,) = (await c.get(f"/conversations/{cid}/scheduled")).json()
        assert (notice["kind"], notice["outcome"], notice["text"]) == (
            "task",
            "reported",
            "Sunny tomorrow, 21°C. No rain.",
        )
        own = notice["chat_id"]
        assert own is not None
        assert own != cid
        stored = (await c.get(f"/conversations/{own}/messages")).json()
        assert stored[0]["origin"] == "schedule"  # the apps show a run, not the user typing
        assert stored[0]["parts"][0]["text"] == "Check the weather in Austin"
        assert "Scheduled task #" in stored[0]["parts"][1]["text"]  # the brain was told
        assert (await c.get(f"/conversations/{cid}/messages")).json()[0].get("origin") is None
        assert (await c.get("/scheduled")).json()["scheduled"] == []


async def test_a_watch_stays_quiet_until_its_end_then_reports_once_and_stops(
    store: Store, schedule: Schedule
) -> None:
    finish = ToolCall(
        id="f1", name="finish_task", arguments_json=json.dumps({"why": "table at 7pm"})
    )
    brain = ScriptedBrain(
        [
            Message.assistant("Not yet: nothing free on Friday."),
            Message.assistant(tool_calls=(finish,)),
            Message.assistant("A table for two is free Friday at 7pm."),
        ]
    )
    _svc, _runner, tasks, _bus, shown = runner_for(store, brain, schedule)
    tid = await task(
        schedule,
        "Look for a table for two on Friday",
        repeat="hourly",
        max_runs=24,
        stop_when="a table is free",
    )
    first = await tasks.run((await schedule.claim_tasks(la(21, 8)))[0])
    second = await tasks.run((await schedule.claim_tasks(la(21, 9)))[0])
    assert (first.outcome, first.stopped) == ("quiet", False)
    assert (second.outcome, second.stopped) == ("finished", True)
    found = "Look for a table for two on Friday: A table for two is free Friday at 7pm."
    assert shown == [f"{found} Done: it stops now."]  # the quiet run did not interrupt anyone
    assert await schedule.claim_tasks(la(22, 12)) == []
    assert (await schedule.get(tid)).status == "done"  # type: ignore[union-attr]


async def test_a_run_that_needs_an_approval_waits_for_the_user(
    store: Store, schedule: Schedule
) -> None:
    email = ToolCall(id="e1", name="send_email", arguments_json='{"value": "the report"}')
    brain = ScriptedBrain([Message.assistant(tool_calls=(email,))])
    _svc, _runner, tasks, _bus, shown = runner_for(store, brain, schedule)
    await task(schedule, "Email the weekly report to Bob")
    end = await tasks.run((await schedule.claim_tasks(la(21, 8)))[0])
    assert end.outcome == "needs_approval"
    assert t.ran == []  # a schedule can never send on its own (§12.3)
    waits = "Email the weekly report to Bob: It waits for your approval to go on."
    assert shown == [f"{waits} That was its last run."]


def nothing_said() -> BrainResponse:
    """What a provider's empty answer comes to: replay data and not a word."""
    return BrainResponse(
        provider="fake",
        model="m-main",
        message=Message(role="assistant", parts=(NativePart(provider="fake", payload={}),)),
        stop_reason="end_turn",
        usage=Usage(input_tokens=1, output_tokens=0),
        latency_ms=0.0,
    )


async def test_an_empty_run_never_says_done(store: Store, schedule: Schedule) -> None:
    def step(cid: str, words: str | None = None) -> Message:
        call = ToolCall(id=cid, name="step", arguments_json='{"value": "x"}')
        return Message.assistant(words, tool_calls=(call,))

    brain = ScriptedBrain(
        [
            nothing_said(),
            *(step("s1"), nothing_said()),
            *(step("s2", "Two parcels came in."), nothing_said()),
        ]
    )
    _svc, _runner, tasks, _bus, shown = runner_for(store, brain, schedule)
    await task(schedule, repeat="hourly", max_runs=9, stop_when="it rains")
    ends = [await tasks.run((await schedule.claim_tasks(la(21, h)))[0]) for h in (8, 9, 10)]
    # Work that got done is no failure, but it is always said: nobody knows if "it rains" is met.
    assert [e.outcome for e in ends] == ["failed", "reported", "reported"]
    what = "Check the weather: "
    assert shown == [
        f"{what}The model gave an empty answer, and no step worked.",
        f"{what}It ran 1 step and stopped without a report. Open its chat to see what it did.",
        f"{what}It ran 1 step and stopped without a report. The last thing it said: "
        "“Two parcels came in.”",
    ]


async def test_a_failing_run_is_reported_and_the_task_goes_on(
    store: Store, schedule: Schedule
) -> None:
    brain = ScriptedBrain([RateLimitError("slow down", provider="fake", model="m-main")] * 2)
    _svc, _runner, tasks, _bus, shown = runner_for(store, brain, schedule)
    await task(schedule, repeat="hourly", max_runs=5)
    end = await tasks.run((await schedule.claim_tasks(la(21, 8)))[0])
    assert (end.outcome, end.stopped) == ("failed", False)
    assert len(shown) == 1


async def test_an_outage_never_ends_a_task_and_is_said_once(
    store: Store, schedule: Schedule
) -> None:
    """A night with no internet is not the task's fault: it goes on once the model answers."""
    down = [ProviderConnectionError("no route", provider="fake", model="m-main")]
    works = [Message.assistant("Sunny.")]
    brain = ScriptedBrain([*down * 5, *works, *down])
    _svc, _runner, tasks, _bus, shown = runner_for(store, brain, schedule)
    tid = await task(schedule, repeat="hourly", max_runs=20)
    ends = [await tasks.run((await schedule.claim_tasks(la(21, h)))[0]) for h in range(8, 13)]
    assert [(e.outcome, e.stopped) for e in ends] == [("failed", False)] * 5
    assert len(shown) == 1  # five runs, one notification
    assert shown[0].endswith("It tries again at its next time.")
    assert (await schedule.get(tid)).status == "active"  # type: ignore[union-attr]
    await tasks.run((await schedule.claim_tasks(la(21, 13)))[0])
    assert shown[1:] == ["Check the weather: Sunny."]
    await tasks.run((await schedule.claim_tasks(la(21, 14)))[0])
    assert len(shown) == 3  # a new outage is news again


async def test_an_outage_does_not_hide_a_task_that_really_fails(schedule: Schedule) -> None:
    tid = await task(schedule, repeat="hourly", max_runs=10)
    ends = []
    for hour, outage in ((8, False), (9, True), (10, False), (11, True), (12, False)):
        (start,) = await schedule.claim_tasks(la(21, hour))
        ends.append(
            await schedule.finish_run(
                tid,
                due_at=start.due_at,
                late=False,
                outcome="failed",
                summary="x",
                outage=outage,
            )
        )
    assert [e.stopped for e in ends] == [False, False, False, False, True]


async def test_a_run_no_model_answered_is_not_one_of_its_runs(schedule: Schedule) -> None:
    """ "Three times" means three answers: an outage at the last one must not end the task."""
    tid = await task(schedule, repeat="hourly", max_runs=2)

    async def run(hour: int, *, outage: bool) -> bool:
        (start,) = await schedule.claim_tasks(la(21, hour))
        end = await schedule.finish_run(
            tid,
            due_at=start.due_at,
            late=False,
            outcome="failed" if outage else "reported",
            summary="x",
            outage=outage,
            now=la(21, hour),
        )
        return end.stopped

    assert [await run(8, outage=True), await run(9, outage=False)] == [False, False]
    assert not await run(10, outage=True)  # it was the last one
    job = await schedule.get(tid)
    assert (job.runs, job.next_run_at) == (1, la(21, 11))  # type: ignore[union-attr]
    assert await run(11, outage=False)


async def test_the_runner_starts_due_tasks_and_is_busy_while_they_run(
    store: Store, schedule: Schedule
) -> None:
    brain = ScriptedBrain([Message.assistant("Done.")])
    _svc, runner, tasks, _bus, _shown = runner_for(store, brain, schedule)
    await schedule.schedule_task(
        "Tidy my notes", at=datetime.now(UTC) + timedelta(milliseconds=50), timezone="UTC"
    )
    import asyncio  # noqa: PLC0415

    await asyncio.sleep(0.1)
    await runner.tick()
    assert tasks.running == 1  # started, without waiting for it
    for _ in range(100):
        if tasks.running == 0:
            break
        await asyncio.sleep(0.02)
    assert tasks.running == 0
    assert await schedule.active() == []


async def test_finish_task_only_works_inside_a_run(schedule: Schedule) -> None:
    finished = FinishedTasks()
    registry = ToolRegistry(schedule_tools(schedule, finished))
    call = ToolCall(id="f1", name="finish_task", arguments_json=json.dumps({"why": "done now"}))
    outside = await registry.execute(call)
    assert outside.status == "failed"
    assert "Only a scheduled task's run can finish it" in outside.result.content
    token = job_var.set(7)
    try:
        inside = await registry.execute(call)
    finally:
        job_var.reset(token)
    assert inside.status == "ok"
    assert finished.take(7) == "done now"


async def test_a_cancelled_task_never_runs_again(schedule: Schedule) -> None:
    tid = await task(schedule, repeat="daily", max_runs=7)
    await schedule.cancel(tid)
    assert await schedule.claim_tasks(la(30, 12)) == []


def _job(**more: object):  # type: ignore[no-untyped-def]
    from enzo.schedule.store import Job  # noqa: PLC0415

    fields = {
        "id": 7,
        "kind": "task",
        "text": "Check the weather",
        "timezone": "America/Los_Angeles",
        "first_at": la(21, 8),
        "repeat": "once",
        "every": 1,
        "ends_on": None,
        "max_runs": None,
        "runs": 0,
        "next_run_at": la(21, 8),
        "status": "active",
        "conversation_id": None,
        "created_at": la(20, 9),
        **more,
    }
    return Job(**fields)  # type: ignore[arg-type]


def _done(stop: str, text: str):  # type: ignore[no-untyped-def]
    from enzo.agent.loop import TurnOutcome  # noqa: PLC0415

    return TurnOutcome(stop=stop, text=text, messages=(), steps=1)  # type: ignore[arg-type]


async def test_all_of_a_tasks_runs_happen_in_its_one_chat(store: Store, schedule: Schedule) -> None:
    brain = ScriptedBrain([Message.assistant("Run one."), Message.assistant("Run two.")])
    _svc, _runner, tasks, _bus, _shown = runner_for(store, brain, schedule)
    tid = await task(schedule, repeat="hourly", max_runs=5)
    await tasks.run((await schedule.claim_tasks(la(21, 8)))[0])
    chat = (await schedule.get(tid)).chat_id  # type: ignore[union-attr]
    await tasks.run((await schedule.claim_tasks(la(21, 9)))[0])
    assert chat is not None
    assert (await schedule.get(tid)).chat_id == chat  # type: ignore[union-attr]
    assert await store.scheduled(chat) == {0, 2}  # both runs, one after the other


async def test_a_repeating_task_sends_no_more_than_it_needs(
    store: Store, schedule: Schedule
) -> None:
    """The chat keeps every run whole; the model gets the newest two and what the others said."""
    brain = ScriptedBrain([Message.assistant(f"Day {n}: {'sunny ' * 200}") for n in range(12)])
    _svc, _runner, tasks, _bus, _shown = runner_for(store, brain, schedule)
    tid = await task(schedule, repeat="hourly", max_runs=20)
    for hour in range(8, 20):
        await tasks.run((await schedule.claim_tasks(la(21, hour)))[0])
    sent = brain.calls[-1].messages
    assert sum(m.role == "user" for m in sent) == 4  # the note, two runs, this one
    said = [m.text for m in sent if m.role == "assistant"]
    assert [line.split(": ")[1] for line in said[0].splitlines()] == [f"Day {n}" for n in range(9)]
    assert [s.split(":")[0] for s in said[1:]] == ["Day 9", "Day 10"]
    chat = (await schedule.get(tid)).chat_id  # type: ignore[union-attr]
    assert len(await store.history(chat)) == 24  # type: ignore[arg-type]


async def test_a_run_that_breaks_never_finishes_the_next_one(
    store: Store, schedule: Schedule, monkeypatch: pytest.MonkeyPatch
) -> None:
    brain = ScriptedBrain([Message.assistant("Still nothing.")])
    _svc, _runner, tasks, _bus, _shown = runner_for(store, brain, schedule)
    tid = await task(schedule, repeat="hourly", max_runs=5, stop_when="it rains")
    real = TaskRunner._turn

    async def breaks(self: TaskRunner, *_args: object) -> object:
        self._finished.mark(tid, "rain")  # it said "done"…
        raise RuntimeError("…and then the run broke")

    monkeypatch.setattr(TaskRunner, "_turn", breaks)
    broken = await tasks.run((await schedule.claim_tasks(la(21, 8)))[0])
    monkeypatch.setattr(TaskRunner, "_turn", real)
    after = await tasks.run((await schedule.claim_tasks(la(21, 9)))[0])
    assert (broken.outcome, after.outcome) == ("failed", "quiet")  # not "finished"


async def test_a_gateway_running_a_task_is_never_idle(schedule: Schedule) -> None:
    import asyncio  # noqa: PLC0415

    idle: list[bool] = []
    busy = [True]
    runner = Runner(schedule, Bus(), tick_s=0.05, on_idle=lambda: idle.append(True))
    runner.connect(lambda _s: None, lambda: busy[0])
    runner.start()
    try:
        await asyncio.sleep(0.2)
        assert idle == []  # nothing left to schedule, but a run is still going
        busy[0] = False
        for _ in range(40):
            if idle:
                break
            await asyncio.sleep(0.05)
    finally:
        await runner.stop()
    assert idle


async def test_closing_enzo_in_the_middle_of_runs_never_ends_the_task(
    schedule: Schedule, store: Store
) -> None:
    """The computer was shut down during three runs in a row: the task did not fail."""
    await task(schedule, repeat="hourly", max_runs=9)
    for hour in (8, 9, 10):
        assert await schedule.claim_tasks(la(21, hour))
        (ended,) = await Schedule(store.engine).recover(la(21, hour, 30))
        assert ended.job.status == "active"
    assert await schedule.claim_tasks(la(21, 11))
