"""A database made while pgvector was off (the bundled Postgres had no portable build, ADR 0016):
no extension, no vectors, Enzo finds things by their words; vectors come once it may use them."""

import asyncio
from pathlib import Path

import asyncpg
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import create_async_engine

from enzo.memory import Memory
from enzo.semantic import SemanticIndex, status_line
from enzo.store.migrate import upgrade
from enzo.store.repository import Store
from enzo.store.schema import Base
from tests.pg import ADMIN_URL, create_database, drop_database
from tests.semantic.embedders import ConceptEmbedder


async def admin(sql: str) -> None:
    conn = await asyncpg.connect(ADMIN_URL)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


async def catalog(url: str) -> tuple[bool, bool]:
    """(the vector extension exists, chunks has an embedding column)."""
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            extension = await conn.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
            column = await conn.scalar(
                text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = 'chunks' AND column_name = 'embedding')"
                )
            )
            return bool(extension), bool(column)
    finally:
        await engine.dispose()


async def schema_diff(url: str) -> list[object]:
    engine = create_async_engine(url)

    def diff(conn: Connection) -> list[object]:
        return list(compare_metadata(MigrationContext.configure(conn), Base.metadata))

    try:
        async with engine.connect() as conn:
            return await conn.run_sync(diff)
    finally:
        await engine.dispose()


@pytest.fixture
def database() -> object:
    name, url = create_database()
    try:
        yield name, url
    finally:
        drop_database(name)


async def test_without_pgvector_memories_are_found_by_words_and_by_meaning_once_it_is_back(
    database: tuple[str, str], tmp_path: Path
) -> None:
    name, url = database
    # What the bundled server says when Enzo's portable pgvector is not in place (set per
    # database here, so other test runs on this server are not touched).
    await admin(f"ALTER DATABASE \"{name}\" SET enzo.pgvector = 'off'")
    await asyncio.to_thread(upgrade, url)
    assert await catalog(url) == (False, False)  # pgvector's library was never loaded

    store = Store.from_url(url)
    try:
        embedder = ConceptEmbedder()
        index = SemanticIndex(store.engine, embedder)
        memory = Memory(store.engine, tmp_path / "Enzo", index=index)
        await memory.remember("Allergic to shellfish.", kind="about")
        await index.sync()
        assert [f.text for f in await memory.search("any shellfish allergy?")] == [
            "Allergic to shellfish."
        ]
        assert await memory.recall("Can I have shrimp scampi tonight?") == []  # needs meaning
        assert embedder.batches == []  # nothing embedded for vectors that could not be kept
        assert not index.by_meaning
        status = await index.status()
        assert status.state == "no_vectors"
        assert "cannot compare meanings yet" in status_line(status)
        # The model is not even fetched: its vectors could not be kept.
        waiting = ConceptEmbedder(ready=False)
        await SemanticIndex(store.engine, waiting)._prepare()
        assert waiting.prepared == 0
    finally:
        await store.close()

    # A later start, with Enzo's build in place: the setting is gone, vectors are added.
    await admin(f'ALTER DATABASE "{name}" RESET enzo.pgvector')
    await asyncio.to_thread(upgrade, url)
    assert await catalog(url) == (True, True)
    assert await schema_diff(url) == []  # the same schema as a database that had them at once

    store = Store.from_url(url)
    try:
        index = SemanticIndex(store.engine, ConceptEmbedder())
        memory = Memory(store.engine, tmp_path / "Enzo", index=index)
        await index.sync()  # the memory kept meanwhile is embedded like any other
        recalled = await memory.recall("Can I have shrimp scampi tonight?")
        assert [f.text for f in recalled] == ["Allergic to shellfish."]
        assert (await index.status()).state == "ready"
    finally:
        await store.close()


async def test_a_database_with_vectors_stops_using_them_when_the_server_says_off(
    database: tuple[str, str], tmp_path: Path
) -> None:
    """After `enzo update` offline, the new release's build is not in place yet: vectors made
    before stay, but nothing reads them (the library is gone; reading would only fail)."""
    name, url = database
    await asyncio.to_thread(upgrade, url)
    await admin(f"ALTER DATABASE \"{name}\" SET enzo.pgvector = 'off'")
    await asyncio.to_thread(upgrade, url)  # nothing to add, nothing removed
    assert await catalog(url) == (True, True)
    store = Store.from_url(url)
    try:
        embedder = ConceptEmbedder()
        index = SemanticIndex(store.engine, embedder)
        memory = Memory(store.engine, tmp_path / "Enzo", index=index)
        await memory.remember("Allergic to shellfish.", kind="about")
        assert await memory.recall("Can I have shrimp scampi tonight?") == []
        assert embedder.batches == []
        assert (await index.status()).state == "no_vectors"
    finally:
        await store.close()
