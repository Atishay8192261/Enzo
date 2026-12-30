"""Tells the user that a reply which waited out an outage is there (ADR 0139): by then they are
doing something else. Enzo's own work (a task, a watch, a helper) has a report of its own."""

import asyncio
import uuid

from enzo.agent.loop import TurnOutcome
from enzo.schedule.notify import LATE_TITLE, Notify

#: A shorter wait than this is a slow reply: they are still there.
LONG_S = 180.0
#: Not the chat's own words: they would be on the lock screen and stay in the computer's list of
#: notifications, also those of a temporary chat.
WORDS = "Open Enzo to read it."


class LateReply:
    """Hears each finished turn (``ConversationService.add_finished``)."""

    def __init__(self, notify: Notify) -> None:
        self._notify = notify
        self._telling: set[asyncio.Task[bool]] = set()

    def __call__(
        self, _chat: uuid.UUID, _text: str, origin: str | None, outcome: TurnOutcome
    ) -> None:
        if origin != "user" or outcome.waited_s < LONG_S or outcome.stop == "cancelled":
            return
        task = asyncio.get_running_loop().create_task(self._tell())
        self._telling.add(task)
        task.add_done_callback(self._telling.discard)

    async def _tell(self) -> bool:
        return await self._notify(LATE_TITLE, WORDS)
