"""An update from the released Enzo, with things in its database: nothing may be lost.

``seed``: run with the old Enzo's Python; it starts its own gateway and saves a chat, memories, a
person and a repeating task. ``check``: run with the new Enzo's Python over the same folders.

Run with ENZO_VAULT_KEY set, and for ``check`` ENZO_RELEASE_BASE and VERSION.
"""

import asyncio
import os
import sys
import tarfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text

from enzo import bundled_db, launcher
from enzo.brain import Message
from enzo.memory import Memory
from enzo.paths import data_dir, state_dir
from enzo.people import People
from enzo.people.store import NewFact
from enzo.schedule import Schedule
from enzo.store.repository import Store

PORT = int(os.environ.get("ENZO_PORT", "8787"))
ASKED, ANSWER = "When does Nora land?", "Friday at 6:40pm, gate B12."
ALLERGY, PLAIN = "Allergic to peanuts.", "The bike is green."


def opened() -> tuple[str, Store]:
    url = bundled_db.url_for_command(data_dir(), create=False)
    assert url is not None
    return url, Store.from_url(url)


async def seed() -> None:
    _, store = opened()
    notes = Path.home() / "Enzo"
    try:
        chat = await store.create_conversation(title="Nora")
        await store.save_turn(
            chat, messages=[Message.user(ASKED), Message.assistant(ANSWER)]
        )
        memory = Memory(store.engine, notes)
        await memory.remember(ALLERGY, kind="fact")
        await memory.remember(PLAIN, kind="fact")
        fact = NewFact("food", "Allergic to shellfish.")
        await People(store.engine, notes).note(name="Dana", facts=[fact])
        at = datetime.now(UTC) + timedelta(days=1)
        await Schedule(store.engine).schedule_task(
            "Say good morning.", at=at, timezone="UTC", repeat="daily", max_runs=30
        )
        print("seeded:", await counts(store))
    finally:
        await store.close()


async def counts(store: Store) -> dict[str, int]:
    tables = ("conversations", "messages", "memories", "people", "person_facts", "jobs")
    async with store.engine.connect() as conn:
        return {
            t: await conn.scalar(text(f"SELECT count(*) FROM {t}")) or 0 for t in tables
        }


async def check() -> None:
    _, store = opened()
    try:
        async with store.engine.connect() as conn:

            async def all_of(sql: str) -> list[tuple[object, ...]]:
                return [tuple(r) for r in (await conn.execute(text(sql))).all()]

            chats = await all_of("SELECT id FROM conversations WHERE title = 'Nora'")
            memories = dict(await all_of("SELECT text, always FROM memories"))
            facts = await all_of("SELECT text, safety FROM person_facts")
            jobs = await all_of(
                "SELECT text, status FROM jobs WHERE text = 'Say good morning.'"
            )
            version = await all_of("SELECT version_num FROM alembic_version")
        print("after:", version, memories, facts, jobs, await counts(store))
        assert len(chats) == 1
        said = [m.text for m in await store.history(chats[0][0])]  # type: ignore[arg-type]
        assert said == [ASKED, ANSWER], said
        assert memories == {ALLERGY: "safety", PLAIN: None}, (
            "the allergy always comes along"
        )
        assert facts == [("Allergic to shellfish.", True)]
        assert jobs == [("Say good morning.", "active")]
        made = sorted(
            (Path.home() / "Enzo-backups" / "before-updates").glob("enzo-*.tar.gz")
        )
        assert len(made) == 1, made
        with tarfile.open(made[0]) as backup:
            print("backed up first:", made[0].name, backup.getnames()[:4])
    finally:
        await store.close()


def main(mode: str) -> None:
    state = state_dir()
    launcher.attach(state, PORT)
    try:
        running = launcher.health(PORT)
        assert running is not None
        print(mode, "on Enzo", running["version"])
        if mode == "check":
            assert running["version"] == os.environ["VERSION"], "wrong gateway"
        asyncio.run(seed() if mode == "seed" else check())
    finally:
        launcher.release(state)
    time.sleep(1)
    for _ in range(60):  # it finishes what it does before it stops
        if launcher.health(PORT) is None:
            break
        time.sleep(1)
    assert launcher.health(PORT) is None, (
        "gateway still running after the last app closed"
    )
    print(mode, "ok")


if __name__ == "__main__":
    main(sys.argv[1])
