"""How a tool tells the user to connect an account, in the words of the app they are in.

Tools say it one way, as the terminal does: ``Google is not connected: run /login google``. That is
what is stored, and what a sign-in is recognized by (``named``). On the web there is no such
command, only a button under the reply (ADR 0088 #8): there the brain never reads the command, so
it can't repeat it, whatever the model."""

import re
from collections.abc import Sequence

from enzo.brain.models import Message, NativePart, Part, TextPart, ToolResult, ToolSpec
from enzo.tools.fence import holds_fenced
from enzo.tools.focus import LOAD_TOOLS

#: The accounts whose sign-in is one press, and picks the request up afterwards.
NAMES = {"google": "Google", "github": "GitHub"}
WEB_DEVICE = "web"

#: Not "Connect GitHub Actions to AWS": the button's own words end with the account.
_NAMED = re.compile(r"/login\s+(google|github)\b|\bConnect (Google|GitHub)\b(?! [A-Z])")
_COMMAND = re.compile(
    r"(?P<verb>\b(?:[Rr]un|[Uu]se|with)\s+)?`?/login\s+(?P<account>[a-z]+)\b"
    r"(?:\s+(?P<how>read|own|token|code|key)\b)?`?"
)


def named(text: str) -> str | None:
    """The account ``text`` asks to connect, if any."""
    found = _NAMED.search(text)
    return (found.group(1) or found.group(2)).lower() if found else None


def for_app(view: Sequence[Message], device: str | None) -> list[Message]:
    """The prompt for a reply that is read on ``device``."""
    return [_for_web(m) for m in view] if device == WEB_DEVICE else list(view)


def offered_in(specs: Sequence[ToolSpec], device: str | None) -> list[ToolSpec]:
    """The tools of that prompt: the list of toolboxes names the accounts that are missing."""
    return [
        s.model_copy(update={"description": _COMMAND.sub(_button, s.description)})
        if device == WEB_DEVICE and s.name == LOAD_TOOLS
        else s
        for s in specs
    ]


def _for_web(message: Message) -> Message:
    parts = tuple(_told(p, message.role, i) for i, p in enumerate(message.parts))
    if parts == message.parts:
        return message
    # A provider's own copy of a reply would bring the old words back.
    parts = tuple(p for p in parts if not isinstance(p, NativePart))
    return message.model_copy(update={"parts": parts})


def _told(part: Part, role: str, at: int) -> Part:
    """Only what Enzo itself said: a tool's error, a reply (maybe read in the terminal then), and
    the notes after the user's words, where an older chat can come back. Never the words the user
    typed, nor the outside's."""
    if isinstance(part, ToolResult) and part.is_error and not holds_fenced(part.content):
        return part.model_copy(update={"content": _COMMAND.sub(_button, part.content)})
    enzos = role == "assistant" or (role == "user" and at > 0)
    if isinstance(part, TextPart) and enzos and not holds_fenced(part.text):
        return part.model_copy(update={"text": _COMMAND.sub(_button, part.text)})
    return part


def _button(found: re.Match[str]) -> str:
    beside = (found["verb"] or "").strip() == "with"
    name = NAMES.get(found["account"])
    if name is None or found["how"] not in (None, "read"):
        return "in Settings, Accounts" if beside else "connect it in Settings, Accounts"
    return f"{'with' if beside else 'press'} Connect {name} under this reply"
