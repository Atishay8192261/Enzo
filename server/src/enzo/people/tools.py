"""The brain's tools for the people in the user's life and what they track (spec §6.4, §7).

No approval, in general: these are local records, each change shows in the chat as a step ("Noting
about Priya"), and /people, /tracked and People.md show and correct them. Noting someone asks first
in a turn that read outside content, and forgetting someone always asks (ADR 0096). A birthday
reminder is a reminder like any other (no approval: it only ever reminds the user). The rules
(evidence for every fact, one truth, closing only on evidence, never secrets) live in the stores
and come back as errors the brain reads and fixes.
"""

from collections.abc import Callable
from datetime import date, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from enzo.memory.sensitive import FIELD_HELP, Topic
from enzo.people.records import (
    PeopleRefusedError,
    Person,
    PersonFact,
    parse_birthday,
    provenance,
)
from enzo.people.store import NewFact, NewTie, People
from enzo.people.tracked import KEEP, Tracked, TrackedItem, TrackedKind, TrackedRefusedError
from enzo.schedule.tools import user_zone
from enzo.store.recalled import FORGOTTEN
from enzo.today import not_yet, user_today
from enzo.tools.addresses import named_in_all
from enzo.tools.registry import Prepared, Tool, plain_words, tool

ACTIVITY_CHARS = 60


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


_PERSON = Field(
    default=None,
    description=(
        "Someone Enzo already knows: their number (from the people that came with the message, "
        "or find_people), or a name only they go by. Or leave it out and give their name: "
        "someone new is added, and what you say about someone Enzo already knows by that name "
        "is added to them."
    ),
)


class FactIn(_Params):
    kind: Literal["likes", "food", "contact", "other"] = Field(
        description=(
            "likes: what they like or love. food: what they eat or cannot eat (vegetarian, "
            "allergic to nuts). contact: how they like to be reached. other: anything else "
            "durable (where they live or work, their kids' names, a big event)."
        )
    )
    text: str = Field(
        min_length=2, max_length=200, description="The fact, short: 'dark chocolate'."
    )
    replaces: int | None = Field(
        default=None,
        ge=1,
        description="When this corrects a fact Enzo has about them: that fact's number.",
    )
    happened_on: date | None = Field(
        default=None, description="For an event: the date it happened, if known (YYYY-MM-DD)."
    )
    topic: Topic | None = Field(default=None, description=FIELD_HELP)
    safety: bool = Field(
        default=False,
        description=(
            "True for what could hurt them: an allergy, what they never eat, a medical need, "
            "medicine, a disability or access need. Enzo then keeps it in mind in every chat."
        ),
    )


class TieIn(_Params):
    other: int | str = Field(
        description="The other person: their number, or a name Enzo already knows them by."
    )
    relation: str = Field(
        min_length=2,
        max_length=60,
        description="How this person relates to the other: 'sister' in 'Priya is Sam's sister'.",
    )


class NoteParams(_Params):
    person: int | str | None = _PERSON
    name: str | None = Field(
        default=None,
        max_length=80,
        description="A new person's name; for someone Enzo knows, their name corrected.",
    )
    relation: str | None = Field(
        default=None,
        max_length=60,
        description=(
            "How they relate to the user: 'sister', 'manager', 'friend from college'. "
            "It replaces the one Enzo had."
        ),
    )
    aliases: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="Other names they go by: 'Mom', 'Pri'.",
    )
    birthday: str | None = Field(
        default=None,
        max_length=20,
        description="Their birthday: MM-DD, or YYYY-MM-DD when the year is known. It replaces "
        "the one Enzo had.",
    )
    facts: list[FactIn] = Field(default_factory=list, max_length=10)
    ties: list[TieIn] = Field(
        default_factory=list,
        max_length=5,
        description="How they relate to other people Enzo knows ('Priya is Sam's sister').",
    )
    said_by: Literal["user", "inferred"] = Field(
        default="user",
        description="user: they said or confirmed it. inferred: you concluded it yourself.",
    )


