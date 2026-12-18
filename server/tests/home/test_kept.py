"""Home's kept Google answers: a reload within a minute asks Google nothing; after it, the kept
copy shows at once while one fresh read runs; loads at the same time share one read."""

import asyncio

from enzo.home.kept import KeptAnswers


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


async def test_a_fresh_answer_is_kept_and_a_stale_one_shows_while_one_read_refreshes_it() -> None:
    clock = Clock()
    kept: KeptAnswers[int] = KeptAnswers(fresh_s=60, clock=clock)
    reads: list[int] = []
    gate = asyncio.Event()

    async def read() -> int:
        reads.append(1)
        if len(reads) > 1:
            await gate.wait()  # the background read is slow
        return len(reads)

    assert await kept.get("inbox", read) == 1
    clock.now = 59
    assert await kept.get("inbox", read) == 1
    assert len(reads) == 1  # fresh: Google was not asked again

    clock.now = 61
    assert await kept.get("inbox", read) == 1  # stale: the kept copy, at once
    assert await kept.get("inbox", read) == 1  # the read already running is not started again
    await asyncio.sleep(0)
    assert len(reads) == 2
    gate.set()
    for _ in range(3):
        await asyncio.sleep(0)
    assert await kept.get("inbox", read) == 2  # the fresh answer, kept from now


async def test_loads_at_the_same_time_share_one_read_and_forget_drops_everything() -> None:
    kept: KeptAnswers[str] = KeptAnswers()
    reads = 0

    async def read() -> str:
        nonlocal reads
        reads += 1
        await asyncio.sleep(0.01)
        return "rows"

    assert await asyncio.gather(*(kept.get("calendar", read) for _ in range(5))) == ["rows"] * 5
    assert reads == 1
    kept.forget()
    assert await kept.get("calendar", read) == "rows"
    assert reads == 2
