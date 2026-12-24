"""Runs a scheduled task (spec §9.3): an agent turn in the task's own chat, then a report.

Each run is an ordinary turn, so every safety rule holds: tools validate, outside content stays
data, and an action that needs approval stops the run and waits for the user. The run's message
says what it is for (the brain sees it as the schedule's, not the user's, words); the apps show
it as a scheduled run. The report goes to the chat the task was set in, to open apps and to the
desktop, except for a watch ("tell me when…") whose condition is not met yet: that run is quiet.
"""

import asyncio
import logging
import re
import uuid
from typing import Literal

from enzo.agent.loop import TurnDone, TurnOutcome
from enzo.agent.service import ConversationService, TurnFailed, TurnInProgressError, TurnMeta
from enzo.context import job_var
from enzo.schedule.bus import Bus, Event
from enzo.schedule.notify import TASK_TITLE, Notify, silent
from enzo.schedule.recurrence import zone
from enzo.schedule.store import Job, Outcome, Schedule, TaskEnd, TaskStart
from enzo.schedule.tools import FinishedTasks
from enzo.tools.focus import LOAD_TOOLS
from enzo.tools.registry import plain_words

log = logging.getLogger("enzo.schedule")

#: A task's chat busy with the user (they opened it and are talking): try again after this.
BUSY_RETRY_S = 60.0
BUSY_TRIES = 10
SUMMARY_CHARS = 200

_LEAD = re.compile(r"^\s*(?:[-*•>]+|#+|\d+[.)])\s+")
_MARKS = re.compile(r"\*\*|__|`")

#: Stops that mean the run did not do its work.
FAILED_STOPS = {"brain_failure", "refusal", "over_budget", "truncated", "max_steps", "cancelled"}

#: Why no model answered, when it says nothing about the task: the internet, the provider, a used-up
#: limit, or the sign-in (``TurnOutcome.failure``). The task goes on once a model answers again.
OUTAGES = {
    "connection",
    "timeout",
    "server_error",
    "rate_limit",
    "all_brains_failed",
    "auth",
    "not_connected",
}


class TaskRunner:
    def __init__(
        self,
        schedule: Schedule,
        service: ConversationService,
        bus: Bus,
        finished: FinishedTasks,
        *,
        notify: Notify = silent,
        busy_retry_s: float = BUSY_RETRY_S,
    ) -> None:
        self._schedule = schedule
        self._service = service
        self._bus = bus
        #: Tasks whose stop condition a run found met (the finish_task tool), and why.
        self._finished = finished
        self._notify = notify
        self._busy_retry_s = busy_retry_s
        self._runs: set[asyncio.Task[TaskEnd]] = set()
        #: No model answered the last run, and the user was told: said once, not at every run.
        self._out = False

    @property
    def running(self) -> int:
        return len(self._runs)

    def start(self, start: TaskStart) -> None:
        run = asyncio.get_running_loop().create_task(self.run(start))
        self._runs.add(run)
        run.add_done_callback(self._runs.discard)

    async def stop(self) -> None:
        for run in list(self._runs):
            run.cancel()
        await asyncio.gather(*self._runs, return_exceptions=True)

    async def run(self, start: TaskStart) -> TaskEnd:
        job = start.job
        chat: uuid.UUID | None = None
        outage = False
        try:
            chat = await self._chat_for(job)
            outcome, summary, outage = await self._turn(job, chat, start)
        except Exception as exc:  # a run that breaks is recorded, never left "running"
            log.exception("task.run_failed", extra={"task": job.id})
            outcome, summary = "failed", f"The run broke ({type(exc).__name__}); see enzo logs."
        self._finished.take(job.id)  # a run that broke may have marked it: never carry it over
        end = await self._schedule.finish_run(
            job.id,
            due_at=start.due_at,
            late=start.late,
            outcome=outcome,
            summary=summary,
            outage=outage,
        )
        await self._report(end, summary, chat, outage=outage)
        return end

    async def _chat_for(self, job: Job) -> uuid.UUID:
        """The task's own chat: made at its first run, named after what it does."""
        if job.chat_id is not None and await self._service.store.conversation(job.chat_id):
            return job.chat_id
        chat = await self._service.store.create_conversation(
            title=f"⏰ {plain_words(job.text, 56)}"
        )
        await self._schedule.set_chat(job.id, chat)
        return chat

    async def _turn(self, job: Job, chat: uuid.UUID, start: TaskStart) -> tuple[Outcome, str, bool]:
        """How the run went, the line that reports it, and whether no model could answer."""
        meta = TurnMeta(timezone=job.timezone, device="schedule", note=run_note(job, start))
        job_var.set(job.id)  # its tools (finish_task) know which task they serve
        for _ in range(BUSY_TRIES):
            try:
                events = await self._service.send(chat, job.text, meta, origin="schedule")
                break
            except TurnInProgressError:
                await asyncio.sleep(self._busy_retry_s)
        else:
            return "failed", "Its chat stayed busy, so this run did not happen.", False
        done: TurnOutcome | None = None
        async for event in events:
            if isinstance(event, TurnFailed):
                return "failed", f"The run failed: {plain_words(event.message, 120)}", False
            if isinstance(event, TurnDone):
                done = event.outcome
        outcome, summary = judge(job, done, self._finished.take(job.id))
        return outcome, summary, done is not None and done.failure in OUTAGES

    async def _report(
        self, end: TaskEnd, summary: str, chat: uuid.UUID | None, *, outage: bool
    ) -> None:
        job = end.job
        words = report_words(job, end, summary, outage=outage)
        self._bus.publish(
            Event(
                "task",
                {
                    "task": job.id,
                    "run": end.run_id,
                    "outcome": end.outcome,
                    "words": words,
                    "chat_id": str(chat) if chat else None,
                    "conversation_id": str(job.conversation_id) if job.conversation_id else None,
                    "stopped": end.stopped,
                },
            )
        )
        told, self._out = self._out, outage or (self._out and end.outcome == "failed")
        if outage and told and not end.stopped:  # still out: they know, and it goes on
            return
        if end.outcome != "quiet":  # "not yet" is not worth interrupting anyone for
            await self._notify(TASK_TITLE, words)


