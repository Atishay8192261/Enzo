"""A reply that says a job was done, or is being done now, when no step did it (ADR 0138).

A model, mostly a small one, ends its reply with "Saved." or "I'll set that reminder" and calls no
tool. Enzo knows which steps ran, so it does not guess from the words, which would work in one
language only: it asks the model to do the job now, then gives it to a stronger one, and only
with nothing left to try says what stands in the way. A step that ran and failed is not this
module's: the reply after it is no unproved claim here.
"""

import re
from collections.abc import Sequence
from itertools import pairwise

from enzo.agent.history import error_kind
from enzo.brain.models import BrainResponse, Message, ToolCall, ToolResult
from enzo.steer import last_turn
from enzo.tools.registry import AFTER_ANOTHER, AFTER_OUTSIDE_CONTENT, Outside, ToolRegistry

FROM_ENZO = "[A check by Enzo. The user did not write this and does not see it.]\n"
#: Both are sent after the reply, for one call only: never kept in the chat.
DO_IT_NOW = Message.user(
    f"{FROM_ENZO}"
    "No step that changes anything ran for your last reply. Does it say that something was done "
    "just now, or that you are doing it or will do it now?\n"
    "- Yes: do it now, by calling the tool for it. If none of your tools fits, answer only NOT "
    "DONE.\n"
    "- No (an answer, a question, an offer, a plan, something done earlier, something that waits "
    "for the user or that a helper does): answer only OK."
)
ANOTHER_ROUTE = Message.user(
    f"{FROM_ENZO}"
    "What your last reply says is still not done. Go through all your tools, and the toolboxes "
    "load_tools can load, and take the best route there is: call it now.\n"
    "Only if there is none, write to the user, in the language of this chat, one or two short "
    "sentences: what stands in the way, and what would clear it, like \"It isn't saved yet: your "
    "calendar isn't connected. Connect it under Connections and I'll add it.\" Never tell them "
    "to ask again.\n"
    "If your last reply claims nothing that was not done, answer only OK."
)
#: How often one model is asked in a turn, both notes together.
MOST_LOOKS = 3
#: What the user reads when no route is left and the model gives no reason.
NO_ROUTE = "This isn't done. The AI model found no way to do it; a stronger one might."

#: Errors of a call that never ran.
_NEVER_RAN = frozenset({"invalid_arguments", "unknown_tool"})
#: A question mark that ends the reply, in any script, before a closing mark or an emoji.
_ASKS = re.compile(r"[?？؟;՞፧]\W*$")  # noqa: RUF001 - other scripts' marks, on purpose


def claims_unproved(reply: str, messages: Sequence[Message], tools: ToolRegistry) -> bool:
    """Whether ``reply``, which ends the turn, may claim a job that no step did. Not after a step
    that changes something was tried, whatever came of it: asking for it again could do it twice,
    or press on after a no. Not for a question: a weak model would take the check for a yes. Not
    when the turn read a page or a mail: its words must not gain a step from being asked again."""
    if not reply.strip() or _ASKS.search(reply) or all(t.reads for t in tools.all()):
        return False
    turn = messages[last_turn(messages) :]
    if tools.read_outside_content(turn) == "remote":
        return False
    return not any(_tried(p, tools) for m in turn for p in m.parts if isinstance(p, ToolResult))


def why_ask(
    call: ToolCall, messages: Sequence[Message], tools: ToolRegistry, outside: Outside
) -> str | None:
    """Why a step that changes something, and that a look led to, runs only on the user's own yes:
    outside content in the chat may have asked for it, or an earlier turn tried a step of this
    kind, so it may be the same job again. The history itself shows a look (a reply right after
    a reply), so a turn that resumes asks the same."""
    tool, start = tools.get(call.name), last_turn(messages)
    looked = any(a.role == b.role == "assistant" for a, b in pairwise(messages[start:]))
    if tool is None or tool.reads or not looked:
        return None
    if outside is not None:
        return AFTER_OUTSIDE_CONTENT
    results = (p for m in messages[:start] for p in m.parts if isinstance(p, ToolResult))
    before = any(r.name == call.name and _tried(r, tools) for r in results)
    return AFTER_ANOTHER if before else None


def _tried(result: ToolResult, tools: ToolRegistry) -> bool:
    if result.is_error and error_kind(result.content) in _NEVER_RAN:
        return False
    tool = tools.get(result.name)
    return tool is None or not tool.reads


def said_to_user(answer: BrainResponse | None) -> str | None:
    """What an answer without a call says to the user: nothing for OK or for no answer, None when
    it says that the job is not done."""
    text = answer.text if answer is not None else ""
    plain = re.sub(r"\W+", " ", text).strip().upper()
    if plain.startswith("NOT DONE"):
        return None
    return "" if plain in {"", "OK", "OKAY"} else text.strip()


def without_claims(messages: Sequence[Message]) -> list[Message]:
    """The chat for the brain that takes the job over: without this turn's untrue words, which it
    would believe. What was read and tried stays."""
    start = last_turn(messages)
    return [
        m for i, m in enumerate(messages) if i <= start or m.role != "assistant" or m.tool_calls
    ]


def is_look(message: Message) -> bool:
    return message in (DO_IT_NOW, ANOTHER_ROUTE)
