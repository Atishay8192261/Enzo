"""What one command may use up (ADR 0118): a quarter of the memory, and never the last of the disk.

Neither Landlock nor Seatbelt limits this, so Enzo adds up the command's processes every second.
On Linux a full memory takes the command first anyway (``oom_score_adj``), never Enzo.
"""

import asyncio
import contextlib
import shutil
from collections.abc import Iterable
from pathlib import Path

import psutil

from enzo.boxes import keeper

GB = 1024**3
LOOK_S = 1.0
#: The disk is nearly full below this, and it counts as the command's doing once it took so much.
LEAST_FREE = GB
MOST_TAKEN = GB // 5


def most_memory() -> int:
    return max(GB, psutil.virtual_memory().total // 4)


async def took_too_much(keeper_pid: int, mark: str, folder: Path) -> str:
    """Waits until the command under ``keeper_pid`` uses too much; why it must be stopped."""
    most, before = most_memory(), _free(folder)
    while True:
        await asyncio.sleep(LOOK_S)
        if await asyncio.to_thread(memory_of, keeper_pid, mark, most) > most:
            return f"it used more than {most / GB:.0f} GB of memory"
        free = _free(folder)
        if free < LEAST_FREE and before - free > MOST_TAKEN:
            return "it had nearly filled the disk"


def _free(folder: Path) -> int:
    """What is free on the folder's disk, also once the folder itself is gone."""
    while not folder.exists():
        folder = folder.parent
    return shutil.disk_usage(folder).free


def memory_of(keeper_pid: int, mark: str, most: int) -> int:
    """The memory of everything the command started. Memory that programs share is counted once
    for each of them, which is quick, and exactly only when that sum is past ``most``."""
    found: dict[int, psutil.Process] = {}
    with contextlib.suppress(psutil.Error):
        found = {p.pid: p for p in psutil.Process(keeper_pid).children(recursive=True)}
    if not keeper.LINUX:  # one that left the group is no child of the keeper there
        for pid in keeper.marked(mark):
            with contextlib.suppress(psutil.Error):
                found[pid] = psutil.Process(pid)
    used = _sum(found.values(), exact=False)
    return used if used <= most else _sum(found.values(), exact=True)


def _sum(processes: Iterable[psutil.Process], *, exact: bool) -> int:
    total = 0
    for process in processes:
        with contextlib.suppress(psutil.Error):  # gone since
            if exact:
                full = process.memory_full_info()
                total += getattr(full, "pss", full.uss)
            else:
                total += process.memory_info().rss
    return total
