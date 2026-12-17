"""People in the user's life (spec §6.4 tier 4, §6.5, ADR 0036): records with ids and evidence,
corrected in place (never two truths), recalled when a message names them, linked to goals and
reminders, and a yearly birthday reminder that follows the birthday."""

import io
import json
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from enzo import logs
from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.brain.tokens import text_tokens
from enzo.context import conversation_var, turn_var
from enzo.goals import Goals
from enzo.people import Birthday, People, PeopleRefusedError, Person, Tracked, people_tools
from enzo.people.names import mentioned
from enzo.people.recall import people_note
from enzo.people.records import PersonFact, parse_birthday
from enzo.people.store import NewFact, NewTie
from enzo.schedule import Schedule
from enzo.schedule.recurrence import describe, next_after, occurrence
from enzo.schedule.store import ScheduleRefusedError
from enzo.store.repository import Store
from enzo.store.schema import JobRow, PersonFactRow
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import client, events, new_conversation
from tests.people.helpers import call, people_part, results, service
from tests.test_logs import reset

LA = "America/Los_Angeles"


async def test_two_people_taught_across_chats_corrected_and_used_in_a_new_chat(
    store: Store, people: People, tracked: Tracked, schedule: Schedule
) -> None:
    """The brief's journey through the gateway: teach facts about two people in two chats,
    correct one, then ask in a new chat: the provider's request carries the person's current
    facts with their numbers and sources, and never the old value."""
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(
                    call(
                        "c1",
                        "note_person",
                        name="Priya",
                        relation="sister",
                        aliases=["Pri"],
                        birthday="03-14",
                        facts=[{"kind": "food", "text": "vegetarian"}],
                    ),
                )
            ),
            Message.assistant("Noted: Priya, your sister."),
            Message.assistant(
                tool_calls=(
                    call(
                        "c2",
                        "note_person",
                        name="Sam",
                        relation="manager",
                        facts=[{"kind": "likes", "text": "dark chocolate"}],
                        ties=[],
                    ),
                )
            ),
            Message.assistant("Noted: Sam, your manager."),
            # The user corrects Priya: she eats fish now.
            Message.assistant(
                tool_calls=(
                    call(
                        "c3",
                        "note_person",
                        person="Pri",
                        facts=[{"kind": "food", "text": "pescatarian", "replaces": 3}],
                    ),
                )
            ),
            Message.assistant("Updated: Priya is pescatarian."),
            Message.assistant("A fish dish for Priya, then."),
        ]
    )
    out = io.StringIO()
    logs.configure(stream=out)
    try:
        async with client(service(store, people, tracked, brain, schedule)) as c:
            one = await new_conversation(c)
            await c.post(f"/conversations/{one}/turns", json={"message": "My sister Priya…"})
            two = await new_conversation(c)
            await c.post(f"/conversations/{two}/turns", json={"message": "My manager Sam…"})
            fix = {"message": "Pri eats fish now, she's pescatarian"}
            await c.post(f"/conversations/{two}/turns", json=fix)
            three = await new_conversation(c)
            ask = {"message": "What should I cook for my sister on Friday?"}
            last = await c.post(f"/conversations/{three}/turns", json=ask)
            assert events(last.text)[-1][1]["text"] == "A fish dish for Priya, then."
            listed = (await c.get("/people")).json()
            priya = (await c.get(f"/people/{listed['people'][0]['id']}")).json()
    finally:
        reset()

    assert people_part(brain.calls[0].messages[-1]) == ""  # no one known yet: nothing sent
    sent = people_part(brain.calls[6].messages[-1])
    assert "#1 Priya (also “Pri”)" in sent  # "my sister" found her by her relation
    assert "Food: pescatarian (#" in sent
    assert "you said" in sent
    assert "vegetarian" not in sent.replace("pescatarian", "")  # the old value is never sent
    assert "#2 Sam" not in sent  # only who the message is about
    assert [p["name"] for p in listed["people"]] == ["Priya", "Sam"]
    assert priya["relation"] == "sister"
    assert priya["birthday"] == "14 March"
    food = next(f for f in priya["facts"] if f["kind"] == "food")
    assert (food["text"], food["conversation_id"]) == ("pescatarian", two)  # where it was said
    assert food["source"].startswith("you said, ")
    fixed = results(brain, 5)[0]
    assert [f["fact"] for f in fixed["replaced"]] == ["Food: vegetarian"]
    # Log lines name numbers, never the words.
    assert "people.recalled" in out.getvalue()
    assert "pescatarian" not in out.getvalue()
    assert "Priya" not in out.getvalue()


