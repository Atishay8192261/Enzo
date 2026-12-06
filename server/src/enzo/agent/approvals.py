"""Approval gating keyed to the exact action of one request (spec §3 step 5, §12.2, §12.3).

An approval covers one tool call with one exact set of arguments. If any argument changes, the id
changes, so Enzo asks again. The same action asked for again later is a new request with a new id:
an earlier yes or no never decides it (ADR 0014). A claim of past consent is not consent: only a
recorded decision for this id counts.

"Approve for this session" (ADR 0049) keeps that: the user's choice is recorded on this request,
and it adds an explicit rule for the same kind of action in this chat. A later call the rule
covers gets its own approval record, decided by that rule and naming the request that made it.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from enzo.brain.models import ToolCall
from enzo.tools.registry import ASKS_EVERY_TIME, SessionRule, shown_arguments


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    id: str
    call: ToolCall
    tool: str
    arguments: dict[str, Any]
    #: The exact action in plain words, for the approval card. Not part of the approval id: the
    #: id covers the tool and its exact arguments, which are what gets approved.
    summary: str | None = None
    #: What the action will change, shown with it (e.g. the diff a merge would land).
    detail: str | None = None
    #: Private details the action includes, in plain lines for the card ("This includes a
    #: health detail: …", ADR 0029). Not part of the id: they describe the exact arguments.
    privacy: tuple[str, ...] = ()
    #: The arguments as the card shows them: without Enzo's own pins (§10.3). ``arguments``,
    #: which the id covers and the record keeps, still holds them.
    shown: dict[str, Any] | None = None
    #: What "Approve for this session" would cover (ADR 0049); None: this action asks every
    #: time (risky, or it carries a private detail). Not part of the id.
    session: SessionRule | None = None
    #: When ``session`` is None: why, in plain words for the card ("deletes").
    always: str | None = None


def approval_request(  # noqa: PLR0913 - one card's parts, the extras keyword-only
    call: ToolCall,
    args: BaseModel,
    summary: str | None = None,
    detail: str | None = None,
    *,
    privacy: Sequence[str] = (),
    session: SessionRule | None = None,
    always: str | None = None,
    pin: str | None = None,
) -> ApprovalRequest:
    """``pin``: the connector installation the call goes to (ADR 0062), part of the id."""
    arguments = args.model_dump(mode="json")
    exact: dict[str, Any] = {"call": call.id, "tool": call.name, "arguments": arguments}
    if pin is not None:
        exact["pin"] = pin
    canonical = json.dumps(exact, sort_keys=True)
    digest = hashlib.sha256(canonical.encode()).hexdigest()[:32]
    return ApprovalRequest(
        id=f"appr_{digest}",
        call=call,
        tool=call.name,
        arguments=arguments,
        summary=summary,
        detail=detail,
        privacy=tuple(privacy),
        shown=shown_arguments(type(args), arguments),
        session=session,
        always=None if session is not None else (always or ASKS_EVERY_TIME),
    )
