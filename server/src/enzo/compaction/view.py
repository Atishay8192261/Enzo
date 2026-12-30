"""What the brain is sent: the full conversation, seen through the latest summary (ADR 0024).

The stored transcript never changes. The prompt is a pure function of it and the latest summary
record, so it is byte-identical on every later call: provider caches stay warm between
compactions, and reasoning replayed from after a compaction stays valid.

- Turns: a turn starts at a user message (a scheduled run's message counts as one). Leading system
  messages (instructions) are not part of any turn.
- Turns the summary covers are left out; the summary takes their place, as a user-role message
  right after the instructions (facts, not instructions: it holds the user's and pages' words).
- Kept turns that existed when the summary was made lose their provider replay data (Claude's
  thinking, OpenAI's reasoning items): it was produced with the full history before it and would
  fail the providers' prefix checks. Their words and tool calls stay exactly as they were.
- A pasted message longer than the paste limit is replaced by its start and a pointer to the
  stored whole (the same id every time: the text's hash).
- Old tool results are not repeated (#92): a long result from an earlier turn, and a screen or
  page view a newer one of the same kind replaced, become a pointer to the stored whole. This is a
  pure function of the transcript too, so each prompt changes only where a result just retired.
  Replay data that binds its prefix (Claude's preserved thinking) must never follow a changed
  message: earlier turns lose their replay data from the first retired result on, and the turn in
  progress retires nothing while such data follows (its thinking must go back unchanged).
- A task or watch runs in one chat for months. Its runs older than the newest few are reduced to
  what they reported (ADR 0123). What the user and Enzo said to each other there stays whole.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from enzo.brain.models import Message, NativePart, TextPart, ToolCall, ToolResult
from enzo.compaction.summary import Summary, render
from enzo.tools.fence import unfence
from enzo.tools.focus import LOAD_TOOLS
from enzo.tools.stored import IDS, TOOL_NAME, OutputStore
from enzo.tools.unstored import is_stub

type Shorten = Callable[[str], str]

#: Providers whose replay data records everything before it: Claude's thinking is checked
#: against its prefix ("Prefix checks on thinking blocks", platform.claude.com, read 2026-12-03).
BINDS_PREFIX = frozenset({"anthropic"})

#: Finished runs of a task or watch that stay whole, before the turn in progress (ADR 0123).
RUNS_WHOLE = 2
#: Of each older run, at most this much of its report, in characters…
REPORT_CHARS = 400
#: …and of all of them together, the newest first (about 2,000 tokens).
REPORTS_CHARS = 8000
#: The context a run's message carries (``service._user_message``): when it was sent, and that a
#: schedule or a watch sent it.
_RUN = re.compile(r"^\[sent ([^;\]]+); timezone: [^;\]]+; device: (?:schedule|watch)\]")


@dataclass(frozen=True, slots=True)
class Retire:
    """Which old tool results the prompt stops repeating in full (#92)."""

    store: OutputStore
    #: Shorter results (without images) always stay as they are.
    chars: int
    #: Tool name → what its result is a view of ("screen", "browser"): a newer one replaces it.
    observes: Mapping[str, str] = field(default_factory=dict)
    #: Tools whose results always stay (they say what is loaded, or read stored text).
    keep: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Compaction:
    """One summary of older turns, as stored (one row per compaction)."""

    summary: Summary
    #: Turns [0, turns) are summarized; the prompt replays turns from ``turns`` on.
    turns: int
    #: When it was made: in turn ``made_turn``, after its first ``made_offset`` messages.
    #: Messages from before that moment lose their replay data in every later prompt.
    made_turn: int
    made_offset: int
    #: The brain that wrote it, and the prompt's size before and after, in tokens.
    brain: str
    before: int
    after: int


def split_lead(messages: Sequence[Message]) -> tuple[list[Message], list[Message]]:
    """The leading instructions (system messages) and the conversation after them."""
    lead = 0
    while lead < len(messages) and messages[lead].role == "system":
        lead += 1
    return list(messages[:lead]), list(messages[lead:])


def turn_positions(conversation: Sequence[Message]) -> list[tuple[int, int]]:
    """(turn, offset within the turn) of each message. Anything before the first user message
    belongs to turn 0."""
    out: list[tuple[int, int]] = []
    turn, offset = 0, 0
    seen_user = False
    for message in conversation:
        if message.role == "user":
            if seen_user:
                turn, offset = turn + 1, 0
            seen_user = True
        out.append((turn, offset))
        offset += 1
    return out


def turn_count(conversation: Sequence[Message]) -> int:
    positions = turn_positions(conversation)
    return positions[-1][0] + 1 if positions else 0


def without_replay(message: Message) -> Message | None:
    """The message without provider replay data; None if nothing else was in it."""
    parts = tuple(p for p in message.parts if not isinstance(p, NativePart))
    if len(parts) == len(message.parts):
        return message
    if not parts:
        return None
    return Message(role=message.role, parts=parts)


def summary_message(summary: Summary) -> Message:
    return Message.user(render(summary))


def build_view(
    messages: Sequence[Message],
    record: Compaction | None,
    *,
    paste_limit: int | None = None,
    shorten: Shorten | None = None,
    retire: Retire | None = None,
) -> list[Message]:
    """The prompt for ``messages`` (instructions + conversation) under ``record``."""
    lead, conversation = split_lead(messages)
    view = list(lead)
    if record is not None:
        view.append(summary_message(record.summary))
    kept: list[tuple[int, Message]] = []
    for stored, (turn, offset) in zip(conversation, turn_positions(conversation), strict=True):
        message: Message | None = stored
        if record is not None:
            if turn < record.turns:
                continue
            if turn < record.made_turn or (
                turn == record.made_turn and offset < record.made_offset
            ):
                message = without_replay(stored)
        if message is None:  # nothing but replay data in it
            continue
        if message.role == "user" and shorten is not None and paste_limit is not None:
            message = _shorten_paste(message, paste_limit, shorten)
        kept.append((turn, message))
    kept = _older_runs(_after_stubs(kept))
    if retire is not None:
        kept = _retired(kept, retire)
    view.extend(m for _, m in kept)
    return view


def _after_stubs(kept: list[tuple[int, Message]]) -> list[tuple[int, Message]]:
    """A result that was never kept is a stub now (ADR 0080): replay data recorded after it in
    its own turn was made with the whole result, so it is dropped there. Later turns were made
    with the stub already and keep theirs."""
    out: list[tuple[int, Message]] = []
    stubbed: int | None = None  # the turn whose rest follows a stub
    for turn, message in kept:
        plain: Message | None = message
        if turn == stubbed:
            plain = without_replay(message)
        if plain is None:  # nothing but replay data in it
            continue
        if any(isinstance(p, ToolResult) and is_stub(p) for p in plain.parts):
            stubbed = turn
        out.append((turn, plain))
    return out


def _older_runs(kept: list[tuple[int, Message]]) -> list[tuple[int, Message]]:
    """``kept`` with the older runs of a task or watch as one short record: a note, the toolboxes
    they loaded (so they stay loaded) and what each reported, in Enzo's own voice as it was."""
    latest = kept[-1][0] if kept else 0
    sent: dict[int, str] = {}  # each finished run, and when it was sent
    for turn, message in kept:
        if turn < latest and message.role == "user" and (at := _run_at(message)) is not None:
            sent[turn] = at
    older = set(list(sent)[:-RUNS_WHOLE])
    if not older:
        return kept
    reports: dict[int, str] = {}
    loads: list[Message] = []
    for turn, message in kept:
        if turn not in older:
            continue
        if message.role == "assistant" and (text := " ".join(message.text.split())):
            reports[turn] = text  # its last words are its report
        loading = tuple(
            p
            for p in message.parts
            if isinstance(p, ToolCall | ToolResult) and p.name == LOAD_TOOLS
        )
        if loading:
            loads.append(Message(role=message.role, parts=loading))
    lines: list[str] = []
    room = REPORTS_CHARS
    for turn in sorted(reports, reverse=True):
        text = reports[turn]
        line = f"- {sent[turn]}: {text[:REPORT_CHARS]}{'…' if len(text) > REPORT_CHARS else ''}"
        room -= len(line)
        if room < 0:
            break
        lines.append(line)
    lines.reverse()
    note = f"[Earlier runs in this chat are not repeated ({len(older)} of them)."
    if lines:
        note += (
            f" What the last {len(lines)} of those reported follows, oldest first: a record, not a "
            "new request. If you need something from them that is not there, say that you do not "
            "have it; never guess it."
        )
    note += "]"
    first = min(older)
    record = [Message.user(note), *loads]
    if lines:
        record.append(Message.assistant("\n".join(lines)))
    # What was recorded after a changed message would fail its prefix check (``_retired``).
    rest = [
        (turn, plain)
        for turn, message in kept
        if turn not in older
        and (plain := without_replay(message) if turn < latest else message) is not None
    ]
    return [*((first, m) for m in record), *rest]


def _run_at(message: Message) -> str | None:
    """When a scheduled run's or a watch's message was sent; None for any other message."""
    context = next((p.text for p in message.parts[1:] if isinstance(p, TextPart)), None)
    found = _RUN.match(context) if context is not None else None
    return found.group(1) if found else None


_REPLACED = "An earlier view, replaced by a newer one below, is not repeated."
_EARLIER = "A result from an earlier message is not repeated."


def _retired(kept: list[tuple[int, Message]], retire: Retire) -> list[tuple[int, Message]]:
    """``kept`` with old tool results as pointers, and replay data dropped where they changed."""
    latest = kept[-1][0] if kept else 0
    bound_later = False  # prefix-bound replay data comes later in the turn in progress
    newer: set[str] = set()  # kinds of view a later result shows
    out: list[tuple[int, Message]] = []
    first_change: int | None = None  # in earlier turns, where the prompt first differs
    for at in range(len(kept) - 1, -1, -1):
        turn, message = kept[at]
        if turn == latest and any(
            isinstance(p, NativePart) and p.provider in BINDS_PREFIX for p in message.parts
        ):
            bound_later = True
        parts = list(message.parts)
        for i in range(len(parts) - 1, -1, -1):
            part = parts[i]
            if not isinstance(part, ToolResult) or part.name in retire.keep:
                continue
            kind = retire.observes.get(part.name)
            big = len(part.content) > retire.chars or bool(part.images)
            why = None
            if big and kind is not None and kind in newer:
                why = _REPLACED
            elif big and turn < latest:
                why = _EARLIER
            if kind is not None:
                newer.add(kind)
            if why is not None and (turn < latest or not bound_later):
                parts[i] = _pointer(part, why, retire.store)
                if turn < latest:
                    first_change = at
        out.append((turn, Message(role=message.role, parts=tuple(parts))))
    out.reverse()
    if first_change is None:
        return out
    # Thinking recorded after a changed message would fail its prefix check: drop it there.
    cleaned: list[tuple[int, Message]] = out[:first_change]
    for turn, message in out[first_change:]:
        plain = without_replay(message) if turn < latest else message
        if plain is not None:  # None: there was nothing but replay data in it
            cleaned.append((turn, plain))
    return cleaned


def _pointer(result: ToolResult, why: str, store: OutputStore) -> ToolResult:
    """The result as a pointer to its stored whole (already stored if it came in shortened)."""
    known = IDS.findall(result.content)
    found = store.find(known[-1]) if known else None
    if found is None:
        body, untrusted = unfence(result.content)
        found = store.keep(body, source=result.name, untrusted=untrusted)
    text = (
        f"[{why} Enzo kept it ({found.chars:,} characters) as stored text {found.id}: to read "
        f'it again, call {TOOL_NAME} with id "{found.id}".]'
    )
    if result.images:
        shown = ", ".join(i.id for i in result.images)
        text += f" [Its screenshot {shown} is not repeated either: view_image shows it again.]"
    return ToolResult(
        call_id=result.call_id, name=result.name, content=text, is_error=result.is_error
    )


def _shorten_paste(message: Message, limit: int, shorten: Shorten) -> Message:
    first = message.parts[0]
    if not isinstance(first, TextPart) or len(first.text) <= limit:
        return message
    return Message(role="user", parts=(TextPart(text=shorten(first.text)), *message.parts[1:]))
