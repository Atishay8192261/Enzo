from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from sqlalchemy import Select, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.store.schema import BriefDraftAttemptRow, JobRow


class DraftStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine)

    async def current_job_id(self) -> int | None:
        async with self._sessions() as session:
            return await session.scalar(
                select(JobRow.id)
                .where(JobRow.kind == "brief", JobRow.status == "active")
                .order_by(JobRow.id.desc())
                .limit(1)
            )

    async def set_consent(self, job_id: int, subject: str, until: datetime) -> bool:
        async with self._sessions.begin() as session:
            found = await session.scalar(
                update(JobRow)
                .where(JobRow.id == job_id, JobRow.kind == "brief", JobRow.status == "active")
                .values(brief_drafts_subject=subject, brief_drafts_until=until)
                .returning(JobRow.id)
            )
            return found is not None

    async def disable(self) -> bool:
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(JobRow)
                .where(
                    JobRow.kind == "brief",
                    JobRow.status == "active",
                    JobRow.brief_drafts_subject.is_not(None),
                )
                .values(brief_drafts_subject=None, brief_drafts_until=None)
                .returning(JobRow.id)
            )
            return result.first() is not None

    async def allowed(self, job_id: int, subject: str) -> bool:
        async with self._sessions() as session:
            return await session.scalar(_allowed(job_id, subject)) is not None

    async def subject(self, job_id: int) -> str | None:
        async with self._sessions() as session:
            return await session.scalar(
                select(JobRow.brief_drafts_subject).where(
                    JobRow.id == job_id,
                    JobRow.kind == "brief",
                    JobRow.status == "active",
                    JobRow.brief_drafts_until > datetime.now(UTC),
                )
            )

    async def attempted(self, subject: str, message_id: str) -> bool:
        async with self._sessions() as session:
            return await session.get(BriefDraftAttemptRow, (subject, message_id)) is not None

    async def reserve(self, job_id: int, subject: str, message_id: str) -> bool:
        async with self._sessions.begin() as session:
            if await session.scalar(_allowed(job_id, subject).with_for_update()) is None:
                return False
            # Commit the attempt before calling Gmail. After a lost response, a retry could
            # create a duplicate because the MCP create operation has no idempotency key.
            found = await session.scalar(
                insert(BriefDraftAttemptRow)
                .values(subject=subject, message_id=message_id)
                .on_conflict_do_nothing()
                .returning(BriefDraftAttemptRow.message_id)
            )
            return found is not None

    @asynccontextmanager
    async def dispatch(self, job_id: int, subject: str) -> AsyncIterator[bool]:
        # Disabling the schedule waits for a write already in flight.
        async with self._sessions.begin() as session:
            yield await session.scalar(_allowed(job_id, subject).with_for_update()) is not None


def _allowed(job_id: int, subject: str) -> Select[int]:
    return select(JobRow.id).where(
        JobRow.id == job_id,
        JobRow.kind == "brief",
        JobRow.status == "active",
        JobRow.brief_drafts_subject == subject,
        JobRow.brief_drafts_until > datetime.now(UTC),
    )
