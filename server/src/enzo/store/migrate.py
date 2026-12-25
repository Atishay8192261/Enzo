"""Bring a database to the latest schema, from the migrations shipped inside the package.

An installed Enzo has no ``alembic.ini``: the gateway migrates on every start, so ``enzo update``
needs no separate step.
"""

import asyncio
import logging
from importlib import resources

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from enzo.store import vectors
from enzo.store.reach import NewerDatabaseError, plainly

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
        _refuse_newer(url, config)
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


def _refuse_newer(url: str, config: Config) -> None:
    """An older Enzo opening a database a newer one changed: say so, and where the copy made
    before that update is, instead of Alembic's "Can't locate revision"."""
    current = asyncio.run(_current(url))
    if current is None:
        return
    try:
        if ScriptDirectory.from_config(config).get_revision(current) is not None:
            return
    except CommandError:
        pass
    from enzo import __version__  # noqa: PLC0415
    from enzo.backup import newest_before_update  # noqa: PLC0415 - pulls in the dump tools
    from enzo.paths import shown  # noqa: PLC0415
    from enzo.updates import INSTALL  # noqa: PLC0415

    words = (
        f"A newer Enzo changed this database, so Enzo {__version__} can't open it."
        " Nothing was changed."
    )
    copy = newest_before_update()
    if copy is not None:
        words += f" The copy Enzo made of it before that update is {shown(copy)}."
    log.error("database.newer", extra={"migration": current})
    raise NewerDatabaseError(f"{words} Update Enzo to keep using it: {INSTALL}")


async def _current(url: str) -> str | None:
    engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
    try:
        async with engine.connect() as conn:
            if await conn.scalar(text("SELECT to_regclass('public.alembic_version')")) is None:
                return None
            row = (await conn.execute(text("SELECT version_num FROM alembic_version"))).first()
            return None if row is None else str(row[0])
    finally:
        await engine.dispose()
