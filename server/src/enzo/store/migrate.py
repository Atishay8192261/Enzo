"""Bring a database to the latest schema, from the migrations shipped inside the package.

An installed Enzo has no ``alembic.ini``: the gateway migrates on every start, so ``enzo update``
needs no separate step.
"""

import asyncio
import logging
from importlib import resources

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from enzo.store import vectors
from enzo.store.reach import plainly

log = logging.getLogger("enzo.database")


def upgrade(url: str) -> None:
    """Run every migration not yet applied, then add vectors to a database made without them
    once pgvector may be used (``enzo.store.vectors``). Synchronous: call it before the event
    loop starts."""
    config = Config()
    config.set_main_option("script_location", str(resources.files("enzo") / "migrations"))
    # Alembic's options are configparser values: "%" starts an interpolation there, and a URL
    # rendered by SQLAlchemy escapes the bundled server's socket path (host=%2F...).
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    with plainly(url):  # a wrong ENZO_DATABASE_URL is said in words, not a traceback
        command.upgrade(config, "head")
        asyncio.run(_add_vectors(url))


async def _add_vectors(url: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.begin() as conn:
            if await vectors.add_when_allowed(conn):
                log.info("database.vectors_added")
    finally:
        await engine.dispose()
