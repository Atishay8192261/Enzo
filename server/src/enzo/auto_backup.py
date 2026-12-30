"""Enzo backs itself up once a day while it runs (ADR 0124).

A runner worker: when the newest automatic backup is a day old and something was said since, it
runs ``enzo backup --automatic`` as a process of its own, at low priority, so a chat never waits
for it. The last few are kept in ``~/Enzo-backups/automatic``, apart from the user's own.
``ENZO_AUTO_BACKUP=off`` turns it off.
"""

import asyncio
import contextlib
import logging
import os
import signal
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from enzo import programs
from enzo.schedule.notify import Notify
from enzo.store.schema import MessageRow
from enzo.tools.registry import plain_words

log = logging.getLogger("enzo.backup")

EVERY = timedelta(days=1)
#: Starting Enzo is not slowed down by it.
AFTER_START = timedelta(minutes=1)
#: Nothing new to back up: look again after this.
LOOK_AGAIN = timedelta(minutes=10)
#: A backup that failed is tried again after this.
RETRY = timedelta(hours=1)
#: Said once this many tries in a row failed: files that kept changing are no news.
TELL_AFTER = 2
TITLE = "Enzo: backup"
COMMAND = (sys.executable, "-P", "-m", "enzo.cli", "backup", "--automatic")


def enabled() -> bool:
    return os.environ.get("ENZO_AUTO_BACKUP", "on").lower() not in ("off", "0", "false", "no")


class AutoBackup:
    def __init__(
        self, engine: AsyncEngine, notify: Notify, *, command: tuple[str, ...] = COMMAND
    ) -> None:
        self._engine = engine
        self._notify = notify
        self._command = command
        self._look_at: datetime | None = None
        self._going: asyncio.Task[None] | None = None
        self._failed = 0

    async def recover(self, now: datetime) -> None:
        self._look_at = now + AFTER_START

    async def tick(self, now: datetime) -> None:
        if self.busy() or (self._look_at is not None and now < self._look_at):
            return
        last = _last()
        if last is not None and now < last + EVERY:
            self._look_at = last + EVERY
        elif not await self._something_new(last):  # a copy of the same would push out an older one
            self._look_at = now + LOOK_AGAIN
        else:
            self._look_at = now + RETRY  # moved on by the backup it makes
            self._going = asyncio.create_task(self._run())

    async def next_due(self) -> datetime | None:
        return None  # no reason for Enzo to stay on

    def busy(self) -> bool:
        return self._going is not None and not self._going.done()

    async def stop(self) -> None:
        if self._going is not None:
            self._going.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._going

    async def _something_new(self, last: datetime | None) -> bool:
        async with self._engine.connect() as conn:
            said = await conn.scalar(select(func.max(MessageRow.created_at)))
        return said is not None and (last is None or said > last)

    async def _run(self) -> None:
        process = await programs.start(
            *self._command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, err = await process.communicate()
        except asyncio.CancelledError:  # Enzo is closing: it leaves no half-made file behind
            with contextlib.suppress(ProcessLookupError):
                process.send_signal(signal.SIGINT)
            await process.wait()
            raise
        if process.returncode == 0:
            self._failed = 0
            log.info("backup.made")
            return
        self._failed += 1
        why = plain_words(err.decode(errors="replace").strip().removeprefix("✗ "), 300)
        log.warning("backup.failed", extra={"tries": self._failed, "why": why})
        if self._failed == TELL_AFTER:
            await self._notify(TITLE, f"Enzo could not back itself up. {why}")


def _last() -> datetime | None:
    from enzo.backup import automatic_folder, newest_in  # noqa: PLC0415 - the dump tools

    newest = newest_in(automatic_folder())
    return None if newest is None else datetime.fromtimestamp(newest.stat().st_mtime, UTC)
