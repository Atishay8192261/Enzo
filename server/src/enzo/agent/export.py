"""A chat as Markdown, to keep or share outside Enzo (EZ-03, ADR 0069).

What the person saw, in order: their words, Enzo's replies, each step as one line with how it
went, what they approved or declined, the files a reply made (linked from the export's folder)
and its cards. Never the context part sent with each message, memory or other notes, a tool's
arguments or results, or replay data: those are for the model, not the reader. The whole text
then passes through ``enzo.redact`` and ``hide_secrets``: a key pasted into the chat by mistake, or
a secret typed with a label ("password: …", ADR 0087), does not leave in it.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

from enzo.agent.delivery import FileOut
from enzo.brain.models import ImagePart, Message, TextPart, ToolCall, ToolResult
from enzo.memory.guard import hide_secrets
from enzo.redact import redact
from enzo.tools.cards import Card

#: Where exports are saved, inside the Enzo folder.
FOLDER = "Exports"
SOME_STEP = "Working on a step"
#: How a finished step went, after its words; the same words the apps use.
_STATUS = {"ok": "", "stopped": " · stopped", "skipped": " · not run", "failed": " · failed"}
#: Who wrote a message the user did not type (``messages.origin``).
_ORIGIN = {
    "schedule": "Scheduled run",
    "watch": "Watch",
    "brief": "Helper's brief",
    "signin": "Run again after sign-in",
}


@dataclass(frozen=True, slots=True)
class Decision:
    """What the user said to a step that asked first."""

    approved: bool | None
    summary: str | None
    #: "rule": "Approve for this session" let it through without a card.
    scope: str | None = None


def chat_markdown(  # noqa: PLR0913 - one stored chat, in its parts
    *,
    title: str,
    history: Sequence[Message],
    times: Sequence[datetime],
    origins: dict[int, str],
    label: Callable[[ToolCall], str],
    decisions: dict[str, Decision],
    files: dict[int, list[FileOut]],
    cards: dict[int, list[Card]],
    zone: ZoneInfo,
    now: datetime,
) -> str:
    """The chat as one Markdown document. ``times`` lines up with ``history``; ``files`` and
    ``cards`` are keyed by the message they go with (``Delivery.per_message``,
    ``cards_per_message``); ``decisions`` by tool call id."""
    results = _results(history)
    out = [f"# {_line(title)}", ""]
    stamped = [t.astimezone(zone) for t in times]
    if stamped:
        first, last = _when(stamped[0]), _when(stamped[-1])
        span = first if first == last else f"{first} to {last}"
        out += [f"{span}. Exported from Enzo on {_when(now.astimezone(zone))}.", ""]
    previous: str | None = None
    for i, message in enumerate(history):
        at = stamped[i] if i < len(stamped) else None
        block = _message(i, message, at, origins, previous)
        if message.role == "assistant":
            # Paragraph, steps, files and each card: separate blocks, a blank line between.
            for part in (
                _steps(message, label, results, decisions),
                [_file(f) for f in files.get(i, [])],
                *(_card(card) for card in cards.get(i, [])),
            ):
                if part:
                    block += ["", *part] if block else part
        if block:
            # A reply after steps reads on from them, under the same heading.
            follows = message.role == "assistant" and previous == "assistant"
            out += [*block, ""] if follows else ["---", "", *block, ""]
            previous = message.role
    return hide_secrets(redact("\n".join(out).rstrip() + "\n"))


def first_words(history: Sequence[Message]) -> str:
    """A chat with no title is named by its first message, as the apps' lists do."""
    for message in history:
        if message.role == "user" and (words := _words(message)):
            return _line(words.splitlines()[0])[:60]
    return ""


#: The longest title in a file name, in bytes: room is left for the date, " (999)" and ".md"
#: within the 255 bytes a file name may have.
NAME_BYTES = 200


def file_name(title: str, now: datetime) -> str:
    """``<chat title> 2026-12-07.md``: a name a person recognises later; never a key in it."""
    words = _line(hide_secrets(redact(title)))[:80].encode()[:NAME_BYTES].decode(errors="ignore")
    return f"{words.strip() or 'Chat'} {now:%Y-%m-%d}.md"


