"""Real AI asks for repeating tasks (PRs 472, 473 and 474). Nothing here is scripted.

Run from `server/` of the test build:
    uv run python ../monday/repeats.py CASE [--model gpt-luna]
Like chats.py: each case starts a whole Enzo of its own, with an empty database. To make a task
due, Enzo is closed, the task's time is set to now, and Enzo is opened again: it runs late, as
after a night with the computer off. "No internet" means that no name is found, as with
the Wi-Fi off.
"""

import asyncio
import os
import signal
import sys
import time

import chats
from chats import Chat, Enzo, check, say
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

chats.OK_TO_RUN |= {"schedule_task"}


async def sql(enzo: Enzo, words: str, **values: object) -> list[tuple]:
    url = enzo.job["db"].replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            found = await conn.execute(text(words), values)
            return [tuple(r) for r in found.all()] if found.returns_rows else []
    finally:
        await engine.dispose()


async def runs(enzo: Enzo) -> list[tuple]:
    return await sql(enzo, "SELECT id, outcome, text, conversation_id FROM job_runs ORDER BY id")


async def due(enzo: Enzo, *, offline: bool = False) -> bool:
    """The task comes due once. True once its run ended, or an outage was noted."""
    before = await runs(enzo)
    await enzo.die(signal.SIGTERM)
    await sql(enzo, "UPDATE jobs SET next_run_at = now() WHERE status = 'active'")
    os.environ["MONDAY_OFFLINE"] = "yes" if offline else ""
    await enzo.open()
    end = time.monotonic() + (25 if offline else 180)
    while time.monotonic() < end:
        for (chat,) in await sql(enzo, "SELECT chat_id FROM jobs WHERE chat_id IS NOT NULL"):
            await Chat(enzo, str(chat)).yes()
        ((busy,),) = await sql(enzo, "SELECT count(*) FROM jobs WHERE running_since IS NOT NULL")
        if len(await runs(enzo)) > len(before) and not busy:
            break
        await asyncio.sleep(1)
    for (chat,) in await sql(enzo, "SELECT chat_id FROM jobs WHERE chat_id IS NOT NULL"):
        await Chat(enzo, str(chat)).rest()  # a file or command of the run asks: yes, as a person
    new = (await runs(enzo))[len(before) :]
    say("RUN   ", "no internet:" if offline else "", new[-1][1:3] if new else "no run on record")
    return bool(new)


async def task(enzo: Enzo, ask: str) -> bool:
    chat = await enzo.chat()
    await chat.turn(ask)
    await chat.rest()
    jobs = await sql(enzo, "SELECT text, repeat, max_runs FROM jobs WHERE status = 'active'")
    say("TASK  ", jobs)
    if len(jobs) != 1 or jobs[0][1] == "once":
        check(None, f"one repeating task was set: {jobs}")
        return False
    return True


async def case_outage(enzo: Enzo) -> None:
    """PR 472: four runs without internet do not end the task."""
    if not await task(enzo, "every hour, tell me one fact about san jose. 5 times"):
        return
    check(await due(enzo), "it runs with internet")
    for _ in range(4):
        await due(enzo, offline=True)
    ((status, done),) = await sql(enzo, "SELECT status, runs FROM jobs")
    check(status == "active", f"after four runs with no internet the task is {status}")
    check(done == 1, f"those runs are given back: {done} of 5 used")
    check(await due(enzo), "with internet again it runs")
    say("READ IT: the last run holds a real fact, and only one notice was about the outage")


