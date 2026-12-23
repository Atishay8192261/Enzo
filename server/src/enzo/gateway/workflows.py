"""``/workflows`` (the plans, start one), ``/workflow-runs`` (list, one run's steps, stop) and each
chat's workflow notices (spec §9.6, ADR 0032). Tool names never leave the gateway (§10.3)."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, params, status
from pydantic import BaseModel, ConfigDict, Field

from enzo.workflows import (
    Run,
    Step,
    StepRun,
    Workflow,
    WorkflowInputError,
    WorkflowRefusedError,
    Workflows,
)


class InputOut(BaseModel):
    name: str
    about: str
    #: A list: a fan-out step runs once per item.
    many: bool
    required: bool
    default: str | None


class PlanStepOut(BaseModel):
    name: str
    title: str
    #: The list input it runs once per item of, if any.
    each: str | None


class WorkflowOut(BaseModel):
    name: str
    title: str
    about: str
    version: int
    #: A hash of the whole definition: the same plan has the same fingerprint.
    fingerprint: str
    inputs: list[InputOut]
    steps: list[PlanStepOut]
    #: Why it cannot start now ("connect Gmail first: /login google read"); None: it can.
    needs: str | None
    #: How to start it from the terminal: "/run compare-products <…> ; <…>".
    usage: str


class WorkflowListOut(BaseModel):
    workflows: list[WorkflowOut]


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Its inputs by name; or ``text``: all of them on one line, separated by “;”.
    inputs: dict[str, str | list[str]] | None = None
    text: str | None = Field(default=None, max_length=8000)
    #: The chat it reports to; None: a new chat of its own.
    conversation_id: uuid.UUID | None = None


class RunOut(BaseModel):
    id: int
    workflow: str
    title: str
    version: int
    fingerprint: str
    #: running, waiting (a step waits for the user's approval), done, failed, stopped,
    #: interrupted.
    status: str
    inputs: dict[str, str | list[str]]
    conversation_id: uuid.UUID | None
    started_by: str
    created_at: datetime
    finished_at: datetime | None
    steps: int
    steps_done: int
    #: What its steps used: model calls, cost (None: some call has no price), plan billing.
    calls: int
    cost_usd: float | None
    plan: bool
    #: Why it did not finish, in plain words.
    error: str | None
    result: str | None


class StepOut(BaseModel):
    id: int
    #: Its place in the plan, and the item's place in a fan-out step.
    index: int
    item_index: int
    step: str
    title: str
    item: str | None
    status: str
    #: The brief it got, and its report.
    input: str | None
    output: str | None
    #: The agent that did it: its helper, its own chat, the brains and models that answered.
    helper: int | None
    chat_id: uuid.UUID | None
    brains: list[str]
    models: list[str]
    calls: int
    tool_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    plan: bool
    started_at: datetime | None
    finished_at: datetime | None
    ms: int | None
    #: While it waits: the action it asks the user to approve, in plain words.
    waiting: str | None = None


class RunDetailOut(RunOut):
    plan_steps: list[PlanStepOut]
    step_runs: list[StepOut]


class RunListOut(BaseModel):
    runs: list[RunOut]


class StoppedOut(BaseModel):
    #: False: it was not working any more, so there was nothing to stop.
    stopped: bool
    run: RunOut


class WorkflowNoticeOut(BaseModel):
    run: int
    kind: str
    text: str
    #: A finished run's result, shown under its line.
    result: str | None
    after: int
    at: datetime


def workflows_of(request: Request) -> Workflows:
    found: Workflows | None = getattr(request.app.state, "workflows", None)
    if found is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "workflows are not running")
    return found


WorkflowsDep = Annotated[Workflows, Depends(workflows_of)]


def workflow_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(dependencies=[auth])

    @router.get("/workflows")
    async def list_workflows(w: WorkflowsDep) -> WorkflowListOut:
        return WorkflowListOut(workflows=[_plan(w, f) for f in w.catalog.values()])

    @router.post("/workflows/{name}/runs", status_code=status.HTTP_201_CREATED)
    async def start(name: str, body: StartIn, w: WorkflowsDep) -> RunOut:
        """Start a run; it reports to ``conversation_id``, or to a new chat of its own."""
        flow = w.get(name)
        if flow is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                f"There is no workflow called {name}. /workflows lists them.",
            )
        chat = body.conversation_id
        if chat is not None and await w.service.store.conversation(chat) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no conversation {chat}")
        text = body.text if not body.inputs else None
        try:  # checked before a chat is made for it
            why = w.needs(flow)
            if why is not None:
                raise WorkflowRefusedError(why)
            if flow.confirm:  # its yes is a card in a chat, with the plan on it (ADR 0066)
                raise WorkflowRefusedError(
                    f"“{flow.title}” shows its plan before it starts: ask Enzo for it in the "
                    "chat instead."
                )
            _ = flow.take_text(text) if text is not None else flow.take(body.inputs or {})
            if chat is None:
                chat = await w.service.store.create_conversation(title=f"Workflow: {flow.title}")
            run = await w.start(name, body.inputs, chat=chat, started_by="user", text=text)
        except (WorkflowRefusedError, WorkflowInputError) as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
        return await _run(w, run)

    @router.get("/workflow-runs")
    async def runs(w: WorkflowsDep, limit: Annotated[int, Query(ge=1, le=100)] = 20) -> RunListOut:
        """Runs at work first, then the latest that ended."""
        return RunListOut(runs=[await _run(w, r) for r in await w.store.recent(limit)])

    @router.get("/workflow-runs/{run_id}")
    async def run(run_id: int, w: WorkflowsDep) -> RunDetailOut:
        """One run: the plan it followed, and every step's input, output and agent."""
        found = await w.store.get(run_id)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no workflow run {run_id}")
        rows = await w.store.steps(run_id)
        return RunDetailOut(
            **(await _run(w, found, rows)).model_dump(),
            plan_steps=[_plan_step(s) for s in found.plan().steps],
            step_runs=[await _step(w, r) for r in rows],
        )

    @router.post("/workflow-runs/{run_id}/stop")
    async def stop(run_id: int, w: WorkflowsDep) -> StoppedOut:
        """Stop a run: its running steps stop at once, the rest never start."""
        found = await w.store.get(run_id)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no workflow run {run_id}")
        try:
            stopped = await w.stop(run_id, by="user")
        except WorkflowRefusedError:  # not working any more
            return StoppedOut(stopped=False, run=await _run(w, found))
        return StoppedOut(stopped=True, run=await _run(w, stopped))

    @router.get("/conversations/{conversation_id}/workflows")
    async def notices(conversation_id: uuid.UUID, w: WorkflowsDep) -> list[WorkflowNoticeOut]:
        """The lines about workflow runs in a chat's timeline, in order."""
        return [
            WorkflowNoticeOut(
                run=n.run_id,
                kind=n.kind,
                text=n.text,
                result=n.result,
                after=n.after,
                at=n.created_at,
            )
            for n in await w.store.notices(conversation_id)
        ]

    return router


