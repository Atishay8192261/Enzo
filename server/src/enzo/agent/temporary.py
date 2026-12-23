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
        # A chat deleted forever whose folder could not be removed then (a full or read-only
        # disk): its folder goes now.
        if self.stored is not None:
            await sweep_context(self.store, self.stored, now)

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
    they held. Returns how many images were forgotten.

    The chats are already gone from the database, so a file that can't be removed never undoes
    that: it is logged (counts and the error's kind, never a name or a chat's text), and a
    chat's folder is removed at the next start (``sweep_context``)."""
    left = 0
    for chat in gone:
        if stored is not None:
            left += await asyncio.to_thread(_remove, stored / str(chat))
    forgotten = 0
    if images is not None and loose:
        forgotten, failed = await asyncio.to_thread(_forget, images, loose, now - FRESH)
        left += failed
    if left:
        log.warning("chats.files_left", extra={"chats": len(gone), "files": left})
    return forgotten


#: A folder is never swept while this new: its chat may be on its way to the database.
SWEEP_QUIET = timedelta(hours=1)
#: In the long-text folder: the id of the database whose chats it holds (see ``sweep_context``).
DATABASE_ID = ".database-id"


async def sweep_context(store: Store, stored: Path, now: datetime) -> int:
    """Remove the long-text folders whose chat no longer exists. Returns how many went.

    Only a folder named exactly as a chat id is a candidate, and only one unchanged for
    ``SWEEP_QUIET``. The folders are listed before the database is asked, and a chat's row is
    written before its first long text, so a chat being made, open, in the trash or temporary
    always has its row by then and keeps its folder.

    It runs only beside its own database: the folder keeps that database's id in a file. Enzo
    started on another database, a new empty one, or one from before this check sweeps nothing,
    so their missing chats never cost the first database its long texts."""
    if not await _same_database(store, stored):
        return 0
    cutoff = (now - SWEEP_QUIET).timestamp()
    candidates = await asyncio.to_thread(_quiet_chat_folders, stored, cutoff)
    if not candidates:
        return 0
    alive = await store.existing_chats(list(candidates))
    orphans = [candidates[c] for c in candidates if c not in alive]
    left = sum([await asyncio.to_thread(_remove, folder) for folder in orphans])
    if orphans:
        log.info("chats.folders_swept", extra={"folders": len(orphans), "files": left})
    return len(orphans)


async def _same_database(store: Store, stored: Path) -> bool:
    """Whether this folder and this database belong together, and the database has chats.

    No id file yet (a new install, or the first start with this check): mark the folder with
    the database's id, only if all its chat folders are this database's, and sweep nothing
    this time. A file that names another id, or a database
    that has none, is left as it is: no start sweeps until both say the same."""
    marker = stored / DATABASE_ID
    try:
        marked = await asyncio.to_thread(marker.read_text, encoding="utf-8")
    except FileNotFoundError:
        # Mark it only when every chat folder in it belongs to this database: an unmarked folder
        # beside another database would otherwise be marked as its own and swept at the next
        # start. A folder that can't be matched is never swept: it only costs disk space.
        named = await asyncio.to_thread(_quiet_chat_folders, stored, float("inf"))
        if set(named) - await store.existing_chats(list(named)):
            log.warning("chats.sweep_skipped", extra={"reason": "folder not from this database"})
            return False
        await asyncio.to_thread(_mark, stored, await store.database_id())
        log.info("chats.sweep_marked")
        return False
    except OSError:
        return False
    mine = await store.database_id_if_made()
    if mine is None:
        await store.database_id()  # from now on, backups carry it
    if mine is None or marked.strip() != str(mine):
        log.warning("chats.sweep_skipped", extra={"reason": "another database"})
        return False
    return await store.has_chats()


def _mark(stored: Path, database: uuid.UUID) -> None:
    """Write the database's id into the folder, made now if it isn't there yet, so the folder
    is marked by the database that first used it."""
    stored.mkdir(parents=True, exist_ok=True)
    marker = stored / DATABASE_ID
    if not marker.is_symlink():
        marker.write_text(str(database), encoding="utf-8")


def _quiet_chat_folders(stored: Path, cutoff: float) -> dict[uuid.UUID, Path]:
    found: dict[uuid.UUID, Path] = {}
    if not stored.is_dir():
        return found
    for entry in stored.iterdir():
        try:
            chat = uuid.UUID(entry.name)
        except ValueError:
            continue
        if str(chat) != entry.name or entry.is_symlink() or not entry.is_dir():
            continue
        try:
            newest = max([entry.stat().st_mtime, *(f.stat().st_mtime for f in entry.iterdir())])
        except OSError:
            continue
        if newest < cutoff:
            found[chat] = entry
    return found


def _remove(folder: Path) -> int:
    """Remove a folder and what is in it; how many entries could not be removed."""
    failed = 0

    def count(*_: object) -> None:
        nonlocal failed
        failed += 1

    if folder.exists() or folder.is_symlink():
        shutil.rmtree(folder, onexc=count)
    return failed


def _forget(images: ImageStore, loose: set[str], fresh: datetime) -> tuple[int, int]:
    """Forget the images no chat holds now, except one kept again since ``fresh``. Returns how
    many were forgotten, and how many could not be (a file that would not go)."""
    forgotten = failed = 0
    for i in sorted(loose):
        try:
            if not images.kept_since(i, fresh):
                forgotten += images.forget(i)
        except OSError:
            failed += 1
    return forgotten, failed