async def case_growing(enzo: Enzo) -> None:
    """PR 473: a run late in a task's life costs no more than an early one."""
    log = enzo.folder / "log.md"
    log.write_text("day 0: started\n")
    ask = "every hour, read log.md in my enzo folder and tell me whats new since last time. 30 times"
    if not await task(enzo, ask):
        return
    for n, word in enumerate("apple river candle tiger violin rocket pepper island".split(), 1):
        with log.open("a") as f:
            f.write(f"day {n}: bought a {word}\n")
        if not await due(enzo):
            check(None, f"run {n} ended")
            return
        last = (await runs(enzo))[-1][2]
        check(word in last.lower(), f"run {n} names {word!r}: {last[:120]!r}")
    cost = await sql(
        enzo,
        "SELECT c.turn_id, sum(c.input_tokens) FROM brain_calls c JOIN jobs j "
        "ON j.chat_id = c.conversation_id GROUP BY c.turn_id ORDER BY min(c.started_at)",
    )
    used = [int(n) for _, n in cost]
    say("TOKENS per run:", used)
    check(len(used) > 5 and used[-1] < 1.6 * used[2], "the last run cost about what the third did")


async def case_silent(enzo: Enzo) -> None:
    """PR 474: a run with nothing to say never says "Done." of its own."""
    ask = "every hour, add the time as a new line to times.txt in my enzo folder. do not write any reply. 9 times"
    if not await task(enzo, ask):
        return
    for _ in range(3):
        await due(enzo)
    lines = enzo.files().get("times.txt", "").splitlines()
    check(len(lines) >= 3 or None, f"times.txt has a line per run: {lines}")
    ((status,),) = await sql(enzo, "SELECT status FROM jobs")
    check(status == "active", f"the task is {status}")
    said = [r[2] for r in await runs(enzo)]
    say("READ IT: a bare 'Done.' is only right if the AI wrote it in the chat:", said)


async def case_closing(enzo: Enzo) -> None:
    """PR 481: Enzo closed in the middle of three runs in a row does not end the task."""
    if not await task(enzo, "every hour, write 300 words about a random animal. 9 times"):
        return
    for n in range(3):
        await enzo.die(signal.SIGTERM)
        await sql(enzo, "UPDATE jobs SET next_run_at = now(), running_since = NULL")
        await enzo.open()
        for _ in range(100):
            if await sql(enzo, "SELECT 1 FROM jobs WHERE running_since IS NOT NULL"):
                break
            await asyncio.sleep(0.1)
        else:
            check(None, f"run {n + 1} was closed in the middle")
            return
        await enzo.die(signal.SIGKILL)
        await enzo.open()
    ((status,),) = await sql(enzo, "SELECT status FROM jobs")
    check(status == "active", f"after three runs cut by closing Enzo the task is {status}")


async def case_limit(enzo: Enzo) -> None:
    """PR 479: past the daily limit Enzo asks before the next call; yes goes on, no ends it."""
    os.environ["MONDAY_COUNT_PLAN"] = "yes"
    await enzo.die(signal.SIGTERM)
    await enzo.open()
    put = await enzo.http.put("/usage/limit", json={"daily_usd": 0.000001})
    say("LIMIT ", put.raise_for_status().json())
    chat = await enzo.chat()
    await chat.turn("name one red fruit")  # nothing was spent yet, so this one is answered
    await chat.rest()
    first = len(await chat.replies())
    check(first == 1, "under the limit it answers")
    for answer in (True, False):
        await chat.turn("make a file one.txt with the word uno" if answer else "name one fish")
        cards = (await chat.look())["pending_approvals"]
        check([c["tool"] for c in cards] == ["spend_more_today"], "past the limit it asks first")
        if not cards:
            return
        say("CARD  ", cards[0]["summary"])
        await enzo.http.post(f"{chat.url}/approvals/{cards[0]['id']}", json={"approved": answer})
        if answer:  # so that the rest of this job stays under it
            await enzo.http.put("/usage/limit", json={"daily_usd": 100})
        await chat.rest()
        await enzo.http.put("/usage/limit", json={"daily_usd": 0.000001})
    check(enzo.files().get("one.txt", "").lower() == "uno", "after the yes the job was done")
    check("spending limit" in (await chat.replies())[-1], "after the no it stopped and said why")


CASES = {
    "outage": case_outage, "growing": case_growing, "silent": case_silent,
    "closing": case_closing, "limit": case_limit,
}  # fmt: skip

if __name__ == "__main__":
    chats.CASES.clear()
    chats.CASES.update(CASES)
    sys.exit(asyncio.run(chats.main()))
