"""Workflow runs as records (spec §9.6, §9.2): the plan each ran, every step's input, output and
agent, and the lines about each run in the chat it reports to.

Kept in the database, so a restart knows which runs were at work and goes on from their last
finished step. A run and a step each close once: closing is a guarded update, so a stop and a
finish that race each other never both count.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from enzo.store.schema import (
    Conversation,
    MessageRow,
    WorkflowNoticeRow,
    WorkflowRunRow,
    WorkflowStepRow,
)
from enzo.workflows.definition import Inputs, Workflow

type RunStatus = Literal["running", "waiting", "done", "failed", "stopped", "interrupted"]
type StepStatus = Literal[
    "pending", "working", "waiting", "done", "failed", "stopped", "interrupted", "skipped"
]
type StartedBy = Literal["user", "enzo", "schedule"]
type NoticeKind = Literal[
    "started", "waiting", "resumed", "done", "failed", "stopped", "interrupted"
]

#: Lines the feed leaves out: they follow from something the user did.
QUIET: tuple[NoticeKind, ...] = ("started", "resumed")
OPEN_RUN: tuple[RunStatus, ...] = ("running", "waiting")
OPEN_STEP: tuple[StepStatus, ...] = ("pending", "working", "waiting")
ACTIVE_STEP: tuple[StepStatus, ...] = ("working", "waiting")


@dataclass(frozen=True, slots=True)
class Run:
    id: int
    workflow: str
    title: str
    version: int
    fingerprint: str
    definition: dict[str, Any]
    inputs: Inputs
    conversation_id: uuid.UUID | None
    started_by: StartedBy
    status: RunStatus
    result: str | None
    error: str | None
    stopped_by: str | None
    outside: bool
    restarts: int
    seen_at: datetime | None
    created_at: datetime
    finished_at: datetime | None

    @property
    def open(self) -> bool:
        return self.status in OPEN_RUN

    def plan(self) -> Workflow:
        """The plan this run follows: the definition as it was when it started."""
        return Workflow.from_spec(self.definition)


@dataclass(frozen=True, slots=True)
class Used:
    """What a step's agent used, from the ledger of its chat."""

    brains: tuple[str, ...] = ()
    models: tuple[str, ...] = ()
    calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    #: None: some call has no published price (never shown as 0).
    cost_usd: float | None = 0.0
    plan: bool = False


@dataclass(frozen=True, slots=True)
class StepRun:
    id: int
    run_id: int
    step_index: int
    item_index: int
    step: str
    title: str
    item: str | None
    status: StepStatus
    input: str | None
    output: str | None
    tools: tuple[str, ...]
    ask: tuple[str, ...]
    used: Used
    started_at: datetime | None
    finished_at: datetime | None

    @property
    def finished(self) -> bool:
        return self.status not in OPEN_STEP

    @property
    def ms(self) -> int | None:
        if self.started_at is None or self.finished_at is None:
            return None
        return round((self.finished_at - self.started_at).total_seconds() * 1000)


@dataclass(frozen=True, slots=True)
class NewStep:
    step_index: int
    item_index: int
    step: str
    title: str
    item: str | None
    tools: tuple[str, ...]
    ask: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Notice:
    """A line about a run in the chat it reports to, where it arrived."""

    run_id: int
    kind: NoticeKind
    text: str
    result: str | None
    after: int
    created_at: datetime
    #: The step a "waiting" line is about; None for every other line.
    step_id: int | None = None


class WorkflowStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def add(
        self,
        flow: Workflow,
        inputs: Inputs,
        steps: Sequence[NewStep],
        *,
        conversation_id: uuid.UUID | None,
        started_by: StartedBy,
        turn_id: str | None,
        outside: bool = False,
    ) -> Run:
        """A new run and all its steps (each item of a fan-out step is a step), at once."""
        async with self._sessions.begin() as session:
            row = WorkflowRunRow(
                workflow=flow.name,
                title=flow.title,
                version=flow.version,
                fingerprint=flow.fingerprint,
                definition=flow.spec(),
                inputs=dict(inputs),
                conversation_id=conversation_id,
                started_by=started_by,
                outside=outside,
                status="running",
                turn_id=turn_id,
            )
            session.add(row)
            await session.flush()
            session.add_all(
                WorkflowStepRow(
                    run_id=row.id,
                    step_index=s.step_index,
                    item_index=s.item_index,
                    step=s.step,
                    title=s.title,
                    item=s.item,
                    status="pending",
                    tools=list(s.tools),
                    ask=list(s.ask),
                )
                for s in steps
            )
            await session.flush()
            await session.refresh(row)
            return _run(row)

    async def get(self, run_id: int) -> Run | None:
        async with self._sessions() as session:
            row = await session.get(WorkflowRunRow, run_id)
            return _run(row) if row is not None else None

    async def open(self) -> list[Run]:
        """Runs still at work, oldest first."""
        return await self._runs(WorkflowRunRow.status.in_(OPEN_RUN))

    async def recent(self, limit: int = 20) -> list[Run]:
        """Runs at work first (oldest first), then the latest that ended."""
        at_work = await self.open()
        async with self._sessions() as session:
            rows = await session.scalars(
                select(WorkflowRunRow)
                .where(
                    WorkflowRunRow.status.not_in(OPEN_RUN),
                    # One that ended since the first look is listed once, as it was then.
                    WorkflowRunRow.id.not_in([r.id for r in at_work]),
                )
                .order_by(WorkflowRunRow.finished_at.desc().nulls_last(), WorkflowRunRow.id.desc())
                .limit(max(0, limit - len(at_work)))
            )
            return at_work + [_run(r) for r in rows]

    async def for_chat(self, conversation_id: uuid.UUID) -> list[Run]:
        """This chat's runs at work, and those that ended whose result its brain has not seen."""
        return await self._runs(
            WorkflowRunRow.conversation_id == conversation_id,
            WorkflowRunRow.status.in_(OPEN_RUN) | WorkflowRunRow.seen_at.is_(None),
        )

    async def steps(self, run_id: int) -> list[StepRun]:
        """A run's steps in plan order (a fan-out step's items in order)."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(WorkflowStepRow)
                .where(WorkflowStepRow.run_id == run_id)
                .order_by(WorkflowStepRow.step_index, WorkflowStepRow.item_index)
            )
            return [_step(r) for r in rows]

    async def step(self, step_id: int) -> StepRun | None:
        async with self._sessions() as session:
            row = await session.get(WorkflowStepRow, step_id)
            return _step(row) if row is not None else None

    async def set_input(self, step_id: int, text: str, now: datetime | None = None) -> None:
        """The brief a step is about to get, before its helper starts."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(WorkflowStepRow)
                .where(WorkflowStepRow.id == step_id, WorkflowStepRow.status == "pending")
                .values(input=text, started_at=now or datetime.now(UTC))
            )

    async def set_step_status(self, step_id: int, status: StepStatus) -> bool:
        """Pending to working, or between working and waiting; False when it already ended."""
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(WorkflowStepRow)
                .where(
                    WorkflowStepRow.id == step_id,
                    WorkflowStepRow.status.in_(OPEN_STEP),
                    WorkflowStepRow.status != status,
                )
                .values(status=status)
            )
            return bool(getattr(result, "rowcount", 0))

    async def finish_step(
        self,
        step_id: int,
        status: StepStatus,
        *,
        output: str | None,
        used: Used,
        now: datetime | None = None,
    ) -> StepRun | None:
        """Record how a step ended, once: None when it was recorded already."""
        async with self._sessions.begin() as session:
            row = await session.scalar(
                update(WorkflowStepRow)
                .where(WorkflowStepRow.id == step_id, WorkflowStepRow.status.in_(OPEN_STEP))
                .values(
                    status=status,
                    output=output,
                    brains=list(used.brains),
                    models=list(used.models),
                    calls=used.calls,
                    tool_calls=used.tool_calls,
                    input_tokens=used.input_tokens,
                    output_tokens=used.output_tokens,
                    cost_usd=None if used.cost_usd is None else Decimal(str(used.cost_usd)),
                    plan=used.plan,
                    finished_at=now or datetime.now(UTC),
                )
                .returning(WorkflowStepRow)
            )
            return _step(row) if row is not None else None

    async def skip_pending(self, run_id: int) -> int:
        """Steps that never started, of a run that ended: they will not run."""
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(WorkflowStepRow)
                .where(WorkflowStepRow.run_id == run_id, WorkflowStepRow.status == "pending")
                .values(status="skipped")
            )
            return int(getattr(result, "rowcount", 0))

    async def set_status(self, run_id: int, status: Literal["running", "waiting"]) -> bool:
        async with self._sessions.begin() as session:
            result = await session.execute(
                update(WorkflowRunRow)
                .where(
                    WorkflowRunRow.id == run_id,
                    WorkflowRunRow.status.in_(OPEN_RUN),
                    WorkflowRunRow.status != status,
                )
                .values(status=status)
            )
            return bool(getattr(result, "rowcount", 0))

    async def close(
        self,
        run_id: int,
        status: RunStatus,
        *,
        result: str | None = None,
        error: str | None = None,
        stopped_by: str | None = None,
        now: datetime | None = None,
    ) -> Run | None:
        """Close a run once: None when it was closed already (a stop and a finish raced)."""
        async with self._sessions.begin() as session:
            row = await session.scalar(
                update(WorkflowRunRow)
                .where(WorkflowRunRow.id == run_id, WorkflowRunRow.status.in_(OPEN_RUN))
                .values(
                    status=status,
                    result=result,
                    error=error,
                    stopped_by=stopped_by,
                    finished_at=now or datetime.now(UTC),
                )
                .returning(WorkflowRunRow)
            )
            return _run(row) if row is not None else None

    async def set_result(self, run_id: int, result: str) -> None:
        """A closed run's result, made after it closed (a partial report, ADR 0066)."""
        async with self._sessions.begin() as session:
            await session.execute(
                update(WorkflowRunRow).where(WorkflowRunRow.id == run_id).values(result=result)
            )

    async def restarted(self, run_id: int) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(WorkflowRunRow)
                .where(WorkflowRunRow.id == run_id)
                .values(restarts=WorkflowRunRow.restarts + 1)
            )

    async def seen(self, run_ids: Sequence[int], now: datetime | None = None) -> None:
        """The chat's brain took these results in."""
        if not run_ids:
            return
        async with self._sessions.begin() as session:
            await session.execute(
                update(WorkflowRunRow)
                .where(WorkflowRunRow.id.in_(run_ids), WorkflowRunRow.seen_at.is_(None))
                .values(seen_at=now or datetime.now(UTC))
            )

    async def notice(
        self,
        run: Run,
        kind: NoticeKind,
        text: str,
        result: str | None = None,
        *,
        step_id: int | None = None,
    ) -> Notice | None:
        """Put a line about ``run`` in the chat it reports to, after its messages so far."""
        chat = run.conversation_id
        if chat is None:  # its chat was deleted: nowhere to show it
            return None
        async with self._sessions.begin() as session:
            after = await session.scalar(
                select(func.count())
                .select_from(MessageRow)
                .where(MessageRow.conversation_id == chat)
            )
            row = WorkflowNoticeRow(
                run_id=run.id,
                conversation_id=chat,
                kind=kind,
                text=text,
                result=result,
                after=after or 0,
                step_id=step_id,
            )
            session.add(row)
            await session.flush()
            await session.refresh(row)
            return _notice(row)

    async def notices(self, conversation_id: uuid.UUID) -> list[Notice]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(WorkflowNoticeRow)
                .where(WorkflowNoticeRow.conversation_id == conversation_id)
                .order_by(WorkflowNoticeRow.id)
            )
            return [_notice(r) for r in rows]

    async def latest(self, limit: int) -> list[tuple[uuid.UUID, Notice]]:
        """The latest lines about runs in every chat, newest first, each with the chat it
        arrived in (the feed); a run starting or going on again is left out."""
        async with self._sessions() as session:
            rows = await session.scalars(
                select(WorkflowNoticeRow)
                .join(Conversation, Conversation.id == WorkflowNoticeRow.conversation_id)
                .where(WorkflowNoticeRow.kind.not_in(QUIET), Conversation.archived_at.is_(None))
                .order_by(WorkflowNoticeRow.id.desc())
                .limit(limit)
            )
            return [(r.conversation_id, _notice(r)) for r in rows]

    async def _runs(self, *conditions: object) -> list[Run]:
        async with self._sessions() as session:
            rows = await session.scalars(
                select(WorkflowRunRow).where(*conditions).order_by(WorkflowRunRow.id)  # type: ignore[arg-type]
            )
            return [_run(r) for r in rows]


