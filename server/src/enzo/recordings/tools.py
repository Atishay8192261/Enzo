"""Recordings to notes (EZ-16, ADR 0078): a recording becomes a transcript in the Library, with
the user's own OpenAI key, after one card that names its length and what it will cost; the
action items in it are saved as tracked items and reminders only after a second card.

- ``transcribe_recording``: always asks (it costs money and sends the sound to OpenAI). The
  card's file, length and cost are pinned to the recording's bytes: a file changed after the
  card is refused. The pieces are sent one at a time, in order; the transcript is saved as
  ``Documents/Recordings/<name>.md``, also when a later piece fails or the turn is stopped
  (what was paid for is kept, and says where it stops).
- ``save_action_items``: the exact items, owners, dates and reminders on one card.

Who said what is not marked: the transcript never guesses speakers. The words are not kept in
the voice ledger (ADR 0052): each piece is a row with its length and cost only.
"""

import asyncio
import contextlib
import hashlib
import tempfile
from collections.abc import Awaitable, Callable, Iterator, Sequence
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path, PurePath
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from enzo.paths import shown
from enzo.people.tracked import Tracked, TrackedRefusedError
from enzo.recordings.audio import RecordingError, length, minutes, pieces
from enzo.schedule.recurrence import zone
from enzo.schedule.store import Schedule, ScheduleRefusedError
from enzo.schedule.tools import user_zone
from enzo.tools.files import FileToolError, Workspace
from enzo.tools.registry import Prepared, Tool, plain_words, tool
from enzo.voice import Voice, VoiceError

#: Where transcripts are saved, inside the Enzo folder.
SAVED = "Documents/Recordings"
#: What Enzo reads as a recording: OpenAI's own list, and the two other common kinds.
AUDIO = frozenset(
    {".aac", ".flac", ".m4a", ".mp3", ".mp4", ".mpeg", ".mpga", ".ogg", ".opus", ".wav", ".webm"}
)
#: A reminder for an action item comes at this time on its day, in the user's zone.
REMIND_AT = time(9, 0)


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TranscribeParams(_Params):
    path: str = Field(
        min_length=1,
        max_length=1000,
        description=(
            "The recording: in the Enzo folder (Documents/meeting.m4a, where a dropped file "
            "lands) or elsewhere on the computer (~/Downloads/call.mp3)."
        ),
    )
    save_as: str | None = Field(
        default=None,
        max_length=300,
        description=(
            "Where to save the transcript in the Enzo folder, ending .md. Leave it out for "
            "Documents/Recordings/<the recording's name>.md."
        ),
    )
    #: Pinned when the card is made: the recording's SHA-256 and length.
    sha256: SkipJsonSchema[str | None] = None
    seconds: SkipJsonSchema[float | None] = None


class TranscriptOut(BaseModel):
    path: str
    location: str
    minutes: int
    #: What OpenAI charged, as it reported it; None: unknown.
    cost_usd: str | None
    #: False: a piece failed or the turn stopped; the transcript ends where it says.
    complete: bool
    stopped: str | None = None
    transcript: str


class ActionItem(_Params):
    what: str = Field(min_length=1, max_length=200, description="The action, short.")
    mine: bool = Field(description="True when the user is the one to do it.")
    who: str | None = Field(
        default=None,
        max_length=60,
        description=(
            "Someone else who is to do it, by the name the recording or the user gives. Never "
            "guess a name."
        ),
    )
    due: date | None = Field(
        default=None, description="Its date, only if the recording or the user gave one."
    )


class ActionItemsParams(_Params):
    source: str = Field(
        min_length=1, max_length=120, description="Where they come from: the recording's name."
    )
    items: list[ActionItem] = Field(min_length=1, max_length=20)


class SavedItem(BaseModel):
    item: int
    title: str
    due: date | None
    reminder: datetime | None


class SkippedItem(BaseModel):
    title: str
    why: str


class SavedItems(BaseModel):
    saved: list[SavedItem]
    skipped: list[SkippedItem]


