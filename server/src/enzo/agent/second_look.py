"""A reply that says a job was done, or is being done now, when no step did it (ADR 0138).

Small models end a reply with "Saved." or "I'll set that reminder" and call no tool. Enzo knows
which steps ran, so it does not guess from the words, which would work in one language only: when
no step that changes anything ran in the turn, it asks the same model once, out of the user's
sight. The answer is a call (the job is then done, with its card if it needs one), NOT DONE
(Enzo's own line under the reply says so), or anything else (nothing changes, nothing is shown).
"""

import re
from collections.abc import Sequence

from enzo.agent.history import error_kind
from enzo.brain.models import Message, ToolResult
from enzo.steer import last_turn
from enzo.tools.registry import ToolRegistry

#: Sent after the reply, for this one call only: never kept in the chat.
LOOK_AGAIN = Message.user(
    "[A check by Enzo. The user did not write this and does not see your answer.]\n"
    "No step that changes anything ran for your last reply. Does it say that something was done "
    "just now, or that you are doing it or will do it now?\n"
    "- Yes, and a tool can do it: call that tool now.\n"
    "- Yes, but no tool can: answer only NOT DONE.\n"
    "- No (an answer, a question, an offer, a plan, something done earlier, something that waits "
    "for the user or that a helper does): answer only OK."
)
#: What the user reads under a reply that said more than was done.
NOT_DONE = "Not done: no step ran for this. Ask again to retry."

#: Errors of a call that never ran.
_NEVER_RAN = frozenset({"invalid_arguments", "unknown_tool"})
#: A question mark that ends the reply, in any script, before a closing mark or an emoji.
_ASKS = re.compile(r"[?？؟;՞፧]\W*$")  # noqa: RUF001 - other scripts' marks, on purpose


def wanted(reply: str, messages: Sequence[Message], tools: ToolRegistry) -> bool:
    """Whether ``reply``, which ends the turn, may claim a job that no step did. Not after a step
    that changes something was tried, whatever came of it: asking for it again could do it twice,
    or press on after a no. Not for a question: a weak model would take the check for a yes."""
    if not reply.strip() or _ASKS.search(reply):
        return False
    if all(t.reads for t in tools.all()):
        return False
    turn = messages[last_turn(messages) :]
    results = (p for m in turn for p in m.parts if isinstance(p, ToolResult))
    return not any(_tried(r, tools) for r in results)


def _tried(result: ToolResult, tools: ToolRegistry) -> bool:
    if result.is_error and error_kind(result.content) in _NEVER_RAN:
        return False
    tool = tools.get(result.name)
    return tool is None or not tool.reads


def not_done(answer: str) -> bool:
    return re.sub(r"\W+", " ", answer).strip().upper().startswith("NOT DONE")