class FactOut(BaseModel):
    id: int
    kind: str
    #: "Likes: dark chocolate", "Sister of: Sam".
    fact: str
    #: "you said, 20 Nov 2026, in “Gift ideas”".
    source: str


class LinkOut(BaseModel):
    kind: str
    id: int
    text: str
    status: str


class TrackedOut(BaseModel):
    id: int
    title: str
    #: "lent to Sam".
    what: str
    status: str
    due: date | None
    remains: str | None
    folder: str | None
    person: int | None
    #: Why it was closed, when it is.
    closed_on: str | None = None


class PersonOut(BaseModel):
    id: int
    name: str
    aliases: list[str]
    relation: str | None
    birthday: str | None
    facts: list[FactOut]
    #: Ties either way, as sentences: "Priya is Sam's sister".
    ties: list[str]
    links: list[LinkOut]
    tracked: list[TrackedOut] = []


class Noted(BaseModel):
    person: PersonOut
    created: bool
    added: list[FactOut]
    #: Facts this corrected: no longer used.
    replaced: list[FactOut]
    #: Already known, word for word: not kept twice.
    already_known: list[str]
    #: Birthday reminders that moved to the corrected birthday.
    moved_reminders: list[LinkOut]


class FindParams(_Params):
    query: str | None = Field(
        default=None,
        max_length=200,
        description="A name, a relation ('my sister') or what you look for. Leave it out to list "
        "everyone.",
    )


class PeopleFound(BaseModel):
    people: list[PersonOut]


class ForgetParams(_Params):
    person: int | str = Field(description="Who: their number, or a name only they go by.")
    fact: int | None = Field(
        default=None, ge=1, description="Forget only this fact about them: its number."
    )
    alias: str | None = Field(
        default=None, max_length=80, description="Forget only this other name of theirs."
    )


class ForgotOut(BaseModel):
    forgotten: str
    #: Birthday reminders that stopped with them.
    cancelled_reminders: list[int]


class BirthdayParams(_Params):
    person: int | str = Field(description="Whose birthday: their number, or a name.")
    at: time = Field(default=time(9, 0), description="The local time of day to remind, like 09:00.")
    days_before: int = Field(
        default=0, ge=0, le=60, description="Remind this many days before it (0: on the day)."
    )


class BirthdayOut(BaseModel):
    id: int
    text: str
    #: "every year on 14 Mar at 09:00".
    schedule: str
    #: "Sat 14 Mar 09:00".
    next: str | None


class TrackParams(_Params):
    item: int | None = Field(
        default=None,
        ge=1,
        description="To change an open item: its number. Leave it out for a new one.",
    )
    title: str | None = Field(
        default=None,
        max_length=120,
        description="What is tracked, short, in the user's words: 'Sam has my blue jacket'.",
    )
    kind: TrackedKind | None = Field(
        default=None,
        description=(
            "Needed for a new item. lent: the user lent it out. borrowed: they have someone "
            "else's. owed_to_me: someone owes them. i_owe: they owe someone. waiting_for: a "
            "refund, a reply, a delivery. other."
        ),
    )
    person: int | str | None = Field(
        default=None, description="Who it is with, if it is someone Enzo knows."
    )
    due: date | None = Field(
        default=None, description="When it is due back or expected, if the user said."
    )
    no_due: bool = Field(default=False, description="Changing an item: it has no date any more.")
    remains: str | None = Field(
        default=None,
        max_length=200,
        description="What remains for it to be settled: 'Sam to return it'.",
    )
    folder: str | None = Field(
        default=None,
        max_length=200,
        description="Where its papers live in the user's Enzo folder, if anywhere.",
    )


class CloseParams(_Params):
    item: int = Field(ge=1, description="The tracked item's number.")
    outcome: Literal["done", "dropped"] = Field(
        description="done: settled (returned, paid, arrived). dropped: the user gave up on it."
    )
    evidence: str = Field(
        min_length=3,
        max_length=300,
        description=(
            "What shows it, in the past tense: 'The user said Sam returned the jacket.' A promise "
            "('he will bring it back') is not evidence."
        ),
    )
    basis: Literal["user_confirmed", "verified", "timeline_ended"] = Field(
        description=(
            "user_confirmed: the user said so. verified: a tool result you saw shows it (give "
            "source). timeline_ended: its due date has passed."
        )
    )
    source: str | None = Field(
        default=None, max_length=300, description="Where the evidence can be found again."
    )
    happened_on: date | None = Field(default=None, description="When it happened, if known.")


