"""A Mac stays awake while Enzo works, and sleeps as usual after (ADR 0126).

macOS's own ``caffeinate`` holds it: ``-i`` stops only the sleep that comes from nobody using the
computer (the screen still turns off, and a closed lid still sleeps), ``-w`` ends the hold when
Enzo's process ends, also when Enzo is killed.
"""

import asyncio
import contextlib
import logging
import os
import sys
from collections.abc import Callable, Sequence

from enzo import programs

log = logging.getLogger(__name__)

EVERY_S = 5.0
CAFFEINATE = ("/usr/bin/caffeinate", "-i", "-w", str(os.getpid()))


class Awake:
    def __init__(
        self,
        working: Callable[[], bool],
        *,
        command: Sequence[str] | None = CAFFEINATE if sys.platform == "darwin" else None,
        every_s: float = EVERY_S,
    ) -> None:
        self._working = working
        #: None: this computer has no such command, and nothing is held.
        self._command = command
        self._every = every_s
        self._held: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._command:
            self._task = asyncio.create_task(self._watch(self._command))

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        await self._let_go()

    async def _watch(self, command: Sequence[str]) -> None:
        while True:
            if self._working():
                if self._held is None or self._held.returncode is not None:
                    try:
                        self._held = await programs.start(*command)
                    except OSError:  # the work goes on all the same
                        log.warning("awake.failed", exc_info=True)
                        return
                    log.info("awake.held")
            else:
                await self._let_go()
            await asyncio.sleep(self._every)

    async def _let_go(self) -> None:
        held, self._held = self._held, None
        if held is None:
            return
        with contextlib.suppress(ProcessLookupError):
            held.terminate()
        await held.wait()
        log.info("awake.let_go")
