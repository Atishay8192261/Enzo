"""Auto: which kind of model each reply of a turn needs (ADR 0133).

No model is asked. The AI already says what the job is when it opens a toolbox, and the results of
its steps say how it is going, so both are read from the chat's own messages:

- **the job:** the toolboxes this turn opened or used (``routing.jobs``);
- **trouble:** steps that keep failing with none working between them (``routing.trouble``).

A new message starts as the last work in the chat ended, so a follow-up stays on the same model and
its prompt cache. Read from the messages alone, a turn that waited for a yes, or for Enzo to start
again, goes on as it was. A model or a tier the user picked is never changed.
"""

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from enzo.brain.config import TIERS, BrainsConfig, TaskKind
from enzo.brain.models import Message, ToolResult
from enzo.brain.router import Router
from enzo.tools.fence import unfence
from enzo.tools.focus import loaded_toolboxes
from enzo.tools.registry import Tool, ToolRegistry

#: What a step's result says when the model, or the way it chose, was wrong. Not a no from the
#: user, a stop, or a step cut off.
_WRONG = {"invalid_arguments", "unknown_tool", "failed", "bad_result", "timeout", "not_run"}


@dataclass
class _Work:
    """What one user message led to."""

    boxes: list[str] = field(default_factory=list)
    #: Failed steps with none working since; and the most there were at once.
    failing: int = 0
    worst: int = 0


def wanted(
    config: BrainsConfig, registry: ToolRegistry, messages: Sequence[Message], base: TaskKind
) -> list[tuple[TaskKind, str]]:
    """The tasks the next reply may be routed as, best first, each with why; ``base`` is the last.
    Never one with a weaker tier than ``base``."""
    if base == "reading":  # stuck or not, the model that asked for it goes on from the report
        return [(base, "it only reads"), ("streaming", "the reader's model gave no answer")]
    routing = config.routing
    work = _work(registry, messages)
    now = next(work, _Work())
    # What came before counts until this turn does something else.
    before = next((w for w in work if w.boxes), _Work())
    if now.boxes and not set(now.boxes) & set(before.boxes):
        before = _Work()
    out: list[tuple[TaskKind, str]] = []
    worst = max(now.worst, before.worst)
    if worst >= routing.trouble.failed_steps:
        out.append(("hard", f"{worst} steps in a row failed"))
    box = next((b for b in (*now.boxes, *before.boxes) if b in routing.jobs), None)
    if box is not None:
        out.append((routing.jobs[box], f"the job uses the {box} toolbox"))
    floor = TIERS.index(config.tier_of(base))
    kept = [(t, why) for t, why in out if TIERS.index(config.tier_of(t)) >= floor and t != base]
    return [*kept, (base, "the message")]


def advice(
    router: Router,
    registry: ToolRegistry,
    messages: Sequence[Message],
    *,
    picked: str | None,
    affinity: str | None,
    out_of_steps: bool,
) -> str | None:
    """What to tell the user when the model they picked could not do the job and their account has
    a stronger one; None otherwise. Auto moves up by itself."""
    if picked is None:
        return None
    failing = next(_work(registry, messages), _Work()).failing
    if not out_of_steps and failing < router.config.routing.trouble.failed_steps:
        return None
    pair = router.stronger(picked, affinity)
    if pair is None:
        return None
    now, stronger = (router.config.brains[n].model for n in pair)
    return (
        f"{now} could not do this one. {stronger} is stronger: choose Auto or {pair[1]} with "
        "/model, then ask again."
    )


def _work(registry: ToolRegistry, messages: Sequence[Message]) -> Iterator[_Work]:
    """What each user message led to, the latest first."""
    end = len(messages)
    for start in range(len(messages) - 1, -1, -1):
        if messages[start].role == "user":
            yield _read(registry, messages[start:end])
            end = start


def _read(registry: ToolRegistry, messages: Sequence[Message]) -> _Work:
    work = _Work()
    boxes = dict.fromkeys(loaded_toolboxes(messages))
    for part in (p for m in messages for p in m.parts):
        if not isinstance(part, ToolResult) or (tool := registry.get(part.name)) is None:
            continue
        if tool.toolbox is not None:
            boxes.setdefault(tool.toolbox)
        if tool.reads:
            continue  # looking again after a miss neither fixes nor worsens it
        if part.is_error:
            work.failing += _error(part) in _WRONG
            work.worst = max(work.worst, work.failing)
        elif _gets_on(tool):
            work.failing = 0
    work.boxes = list(boxes)
    return work


def _gets_on(tool: Tool) -> bool:  # type: ignore[type-arg]
    """Whether its success moves a job on. In an app or on a page only a step that acts does:
    opening the app again or scrolling between misses does not."""
    return tool.acts or tool.observes is None


def _error(result: ToolResult) -> str | None:
    try:
        data = json.loads(unfence(result.content)[0])
    except ValueError:
        return None
    return data.get("error") if isinstance(data, dict) else None
