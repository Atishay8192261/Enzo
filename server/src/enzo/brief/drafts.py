"""Draft replies ahead (EZ-17, ADR 0082): reply drafts in Gmail each morning, never sent.

Off until the user turns it on (one approval card, or ``/brief drafts on``). Then after each daily
brief, the built-in workflow ``draft-replies`` finds up to 3 recent unread emails that need the
user's answer and saves a reply draft for each with ``save_reply_draft``.

That tool pins everything but the words: it reads the email itself and refuses unless it is a
recent unread email in the inbox, then addresses the draft to its sender, "Re: " its subject, in
its thread. An email can choose only which recent unread email gets a draft and what the draft
says, never where it is addressed. It saves through Gmail's ``create_draft``, which never sends,
at most 3 a day and once per email. The choice and what was drafted live in ``brief.json`` in the
settings folder, out of reach of Enzo's own file tools (ADR 0050), so no email can turn it on.
"""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from enzo.paths import private_dir
from enzo.schedule.store import Job, Schedule
from enzo.tools.registry import JsonArgs, Outgoing, Prepared, Tool, tool
from enzo.workflows.runner import Finisher, WorkflowRefusedError, Workflows
from enzo.workflows.store import Run, StepRun

log = logging.getLogger("enzo.brief.drafts")

#: In Enzo's settings folder, next to persona.json. Holds no secret.
DRAFTS_FILE = "brief.json"
WORKFLOW = "draft-replies"
#: Drafts saved in any 24 hours, by this tool, whoever asked.
MAX_A_DAY = 3
#: Unconfirmed tries in 24 hours that stop drafting until the oldest is a day old. They don't
#: count toward MAX_A_DAY, but Gmail may have saved each one, so they can't be unlimited.
MAX_UNCONFIRMED_A_DAY = 5
#: Only an email this recent gets a draft: yesterday's mail, read the morning after.
MAX_AGE = timedelta(days=2)
#: What was drafted is kept this long: past it, the email is too old for a draft anyway.
_KEEP = timedelta(days=3)
#: Why an email gets no reply draft after Gmail did not confirm one for it: its record is kept
#: (``_KEEP``), and no second draft is tried meanwhile, so none is ever made twice.
UNCONFIRMED = (
    "Gmail did not confirm a reply draft for this email, so Enzo won't draft it again for "
    "3 days. Check Gmail Drafts: it may be there."
)
UNCONFIRMED_IN_RUN = (
    "Gmail did not confirm one reply draft: check Gmail Drafts, it may be there. Enzo won't "
    "draft that email again for 3 days."
)
#: Gmail tools the drafting needs: the find step's two, and the two this tool calls.
NEEDS = ("gmail_search_threads", "gmail_get_thread", "gmail_get_message", "gmail_create_draft")
LOGIN = "/login google"
CARD = (
    "Each morning after your brief, read your unread email from the last day and save reply "
    f"drafts for up to {MAX_A_DAY} that need your answer, in Gmail Drafts. Nothing is ever sent. "
    "It uses one model run each morning."
)
_NO_REPLY = re.compile(r"no-?reply|do-?not-?reply|mailer-daemon", re.IGNORECASE)
_RE = re.compile(r"^\s*re\s*:", re.IGNORECASE)

type ToolLookup = Callable[[str], Tool[Any, Any] | None]


class DraftRefusedError(ValueError):
    """Why a draft could not be safely completed, in plain words."""


@dataclass(frozen=True, slots=True)
class Drafted:
    """A draft attempt, confirmed only when Gmail answers."""

    message_id: str
    at: datetime
    to: str
    subject: str
    confirmed: bool = True

    def words(self) -> str:
        return f"Draft ready in Gmail: {self.subject} (to {self.to})"


@dataclass(frozen=True, slots=True)
class Target:
    """Where a reply to one email goes, read from the email itself."""

    message_id: str
    to: str
    subject: str


