import asyncio
import json
import logging
import uuid

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import create_async_engine

from enzo.store.schema import Base
from tests.pg import alembic_config, create_database, drop_database


def test_migrations_upgrade_downgrade_and_upgrade_again() -> None:
    name, url = create_database()
    try:
        cfg = alembic_config(url)
        command.upgrade(cfg, "head")
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
    finally:
        drop_database(name)


async def test_models_and_migrations_describe_the_same_schema(database_url: str) -> None:
    engine = create_async_engine(database_url)

    def diff(conn: Connection) -> list[object]:
        return list(compare_metadata(MigrationContext.configure(conn), Base.metadata))

    try:
        async with engine.connect() as conn:
            assert await conn.run_sync(diff) == []
    finally:
        await engine.dispose()


def test_running_migrations_keeps_enzo_logging_alive() -> None:
    """Regression: Alembic's logging setup disabled every existing logger, silencing Enzo's logs."""
    probe = logging.getLogger("enzo.probe")
    name, url = create_database()
    try:
        command.upgrade(alembic_config(url), "head")
    finally:
        drop_database(name)
    assert not probe.disabled


def test_an_action_approved_before_the_record_existed_is_not_called_undone() -> None:
    """0044: before it, a crash left no trace of whether an approved call had run."""
    name, url = create_database()
    chat, moved_on = uuid.uuid4(), uuid.uuid4()
    call = {"role": "assistant", "parts": [{"type": "tool_call", "id": "c1", "name": "send"}]}
    user = {"role": "user", "parts": [{"type": "text", "text": "never mind"}]}

    async def fill() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as conn:
                for c, bodies in ((chat, [call]), (moved_on, [call, user])):
                    await conn.execute(
                        text("INSERT INTO conversations (id, kind) VALUES (:c, 'main')"), {"c": c}
                    )
                    for seq, body in enumerate(bodies):
                        await conn.execute(
                            text(
                                "INSERT INTO messages (conversation_id, seq, role, body) "
                                "VALUES (:c, :s, :r, cast(:b AS jsonb))"
                            ),
                            {"c": c, "s": seq, "r": body["role"], "b": json.dumps(body)},
                        )
                    await conn.execute(
                        text(
                            "INSERT INTO approvals (conversation_id, id, tool, arguments, call_id, "
                            "summary, approved) VALUES (:c, 'a1', 'send', '{}', 'c1', 'Send', true)"
                        ),
                        {"c": c},
                    )
        finally:
            await engine.dispose()

    async def started() -> list[tuple[object, ...]]:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(
                    text("SELECT conversation_id, call_id, approval_id, words FROM started_calls")
                )
                return [tuple(r) for r in rows]
        finally:
            await engine.dispose()

    try:
        cfg = alembic_config(url)
        command.upgrade(cfg, "0043")
        asyncio.run(fill())
        command.upgrade(cfg, "head")
        assert asyncio.run(started()) == [(chat, "c1", "a1", "Send")]
    finally:
        drop_database(name)