async def test_a_correction_replaces_and_the_old_fact_is_kept_but_never_used(
    people: People,
) -> None:
    made = await people.note(name="Priya", facts=[NewFact("likes", "milk chocolate")])
    (old,) = made.added
    fixed = await people.note(
        person=made.person.id, facts=[NewFact("likes", "dark chocolate", replaces=old.id)]
    )
    assert [f.text for f in fixed.person.facts] == ["dark chocolate"]
    assert [f.id for f in fixed.replaced] == [old.id]
    async with people._sessions() as session:
        row = await session.get(PersonFactRow, old.id)
        assert row is not None
        assert row.status == "replaced"  # kept for the record (§6.2)
    with pytest.raises(PeopleRefusedError, match="not a current fact"):
        await people.note(person="Priya", facts=[NewFact("likes", "tea", replaces=old.id)])


async def test_one_relation_and_one_birthday_at_a_time(people: People) -> None:
    made = await people.note(name="Sam", relation="colleague", birthday=Birthday(6, 2))
    again = await people.note(person="Sam", relation="manager", birthday=Birthday(6, 3, 1990))
    assert again.person.relation == "manager"
    assert again.person.birthday == Birthday(6, 3, 1990)
    assert sorted(f.line() for f in again.replaced) == ["Birthday: 2 June", "Relation: colleague"]
    same = await people.note(person=made.person.id, relation="manager")
    assert same.known == ("Relation: manager",)  # said again: not kept twice
    assert [f.kind for f in same.person.facts].count("relation") == 1


async def test_the_same_fact_twice_is_kept_once(people: People) -> None:
    await people.note(name="Ana", facts=[NewFact("likes", "Hiking")])
    again = await people.note(person="Ana", facts=[NewFact("likes", "hiking")])
    assert again.known == ("Likes: Hiking",)
    assert len(again.person.facts) == 1


async def test_saying_more_about_someone_known_by_name_adds_to_them(people: People) -> None:
    """Regression: "My sister Priya …" a second time was refused ("Enzo already knows someone
    called Priya") instead of adding to her: a model naturally passes the name again."""
    made = await people.note(
        name="Priya", relation="sister", birthday=Birthday(3, 14), facts=[NewFact("food", "veg")]
    )
    more = await people.note(name="priya", relation="Sister", facts=[NewFact("likes", "jazz")])
    assert (more.person.id, more.created) == (made.person.id, False)
    assert more.known == ("Relation: sister",)  # the same relation, said again
    assert [f.line() for f in more.added] == ["Likes: jazz"]
    by_alias = await people.note(name="Priya", aliases=["Pri"])
    again = await people.note(name="Pri", birthday=Birthday(3, 14), facts=[NewFact("food", "veg")])
    assert again.person.id == by_alias.person.id == made.person.id  # another name she goes by
    assert again.known == ("Birthday: 14 March", "Food: veg")
    kept = await people.resolve("Priya")
    assert [f.line() for f in kept.facts].count("Relation: sister") == 1
    assert kept.name == "Priya"  # never renamed by the name it was found by


async def test_the_tool_adds_to_someone_named_again(people: People, tracked: Tracked) -> None:
    """What a real model sends the second time the user talks about Priya: her name again."""
    registry = ToolRegistry(people_tools(people, tracked))
    first = await registry.execute(call("c1", "note_person", name="Priya", relation="sister"))
    again = await registry.execute(
        call(
            "c2",
            "note_person",
            name="Priya",
            relation="sister",
            facts=[{"kind": "other", "text": "moving to Berlin in May"}],
        )
    )
    assert (first.status, again.status) == ("ok", "ok"), again.result.content
    noted = json.loads(again.result.content)
    assert noted["created"] is False
    assert noted["person"]["id"] == json.loads(first.result.content)["person"]["id"]
    assert [f["fact"] for f in noted["added"]] == ["Note: moving to Berlin in May"]


