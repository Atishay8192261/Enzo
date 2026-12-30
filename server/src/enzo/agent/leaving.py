"""The one-time question before a local AI's job goes to a company (ADR 0140).

Enzo asks it with a call of its own, so it is a card like any other: it waits, survives a restart,
and is answered in any app. No model is offered this tool, and none is sent the call.
"""

import uuid
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from enzo.brain.models import Message, ToolCall, ToolResult
from enzo.tools.registry import ToolRegistry, tool

NAME = "let_companies_help"
ASKS = "When your local AI can't do a job, may a connected company's AI do it?"
MEANS = "The chat goes to that company for the job. Asked once: change it in Settings, Accounts."


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Allowed(BaseModel):
    allowed: bool = True


@tool(
    name=NAME,
    description=ASKS,
    requires_approval=True,
    summary=lambda _: f"{ASKS} {MEANS}",
    activity=lambda _: "Letting a company's AI help",
    always_asks="your answer counts for every chat",
)
async def _allow(_: Args) -> Allowed:
    return Allowed()


REGISTRY = ToolRegistry([_allow])


def call() -> Message:
    made = ToolCall(id=f"{NAME}-{uuid.uuid4().hex}", name=NAME, arguments_json="{}")
    return Message.assistant(tool_calls=(made,))


def asked(calls: Sequence[ToolCall]) -> bool:
    """These open calls are Enzo's question. A model's call of that name is not: its id differs."""
    return all(_is(c.name, c.id) for c in calls)


def unseen(messages: Sequence[Message]) -> list[Message]:
    """The prompt without the question and its answer."""
    return [
        m
        for m in messages
        if not any(isinstance(p, ToolCall) and _is(p.name, p.id) for p in m.parts)
        and not any(isinstance(p, ToolResult) and _is(p.name, p.call_id) for p in m.parts)
    ]


def _is(name: str, call_id: str) -> bool:
    return name == NAME and call_id.startswith(f"{NAME}-")