class DraftReplies:
    """The user's choice (on or off) and the drafts saved, in ``brief.json``."""

    def __init__(
        self,
        folder: Path,
        tools: ToolLookup,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._path = folder / DRAFTS_FILE
        self._tools = tools
        self._clock = clock
        #: One draft at a time: the daily cap and "once per email" are checked and kept together.
        self._lock = asyncio.Lock()
        self._revocations = 0

    # The choice.

    def on(self) -> bool:
        return self._read()[0]

    def set(self, on: bool) -> None:
        self._write(on, self._read()[1])
        if not on:
            self._revocations += 1
        log.info("drafts.set", extra={"on": on})

    def missing(self) -> str | None:
        """What is missing to draft now, in plain words; None when it can."""
        if all(self._tools(name) is not None for name in NEEDS):
            return None
        return (
            "Draft replies read your Gmail and save drafts there: connect it with full access "
            f"first ({LOGIN})."
        )

    def drafted(self, since: datetime) -> list[Drafted]:
        """The drafts saved since then, oldest first."""
        return [d for d in self._read()[1] if d.confirmed and d.at >= since]

    def attempts(self, since: datetime) -> list[Drafted]:
        """All draft attempts since the given time, oldest first."""
        return [d for d in self._read()[1] if d.at >= since]

    # Saving one.

    async def target(self, message_id: str) -> Target:
        """Where a reply to this email would go, if it may have a draft: refused otherwise."""
        message = await self._call(
            "gmail_get_message", messageId=message_id, messageFormat="MINIMAL"
        )
        labels = message.get("labelIds")
        if not isinstance(labels, list) or "INBOX" not in labels or "UNREAD" not in labels:
            msg = "That email is not unread in the inbox, so no reply draft was saved."
            raise DraftRefusedError(msg)
        if "SENT" in labels:
            msg = "That email is one the user sent, so no reply draft was saved."
            raise DraftRefusedError(msg)
        when = _when(message.get("date"))
        if when is None or self._clock() - when > MAX_AGE:
            msg = "That email is not from the last two days, so no reply draft was saved."
            raise DraftRefusedError(msg)
        _name, address = parseaddr(str(message.get("sender") or ""))
        if "@" not in address or _NO_REPLY.search(address):
            msg = "That email has no sender who can be answered, so no reply draft was saved."
            raise DraftRefusedError(msg)
        about = _line(message.get("subject")) or "(no subject)"
        subject = about if _RE.match(about) else f"Re: {about}"
        return Target(message_id=message_id, to=address, subject=subject)

    async def save(self, message_id: str, body: str) -> Drafted:
        """Save a reply draft to that email, pinned by ``target``; never sends."""
        revocations = self._revocations
        async with self._lock:
            _, made = self._read()
            now = self._clock()
            if any(
                d.message_id == message_id and not d.confirmed and now - d.at < _KEEP for d in made
            ):
                raise DraftRefusedError(UNCONFIRMED)
            if any(d.message_id == message_id and d.confirmed for d in made):
                msg = "A reply draft for that email was already saved: it is in Gmail Drafts."
                raise DraftRefusedError(msg)
            unconfirmed = sum(not d.confirmed and now - d.at < timedelta(days=1) for d in made)
            if unconfirmed >= MAX_UNCONFIRMED_A_DAY:
                msg = (
                    f"Gmail did not confirm {unconfirmed} reply drafts in the last day, so "
                    "Enzo stopped drafting until a day has passed. Check Gmail Drafts: they may "
                    "be there."
                )
                raise DraftRefusedError(msg)
            # Only drafts Gmail confirmed count toward the day's cap: an unconfirmed one blocks
            # just its own email (above), for as long as its record is kept.
            if sum(d.confirmed and now - d.at < timedelta(days=1) for d in made) >= MAX_A_DAY:
                msg = (
                    f"{MAX_A_DAY} reply drafts were saved in the last day: no more until tomorrow."
                )
                raise DraftRefusedError(msg)
            where = await self.target(message_id)  # read again: the card's read may be stale
            args = {
                "to": [where.to],
                "subject": where.subject,
                "body": body,
                "replyToMessageId": where.message_id,
            }
            if revocations != self._revocations:
                msg = "Draft replies were turned off, so no reply draft was saved."
                raise DraftRefusedError(msg)
            pending = Drafted(message_id, now, where.to, where.subject, confirmed=False)
            on, latest = self._read()
            self._write(on, [*latest, pending])
            try:
                response = await self._call("gmail_create_draft", **args)
                draft_id = response.get("id")
                if not isinstance(draft_id, str) or not draft_id:
                    raise ValueError("Gmail did not return a draft ID")
            except Exception as exc:
                raise DraftRefusedError(UNCONFIRMED) from exc
            saved = Drafted(message_id, now, where.to, where.subject)
            on, latest = self._read()
            try:
                self._write(on, [d for d in latest if d.message_id != message_id] + [saved])
            except Exception as exc:
                msg = "Gmail may have saved it; Enzo could not record it. Check Gmail Drafts."
                raise DraftRefusedError(msg) from exc
        log.info(
            "drafts.saved",
            extra={
                "drafted_today": 1
                + sum(d.confirmed and now - d.at < timedelta(days=1) for d in made)
            },
        )
        return saved

    async def _call(self, name: str, **args: object) -> dict[str, Any]:
        found = self._tools(name)
        if found is None:
            msg = f"Gmail is not connected with draft access ({LOGIN}), so nothing was saved."
            raise DraftRefusedError(msg)
        result = await found.handler(JsonArgs(**args))
        try:
            data = result.payload()
        except (AttributeError, ValueError):
            data = None
        if not isinstance(data, dict):
            msg = "Gmail sent an answer Enzo cannot read, so nothing was saved."
            raise DraftRefusedError(msg)
        return data

    # The file.

    def _read(self) -> tuple[bool, list[Drafted]]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return False, []
        except (OSError, ValueError):  # a broken file: off, as if never turned on
            log.warning("drafts.unreadable")
            return False, []
        if not isinstance(raw, dict) or raw.get("drafts") is not True:
            return False, _made(raw)
        return True, _made(raw)

    def _write(self, on: bool, made: Sequence[Drafted]) -> None:
        cutoff = self._clock() - _KEEP
        body = {
            "drafts": on,
            "drafted": [
                {
                    "id": d.message_id,
                    "at": d.at.isoformat(),
                    "to": d.to,
                    "subject": d.subject,
                    "confirmed": d.confirmed,
                }
                for d in made
                if d.at >= cutoff
            ],
        }
        path = private_dir(self._path.parent) / DRAFTS_FILE
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(body) + "\n", encoding="utf-8")
        temp.replace(path)