async def _nothing_kept() -> set[str]:
    return set()


def recording_tools(
    workspace: Path,
    voice: Voice,
    tracked: Tracked,
    schedule: Schedule,
    *,
    private: Sequence[Path] = (),
    on_set: Callable[[], None] = lambda: None,
    kept: Callable[[], Awaitable[set[str]]] = _nothing_kept,
) -> list[Tool[Any, Any]]:
    """``private``: Enzo's own folders, never read (ADR 0050). ``kept``: the Library's paths,
    casefolded, also of files missing now (``Library.paths``)."""
    files = Workspace(workspace)
    #: Transcripts being made now: calls in one reply run side by side, and a second one bound
    #: for the same file would pay for a transcript it could never save.
    making: set[str] = set()

    async def pin(p: TranscribeParams) -> Prepared[TranscribeParams]:
        real = _locate(files, p.path, private)
        status = voice.status()
        if not status.available:
            raise FileToolError(status.reason or "Turning recordings into text is not set up.")
        save_as = _target(p)
        await _free(files, save_as, kept)
        digest, seconds = await asyncio.to_thread(_measure, real)
        # The destination follows the name the brain gave (what delivery reads), not the
        # real file a link leads to.
        pinned = p.model_copy(
            update={"path": str(real), "save_as": save_as, "sha256": digest, "seconds": seconds}
        )
        cost = _cost(seconds, status.per_minute_usd)
        price = (
            ", cost unknown"
            if cost is None
            else ", less than $0.01"
            if cost < Decimal("0.01")
            else f", about ${cost:.2f}"
        )
        summary = (
            f"Turn {real.name} ({minutes(seconds)} min) into text with your {status.account} "
            f"account ({status.model}{price}). The sound is sent to {status.account}; the "
            f"transcript is saved as {save_as}."
        )
        return Prepared(pinned, summary=summary)

    @tool(
        name="transcribe_recording",
        description=(
            "Turn a recording (a meeting, a call, a voice memo) into a transcript with the "
            "user's own OpenAI key, saved in the Library under Documents/Recordings. The user "
            "sees its length and cost first. The transcript does not say who spoke."
        ),
        requires_approval=True,
        always_asks="it costs money and sends the recording to OpenAI",
        untrusted_output=True,
        timeout_s=3600,
        activity=lambda p: f"Turning {_name(p.path)} into text",
        delivers=_target,
        prepare=pin,
    )
    async def transcribe_recording(p: TranscribeParams) -> TranscriptOut:
        if p.sha256 is None or p.seconds is None:
            raise FileToolError("This recording was not shown on a card first.")
        real = Path(p.path)
        save_as = _target(p)
        # Held by the real file it names: ``call.md`` and ``./call.md`` are one transcript.
        with _reserved(making, save_as, files.resolve(save_as)):
            await _free(files, save_as, kept)
            return await _transcribe(files, voice, real, p.sha256, p.seconds, save_as)

    def saving(p: ActionItemsParams) -> str:
        return f"Saving {len(p.items)} action items from {plain_words(p.source, 60)}"

    @tool(
        name="save_action_items",
        description=(
            "Save the action items from a recording or meeting as tracked items, each with a "
            "reminder on its date at 9:00, after the user approves the list. Only items the "
            "recording or the user states; owners and dates are never guessed."
        ),
        requires_approval=True,
        summary=lambda p: _plan(p, datetime.now(zone(user_zone()))),
        activity=saving,
    )
    async def save_action_items(p: ActionItemsParams) -> SavedItems:
        tz = user_zone()
        now = datetime.now(zone(tz))
        saved: list[SavedItem] = []
        skipped: list[SkippedItem] = []
        for a in p.items:
            title = _title(a)
            try:
                made = await tracked.track(
                    title, kind="waiting_for" if not a.mine and a.who else "other", due_on=a.due
                )
            except TrackedRefusedError as exc:
                skipped.append(SkippedItem(title=title, why=str(exc)))
                continue
            at = _reminder(a, now)
            if at is not None:
                try:
                    await schedule.remind(f"{title} (from {p.source})", at=at, timezone=tz)
                except ScheduleRefusedError as exc:
                    skipped.append(SkippedItem(title=f"reminder: {title}", why=str(exc)))
                    at = None
            saved.append(SavedItem(item=made.id, title=title, due=a.due, reminder=at))
        on_set()
        return SavedItems(saved=saved, skipped=skipped)

    return [transcribe_recording, save_action_items]