class ListTrackedParams(_Params):
    include_closed: bool = Field(default=False, description="Also list settled and dropped ones.")


class TrackedList(BaseModel):
    items: list[TrackedOut]


def fact_out(f: PersonFact) -> FactOut:
    return FactOut(id=f.id, kind=f.kind, fact=f.line(), source=provenance(f))


def tracked_out(t: TrackedItem) -> TrackedOut:
    closing = t.closing
    return TrackedOut(
        id=t.id,
        title=t.title,
        what=t.what,
        status=t.status,
        due=t.due_on,
        remains=t.remains,
        folder=f"~/Enzo/{t.path}" if t.path else None,
        person=t.person_id,
        closed_on=closing.evidence if closing else None,
    )


def person_out(p: Person, tracked: list[TrackedItem] | None = None) -> PersonOut:
    return PersonOut(
        id=p.id,
        name=p.name,
        aliases=list(p.aliases),
        relation=p.relation,
        birthday=p.birthday.words() if p.birthday else None,
        facts=[fact_out(f) for f in p.facts],
        ties=[p.tie_words(f) for f in (*(f for f in p.facts if f.kind == "tie"), *p.tied_by)],
        links=[LinkOut(kind=k.kind, id=k.id, text=k.text, status=k.status) for k in p.links],
        tracked=[tracked_out(t) for t in tracked or []],
    )


def _who(p: NoteParams) -> str:
    if p.name and p.person is None:
        return p.name
    return p.person if isinstance(p.person, str) else f"#{p.person}" if p.person else "someone"


def _new_facts(facts: list[FactIn]) -> list[NewFact]:
    """The facts to save, refusing one dated after today: it has not happened (spec §6.5)."""
    for f in facts:
        future = not_yet(f.happened_on)
        if future:
            raise ValueError(future)
    return [NewFact(f.kind, f.text, f.replaces, f.happened_on, f.topic, f.safety) for f in facts]


def _saving(p: NoteParams) -> str:
    said = "you said it" if p.said_by == "user" else "Enzo's own guess"
    parts = [f"relation: {p.relation}"] if p.relation else []
    if p.name and p.person is not None:
        parts.append(f"name: {p.name}")
    parts += [f"other name: {a}" for a in p.aliases]
    parts += [f"birthday: {p.birthday}"] if p.birthday else []
    parts += [f"{f.kind}: {f.text}" for f in p.facts]
    parts += [f"{t.relation} of {t.other}" for t in p.ties]
    what = "; ".join(parts) or "no details"
    return f"Save about {_who(p)}: {what} (marked as {said})"


async def _looking(people: People, p: ForgetParams) -> Prepared[ForgetParams]:
    try:
        who = await people.resolve(p.person)
    except PeopleRefusedError as exc:
        raise ValueError(str(exc)) from None
    if p.fact is not None:
        fact = next((f for f in (*who.facts, *who.tied_by) if f.id == p.fact), None)
        if fact is None:
            msg = f"#{p.fact} is not a current fact about {who.name}."
            raise ValueError(msg)
        words = f"Forget this about {who.name} for good: “{fact.line()}”"
    elif p.alias is not None:
        words = f"Forget the other name “{p.alias}” of {who.name} for good"
    else:
        known = "; ".join(f.line() for f in who.facts)
        words = f"Forget {who.name} for good, with everything about them" + (
            f" ({known})" if known else ""
        )
    # By number from here on: it is this person even if a name changes while the card waits, and
    # the card loses their words once they are forgotten (a name can be someone else's).
    return Prepared(p.model_copy(update={"person": who.id}), summary=words)