async def test_a_known_name_that_says_something_else_asks_which_person_it_is(
    people: People,
) -> None:
    """A different relation or birthday under a known name may be someone else, or a correction:
    the brain is told exactly which call to make for each."""
    await people.note(name="Priya", relation="sister", birthday=Birthday(3, 14))
    for change in ({"relation": "manager"}, {"birthday": Birthday(5, 6)}):
        with pytest.raises(PeopleRefusedError) as refused:
            await people.note(name="Priya", **change)
        said = str(refused.value)
        assert "Enzo already knows someone called Priya: #1 (" in said
        assert "person=1" in said  # the same person: correct them by number
        assert "fuller name" in said  # someone else: tell them apart
    assert len(await people.all()) == 1
    who = await people.resolve("Priya")
    assert (who.relation, who.birthday) == ("sister", Birthday(3, 14))  # nothing changed


async def test_a_second_person_with_a_known_name_is_refused_with_who_it_is(
    people: People,
) -> None:
    await people.note(name="Sam", relation="brother")
    with pytest.raises(
        PeopleRefusedError, match=r"#1 \(relation brother, not manager\)\. .*person=1"
    ):
        await people.note(name="sam", relation="manager")
    await people.note(name="Sam Lee", relation="manager")  # a fuller name tells them apart
    with pytest.raises(PeopleRefusedError, match="already what Enzo calls #1"):
        await people.note(person="Sam Lee", aliases=["Sam"])
    with pytest.raises(PeopleRefusedError, match="#1 is already called Sam"):
        await people.note(person="Sam Lee", name="Sam")


async def test_ties_between_people_read_both_ways_and_are_corrected_in_place(
    people: People,
) -> None:
    sam = (await people.note(name="Sam")).person
    priya = (await people.note(name="Priya", ties=[NewTie(sam.id, "sister")])).person
    assert priya.facts[0].line() == "Sister of: Sam"
    sam = await people.resolve("Sam")
    assert [sam.tie_words(f) for f in sam.tied_by] == ["Priya is Sam's sister"]
    fixed = await people.note(person="Priya", ties=[NewTie("Sam", "cousin")])
    assert [f.line() for f in fixed.person.facts] == ["Cousin of: Sam"]
    assert [f.line() for f in fixed.replaced] == ["Sister of: Sam"]
    with pytest.raises(PeopleRefusedError, match="two different people"):
        await people.note(person="Priya", ties=[NewTie("Priya", "twin")])
    with pytest.raises(PeopleRefusedError, match="knows no one called “Dev”"):
        await people.note(person="Priya", ties=[NewTie("Dev", "friend")])


async def test_every_fact_keeps_who_said_it_when_and_in_which_chat(
    store: Store, people: People
) -> None:
    chat = await store.create_conversation(title="Gift ideas")
    conversation_var.set(str(chat))
    turn_var.set("t_000000000007")
    try:
        await people.note(name="Mom", relation="mother", facts=[NewFact("likes", "orchids")])
        guess = await people.note(
            person="Mom", facts=[NewFact("other", "may be retiring soon")], said_by="inferred"
        )
    finally:
        conversation_var.set(None)
        turn_var.set(None)
    likes = guess.person.first("likes")
    assert likes is not None
    assert (likes.chat, likes.conversation_id, likes.said_by) == ("Gift ideas", chat, "user")
    note = guess.person.first("other")
    assert note is not None
    assert note.said_by == "inferred"  # §6.5: an inference is told apart
    async with people._sessions() as session:
        row = await session.get(PersonFactRow, likes.id)
        assert row is not None
        assert row.turn_id == "t_000000000007"  # joins the log and the ledgers