def _plan(w: Workflows, f: Workflow) -> WorkflowOut:
    parts = " ; ".join(f"<{i.name}>" if i.required else f"[{i.name}]" for i in f.inputs)
    return WorkflowOut(
        name=f.name,
        title=f.title,
        about=f.about,
        version=f.version,
        fingerprint=f.fingerprint,
        inputs=[
            InputOut(
                name=i.name, about=i.about, many=i.many, required=i.required, default=i.default
            )
            for i in f.inputs
        ],
        steps=[_plan_step(s) for s in f.steps],
        needs=w.needs(f),
        # One that shows its plan first starts only from the chat (ADR 0066).
        usage="Ask Enzo for it in the chat: it shows its plan first."
        if f.confirm
        else f"/run {f.name} {parts}".strip(),
    )


def _plan_step(s: Step) -> PlanStepOut:
    return PlanStepOut(name=s.name, title=s.title, each=s.each)


async def _run(w: Workflows, r: Run, rows: list[StepRun] | None = None) -> RunOut:
    steps = rows if rows is not None else await w.store.steps(r.id)
    # Only steps that ended carry their cost: one still at work is not an unknown cost.
    costs = [s.used.cost_usd for s in steps if s.finished and s.status != "skipped"]
    return RunOut(
        id=r.id,
        workflow=r.workflow,
        title=r.title,
        version=r.version,
        fingerprint=r.fingerprint,
        status=r.status,
        inputs=r.inputs,
        conversation_id=r.conversation_id,
        started_by=r.started_by,
        created_at=r.created_at,
        finished_at=r.finished_at,
        steps=len(steps),
        steps_done=sum(s.status == "done" for s in steps),
        calls=sum(s.used.calls for s in steps),
        cost_usd=None if None in costs else float(sum(c or 0 for c in costs)),
        plan=any(s.used.plan for s in steps),
        error=r.error,
        result=r.result,
    )


async def _step(w: Workflows, s: StepRun) -> StepOut:
    helper = await w.helpers.store.by_step(s.id)
    waiting = None
    if s.status == "waiting" and helper is not None and helper.chat_id is not None:
        cards = await w.service.pending_approvals(helper.chat_id)
        waiting = next((c.summary for c in cards if c.summary), "an action") if cards else None
    return StepOut(
        id=s.id,
        index=s.step_index,
        item_index=s.item_index,
        step=s.step,
        title=s.title,
        item=s.item,
        status=s.status,
        input=s.input,
        output=s.output,
        helper=helper.id if helper else None,
        chat_id=helper.chat_id if helper else None,
        brains=list(s.used.brains),
        models=list(s.used.models),
        calls=s.used.calls,
        tool_calls=s.used.tool_calls,
        input_tokens=s.used.input_tokens,
        output_tokens=s.used.output_tokens,
        cost_usd=s.used.cost_usd,
        plan=s.used.plan,
        started_at=s.started_at,
        finished_at=s.finished_at,
        ms=s.ms,
        waiting=waiting,
    )
