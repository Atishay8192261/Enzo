"""Messages the user sent while a turn ran, which joined it after a step (ADR 0117)."""

from collections.abc import Sequence

from enzo.brain.models import Message, TextPart

#: What the brain hears with such a message, and how it is told from one that starts a turn.
STEER_NOTE = (
    "The user sent this while you were working on what they asked before. Take it in from here. "
    "Where it disagrees with something they said earlier, this is what they want now."
)


def joined(message: Message) -> bool:
    """``message`` joined a turn that ran. The note is Enzo's own part, after the user's words."""
    return message.role == "user" and any(
        isinstance(p, TextPart) and p.text.startswith("[sent ") and p.text.endswith(STEER_NOTE)
        for p in message.parts[1:]
    )


def turn_starts(messages: Sequence[Message]) -> list[int]:
    """Where each turn of a chat starts: at a message of the user's that did not join one."""
    return [i for i, m in enumerate(messages) if m.role == "user" and not joined(m)]


def last_turn(messages: Sequence[Message], default: int = 0) -> int:
    return max(turn_starts(messages), default=default)