@pytest.mark.parametrize(
    "words",
    [
        "Her door code is 4471 and the password is hunter22",
        "card 4242 4242 4242 4242",
        "api key sk-proj-ABCDEFGHIJKLMNOPQRSTUV",
    ],
)
async def test_secrets_about_people_are_never_kept(people: People, words: str) -> None:
    with pytest.raises(PeopleRefusedError, match="Not saved"):
        await people.note(name="Ana", facts=[NewFact("other", words)])
    assert await people.all() == []


async def test_forgetting_a_fact_a_name_or_a_person(people: People, schedule: Schedule) -> None:
    made = await people.note(
        name="Priya", aliases=["Pri"], birthday=Birthday(3, 14), facts=[NewFact("likes", "tea")]
    )
    likes = made.person.first("likes")
    assert likes is not None
    gone = await people.forget("Priya", fact=likes.id)
    assert gone.what == "the fact “Likes: tea” about Priya"
    await people.forget(made.person.id, alias="pri")
    assert (await people.resolve("Priya")).aliases == ()
    reminder = await people.remind_birthday("Priya", at=time(9), days_before=0, timezone=LA)
    everyone_gone = await people.forget("Priya")
    assert everyone_gone.cancelled == (reminder.id,)  # her birthday reminder stops with her
    job = await schedule.get(reminder.id)
    assert job is not None
    assert job.status == "cancelled"
    assert await people.all() == []
    async with people._sessions() as session:
        assert (await session.get(PersonFactRow, likes.id)) is None  # forgetting means gone


# ---- birthdays ---------------------------------------------------------------------------------


def test_birthdays_are_read_in_the_forms_people_write_them() -> None:
    assert parse_birthday("03-14") == Birthday(3, 14)
    assert parse_birthday("1990-03-14") == Birthday(3, 14, 1990)
    assert parse_birthday("14 March") == Birthday(3, 14)
    assert parse_birthday("March 14th, 1990") == Birthday(3, 14, 1990)
    assert parse_birthday("2 Jun") == Birthday(6, 2)
    assert parse_birthday("02-29") == Birthday(2, 29)
    for bad in ("02-30", "13-01", "soon", "1850-01-01", "2999-01-01"):
        with pytest.raises(PeopleRefusedError):
            parse_birthday(bad, date(2026, 11, 30))
    assert Birthday(2, 29).on(2027) == date(2027, 2, 28)
    assert Birthday(3, 14, 1990).words() == "14 March 1990"


def test_a_yearly_repeat_keeps_its_day_and_29_february_falls_on_the_28th() -> None:
    first = datetime(2024, 2, 29, 9, 0, tzinfo=UTC)
    assert [occurrence(first, "yearly", 1, n).date() for n in range(5)] == [
        date(2024, 2, 29),
        date(2025, 2, 28),
        date(2026, 2, 28),
        date(2027, 2, 28),
        date(2028, 2, 29),
    ]
    after = datetime(2031, 3, 1, tzinfo=UTC)
    assert next_after(first, "yearly", 1, after) == datetime(2032, 2, 29, 9, 0, tzinfo=UTC)
    assert describe(first, "yearly", 1) == "every year on 29 Feb at 09:00"
    assert describe(first, "yearly", 2) == "every 2 years on 29 Feb at 09:00"


async def test_a_birthday_reminder_comes_every_year_and_follows_a_corrected_birthday(
    people: People, schedule: Schedule
) -> None:
    await people.note(name="Sam", birthday=Birthday(6, 2))
    now = datetime.now(UTC)
    link = await people.remind_birthday("Sam", at=time(9), days_before=3, timezone=LA)
    job = await schedule.get(link.id)
    assert job is not None
    assert (job.kind, job.repeat, job.text) == (
        "reminder",
        "yearly",
        "Sam's birthday is in 3 days (2 June)",
    )
    assert job.schedule == "every year on 30 May at 09:00"
    assert job.next_run_at is not None
    assert job.next_run_at > now
    local = job.next_run_at.astimezone(ZoneInfo(LA))
    assert (local.month, local.day, local.hour) == (5, 30, 9)
    with pytest.raises(PeopleRefusedError, match="already a reminder"):
        await people.remind_birthday("Sam", at=time(8), days_before=3, timezone=LA)
    fixed = await people.note(person="Sam", birthday=Birthday(6, 12))
    assert [m.id for m in fixed.moved] == [link.id]
    moved = await schedule.get(link.id)
    assert moved is not None
    assert moved.schedule == "every year on 9 Jun at 09:00"  # same time, the new date
    assert moved.text == "Sam's birthday is in 3 days (12 June)"
    sam = await people.resolve("Sam")
    assert [(k.kind, k.days_before) for k in sam.links] == [("reminder", 3)]


