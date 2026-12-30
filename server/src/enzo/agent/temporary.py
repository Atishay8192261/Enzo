"""Temporary chats (EZ-09, ADR 0065): Enzo learns nothing from one, never finds it again, and
deletes it some days after its last message."""

import asyncio
import logging
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from enzo.images.store import ImageStore
from enzo.store.repository import Store

log = logging.getLogger("enzo.temporary")

#: How long a temporary chat is kept after its last message (Atishay's call; the brief's 7).
TEMPORARY_DAYS = 7
#: An image kept again this recently is left alone: it may be attached in another chat, not sent.
FRESH = timedelta(days=1)
#: After a failed removal, the next try waits this long, doubling each time up to RETRY_MOST.
RETRY_FIRST = timedelta(minutes=1)
RETRY_MOST = timedelta(days=1)


def retry_after(attempts: int) -> timedelta:
    """How long to wait after the ``attempts``-th failed try (1 is the first)."""
    doubled: timedelta = RETRY_FIRST * (1 << min(max(attempts - 1, 0), 20))
    return min(doubled, RETRY_MOST)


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
        "have_read",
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
        await self.tick(now)  # what expired while Enzo was off goes now, and what was left

    async def tick(self, now: datetime) -> None:
        gone, _loose = await self.store.expire_temporary(now - self.keep_for)
        removed, _left = await remove_pending(
            self.store, stored=self.stored, images=self.images, now=now
        )
        if gone:
            log.info("temporary.deleted", extra={"chats": len(gone), "files": removed})

    async def next_due(self) -> datetime | None:
        oldest = await self.store.oldest_temporary()
        return None if oldest is None else oldest + self.keep_for

    def busy(self) -> bool:
        return False


async def remove_pending(
    store: Store, *, stored: Path | None, images: ImageStore | None, now: datetime
) -> tuple[int, int]:
    """Remove what deleted chats left on disk, as listed with their delete (ADR 0018): a chat's
    long-text folder and the images only deleted chats held. Returns how many went and how many
    are still listed.

    Only entries that are due are looked at: a picture kept again recently waits until it is no
    longer fresh, and a failed try waits longer after each failure (``retry_after``), so the
    runner's tick never searches all chat text for the same picture all day. Each entry is
    checked again first: a folder only while its chat is not in this database, an image only
    while nothing here holds it. A file that won't go keeps its entry for its next try, and is
    logged by count only, never by name or text. Nothing that is not listed is ever
    removed, so a database that is not the folder's own can't cost it a live chat's files."""
    removed = left = failed = 0
    for entry, kind, target, attempts in await store.pending_removals(now):
        if kind == "image" and images is not None:
            kept = await asyncio.to_thread(images.kept_at, target)
            if kept is not None and kept > now - FRESH:  # before the costly search for it
                await store.removal_wait(entry, kept + FRESH)
                left += 1
                continue
        if not await store.removal_still_needed(kind, target):
            await store.removal_done(entry)  # a chat restored, or an image used again
            continue
        if kind == "folder":
            if stored is None:
                left += 1
                continue
            outcome = await asyncio.to_thread(_remove_chat, stored, target)
        else:
            if images is None:
                left += 1
                continue
            outcome = await asyncio.to_thread(_forget_one, images, target, now - FRESH)
        if outcome == "done":
            await store.removal_done(entry)
            removed += 1
            continue
        left += 1
        if outcome == "later":  # kept again between the two looks
            await store.removal_wait(entry, now + FRESH)
        else:
            await store.removal_failed(entry, now + retry_after(attempts + 1))
            failed += 1
    if failed:
        log.warning("chats.files_left", extra={"files": failed})
    return removed, left


type Outcome = Literal["done", "later", "failed"]


def _remove_chat(stored: Path, target: str) -> Outcome:
    """A chat's long-text folder, by its id only: never a path from anywhere else."""
    try:
        chat = uuid.UUID(target)
    except ValueError:
        return "done"  # nothing such could be here
    return "done" if _remove(stored / str(chat)) == 0 else "failed"


def _forget_one(images: ImageStore, found: str, fresh: datetime) -> Outcome:
    """Forget an image no chat holds, unless it was kept again since ``fresh``: it may be about
    to be sent, so it stays listed and is checked again next time."""
    try:
        if images.kept_since(found, fresh):
            return "later"
        images.forget(found)
    except OSError:
        return "failed"
    return "done"


def _remove(folder: Path) -> int:
    """Remove a folder and what is in it; how many entries could not be removed."""
    failed = 0

    def count(*_: object) -> None:
        nonlocal failed
        failed += 1

    if folder.exists() or folder.is_symlink():
        shutil.rmtree(folder, onexc=count)
    return failed
