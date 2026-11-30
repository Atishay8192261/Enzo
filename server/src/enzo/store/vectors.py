"""Whether a database can compare vectors (pgvector), and adding them once it can (ADR 0030).

A bundled Postgres without Enzo's portable pgvector build says ``enzo.pgvector = off``
(``enzo.bundled_vector``): its ``chunks`` table is made without the ``embedding`` column, and
search by meaning stays off (Enzo finds things by their words). On a later start with the build
in place, :func:`add_when_allowed` creates the extension and the column; the chunks already
there are then embedded like any others.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

#: The server (or this database) has not said pgvector must stay off.
ALLOWED = "current_setting('enzo.pgvector', true) IS DISTINCT FROM 'off'"
HAS_COLUMN = (
    "EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass('chunks') "
    "AND attname = 'embedding' AND NOT attisdropped)"
)


async def usable(conn: AsyncConnection) -> bool:
    """Vectors may be stored and compared here (reads the catalog only: pgvector's library is
    never loaded by asking)."""
    return bool(await conn.scalar(text(f"SELECT {ALLOWED} AND {HAS_COLUMN}")))


async def add_when_allowed(conn: AsyncConnection) -> bool:
    """``chunks`` made while pgvector was off gets its vectors once it is allowed. True when it
    did just now."""
    missing = await conn.scalar(
        text(f"SELECT {ALLOWED} AND to_regclass('chunks') IS NOT NULL AND NOT {HAS_COLUMN}")
    )
    if not missing:
        return False
    await conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
    await conn.exec_driver_sql("ALTER TABLE chunks ADD COLUMN IF NOT EXISTS embedding vector")
    return True