async def test_a_birthday_reminder_needs_a_birthday(people: People) -> None:
    await people.note(name="Ana")
    with pytest.raises(PeopleRefusedError, match="does not know Ana's birthday"):
        await people.remind_birthday("Ana", at=time(9), days_before=0, timezone=LA)


async def test_a_29_february_birthday_is_reminded_on_the_28th_in_other_years(
    people: People, schedule: Schedule
) -> None:
    await people.note(name="Leo", birthday=Birthday(2, 29))
    link = await people.remind_birthday("Leo", at=time(9), days_before=0, timezone=LA)
    job = await schedule.get(link.id)
    assert job is not None
    assert job.schedule == "every year on 29 Feb at 09:00"
    assert job.next_run_at is not None
    local = job.next_run_at.astimezone(ZoneInfo(LA))
    leap = local.year % 4 == 0
    assert (local.month, local.day) == (2, 29 if leap else 28)
    assert job.text == "It's Leo's birthday today (29 February)"


# ---- links -------------------------------------------------------------------------------------


async def test_goals_and_reminders_about_someone_show_on_their_record(
    store: Store, people: People, schedule: Schedule, tmp_path: object
) -> None:
    mom = (await people.note(name="Mom", relation="mother")).person
    goals = Goals(store.engine, None, schedule)
    goal = await goals.create("Plan Mom's 60th", people=[mom.id])
    soon = datetime.now(UTC) + timedelta(days=2)
    reminder = await schedule.remind("Call Mom", at=soon, timezone=LA, people=[mom.id])
    found = await people.resolve("Mom")
    assert [(k.kind, k.id, k.text) for k in found.links] == [
        ("goal", goal.id, "Plan Mom's 60th"),
        ("reminder", reminder.id, "Call Mom"),
    ]
    with pytest.raises(ScheduleRefusedError, match="not someone Enzo knows"):
        await schedule.remind("Call Dev", at=soon, timezone=LA, people=[99])
    async with people._sessions() as session:
        jobs = list(await session.scalars(select(JobRow)))
    assert [j.text for j in jobs] == ["Call Mom"]  # the refused one was never written


# ---- who a message is about --------------------------------------------------------------------


def person(pid: int, name: str, relation: str | None = None, *aliases: str) -> Person:
    facts: tuple[PersonFact, ...] = ()
    if relation:
        facts = (
            PersonFact(
                id=pid * 10,
                person_id=pid,
                kind="relation",
                text=relation,
                said_by="user",
                happened_on=None,
                learned_at=datetime(2026, 11, 20, tzinfo=UTC),
                chat=None,
                conversation_id=None,
            ),
        )
    return Person(
        id=pid,
        name=name,
        aliases=aliases,
        facts=facts,
        tied_by=(),
        created_at=datetime(2026, 11, 20, tzinfo=UTC),
        chat=None,
        conversation_id=None,
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("what does priya like?", ["Priya Sharma"]),  # any case
        ("Lunch with Priya Sharma and Sam", ["Priya Sharma", "Sam"]),
        ("Priya's birthday", ["Priya Sharma"]),  # her first name, possessive
        ("gift for my mom", ["Margaret"]),  # by her relation
        ("call Mum tonight", ["Margaret"]),
        ("my mother-in-law is visiting", ["Ruth"]),
        ("ask my boss about it", ["Sam"]),  # a manager is a boss
        ("Will is coming", ["Will"]),
        ("I will call later", []),  # a name that is a word: only with its capital
        ("pri said hi", ["Priya Sharma"]),  # another name
        ("the weather tomorrow", []),
        ("sampling a new recipe", []),  # whole words only
    ],
)
def test_who_a_message_is_about(text: str, expected: list[str]) -> None:
    everyone = [
        person(1, "Priya Sharma", "older sister", "Pri"),
        person(2, "Sam", "manager"),
        person(3, "Margaret", "mother"),
        person(4, "Will", "friend"),
        person(5, "Ruth", "mother-in-law"),
    ]
    assert [p.name for p in mentioned(text, everyone)] == expected