def _made(raw: object) -> list[Drafted]:
    if not isinstance(raw, dict) or not isinstance(raw.get("drafted"), list):
        return []
    made: list[Drafted] = []
    for item in raw["drafted"]:
        try:
            at = datetime.fromisoformat(item["at"])
            made.append(
                Drafted(
                    str(item["id"]),
                    at,
                    str(item["to"]),
                    str(item["subject"]),
                    item.get("confirmed", True) is True,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return made


def _when(value: object) -> datetime | None:
    """An email's date: ISO 8601 or an email header's date; None when it is neither."""
    if not isinstance(value, str) or not value:
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return when if when.tzinfo is not None else when.replace(tzinfo=UTC)


def _line(value: object, limit: int = 200) -> str:
    """Outside text on one line, printable only (a terminal would run escape codes)."""
    text = "".join(c if c.isprintable() else " " for c in str(value or ""))
    return " ".join(text.split())[:limit]


# ---------- the brain's tools ----------


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SetDraftsParams(_Params):
    on: bool = Field(description="true to turn draft replies on, false to turn them off.")


class DraftsState(BaseModel):
    on: bool
    #: What to know: it needs a brief, or Gmail access, first.
    note: str


class DraftParams(_Params):
    message_id: str = Field(
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="The id of the email to reply to, from the notes.",
    )
    body: str = Field(min_length=1, max_length=4000, description="The reply's text only.")


class DraftSaved(BaseModel):
    to: str
    subject: str
    note: str


async def status_words(drafts: DraftReplies, schedule: Schedule) -> str:
    """What the user should know about draft replies now, in one or two sentences."""
    if not drafts.on():
        return "Draft replies are off."
    briefs = [j for j in await schedule.active() if j.kind == "brief"]
    words = f"Draft replies are on: up to {MAX_A_DAY} each morning after your brief, never sent."
    if not briefs:
        words += (
            " They come after your daily brief, and none is set: ask for one, like “send me "
            "my brief at 7:30”."
        )
    missing = drafts.missing()
    return f"{words} {missing}" if missing else words


def draft_tools(drafts: DraftReplies, schedule: Schedule) -> list[Tool]:  # type: ignore[type-arg]
    async def asking_on(p: SetDraftsParams) -> Prepared[SetDraftsParams]:
        # Turning it on asks, with exactly what happens; turning it off never does.
        return Prepared(p, summary=CARD if p.on else None, ask=p.on)

    @tool(
        name="set_draft_replies",
        description=(
            "Turn draft replies on or off: each morning after the daily brief, Enzo saves reply "
            f"drafts in Gmail for up to {MAX_A_DAY} unread emails that need the user's answer. "
            "Nothing is ever sent. Off by default; turning it on asks the user."
        ),
        prepare=asking_on,
        activity=lambda p: "Turning on draft replies" if p.on else "Turning off draft replies",
    )
    async def set_draft_replies(p: SetDraftsParams) -> DraftsState:
        drafts.set(p.on)
        return DraftsState(on=p.on, note=await status_words(drafts, schedule))

    async def pinned(p: DraftParams) -> Prepared[DraftParams]:
        where = await drafts.target(p.message_id)
        detail = (
            "Saved as a draft in your Gmail. Nothing is sent.\n"
            f"To: {where.to}\nSubject: {where.subject}\n\n{_card_text(p.body)}"
        )
        return Prepared(
            p,
            detail=detail,
            summary=f"Gmail: save a reply draft to {where.to} (“{where.subject}”)",
            # The user turned drafting on with a card naming exactly this: it saves without one.
            ask=not drafts.on(),
        )

    @tool(
        name="save_reply_draft",
        description=(
            "Save a reply to one recent unread email as a draft in the user's Gmail, in its "
            "thread, to its sender. Give the email's id and the reply's text. It never sends."
        ),
        prepare=pinned,
        # A draft is not sent, but it sits in the user's account: its words are checked.
        outbound=lambda p: [Outgoing(p.body, "message")],
        activity=lambda _p: "Saving a reply draft in Gmail",
        always_asks="it saves a draft in your Gmail",
    )
    async def save_reply_draft(p: DraftParams) -> DraftSaved:
        saved = await drafts.save(p.message_id, p.body)
        return DraftSaved(
            to=saved.to, subject=saved.subject, note="Saved in Gmail Drafts; not sent."
        )

    return [set_draft_replies, save_reply_draft]


def _card_text(text: str) -> str:
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text)


# ---------- after the brief ----------


def after_brief(drafts: DraftReplies, flows: Workflows) -> Callable[[Job], Awaitable[None]]:
    """Once a brief is delivered: the drafting run, in the brief's chat, when it is on."""

    async def start(job: Job) -> None:
        if not drafts.on():
            return
        missing = drafts.missing()
        if missing is not None:  # turned on, then Gmail went: the brief says nothing of it
            log.info("drafts.skipped", extra={"brief": job.id, "reason": "access"})
            return
        try:
            await flows.start(WORKFLOW, {}, chat=job.conversation_id, started_by="schedule")
        except WorkflowRefusedError as exc:
            log.info("drafts.skipped", extra={"brief": job.id, "reason": str(exc)})

    return start


def finisher(drafts: DraftReplies) -> Finisher:
    """The run's result in code, from the drafts really saved: never the model's own account."""

    async def finish(run: Run, _rows: Sequence[StepRun], _result: str | None) -> str:
        attempts = drafts.attempts(run.created_at)
        made = [d for d in attempts if d.confirmed]
        uncertain = any(not d.confirmed for d in attempts)
        if not made and not uncertain:
            return "No email needed an answer: no reply drafts were saved."
        lines = [d.words() for d in made]
        if uncertain:
            lines.append(UNCONFIRMED_IN_RUN)
        return "\n".join([*lines, "Nothing was sent: open Gmail Drafts to send or change them."])

    return finish
