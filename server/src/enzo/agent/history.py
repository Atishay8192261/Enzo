"""Keep a conversation's history valid for every provider (#39).

Providers reject a history where a tool call is not followed by its result ("No tool output found
for function call …"). That happened when the user sent a new message while an approval was still
open, and it broke the chat for good.

- ``close_open_calls``: when a new message arrives while calls at the end are still unanswered,
  those calls get a "not run" result first, so the history stays valid and nothing runs unasked.
- ``repair``: chats broken before this fix get the missing results when the prompt is built, so they
  work again. The stored transcript is not rewritten.
"""

import json
from collections.abc import Callable, Collection, Sequence

from enzo.brain.models import Message, ToolCall, ToolResult
from enzo.steer import last_turn
from enzo.tools.registry import ToolError

MOVED_ON = (
    "Not run: the user sent a new message instead of answering the approval. "
    "Ask again if it is still needed."
)
#: The same when the card did have its yes (its window closed before the step could start).
YES_MOVED_ON = (
    "Not run: the user said yes, then sent a new message before this step started, so it did not "
    "happen. Ask again if it is still wanted."
)
NEVER_ANSWERED = "Not run: this action was never answered, so it did not happen."


def open_calls(messages: Sequence[Message]) -> tuple[ToolCall, ...]:
    """Tool calls in the last message that have no results yet (a paused turn)."""
    if not messages or messages[-1].role != "assistant":
        return ()
    return messages[-1].tool_calls


#: Whether an earlier call is the same action as the one about to run.
type Same = Callable[[ToolCall], bool]

#: Failures that happen again for the same call. A timeout, a stop or a no can go another way.
_REPEATS = frozenset({"failed", "bad_result", "invalid_arguments", "unknown_tool"})


def failed_before(
    call: ToolCall, messages: Sequence[Message], *, offered: bool = False
) -> str | None:
    """Why the same call (name and arguments) failed earlier in this turn, when nothing has
    worked since: running it again would only fail again (spec §14 "tool loop"). A step that
    worked in between (a file made, a fix applied) may change the outcome, so then it runs.
    Calls from one reply run together, so a sibling that worked is not a step in between.
    ``offered``: the tool is offered now, so an earlier "no such tool" (its toolbox was not
    loaded yet) is not a failure to repeat: calling it again is what that answer asked for."""
    turn = _this_turn(messages)
    same = {c.id for m in turn for c in m.tool_calls if _same(c, call)}
    why = None
    for message in turn:
        results = [p for p in message.parts if isinstance(p, ToolResult)]
        if message.role != "tool" or not results:
            continue
        if any(not r.is_error for r in results):
            why = None
        for result in results:
            if result.is_error and result.call_id in same and why is None:
                if offered and _kind(result.content) == "unknown_tool":
                    continue
                why = _repeatable(result.content)
    return why


def unchanged(call: ToolCall, messages: Sequence[Message]) -> bool:
    """The last two steps of this turn were this same call alone, and gave the same result."""
    last = _this_turn(messages)
    if last and last[-1].tool_calls:  # the reply that asks for it now
        last = last[:-1]
    if len(last) < 4:
        return False
    before, first, again, second = last[-4:]
    return (
        [_same(c, call) for m in (before, again) for c in m.tool_calls] == [True, True]
        and all(isinstance(p, ToolResult) and not p.is_error for p in (*first.parts, *second.parts))
        and _content(first) == _content(second)
    )


def _content(message: Message) -> list[str]:
    return [p.content for p in message.parts if isinstance(p, ToolResult)]


def declined_before(call: ToolCall, messages: Sequence[Message], same: Same | None = None) -> bool:
    """The user already said no to this exact action earlier in this turn: asking again would
    only tire them (spec §14 "approval fatigue"). A changed action still asks. ``same`` says
    whether an earlier call is the same action (default: name and parsed arguments)."""
    turn = _this_turn(messages)
    match = same or (lambda earlier: _same(earlier, call))
    ids = {c.id for m in turn for c in m.tool_calls if match(c)}
    return any(
        isinstance(part, ToolResult) and part.call_id in ids and _kind(part.content) == "declined"
        for message in turn
        if message.role == "tool"
        for part in message.parts
    )


def unknown_before(call: ToolCall, messages: Sequence[Message]) -> bool:
    """Enzo was cut off in an earlier step of this kind, and no later one was answered since: it
    may be done already, so only the user can have it done again (ADR 0116). Compared by tool,
    not by arguments: the brain words the same email differently the next time."""
    kinds = [
        _kind(part.content) if part.is_error else None
        for message in messages
        for part in message.parts
        if isinstance(part, ToolResult) and part.name == call.name
    ]
    settled = [k for k in kinds if k in (None, "declined", "unknown")]
    return bool(settled) and settled[-1] == "unknown"


def _this_turn(messages: Sequence[Message]) -> Sequence[Message]:
    """The messages after the user's last one."""
    start = last_turn(messages, -1)
    return messages[start + 1 :]


def _same(a: ToolCall, b: ToolCall) -> bool:
    return a.name == b.name and _canonical(a.arguments_json) == _canonical(b.arguments_json)


def _canonical(arguments: str) -> str:
    try:
        return json.dumps(json.loads(arguments), sort_keys=True)
    except ValueError:
        return arguments


def _repeatable(content: str) -> str | None:
    error = _error(content)
    return error.message if error is not None and error.error in _REPEATS else None


def _kind(content: str) -> str | None:
    error = _error(content)
    return error.error if error is not None else None


def _error(content: str) -> ToolError | None:
    try:
        return ToolError.model_validate_json(content)
    except ValueError:
        return None


def close_open_calls(
    messages: Sequence[Message], why: str = MOVED_ON, *, agreed: Collection[str] = ()
) -> Message | None:
    """The results that close the calls left open at the end, or None when there are none. None
    of them may have started: a call that did is settled first (``enzo.agent.unfinished``).
    ``agreed``: ids of the calls the user said yes to."""
    calls = open_calls(messages)
    if not calls:
        return None
    return Message.tool(*(_not_run(c, YES_MOVED_ON if c.id in agreed else why) for c in calls))


def repair(messages: Sequence[Message]) -> list[Message]:
    """Give every tool call that is not the last message a result. Calls at the very end stay
    open: a paused turn resumes from them."""
    out: list[Message] = []
    i = 0
    while i < len(messages):
        message = messages[i]
        out.append(message)
        i += 1
        calls = message.tool_calls if message.role == "assistant" else ()
        if not calls or i == len(messages):
            continue
        following = messages[i] if messages[i].role == "tool" else None
        answered = (
            {p.call_id for p in following.parts if isinstance(p, ToolResult)}
            if following
            else set()
        )
        missing = [_not_run(c, NEVER_ANSWERED) for c in calls if c.id not in answered]
        if not missing:
            continue
        if following is not None:  # all of a reply's results belong in one message
            out.append(
                Message.tool(*(p for p in following.parts if isinstance(p, ToolResult)), *missing)
            )
            i += 1
        else:
            out.append(Message.tool(*missing))
    return out


def not_run(why: str) -> str:
    """A closed call's result: the error shape every tool returns, kind ``not_run``, so a reopened
    chat shows the step as not run (like a declined one), never as failed."""
    return ToolError(error="not_run", message=why).model_dump_json()


def _not_run(call: ToolCall, why: str) -> ToolResult:
    return ToolResult(call_id=call.id, name=call.name, content=not_run(why), is_error=True)