def test_the_people_part_fits_its_budget_first_named_kept_longest() -> None:
    big = [person(i, f"Person{i}", "friend") for i in range(1, 4)]
    whole = people_note(big, budget=10_000)
    assert whole is not None
    assert all(f"#{i} Person{i}" in whole for i in range(1, 4))
    assert "Relation: friend" in whole
    one = people_note(big, budget=text_tokens(whole) - 1)
    assert one is not None
    assert "#1 Person1" in one
    assert "#3 Person3" not in one  # the last named gives way first
    assert people_note(big, budget=5) is None


async def test_recall_finds_the_named_people_and_no_one_else(people: People) -> None:
    await people.note(name="Priya", relation="sister")
    await people.note(name="Sam", relation="manager")
    assert [p.name for p in await people.recall("Is Priya free on Friday?")] == ["Priya"]
    assert [p.name for p in await people.recall("What should I tell my boss?")] == ["Sam"]
    assert await people.recall("What is the weather like?") == []


async def test_find_people_by_name_relation_or_words(people: People) -> None:
    await people.note(name="Priya", relation="sister", facts=[NewFact("food", "vegetarian")])
    await people.note(name="Sam", relation="manager", facts=[NewFact("likes", "jazz")])
    assert [p.name for p in await people.find(None)] == ["Priya", "Sam"]
    assert [p.name for p in await people.find("my sister")] == ["Priya"]
    assert [p.name for p in await people.find("vegetarian")] == ["Priya"]
    assert [p.name for p in await people.find("jazz")] == ["Sam"]
    assert await people.find("opera") == []


async def test_the_tools_say_what_they_do_in_plain_words(people: People, tracked: Tracked) -> None:
    registry = ToolRegistry(people_tools(people, tracked))
    words: dict[str, tuple[dict[str, object], str]] = {
        "note_person": ({"name": "Priya"}, "Noting about Priya"),
        "find_people": ({}, "Looking at the people you know"),
        "forget_person": ({"person": 1}, "Forgetting someone"),
        "remind_birthday": ({"person": "Sam"}, "Setting a birthday reminder for Sam"),
        "track_item": ({"title": "Sam has my jacket"}, "Keeping track: Sam has my jacket"),
        "close_tracked_item": (
            {"item": 2, "outcome": "done", "evidence": "It came back", "basis": "user_confirmed"},
            "Marking tracked item #2 settled",
        ),
    }
    for name, (args, said) in words.items():
        assert registry.activity(call("c", name, **args)) == said
    tools = [registry.get(s.name) for s in registry.specs()]
    # Local records need no card, except forgetting someone: that deletes for good (ADR 0096).
    asking = {t.name for t in tools if t is not None and t.requires_approval}
    assert asking == {"forget_person"}


async def test_the_people_endpoints(
    store: Store, people: People, tracked: Tracked, schedule: Schedule
) -> None:
    await people.note(name="Priya", relation="sister", aliases=["Pri"], birthday=Birthday(3, 14))
    brain = ScriptedBrain([])
    async with client(service(store, people, tracked, brain, schedule)) as c:
        listed = (await c.get("/people")).json()
        missing = await c.get("/people/99")
        bad = await c.get("/tracked?which=everything")
    (priya,) = listed["people"]
    assert (priya["name"], priya["aliases"], priya["birthday"]) == ("Priya", ["Pri"], "14 March")
    assert listed["file"].endswith("Enzo/People.md")
    assert [f["line"] for f in priya["facts"]] == ["Relation: sister", "Birthday: 14 March"]
    assert missing.status_code == 404
    assert bad.status_code == 422
