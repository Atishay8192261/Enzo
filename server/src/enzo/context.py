"""What the current code works for: the chat and the run (one send or resume) of this task.

Set once per run by the conversation service. Log lines carry them (#48), and tools that record
where something came from read them: a memory notes the chat and run it was learned in (§6.5).
"""

import uuid
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass

conversation_var: ContextVar[str | None] = ContextVar("enzo_conversation", default=None)
turn_var: ContextVar[str | None] = ContextVar("enzo_turn", default=None)
#: The user's time zone, as their app reported it with the message (IANA, e.g. Europe/Paris).
timezone_var: ContextVar[str | None] = ContextVar("enzo_timezone", default=None)
#: The scheduled task this run is for, when a schedule started it (its tools need to know).
job_var: ContextVar[int | None] = ContextVar("enzo_job", default=None)
#: The user's own words in the message this run answers: a discretion rule must quote them.
said_var: ContextVar[str | None] = ContextVar("enzo_said", default=None)
#: The words of the message this run answers, when the user (or their schedule) wrote it: a
#: helper's brief carries them, so the user's own limits reach it unchanged (ADR 0028).
request_var: ContextVar[str | None] = ContextVar("enzo_request", default=None)
#: Who wrote the message this run answers: "user" (they typed it), or a scheduled run, a watch,
#: a helper's brief or a report. Another chat is read only when the user asked (ADR 0042).
origin_var: ContextVar[str | None] = ContextVar("enzo_origin", default=None)
#: The brain whose reply asked for the tool calls now running (an image's provenance, §11.2).
brain_var: ContextVar[str | None] = ContextVar("enzo_brain", default=None)
#: Set while a chat's step runs: True when the user said yes to that step's own card, else False.
#: None (the default) means no chat step is running it: background work (a watch, the brief). A
#: service's own question is answered only for a True step (ADR 0026 #10).
approved_var: ContextVar[bool | None] = ContextVar("enzo_approved", default=None)
#: Set while a chat's step runs: the chat read outside content (ADR 0104), so work it hands on
#: (a helper's brief) carries that mark.
outside_var: ContextVar[bool] = ContextVar("enzo_outside", default=False)


def new_turn_id() -> str:
    return f"t_{uuid.uuid4().hex[:12]}"


def current_conversation() -> uuid.UUID | None:
    value = conversation_var.get()
    return uuid.UUID(value) if value else None


@dataclass(frozen=True, slots=True)
class BrowserInUse:
    """Enzo is using the browser for this chat, on ``site``; None: it closed (ADR 0027)."""

    site: str | None


@dataclass(frozen=True, slots=True)
class ComputerInUse:
    """Enzo is using the computer for this chat, in ``app``; None: it stopped (ADR 0035)."""

    app: str | None


@dataclass(frozen=True, slots=True)
class StepSays:
    """A running step's line in the chat now reads ``label`` (it waits in line, ADR 0118)."""

    call_id: str
    label: str


type Notice = BrowserInUse | ComputerInUse | StepSays

#: Sends a live notice to the chat whose run this is, beside the turn's own events (the "Enzo is
#: using your browser" sign). Set per run by the conversation service; None outside a run.
notice_var: ContextVar[Callable[[Notice], None] | None] = ContextVar("enzo_notice", default=None)


def notify(notice: Notice) -> None:
    """Tell the chat whose run this is, if any (a test or a background caller has none)."""
    send = notice_var.get()
    if send is not None:
        send(notice)