def _run(row: WorkflowRunRow) -> Run:
    return Run(
        id=row.id,
        workflow=row.workflow,
        title=row.title,
        version=row.version,
        fingerprint=row.fingerprint,
        definition=row.definition,
        inputs=row.inputs,
        conversation_id=row.conversation_id,
        started_by=row.started_by,  # type: ignore[arg-type]  # the table's check keeps it so
        status=row.status,  # type: ignore[arg-type]
        result=row.result,
        error=row.error,
        stopped_by=row.stopped_by,
        outside=row.outside,
        restarts=row.restarts,
        seen_at=row.seen_at,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


def _step(row: WorkflowStepRow) -> StepRun:
    return StepRun(
        id=row.id,
        run_id=row.run_id,
        step_index=row.step_index,
        item_index=row.item_index,
        step=row.step,
        title=row.title,
        item=row.item,
        status=row.status,  # type: ignore[arg-type]  # the table's check keeps it a StepStatus
        input=row.input,
        output=row.output,
        tools=tuple(row.tools),
        ask=tuple(row.ask),
        used=Used(
            brains=tuple(row.brains or ()),
            models=tuple(row.models or ()),
            calls=row.calls,
            tool_calls=row.tool_calls,
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            cost_usd=None if row.cost_usd is None else float(row.cost_usd),
            plan=row.plan,
        ),
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


def _notice(row: WorkflowNoticeRow) -> Notice:
    return Notice(
        run_id=row.run_id,
        kind=row.kind,  # type: ignore[arg-type]  # the table's check keeps it a NoticeKind
        text=row.text,
        result=row.result,
        after=row.after,
        created_at=row.created_at,
        step_id=row.step_id,
    )
