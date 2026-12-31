"""A PDF from the web, read in a process of its own (ADR 0129).

Anyone can write a small PDF that takes minutes, or all the memory, to read, and a thread that
reads one cannot be stopped. So the reading is done by a process that can: it ends when its time or
memory is used up, when nobody waits for it any more, and when Enzo itself is gone.
"""

import asyncio
import contextlib
import dataclasses
import json
import os
import resource
import sys
import threading
import time
from pathlib import Path
from weakref import WeakKeyDictionary

from enzo.documents.read import DocumentError, DocumentText, pdf_text

#: Start to end. After ``ENOUGH_S`` no new page is begun, so a long PDF gives what it had time for.
SECONDS = 20.0
ENOUGH_S = 12.0
#: What the reading may use beyond the program itself.
MEMORY = 1_000_000_000
TOO_MUCH_MEMORY = 77
LOOK_S = 0.05

#: Two at a time, whoever asks. One set for each event loop: a lock belongs to one.
_turns: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


async def pdf_apart(data: bytes, name: str, *, enough: int) -> DocumentText:
    """``pdf_text``, stopped when it takes too long or too much. Raises ``DocumentError``."""
    job = {"name": name, "enough": enough, "within": ENOUGH_S, "memory": MEMORY, "cpu": SECONDS}
    async with _turns.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(2)):
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-P",
            "-m",
            "enzo.documents.apart",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={},  # it needs no key and no setting of Enzo's
            start_new_session=True,
        )
        try:
            async with asyncio.timeout(SECONDS):
                out, _ = await proc.communicate(json.dumps(job).encode() + b"\n" + data)
        except TimeoutError as exc:
            msg = f"{name} took too long to read, so Enzo stopped"
            raise DocumentError(msg) from exc
        finally:  # also when the turn was stopped
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await asyncio.shield(proc.wait())
    if proc.returncode == TOO_MUCH_MEMORY:
        msg = f"{name} needs too much memory to read, so Enzo stopped"
        raise DocumentError(msg)
    if proc.returncode != 0:
        msg = f"{name} could not be read; the file may be broken"
        raise DocumentError(msg)
    answer = json.loads(out)
    if "error" in answer:
        raise DocumentError(answer["error"])
    return DocumentText(**answer)


def _memory() -> int:
    """The bytes this process holds (on a Mac, the most it ever held)."""
    if sys.platform == "linux":  # there the most it held counts its parent's too
        return int(Path("/proc/self/statm").read_text().split()[1]) * resource.getpagesize()
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def watch_memory(limit: int) -> None:
    """End this process once it has grown by ``limit`` bytes. macOS does not hold a process to a
    memory limit, so it holds itself."""
    start = _memory()

    def look() -> None:
        while _memory() - start < limit:
            time.sleep(LOOK_S)
        os._exit(TOO_MUCH_MEMORY)

    threading.Thread(target=look, daemon=True).start()


def main() -> None:
    job = json.loads(sys.stdin.buffer.readline())
    cpu = int(job["cpu"]) + 1  # it ends by itself when Enzo is no longer there to stop it
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    watch_memory(job["memory"])
    enough = job["enough"]
    try:
        read = pdf_text(sys.stdin.buffer.read(), job["name"], enough=enough, within=job["within"])
    except DocumentError as exc:
        answer: dict[str, object] = {"error": str(exc)}
    else:
        # One character more than asked for, so that it still shows as cut.
        short = dataclasses.replace(
            read, text=read.text[: enough + 1], title=(read.title or "")[:300] or None
        )
        answer = dataclasses.asdict(short)
    sys.stdout.write(json.dumps(answer))


if __name__ == "__main__":
    main()
