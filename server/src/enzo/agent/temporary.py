"""Temporary chats (EZ-09, ADR 0065): Enzo learns nothing from one, never finds it again, and
deletes it some days after its last message."""

import asyncio
import logging
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from enzo.images.store import ImageStore
from enzo.store.repository import Store

log = logging.getLogger("enzo.temporary")

#: How long a temporary chat is kept after its last message (Atishay's call; the brief's 7).
TEMPORARY_DAYS = 7
#: An image kept again this recently is left alone: it may be attached in another chat, not sent.
FRESH = timedelta(days=1)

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
    last message, with their stored long texts and the images no other chat holds."""

    def __init__(
        self,
        store: Store,
        stored: Path | None,
        days: int = TEMPORARY_DAYS,
        *,
        images: ImageStore | None = None,
    ) -> None:
        self.store = store
        self.stored = stored
        self.images = images
        self.keep_for = timedelta(days=days)

    async def recover(self, now: datetime) -> None:
        await self.tick(now)  # what expired while Enzo was off goes now

    async def tick(self, now: datetime) -> None:
        gone, loose = await self.store.expire_temporary(now - self.keep_for)
        forgotten = await forget_files(gone, loose, stored=self.stored, images=self.images, now=now)
        if gone:
            log.info("temporary.deleted", extra={"chats": len(gone), "images": forgotten})

    async def next_due(self) -> datetime | None:
        oldest = await self.store.oldest_temporary()
        return None if oldest is None else oldest + self.keep_for

    def busy(self) -> bool:
        return False


async def forget_files(
    gone: list[uuid.UUID],
    loose: set[str],
    *,
    stored: Path | None,
    images: ImageStore | None,
    now: datetime,
) -> int:
    """What deleted chats kept on disk: their long texts (one folder each) and the images only
    they held. Returns how many images were forgotten."""
    for chat in gone:
        if stored is not None:
            shutil.rmtree(stored / str(chat), ignore_errors=True)
    if images is None or not loose:
        return 0
    return await asyncio.to_thread(_forget, images, loose, now - FRESH)


def _forget(images: ImageStore, loose: set[str], fresh: datetime) -> int:
    """Forget the images no chat holds now, except one kept again since ``fresh``."""
    return sum(images.forget(i) for i in sorted(loose) if not images.kept_since(i, fresh))
