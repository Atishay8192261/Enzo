"""Delivers the daily brief when it comes due (ADR 0053), on the reminders' clock.

A brief due while Enzo was not running comes once on waking, marked late; missed days are
skipped, like any repeat (ADR 0021). It arrives in the chat it was set in, in open apps and as a
desktop notification. A brief going when Enzo stopped is recorded as failed on the next start
(``Schedule.recover``), and the next day's comes as usual.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from enzo.brief.compose import Brief
from enzo.schedule.bus import Bus, Event
from enzo.schedule.notify import BRIEF_TITLE, Notify, silent
from enzo.schedule.recurrence import zone
from enzo.schedule.store import Job, Outcome, Schedule, TaskEnd, TaskStart

log = logging.getLogger("enzo.brief")

#: What runs once a brief is delivered (draft replies, ADR 0082), with the brief's job.
type AfterBrief = Callable[[Job], Awaitable[None]]


class Briefs:
    """A ``Runner`` worker: starts each due brief; it runs on its own."""

    def __init__(
        self, schedule: Schedule, brief: Brief, bus: Bus, *, notify: Notify = silent
    ) -> None:
        self._schedule = schedule
        self.brief = brief
        self._bus = bus
        self._notify = notify
        self._runs: set[asyncio.Task[TaskEnd]] = set()
        self._after: list[AfterBrief] = []

    def then(self, after: AfterBrief) -> None:
        """Run ``after`` once each brief is delivered (a failure there never undoes the brief)."""
        self._after.append(after)

    async def recover(self, now: datetime) -> None:
        """Nothing of its own: the schedule already ended a brief that was going."""

    async def tick(self, now: datetime) -> None:
        for start in await self._schedule.claim_tasks(now, kind="brief"):
            run = asyncio.get_running_loop().create_task(self.run(start))
            self._runs.add(run)
            run.add_done_callback(self._runs.discard)

    async def next_due(self) -> datetime | None:
        return None  # a brief is a job: the schedule's own next time covers it

    def busy(self) -> bool:
        return bool(self._runs)

    async def settle(self) -> None:
        """Wait for the briefs started so far (tests)."""
        while self._runs:  # wait, not gather: that never yields once all are done, and spins
            await asyncio.wait(self._runs)

    async def stop(self) -> None:
        for run in list(self._runs):
            run.cancel()
        await asyncio.gather(*self._runs, return_exceptions=True)

    async def run(self, start: TaskStart) -> TaskEnd:
        job = start.job
        outcome: Outcome = "reported"
        try:
            made = await self.brief.compose(job.timezone)
            text, headline = made.text, made.headline
        except Exception:  # a brief that breaks is recorded, never left "running"
            log.exception("brief.failed", extra={"brief": job.id})
            outcome = "failed"
            text = headline = "Today's brief could not be put together; see enzo logs."
        due = f"{start.due_at.astimezone(zone(job.timezone)):%a %H:%M}"
        if start.late:
            headline = f"{headline} (late: due {due}, Enzo wasn't running)"
        end = await self._schedule.finish_run(
            job.id, due_at=start.due_at, late=start.late, outcome=outcome, summary=text
        )
        log.info(
            "brief.delivered", extra={"brief": job.id, "run_id": end.run_id, "late": start.late}
        )
        self._bus.publish(
            Event(
                "brief",
                {
                    "brief": job.id,
                    "run": end.run_id,
                    "outcome": outcome,
                    "words": headline,
                    "text": text,
                    "late": start.late,
                    #: When it was due, in the user's zone: "Fri 07:30".
                    "due": due,
                    "conversation_id": str(job.conversation_id) if job.conversation_id else None,
                },
            )
        )
        await self._notify(BRIEF_TITLE, headline)
        if outcome == "reported":
            for after in self._after:
                try:
                    await after(job)
                except Exception:  # the brief went out: what follows it fails on its own
                    log.exception("brief.after_failed", extra={"brief": job.id})
        return end