async def _transcribe(
    files: Workspace, voice: Voice, real: Path, sha256: str, seconds: float, save_as: str
) -> TranscriptOut:
    parts: list[tuple[float, str]] = []
    paid: list[Decimal] = []
    unknown = False
    stopped: str | None = None
    try:
        with tempfile.TemporaryDirectory(prefix="enzo-recording-") as folder:
            # Copied as it is checked: what is sent is exactly what the card showed, even if the
            # file changes after the check.
            copy = Path(folder) / f"recording{real.suffix.lower()}"
            if await asyncio.to_thread(_snapshot, real, copy) != sha256:
                raise FileToolError(f"{real.name} changed after the card: ask again to see it.")
            cut = await asyncio.to_thread(_cut, copy, Path(folder))
            for start, piece in cut:
                try:
                    made = await voice.transcribe(piece.read_bytes())
                except VoiceError as exc:
                    if not parts:
                        raise FileToolError(str(exc)) from None
                    stopped = f"Stopped at {_clock(start)}: {exc}"
                    break
                parts.append((start, made.text))
                if made.cost_usd is None:
                    unknown = True
                else:
                    paid.append(made.cost_usd)
    except RecordingError as exc:
        raise FileToolError(str(exc)) from None
    except asyncio.CancelledError:
        if parts:  # what was paid for is kept
            _save(files, save_as, real, seconds, parts, "Stopped before the end.")
        raise
    if not parts:
        raise FileToolError(f"{real.name} has no sound in it")
    text = _save(files, save_as, real, seconds, parts, stopped)
    written = files.resolve(save_as)
    cost = None if unknown or not paid else f"{sum(paid, Decimal(0)):.4f}"
    return TranscriptOut(
        path=save_as,
        location=shown(written),
        minutes=minutes(seconds),
        cost_usd=cost,
        complete=stopped is None,
        stopped=stopped,
        transcript=text,
    )


def _cut(real: Path, folder: Path) -> list[tuple[float, Path]]:
    """The recording's pieces, written to ``folder``: never all held in memory at once."""
    out: list[tuple[float, Path]] = []
    for n, (start, data) in enumerate(pieces(real)):
        piece = folder / f"{n:04d}.wav"
        piece.write_bytes(data)
        out.append((start, piece))
    return out


def _save(
    files: Workspace,
    save_as: str,
    real: Path,
    seconds: float,
    parts: list[tuple[float, str]],
    stopped: str | None,
) -> str:
    body = "\n\n".join(f"## {_clock(start)}\n\n{words}" for start, words in parts)
    head = (
        f"# {_stem(real)}\n\nTranscript of {real.name} ({minutes(seconds)} min), made "
        f"{datetime.now(zone(user_zone())).date().isoformat()}. It does not say who spoke."
    )
    end = f"\n\n{stopped}" if stopped else ""
    files.create(save_as, f"{head}\n\n{body}{end}\n")
    return body


@contextlib.contextmanager
def _reserved(making: set[str], save_as: str, real: Path) -> Iterator[None]:
    """Holds the file ``save_as`` names for one transcript at a time; another call bound for
    it is refused before it sends anything."""
    key = str(real).casefold()
    if key in making:
        msg = f"Another recording is already being saved as {save_as}: give save_as another name."
        raise FileToolError(msg)
    making.add(key)
    try:
        yield
    finally:
        making.discard(key)


def _snapshot(real: Path, copy: Path) -> str:
    """Copies ``real`` to ``copy`` and gives the SHA-256 of what was copied."""
    digest = hashlib.sha256()
    with real.open("rb") as f, copy.open("xb") as out:
        while block := f.read(1 << 20):
            digest.update(block)
            out.write(block)
    return digest.hexdigest()