def judge(job: Job, done: TurnOutcome | None, finished: str | None) -> tuple[Outcome, str]:
    """How a run went, from how its turn ended: and the line that reports it."""
    if done is None:
        return "failed", "The run ended without an answer."
    summary = first_line(done.text)
    if done.stop == "approval_pending":
        return "needs_approval", "It waits for your approval to go on."
    if done.stop in FAILED_STOPS:
        return "failed", summary or f"The run stopped ({done.stop})."
    if finished is not None:
        return "finished", summary or finished
    if not summary:  # said to the user even for a "tell me when": nobody knows how it went
        return silent_run(done)
    return ("quiet" if job.stop_when else "reported"), summary


def silent_run(done: TurnOutcome) -> tuple[Literal["reported", "failed"], str]:
    """A run that ended without a word: never "Done.". Steps that worked are no failure (three
    of those would stop a task that does its work), but the user hears that nobody said how it
    went, and what was said last: some models report together with their last step."""
    worked = sum(o.status == "ok" and o.call.name != LOAD_TOOLS for o in done.tool_outcomes)
    if not worked:
        return "failed", "The model gave an empty answer, and no step worked."
    words = f"It ran {worked} step{'s' if worked > 1 else ''} and stopped without a report."
    for message in reversed(done.messages):
        if message.role == "user":
            break
        if message.role == "assistant" and (last := first_line(message.text)):
            return "reported", f"{words} The last thing it said: “{last}”"
    return "reported", f"{words} Open its chat to see what it did."


def run_note(job: Job, start: TaskStart) -> str:
    """What the brain is told about this run, after the message's context."""
    of = f" of at most {job.max_runs}" if job.max_runs and job.repeat != "once" else ""
    made = job.created_at.astimezone(zone(job.timezone)) if job.created_at else None
    parts = [
        f"Scheduled task #{job.id}, run {start.run}{of}"
        + (f", set by the user on {made:%a %-d %b}" if made else "")
        + ". The message above is the task: do it now, using tools as needed, and report the "
        "result in a few lines.",
    ]
    if job.stop_when:
        parts.append(
            f"The task is done when: {job.stop_when}. If that is true now, call finish_task "
            "and report it. If not, say in one line that it is not yet, and why."
        )
    if start.late:
        due = start.due_at.astimezone(zone(job.timezone))
        parts.append(f"This run is late: it was due {due:%a %H:%M} and Enzo was not running.")
    return " ".join(parts)


def report_words(job: Job, end: TaskEnd, summary: str, *, outage: bool = False) -> str:
    """The report in one line: what the task is, and what this run found."""
    what = plain_words(job.text, 60)
    if outage:
        after = "That was its last run." if end.stopped else "It tries again at its next time."
        return f"{what}: {summary} {after}"
    tail = {
        "finished": " Done: it stops now.",
        "failed": " It stopped after failing several times." if end.stopped else "",
    }.get(end.outcome, " That was its last run." if end.stopped else "")
    return f"{what}: {summary}{tail}"


def first_line(text: str) -> str:
    """The report's first meaningful line, short: what the notification and notice show."""
    for raw in text.splitlines():
        # Plain words for a notification: no list or heading marks, no Markdown emphasis.
        line = _MARKS.sub("", _LEAD.sub("", raw)).strip()
        if line:
            return plain_words(line, SUMMARY_CHARS)
    return ""