def _message(
    i: int, message: Message, at: datetime | None, origins: dict[int, str], previous: str | None
) -> list[str]:
    stamp = f" · {_when(at)}" if at else ""
    if message.role == "user":
        return _asked(message, origins.get(i), stamp)
    if message.role != "assistant" or not (message.text.strip() or message.tool_calls):
        return []
    text = message.text.strip()
    # A reply after steps reads on from them: one "Enzo" heading per run of messages.
    head = [] if previous == "assistant" else [f"**Enzo**{stamp}"]
    if not text:
        return head
    return [*head, "", text] if head else [text]


def _asked(message: Message, origin: str | None, stamp: str) -> list[str]:
    if origin == "handoff":  # Enzo handing helpers' reports to itself: not for the reader
        return []
    words = _words(message)
    if origin in _ORIGIN:
        return [f"**{_ORIGIN[origin]}**{stamp}", "", words]
    pictures = sum(isinstance(p, ImagePart) for p in message.parts)
    if not words and not pictures:
        return []
    lines = [f"**You**{stamp}"] + (["", _quoted(words)] if words else [])
    return lines + (["", f"_({_n(pictures, 'picture')} attached)_"] if pictures else [])


def _quoted(words: str) -> str:
    """The user's words as a quote: a block that ends with them, so a code fence they opened
    and never closed cannot swallow the replies after it. Redacted first: the quote marks
    would split a key from the word before it ("Bearer" on one line, the token on the next)."""
    return "\n".join(f"> {line}" if line.strip() else ">" for line in redact(words).splitlines())


def _words(message: Message) -> str:
    """The user's own words: the first part. The last text part is the context sent with the
    message (time, device), and memory notes ride after it: never exported."""
    first = message.parts[0]
    return first.text.strip() if isinstance(first, TextPart) else ""


def _steps(
    message: Message,
    label: Callable[[ToolCall], str],
    results: dict[str, str],
    decisions: dict[str, Decision],
) -> list[str]:
    lines: list[str] = []
    for call in message.tool_calls:
        decision = decisions.get(call.id)
        status = results.get(call.id)
        words = _line(label(call)) or SOME_STEP
        if decision is not None and decision.scope != "rule":
            asked = _line(decision.summary or words)
            if decision.approved is None:
                lines.append(f"- Waiting for approval: {asked}")
                continue
            lines.append(f"- {'Approved' if decision.approved else 'Declined'}: {asked}")
            if not decision.approved:
                continue
        elif decision is not None:
            lines.append(f"- Approved for this session: {_line(decision.summary or words)}")
        if status is not None:
            lines.append(f"- {words}{_STATUS[status]}")
    return lines


def _results(history: Sequence[Message]) -> dict[str, str]:
    """Each answered call's status, as the apps word it (``storedStatus`` in @enzo/chat)."""
    out: dict[str, str] = {}
    for message in history:
        for part in message.parts:
            if isinstance(part, ToolResult):
                out[part.call_id] = _status(part)
    return out


def _status(result: ToolResult) -> str:
    if not result.is_error:
        return "ok"
    try:
        kind = json.loads(result.content).get("error")
    except (ValueError, AttributeError):
        return "failed"
    if kind in ("stopped", "unknown"):
        return "stopped"
    return "skipped" if kind in ("declined", "not_run") else "failed"


def _file(f: FileOut) -> str:
    # The export sits in Exports/: the file is one folder up. The path is a file's, not an
    # address: every character that means something in a link (#, ?, %, spaces) is encoded,
    # after redacting (an encoded ":" would hide a bot token from the last pass).
    return f"- File: [{_line(redact(f.name))}](<../{quote(redact(f.path), safe='/')}>)"


def _card(card: Card) -> list[str]:
    lines = [f"**{_line(card.title)}**", ""]
    for item in card.items:
        facts = [item.when, item.where, item.price, item.note]
        bits = [_line(b) for b in facts if b]
        if item.source and item.site:
            bits.append(f"[{_line(item.site)}](<{_target(item.source)}>)")
        lines.append(f"- {_line(item.title)}" + (f": {', '.join(bits)}" if bits else ""))
        if item.detail:
            lines.append(f"  {_line(item.detail)}")
    return lines


def _target(address: str) -> str:
    """A link target inside ``<…>``: angle brackets and line breaks would end it early."""
    return _line(redact(address)).replace("<", "%3C").replace(">", "%3E").replace(" ", "%20")


def _when(at: datetime) -> str:
    return f"{at.day} {at:%b %Y, %H:%M}"


def _line(text: str) -> str:
    """One line: no new lines or control characters break the Markdown around it."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _n(count: int, one: str) -> str:
    return f"{count} {one}{'' if count == 1 else 's'}"
