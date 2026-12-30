"""Shared fixtures: one real, migrated Postgres database per test session."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator

import pytest
from alembic import command

from enzo.accounts import vault
from enzo.store.repository import Store
from tests.pg import TABLES, alembic_config, create_database, drop_database

# A gateway started by a test never downloads the embedding model (ADR 0030): tests that need
# search by meaning give it a fake embedder, or the real model from ENZO_TEST_MODEL_DIR.
os.environ.setdefault("ENZO_EMBEDDINGS", "off")
# Nor asks PyPI for a newer Enzo (ADR 0054): update tests turn it on against a fake index.
os.environ.setdefault("ENZO_UPDATE_CHECK", "off")
# Nor backs itself up into the real ~/Enzo-backups (ADR 0124).
os.environ.setdefault("ENZO_AUTO_BACKUP", "off")


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    name, url = create_database()
    try:
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        drop_database(name)


async def _settled() -> None:
    """What a test started has written its last line. A reply's stream ends a moment before its
    turn does, and emptying the tables under that last write is a deadlock (seen in CI)."""
    left = asyncio.all_tasks() - {asyncio.current_task()}
    if left:
        await asyncio.wait(left, timeout=1)


@pytest.fixture
async def store(database_url: str) -> AsyncIterator[Store]:
    s = Store.from_url(database_url)
    try:
        yield s
    finally:
        await _settled()
        async with s.engine.begin() as conn:
            await conn.exec_driver_sql(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
        await s.close()


@pytest.fixture(autouse=True)
def _vault_secrets_forgotten() -> Iterator[None]:
    """A value one test stored in a vault is not redacted from a later test's log."""
    yield
    vault.forget_known()


@pytest.fixture(autouse=True)
def _no_gh_of_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gateway in a test never finds the developer's own ``gh`` and GitHub sign-in (ADR 0132)."""
    monkeypatch.setattr("enzo.gateway.app.gh_tools", list)
