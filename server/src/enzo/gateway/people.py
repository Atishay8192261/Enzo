"""``/people`` and ``/tracked``: the people in the user's life with where each fact came from, and
what the user tracks (spec §6.4, §15.2, ADR 0036)."""

import uuid
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, params, status
from pydantic import BaseModel

from enzo.gateway.conversations import ServiceDep
from enzo.goals.goals_md import BASIS_WORDS
from enzo.paths import shown
from enzo.people import People, Person, PersonFact, Tracked, TrackedItem, provenance


class FactOut(BaseModel):
    id: int
    kind: str
    #: "Likes: dark chocolate", "Sister of: Sam".
    line: str
    text: str
    said_by: str
    happened_on: date | None
    learned_at: datetime
    chat: str | None
    conversation_id: uuid.UUID | None
    #: All of it in words: "you said, 20 Nov 2026, in “Gift ideas”".
    source: str


class LinkOut(BaseModel):
    kind: str
    id: int
    text: str
    #: A goal's status, or a reminder's schedule in words.
    status: str
    next: str | None


class TrackedOut(BaseModel):
    id: int
    title: str
    kind: str
    #: "lent to Sam".
    what: str
    status: str
    due_on: date | None
    #: "Sat 5 Dec 2026".
    due: str | None
    remains: str | None
    folder: str | None
    person_id: int | None
    person: str | None
    created_at: datetime
    closed_at: datetime | None
    chat: str | None
    #: Why it was closed, in words: "you confirmed, 28 Nov 2026: Sam returned it".
    closing: str | None


class PersonOut(BaseModel):
    id: int
    name: str
    aliases: list[str]
    relation: str | None
    #: "14 March".
    birthday: str | None
    facts: list[FactOut]
    #: Ties either way, as sentences: "Priya is Sam's sister".
    ties: list[str]
    links: list[LinkOut]
    tracked: list[TrackedOut]
    created_at: datetime
    #: The chat Enzo first heard of them in, when it still exists.
    chat: str | None
    added_by_hand: bool


class PeopleOut(BaseModel):
    people: list[PersonOut]
    #: Where the readable copy is, as the user types it: ~/Enzo/People.md.
    file: str | None


class TrackedListOut(BaseModel):
    items: list[TrackedOut]


def people_routes(auth: params.Depends) -> APIRouter:
    router = APIRouter(dependencies=[auth])

    @router.get("/people")
    async def list_people(s: ServiceDep) -> PeopleOut:
        people, tracked = _stores(s.people, s.tracked)
        everyone = await people.all()
        items = await tracked.open()
        return PeopleOut(
            people=[_person(p, [t for t in items if t.person_id == p.id]) for p in everyone],
            file=shown(people.file) if people.file else None,
        )

    @router.get("/people/{person_id}")
    async def one_person(person_id: int, s: ServiceDep) -> PersonOut:
        people, tracked = _stores(s.people, s.tracked)
        await people.read_edits()
        found = await people.get(person_id)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"there is no person #{person_id}")
        return _person(found, await tracked.for_person(person_id))

    @router.get("/tracked")
    async def list_tracked(
        s: ServiceDep, which: Literal["open", "closed"] = "open"
    ) -> TrackedListOut:
        _people, tracked = _stores(s.people, s.tracked)
        found = await tracked.open() if which == "open" else await tracked.closed()
        return TrackedListOut(items=[tracked_out(t) for t in found])

    return router


def _stores(people: People | None, tracked: Tracked | None) -> tuple[People, Tracked]:
    if people is None or tracked is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "people are not set up")
    return people, tracked


def _fact(f: PersonFact) -> FactOut:
    return FactOut(
        id=f.id,
        kind=f.kind,
        line=f.line(),
        text=f.text,
        said_by=f.said_by,
        happened_on=f.happened_on,
        learned_at=f.learned_at,
        chat=f.chat,
        conversation_id=f.conversation_id,
        source=provenance(f),
    )


def tracked_out(t: TrackedItem) -> TrackedOut:
    closing = t.closing
    said = None
    if closing is not None:
        when = closing.happened_on or closing.recorded_at.astimezone().date()
        how = BASIS_WORDS.get(closing.basis or "", "recorded")
        said = f"{how}, {when:%-d %b %Y}: {closing.evidence or ''}".rstrip(": ")
    return TrackedOut(
        id=t.id,
        title=t.title,
        kind=t.kind,
        what=t.what,
        status=t.status,
        due_on=t.due_on,
        due=f"{t.due_on:%a %-d %b %Y}" if t.due_on else None,
        remains=t.remains,
        folder=f"~/Enzo/{t.path}" if t.path else None,
        person_id=t.person_id,
        person=t.person,
        created_at=t.created_at,
        closed_at=t.closed_at,
        chat=t.chat,
        closing=said,
    )


def _person(p: Person, tracked: list[TrackedItem]) -> PersonOut:
    return PersonOut(
        id=p.id,
        name=p.name,
        aliases=list(p.aliases),
        relation=p.relation,
        birthday=p.birthday.words() if p.birthday else None,
        facts=[_fact(f) for f in p.facts],
        ties=[p.tie_words(f) for f in (*(f for f in p.facts if f.kind == "tie"), *p.tied_by)],
        links=[
            LinkOut(kind=k.kind, id=k.id, text=k.text, status=k.status, next=k.next)
            for k in p.links
        ],
        tracked=[tracked_out(t) for t in tracked],
        created_at=p.created_at,
        chat=p.chat,
        added_by_hand=p.edited_by_hand,
    )
