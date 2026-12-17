"""Temporary chats (EZ-09, ADR 0065): Enzo learns nothing from one, never finds it again, and
deletes it some days after its last message."""

import logging
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from enzo.store.repository import Store

log = logging.getLogger("enzo.temporary")

#: How long a temporary chat is kept after its last message (Atishay's call; the brief's 7).
TEMPORARY_DAYS = 7

#: Tools a temporary chat is never offered: what would keep something from it (memories, people,
#: goals, ideas, playbooks) or outlast it (helpers, workflows, schedules, reminders, watches, the
#: daily brief, the Library). Reading all of these still works. A test fails if a name here stops
#: existing, so a renamed tool is never quietly let back in.
TEMPORARY_NEVER = frozenset(
    {
        "remember",
        "forget",
        "note_person",
        "forget_person",
        "track_item",
        "save_action_items",
        "close_tracked_item",
        "remind_birthday",
        "create_goal",
        "record_goal_progress",
        "close_goal",
        "keep_idea",
        "close_idea",
        "save_playbook",
        "delegate",
        "run_workflow",
        "schedule_task",
        "remind",
        "watch",
        "enable_watch",
        "set_daily_brief",
        "set_draft_replies",
        "keep_in_library",
        "make_panel",
    }
)

#: For the brain, with every message in a temporary chat.
TEMPORARY_NOTE = (
    "This is a temporary chat: the user asked Enzo not to remember it. Nothing from it is saved "
    "to memory, People, goals or ideas, nothing is scheduled from it, and it is deleted "
    f"{TEMPORARY_DAYS} days after its last message. If asked to remember something or to do "
    "something later, say plainly that you can't in a temporary chat and that /keep (web: Keep "
    "this chat) makes it an ordinary chat. You still know what you knew before this chat."
)


class TemporaryChats:
    """A runner worker (ADR 0021) that deletes temporary chats ``TEMPORARY_DAYS`` after their
    last message, with their stored long texts."""

    def __init__(self, store: Store, stored: Path | None, days: int = TEMPORARY_DAYS) -> None:
        self.store = store
        self.stored = stored
        self.keep_for = timedelta(days=days)

    async def recover(self, now: datetime) -> None:
        await self.tick(now)  # what expired while Enzo was off goes now

    async def tick(self, now: datetime) -> None:
        gone = await self.store.delete_temporary(now - self.keep_for)
        for chat in gone:
            if self.stored is not None:
                shutil.rmtree(self.stored / str(chat), ignore_errors=True)
        if gone:
            log.info("temporary.deleted", extra={"chats": len(gone)})

    async def next_due(self) -> datetime | None:
        oldest = await self.store.oldest_temporary()
        return None if oldest is None else oldest + self.keep_for

    def busy(self) -> bool:
        return False