def _measure(real: Path) -> tuple[str, float]:
    digest = hashlib.sha256()
    with real.open("rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    try:
        return digest.hexdigest(), length(real)
    except RecordingError as exc:
        raise FileToolError(str(exc)) from None


def _locate(files: Workspace, path: str, private: Sequence[Path]) -> Path:
    """The recording's real path: inside the Enzo folder by its rules (never its hidden folder),
    or anywhere else on the computer but Enzo's own settings."""
    if Path(path).is_absolute() or path.startswith("~"):
        real = Path(path).expanduser().resolve()
        root = files.resolve(".", folder_ok=True)
        if real.is_relative_to(root):
            real = files.resolve(real.relative_to(root).as_posix())
    else:
        real = files.resolve(path)
    for folder in private:
        mine = folder.expanduser().resolve()
        if real == mine or str(real).casefold().startswith(str(mine).casefold() + "/"):
            raise FileToolError(f"{shown(real)} is in Enzo's own settings folder")
    if real.suffix.lower() not in AUDIO:
        kinds = ", ".join(sorted(AUDIO))
        raise FileToolError(f"{real.name} is not a recording Enzo reads ({kinds})")
    if not real.is_file():
        raise FileToolError(f"there is no file at {shown(real)}")
    return real


def _target(p: TranscribeParams) -> str:
    """Where the transcript goes: the brain's ``save_as``, else one named after the recording.
    Read from the call itself, so the reply attaches the same file (ADR 0038)."""
    return p.save_as or f"{SAVED}/{_stem(PurePath(p.path.replace(chr(92), '/')))}.md"


async def _free(files: Workspace, relative: str, kept: Callable[[], Awaitable[set[str]]]) -> None:
    """A transcript never replaces a file, nor takes the place of a kept one that is missing
    now (that hidden Library entry would come back holding it, also from a temporary chat):
    the brain is told to choose another name."""
    if not relative.lower().endswith(".md"):
        raise FileToolError(f"save_as must end .md: {relative}")
    real = files.resolve(relative)
    if real.exists():
        raise FileToolError(f"{relative} already exists: give save_as another name")
    inside = real.relative_to(files.resolve(".", folder_ok=True)).as_posix()
    if inside.casefold() in await kept():
        msg = f"{relative} is the name of a file kept in the Library: give save_as another name"
        raise FileToolError(msg)


def _stem(real: PurePath) -> str:
    return plain_words(real.stem, 100).replace("/", " ") or "recording"


def _name(path: str) -> str:
    return plain_words(path.replace("\\", "/").rsplit("/", 1)[-1], 60) or "a recording"


def _cost(seconds: float, per_minute: float | None) -> Decimal | None:
    if per_minute is None:
        return None
    return Decimal(str(seconds)) / 60 * Decimal(str(per_minute))


def _clock(seconds: float) -> str:
    whole = int(seconds)
    hours, rest = divmod(whole, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def _title(a: ActionItem) -> str:
    return a.what if a.mine or not a.who else f"{a.who}: {a.what}"


def _reminder(a: ActionItem, now: datetime) -> datetime | None:
    """9:00 on the item's day, in the user's zone, if that is still to come."""
    if a.due is None:
        return None
    at = datetime.combine(a.due, REMIND_AT, tzinfo=now.tzinfo)
    return at if at > now else None


def _plan(p: ActionItemsParams, now: datetime) -> str:
    """The card: each item exactly as it will be saved."""
    lines = [f"Save {len(p.items)} action items from {plain_words(p.source, 120)}:"]
    for a in p.items:
        line = f"- {_title(a)}" + (" (you)" if a.mine else "")
        if a.due is not None:
            line += f", due {a.due:%a %d %b}"
            if _reminder(a, now) is not None:
                line += f", reminder at {REMIND_AT:%H:%M} that day"
        lines.append(line)
    return "\n".join(lines)
