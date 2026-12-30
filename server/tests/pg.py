"""Real Postgres helpers for tests: fresh databases migrated with Alembic. Never mocked."""

import asyncio
import os
import uuid
from pathlib import Path

import asyncpg
from alembic.config import Config

ADMIN_URL = os.environ.get("ENZO_TEST_ADMIN_URL", "postgresql://enzo:enzo@localhost:5432/postgres")
ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
TABLES = (
    "ideas, projects, media_generations, media_limits, voice_notes, "
    "panels, library_items, workflow_notices, workflow_steps, workflow_runs, hook_events, hooks, "
    "helper_notices, helpers, "
    "chunks, note_files, note_folders, compactions, tracked_events, tracked_items, person_links, "
    "person_facts, "
    "person_aliases, people, goal_events, goal_steps, goals, job_runs, jobs, memories, approvals, "
    "turns, started_calls, tool_calls, brain_calls, messages, conversations, "
    "pending_removals"
)


def alembic_config(url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


async def _admin(sql: str) -> None:
    conn = await asyncpg.connect(ADMIN_URL)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


def create_database() -> tuple[str, str]:
    name = f"enzo_test_{uuid.uuid4().hex[:10]}"
    try:
        asyncio.run(_admin(f'CREATE DATABASE "{name}"'))
    except OSError as exc:  # fail loudly with the fix, never skip
        msg = f"Postgres is required for store tests ({ADMIN_URL}): {exc}"
        raise RuntimeError(msg) from exc
    base = ADMIN_URL.rsplit("/", 1)[0].replace("postgresql://", "postgresql+asyncpg://")
    return name, f"{base}/{name}"


def drop_database(name: str) -> None:
    asyncio.run(_admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
