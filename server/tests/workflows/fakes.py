"""Workflows for tests, and a rig: the real service, store, tools, helpers and workflows, with a
brain that answers each chat from its own script (the step's brief names its route)."""

import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field

from enzo.brain import Message
from enzo.schedule import Schedule
from enzo.store.repository import Store
from enzo.workflows import Input, Run, Step, Workflow, Workflows, WorkflowStore, workflow_tools
from tests.subagents.fakes import Rig, rig

#: Reads each page (one helper per page, two at once), then sums the notes up.
SWEEP = Workflow(
    name="page-sweep",
    title="Page sweep",
    about="Reads each page, then sums the notes up.",
    version=1,
    inputs=(
        Input("pages", "the pages to read", many=True),
        Input("focus", "what to note", default="anything"),
    ),
    steps=(
        Step(
            name="read",
            title="Read {item}",
            each="pages",
            tools=("step",),
            parallel=2,
            brief="SWEEP-READ {item}: note {input.focus}.",
        ),
        Step(name="sum", title="Sum up", brief="SWEEP-SUM of these notes:\n{steps.read}"),
    ),
)
#: One step that posts a note: posting always waits for the user's approval.
POSTING = Workflow(
    name="post-notes",
    title="Post notes",
    about="Posts a note.",
    version=1,
    inputs=(Input("text", "what to post"),),
    steps=(
        Step(name="post", title="Post it", tools=("post_note",), brief="POST-IT: {input.text}"),
    ),
)
#: A step whose own rule makes an ordinary tool ask first.
CAREFUL = Workflow(
    name="careful",
    title="Careful steps",
    about="Records a step, but only with a yes.",
    version=1,
    inputs=(Input("value", "what to record"),),
    steps=(
        Step(
            name="record",
            title="Record it",
            tools=("step",),
            ask=("step",),
            brief="CAREFUL: record {input.value}.",
        ),
        Step(name="tell", title="Say so", brief="CAREFUL-TELL: {steps.record}"),
    ),
)
CATALOG = (SWEEP, POSTING, CAREFUL)


@dataclass
class Flows:
    rig: Rig
    flows: Workflows
    notified: list[str] = field(default_factory=list)
    #: The notifications' titles, in the same order (set in code, ADR 0083).
    titles: list[str] = field(default_factory=list)

    async def ended(self, run_id: int, *statuses: str) -> Run:
        """Wait (with real time: steps run in the background) until the run is in a status."""
        want = statuses or ("done", "failed", "stopped", "interrupted")
        found: list[Run] = []

        async def check() -> bool:
            run = await self.flows.store.get(run_id)
            found[:] = [run] if run is not None else []
            return run is not None and run.status in want

        await until(check)
        # Its end is being told (a line in the chat, an event): let that finish too.
        await self.rig.until(lambda: not self.rig.helpers.busy and not self.flows.busy)
        return found[0]

    async def step_status(self, run_id: int, index: int, item: int = 0) -> str:
        rows = await self.flows.store.steps(run_id)
        return next(r.status for r in rows if (r.step_index, r.item_index) == (index, item))

    async def step_is(self, run_id: int, index: int, item: int, *statuses: str) -> None:
        async def check() -> bool:
            return await self.step_status(run_id, index, item) in statuses

        await until(check)


async def until(check: Callable[[], Awaitable[bool]], limit_s: float = 5.0) -> None:
    async with asyncio.timeout(limit_s):
        while not await check():  # noqa: ASYNC110 - polls rows that have no event to wait on
            await asyncio.sleep(0.01)


def flows(
    store: Store,
    routes: Mapping[str, Sequence[Message]],
    *,
    max_working: int = 4,
    catalog: Sequence[Workflow] = CATALOG,
    schedule: Schedule | None = None,
) -> Flows:
    r = rig(store, dict(routes), max_working=max_working)
    notified: list[str] = []
    titles: list[str] = []

    async def notify(title: str, body: str) -> bool:
        notified.append(body)
        titles.append(title)
        return True

    made = Workflows(r.helpers, WorkflowStore(store.engine), r.bus, catalog, notify=notify)
    for t in workflow_tools(made, schedule):
        r.service.registry.register(t)
    return Flows(r, made, notified, titles)


FENCE_ID = re.compile(r'id="[0-9a-f]{16}"')


def same(text: str | None) -> str | None:
    """Text with its fences' random ids taken out (they differ on every run, by design)."""
    return FENCE_ID.sub('id="…"', text) if text is not None else None
