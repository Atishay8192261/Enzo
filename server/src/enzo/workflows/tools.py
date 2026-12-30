"""The brain's workflow tools (spec §9.6): start a workflow, stop a run.

There is deliberately no tool to check on a run: its result comes back to the chat by itself,
and every new message says which runs are still at work (as for helpers, §9.5). Starting one
needs no approval: each step acts under every rule, so anything it would send, buy or delete
still waits for the user, and the helpers' cap bounds the spend. A workflow that ``confirm``s
(deep research, ADR 0066) shows its plan on a card first and starts only with a yes.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from enzo.context import current_conversation, job_var, outside_var
from enzo.schedule.store import Schedule
from enzo.tools.addresses import named_in
from enzo.tools.registry import Prepared, Tool, plain_words, tool
from enzo.workflows.definition import Workflow, WorkflowInputError
from enzo.workflows.runner import WorkflowRefusedError, Workflows

STARTED = (
    "It runs in the background, step by step; its result comes to this chat by itself, and the "
    "user sees it there. Tell the user in one line that it started, then carry on. Never wait "
    "for it or check on it."
)


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunParams(_Params):
    workflow: str = Field(description="The workflow's name, from the list in this description.")
    inputs: dict[str, str | list[str]] = Field(
        default_factory=dict,
        description="Its inputs by name; a list input takes a list of strings.",
    )


class Started(BaseModel):
    run: int
    steps: int
    note: str


class StopParams(_Params):
    run: int = Field(ge=1, description="The number of the workflow run to stop.")


class StoppedOut(BaseModel):
    run: int
    status: str


def catalog_words(flows: list[Workflow]) -> str:
    """Each workflow for the brain: its name, what it does, and its inputs."""
    lines = []
    for w in flows:
        inputs = ", ".join(
            f"{i.name} ({'a list: ' if i.many else ''}{i.about}"
            + ("" if i.required else ", optional")
            + ")"
            for i in w.inputs
        )
        lines.append(f"- {w.name}: {w.about} Inputs: {inputs}.")
    return "\n".join(lines)


#: Pages a step that reads the web reads at most per item (its brief says so).
PAGES_PER_ITEM = 6


def plan_words(flow: Workflow, inputs: dict[str, str | list[str]]) -> str:
    """The plan card's words, in one line: what it does and roughly how much. The inputs
    themselves (the questions) are on the card as its arguments."""
    fanned = [s for s in flow.steps if s.each is not None]
    parts = [f"{len(inputs[s.each])} {s.each}" for s in fanned if s.each is not None]
    items = sum(len(inputs[s.each]) for s in fanned if s.each is not None)
    reads = any("read_page" in s.tools for s in fanned)
    topic = next((v for v in inputs.values() if isinstance(v, str)), flow.title)
    return (
        f"Start “{flow.title}” on “{topic}”"
        + (f": {', '.join(dict.fromkeys(parts))}" if parts else "")
        + (f", reading about {PAGES_PER_ITEM * items} web pages" if reads else "")
        + ". It works in the background for a few minutes on your model account; "
        "the cost shows in /usage."
    )


def _inputs_name(p: RunParams) -> list[str]:
    values = (v if isinstance(v, list) else [v] for v in p.inputs.values())
    return named_in(*(text for value in values for text in value))


def _start_summary(p: RunParams) -> str:
    named = _inputs_name(p)
    where = f", which may open {', '.join(named)}" if named else ""
    return plain_words(f"Start the workflow “{p.workflow}”{where}", 400)


def workflow_tools(workflows: Workflows, schedule: Schedule | None = None) -> list[Tool[Any, Any]]:
    def starting(p: RunParams) -> str:
        found = workflows.get(p.workflow)
        return f"Starting the “{found.title}” workflow" if found else "Starting a workflow"

    async def plan(p: RunParams) -> Prepared[RunParams]:
        """A workflow that confirms asks with its plan, its inputs tidied and pinned: the yes
        covers exactly these questions. Anything that will be refused runs only to say why."""
        found = workflows.get(p.workflow)
        if found is None or not found.confirm or workflows.needs(found) is not None:
            return Prepared(p)
        try:
            inputs = found.take(p.inputs)
        except WorkflowInputError:
            return Prepared(p)
        return Prepared(
            p.model_copy(update={"inputs": inputs}), summary=plan_words(found, inputs), ask=True
        )

    @tool(
        name="run_workflow",
        description=(
            "Start a workflow: a fixed, repeatable plan Enzo runs step by step in the "
            "background, each step a helper that may use only its own tools. Start one whenever "
            "the user asks for it or for what it does, instead of doing its steps yourself. A "
            "scheduled task can start one too. "
            "Workflows:\n" + catalog_words(list(workflows.catalog.values()))
        ),
        activity=starting,
        # Its steps open what the inputs name, so an address Enzo made up asks here (ADR 0104).
        address=_inputs_name,
        summary=_start_summary,
        prepare=plan,
        always_asks="it runs on its own for a few minutes",
    )
    async def run_workflow(p: RunParams) -> Started:
        chat = current_conversation()
        job = job_var.get()
        if job is not None and schedule is not None:  # a scheduled run reports where it was set
            found = await schedule.get(job)
            chat = (found.conversation_id if found else None) or chat
        try:
            run = await workflows.start(
                p.workflow,
                p.inputs,
                chat=chat,
                started_by="schedule" if job is not None else "enzo",
                outside=outside_var.get() is not None,
            )
        except WorkflowRefusedError as exc:
            raise ValueError(str(exc)) from None
        steps = await workflows.store.steps(run.id)
        return Started(run=run.id, steps=len(steps), note=STARTED)

    def stopping(p: StopParams) -> str:
        return f"Stopping workflow run #{p.run}"

    @tool(
        name="stop_workflow",
        description=(
            "Stop a workflow run this chat started, when the user no longer wants it. Its "
            "running steps stop at once and the rest never start."
        ),
        activity=stopping,
    )
    async def stop_workflow(p: StopParams) -> StoppedOut:
        try:
            done = await workflows.stop(p.run, by="enzo", asking=current_conversation())
        except WorkflowRefusedError as exc:
            raise ValueError(str(exc)) from None
        return StoppedOut(run=done.id, status=done.status)

    return [run_workflow, stop_workflow]
