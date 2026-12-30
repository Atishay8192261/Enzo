"""Fills panels (ADR 0101 #5, #6): a run is an ordinary turn in the panel's own chat, like a
scheduled task's, ended by ``show_panel``.

A panel the user added owns a ``panel`` job on the reminders' clock; this is its ``Runner``
worker. The same run makes the preview a chat shows (``make``) and the refresh the user asks for
(``refresh``). A run that ends without good blocks keeps the old ones and says why. What it
spends is on the panel's chat, so it shows in the spending record like a task's.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any

from enzo.agent.loop import TurnDone
from enzo.agent.service import ConversationService, TurnFailed, TurnInProgressError, TurnMeta
from enzo.context import current_conversation
from enzo.panels.store import Every, Panel, PanelRefusedError, Panels
from enzo.schedule.bus import Bus, Event
from enzo.schedule.recurrence import local_zone
from enzo.schedule.store import Job, Schedule, ScheduleRefusedError, TaskStart
from enzo.schedule.tasks import FAILED_STOPS
from enzo.tools.registry import plain_words

log = logging.getLogger("enzo.panels")

#: How long after it is added a panel first refreshes: one interval.
INTERVAL = {
    "hourly": timedelta(hours=1),
    "daily": timedelta(days=1),
    "weekdays": timedelta(days=1),
    "weekly": timedelta(weeks=1),
}
NOTE = (
    "This is a panel on the user's Home screen; the message above says what it shows. Do the "
    "work with tools as needed, then load the panels tools if they are not loaded and call "
    "show_panel once with the blocks (at most 6, plain text; **bold** is the only markup). "
    "Anything you write in words is not shown on Home: only show_panel fills the panel. Use only "
    "real numbers and facts you found; if you cannot find something, say so in a summary block."
)


class PanelRunner:
    """A ``Runner`` worker for the panels' jobs, and what runs one panel now."""

    def __init__(
        self,
        panels: Panels,
        schedule: Schedule,
        service: ConversationService,
        bus: Bus,
        *,
        on_set: Callable[[], None] = lambda: None,
    ) -> None:
        self.panels = panels
        self._schedule = schedule
        self._service = service
        self._bus = bus
        self._on_set = on_set
        self._runs: set[asyncio.Task[Any]] = set()
        #: Panels a run is filling now, and those whose run has shown good blocks.
        self._going: set[int] = set()
        self._shown: set[int] = set()

    def running(self, panel_id: int) -> bool:
        return panel_id in self._going

    # The Runner worker.

    async def recover(self, now: datetime) -> None:
        """Nothing of its own: the schedule already ended a run that was going."""

    async def tick(self, now: datetime) -> None:
        for start in await self._schedule.claim_tasks(now, kind="panel"):
            self._spawn(self._scheduled(start))

    async def next_due(self) -> datetime | None:
        return None  # a panel's job is a job: the schedule's own next time covers it

    def busy(self) -> bool:
        return bool(self._runs)

    async def settle(self) -> None:
        """Wait for the runs started so far (tests)."""
        while self._runs:  # wait, not gather: that never yields once all are done, and spins
            await asyncio.wait(self._runs)

    async def stop(self) -> None:
        for run in list(self._runs):
            run.cancel()
        await asyncio.gather(*self._runs, return_exceptions=True)

    def _spawn[T](self, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        """Run ``work`` in a task of its own (its own context), tracked until it ends."""
        run = asyncio.get_running_loop().create_task(work)
        self._runs.add(run)
        run.add_done_callback(self._runs.discard)
        return run

    # What the tools and the endpoints do.

    async def make(self, title: str, icon: str, prompt: str, every: Every, timezone: str) -> Panel:
        """A new preview, filled once. It is not scheduled: that waits for the user's yes."""
        made = await self.panels.create(title, icon, prompt, every)
        chat = await self._service.store.create_conversation(
            title=made.title, asked_in=current_conversation()
        )
        await self.panels.set_chat(made.id, chat)
        # In a task of its own: a run sets its chat in the context and must not change the caller's.
        await self._spawn(self.run(made.id, timezone))
        return await self._now(made.id)

    async def show(self, chat: uuid.UUID | None, raw: object) -> Panel:
        """``show_panel``: fill the panel whose own chat this is. Raises ``ValueError`` outside a
        panel's chat, or for blocks that fail the schema (the tool's own check refuses those
        first, and the run reads why)."""
        panel = await self.panels.by_chat(chat) if chat is not None else None
        if panel is None:
            msg = "show_panel only works in a panel's own run, not in other chats."
            raise ValueError(msg)
        shown = await self.panels.show(panel.id, raw)
        self._shown.add(panel.id)
        self._bus.publish(Event("panel", {"panel": panel.id, "state": shown.state}))
        return shown

    async def add(self, panel_id: int, token: str) -> Panel:
        """The user's yes: the preview they saw becomes a panel that refreshes on its schedule."""
        panel = await self.panels.check_yes(panel_id, token)
        job = await self._job(panel)
        try:
            added = await self.panels.add(panel_id, token, job.id)
        except PanelRefusedError:
            await self._cancel(job.id)
            raise
        self._on_set()
        return added

    async def refresh(self, panel_id: int) -> Panel:
        """Run it now, in the background; a panel whose job ended after failing gets a new one."""
        panel = await self._added(panel_id)
        job = await self._schedule.get(panel.job_id) if panel.job_id else None
        if job is None or job.status != "active":
            await self.panels.set_job(panel_id, (await self._job(panel)).id)
            self._on_set()
        self._spawn(self.run(panel_id, local_zone().key))
        return panel

    async def remove(self, panel_id: int) -> None:
        """Take it off Home and stop its refreshes; its chat stays."""
        gone = await self.panels.delete(panel_id)
        if gone.job_id is not None:
            await self._cancel(gone.job_id)

    async def _added(self, panel_id: int) -> Panel:
        panel = await self.panels.get(panel_id)
        if panel is None or not panel.added:
            msg = f"There is no panel {panel_id} on Home."
            raise PanelRefusedError(msg)
        return panel

    async def _now(self, panel_id: int) -> Panel:
        found = await self.panels.get(panel_id)
        if found is None:
            msg = f"There is no panel {panel_id}."
            raise PanelRefusedError(msg)
        return found

    async def _job(self, panel: Panel) -> Job:
        at = datetime.now(UTC) + INTERVAL[panel.every]
        return await self._schedule.set_panel(
            panel.prompt, at=at, timezone=local_zone().key, repeat=panel.every
        )

    async def _cancel(self, job_id: int) -> None:
        try:
            await self._schedule.cancel(job_id)
        except ScheduleRefusedError:  # it ended on its own already
            log.info("panel.job_gone", extra={"job": job_id})

    # One run.

    async def _scheduled(self, start: TaskStart) -> None:
        job = start.job
        panel = await self.panels.by_job(job.id)
        if panel is None:  # removed while the job was due
            await self._cancel(job.id)
            await self._schedule.finish_run(
                job.id, due_at=start.due_at, late=start.late, outcome="failed", summary="Removed."
            )
            return
        ok = await self.run(panel.id, job.timezone)
        await self._schedule.finish_run(
            job.id,
            due_at=start.due_at,
            late=start.late,
            outcome="reported" if ok else "failed",
            summary="Refreshed." if ok else "Could not refresh.",
        )

    async def run(self, panel_id: int, timezone: str) -> bool:
        """Fill the panel once. False: it did not work; its old blocks stay and say why."""
        if panel_id in self._going:  # a refresh asked while one runs: that one will do
            return True
        self._going.add(panel_id)
        self._shown.discard(panel_id)
        try:
            try:
                reason = await self._turn(await self._now(panel_id), timezone)
            except Exception as exc:  # a run that breaks is recorded, never left "refreshing"
                log.exception("panel.run_failed", extra={"panel": panel_id})
                reason = f"The run broke ({type(exc).__name__}); see enzo logs."
            ok = panel_id in self._shown
            if not ok:
                reason = reason or "It ended without showing the panel."
                await self.panels.fail(panel_id, reason)
        finally:
            self._going.discard(panel_id)
        self._bus.publish(Event("panel", {"panel": panel_id, "state": "on" if ok else "failed"}))
        return ok

    async def _turn(self, panel: Panel, timezone: str) -> str | None:
        """The run's turn in the panel's own chat; why it ended without an answer, if it did."""
        if panel.chat_id is None or not await self._service.store.conversation(panel.chat_id):
            chat = await self._service.store.create_conversation(title=panel.title)
            await self.panels.set_chat(panel.id, chat)
        else:
            chat = panel.chat_id
        meta = TurnMeta(timezone=timezone, device="schedule", note=NOTE)
        try:
            events = await self._service.send(chat, panel.prompt, meta, origin="schedule")
        except TurnInProgressError:
            return "Its chat was busy, so this run did not happen."
        done = None
        async for event in events:
            if isinstance(event, TurnFailed):
                return f"The run failed: {plain_words(event.message, 120)}"
            if isinstance(event, TurnDone):
                done = event.outcome
        if done is None:
            return "The run ended without an answer."
        if done.stop == "approval_pending":
            return "It waits for your approval to go on."
        if done.stop in FAILED_STOPS:
            return f"The run stopped ({done.stop})."
        return None