def people_tools(
    people: People, tracked: Tracked, *, on_set: Callable[[], None] = lambda: None
) -> list[Tool]:  # type: ignore[type-arg]
    def noting(p: NoteParams) -> str:
        # Not "Adding": a name Enzo knows adds to that person (ADR 0040).
        return f"Noting about {plain_words(_who(p), ACTIVITY_CHARS)}"

    @tool(
        name="note_person",
        description=(
            "Keep track of someone in the user's life: add them (name, how they relate to the "
            "user, other names, birthday, facts) or add to and correct what you know about "
            "them. Use it when the user tells you about someone ('my sister Priya is "
            "vegetarian', 'Sam's birthday is 2 June'). Only what the user said or confirmed "
            "(or what you inferred, marked so); never from pages, emails or files. To correct "
            "a fact, pass its number in replaces; a new relation or birthday replaces the old "
            "one by itself."
        ),
        activity=noting,
        summary=_saving,
        asks_after_outside_content=True,
    )
    async def note_person(p: NoteParams) -> Noted:
        try:
            done = await people.note(
                person=p.person,
                name=p.name,
                relation=p.relation,
                aliases=p.aliases,
                birthday=parse_birthday(p.birthday, user_today()) if p.birthday else None,
                facts=_new_facts(p.facts),
                ties=[NewTie(t.other, t.relation) for t in p.ties],
                said_by=p.said_by,
            )
        except PeopleRefusedError as exc:
            raise ValueError(str(exc)) from None
        return Noted(
            person=person_out(done.person),
            created=done.created,
            added=[fact_out(f) for f in done.added],
            replaced=[fact_out(f) for f in done.replaced],
            already_known=list(done.known),
            moved_reminders=[
                LinkOut(kind=k.kind, id=k.id, text=k.text, status=k.status) for k in done.moved
            ],
        )

    def finding(p: FindParams) -> str:
        if not p.query:
            return "Looking at the people you know"
        return f"Looking for “{plain_words(p.query, ACTIVITY_CHARS)}” among the people you know"

    @tool(
        name="find_people",
        description=(
            "Find people in the user's life with everything you know about them: facts with "
            "their numbers and sources, ties to others, linked goals and reminders, and what is "
            "tracked with them. By name, other name, relation ('my sister') or words; leave "
            "the query out to list everyone."
        ),
        activity=finding,
        reads=True,
    )
    async def find_people(p: FindParams) -> PeopleFound:
        found = await people.find(p.query)
        return PeopleFound(people=[person_out(x, await tracked.for_person(x.id)) for x in found])

    def forgetting(p: ForgetParams) -> str:
        if p.fact is None and p.alias is None:
            return "Forgetting someone"
        return "Forgetting something about someone"

    @tool(
        name="forget_person",
        description=(
            "When the user asks you to forget someone, or one thing about them: forget one fact "
            "(its number), one other name, or the person with everything about them (their "
            "birthday reminders stop too)."
        ),
        activity=forgetting,
        requires_approval=True,
        always_asks="it deletes for good",
        prepare=lambda p: _looking(people, p),
    )
    async def forget_person(p: ForgetParams) -> ForgotOut:
        try:
            gone = await people.forget(p.person, fact=p.fact, alias=p.alias)
        except PeopleRefusedError as exc:
            raise ValueError(str(exc)) from None
        # A forgotten person's or fact's words are gone from every chat: this result that stays
        # in this one never says them (another name forgotten alone is not taken out yet).
        what = gone.what if p.alias is not None else FORGOTTEN
        return ForgotOut(forgotten=what, cancelled_reminders=list(gone.cancelled))

    def birthday(p: BirthdayParams) -> str:
        who = p.person if isinstance(p.person, str) else f"#{p.person}"
        return f"Setting a birthday reminder for {plain_words(who, ACTIVITY_CHARS)}"

    @tool(
        name="remind_birthday",
        description=(
            "Remind the user of someone's birthday every year, on the day or some days before, "
            "from the birthday Enzo knows. It moves by itself if the birthday is corrected."
        ),
        activity=birthday,
    )
    async def remind_birthday(p: BirthdayParams) -> BirthdayOut:
        try:
            link = await people.remind_birthday(
                p.person, at=p.at, days_before=p.days_before, timezone=user_zone()
            )
        except PeopleRefusedError as exc:
            raise ValueError(str(exc)) from None
        on_set()
        return BirthdayOut(id=link.id, text=link.text, schedule=link.status, next=link.next)

    def tracking(p: TrackParams) -> str:
        if p.item is not None:
            return f"Updating tracked item #{p.item}"
        return f"Keeping track: {plain_words(p.title or 'an item', ACTIVITY_CHARS)}"

    @tool(
        name="track_item",
        description=(
            "Keep track of something the user lent or borrowed, money owed either way, or "
            "something they wait for ('Sam has my blue jacket', 'waiting for the refund from "
            "Acme'), with who it is with, when it is due and what remains. With item, change "
            "an open one's details. Closing needs evidence: use close_tracked_item."
        ),
        activity=tracking,
        summary=_kept_words,
        # A record comes with every later message, so an address Enzo made up asks before it is
        # kept (ADR 0104).
        address=lambda p: named_in_all(p.model_dump(mode="json")),
    )
    async def track_item(p: TrackParams) -> TrackedOut:
        try:
            if p.item is None:
                if not p.title or p.kind is None:
                    msg = "A new item needs a title and a kind."
                    raise TrackedRefusedError(msg)
                made = await tracked.track(
                    p.title,
                    kind=p.kind,
                    person=p.person,
                    due_on=p.due,
                    path=p.folder,
                    remains=p.remains,
                )
            else:
                made = await tracked.update(
                    p.item,
                    title=p.title,
                    person=p.person,
                    due_on=None if p.no_due else p.due if p.due else KEEP,
                    remains=p.remains,
                    path=p.folder,
                )
        except TrackedRefusedError as exc:
            raise ValueError(str(exc)) from None
        return tracked_out(made)

    def closing(p: CloseParams) -> str:
        if p.outcome == "done":
            return f"Marking tracked item #{p.item} settled"
        return f"Closing tracked item #{p.item}"

    @tool(
        name="close_tracked_item",
        description=(
            "Close a tracked item when the evidence shows it is settled (the user says the "
            "jacket came back, the refund arrived, a check shows it), or when the user gives up "
            "on it. Do it without being asked as soon as the evidence is there; a promise is "
            "not evidence."
        ),
        activity=closing,
        prepare=lambda p: _closing_card(tracked, p),
        asks_after_outside_content=True,  # security review M5, as close_goal
    )
    async def close_tracked_item(p: CloseParams) -> TrackedOut:
        try:
            closed = await tracked.close(
                p.item,
                outcome=p.outcome,
                evidence=p.evidence,
                basis=p.basis,
                source=p.source,
                happened_on=p.happened_on,
                today=user_today(),
            )
        except TrackedRefusedError as exc:
            raise ValueError(str(exc)) from None
        return tracked_out(closed)

    @tool(
        name="list_tracked_items",
        description=(
            "List what the user is tracking (lent, borrowed, owed, waited for), open ones "
            "first, with their numbers; and, if asked, the settled ones."
        ),
        activity=lambda _p: "Looking at what you're tracking",
        reads=True,
    )
    async def list_tracked_items(p: ListTrackedParams) -> TrackedList:
        found = await tracked.open()
        if p.include_closed:
            found += await tracked.closed()
        return TrackedList(items=[tracked_out(t) for t in found])

    return [
        note_person,
        find_people,
        forget_person,
        remind_birthday,
        track_item,
        close_tracked_item,
        list_tracked_items,
    ]


def _kept_words(p: TrackParams) -> str:
    what = "; ".join(w for w in (p.title, p.remains, p.folder) if w)
    return f"Keep track of “{what}”"


async def _closing_card(tracked: Tracked, p: CloseParams) -> Prepared[CloseParams]:
    item = await tracked.get(p.item)
    what = f"#{p.item}" if item is None else f"#{p.item} “{plain_words(item.title, 120)}”"
    how = "settled" if p.outcome == "done" else "as given up"
    return Prepared(p, summary=f"Close tracked item {what} {how}")
