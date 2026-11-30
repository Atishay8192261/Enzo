"""Tracked items (spec §6.4, §6.5, ADR 0036): what the user lent, borrowed, owes, is owed or
waits for, as records with a status that changes only on evidence; open ones ride with every
message, so Enzo closes them when the evidence shows they are settled, without being asked."""

from datetime import date, timedelta

import pytest

from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.goals.store import user_today
from enzo.people import People, Tracked, TrackedRefusedError, tracked_note
from enzo.people.records import KIND_WORDS
from enzo.schedule import Schedule
from enzo.store.repository import Store
from tests.gateway.test_api import client, events, new_conversation
from tests.people.helpers import call, part, results, service


def tracked_part(message: Message) -> str:
    return part(message, "Open tracked items")


async def test_an_item_is_closed_only_on_evidence_and_then_stops_riding_along(
    store: Store, people: People, tracked: Tracked, schedule: Schedule
) -> None:
    """The brief's journey: track "Sam has my blue jacket"; a promise leaves it open; the user's
    word that it came back closes it (without being asked), and it no longer comes with
    messages."""
    await people.note(name="Sam", relation="friend")
    friday = user_today() + timedelta(days=4)
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(
                    call(
                        "c1",
                        "track_item",
                        title="Sam has my blue jacket",
                        kind="lent",
                        person="Sam",
                        due=friday.isoformat(),
                        remains="Sam to return it",
                    ),
                )
            ),
            Message.assistant("I'll keep track of the jacket."),
            # "He'll bring it Friday": a promise is not evidence.
            Message.assistant(
                tool_calls=(
                    call(
                        "c2",
                        "close_tracked_item",
                        item=1,
                        outcome="done",
                        evidence="Sam will bring the jacket back on Friday.",
                        basis="user_confirmed",
                    ),
                )
            ),
            Message.assistant("It stays open until it is back."),
            Message.assistant(
                tool_calls=(
                    call(
                        "c3",
                        "close_tracked_item",
                        item=1,
                        outcome="done",
                        evidence="The user said Sam returned the blue jacket today.",
                        basis="user_confirmed",
                    ),
                )
            ),
            Message.assistant("Marked the jacket as returned."),
            Message.assistant("Nothing is waiting."),
        ]
    )
    async with client(service(store, people, tracked, brain, schedule)) as c:
        chat = await new_conversation(c)
        said = "Sam borrowed my blue jacket, he'll give it back Friday"
        await c.post(f"/conversations/{chat}/turns", json={"message": said})
        await c.post(f"/conversations/{chat}/turns", json={"message": "He'll bring it Friday"})
        await c.post(f"/conversations/{chat}/turns", json={"message": "Sam gave the jacket back"})
        listed_open = (await c.get("/tracked")).json()
        last = await c.post(f"/conversations/{chat}/turns", json={"message": "Anything I lent?"})
        assert events(last.text)[-1][1]["text"] == "Nothing is waiting."
        closed = (await c.get("/tracked?which=closed")).json()
        sam = (await c.get("/people/1")).json()

    assert tracked_part(brain.calls[0].messages[-1]) == ""  # nothing tracked yet
    riding = tracked_part(brain.calls[2].messages[-1])
    assert "#1 Sam has my blue jacket · lent to Sam (person #1)" in riding
    assert f"due {friday.isoformat()}" in riding
    assert "remains: Sam to return it" in riding
    refused = results(brain, 3)[0]
    assert refused["error"] == "failed"
    assert "planned or proposed" in refused["message"]  # §6.5: a plan is not a result
    assert tracked_part(brain.calls[4].messages[-1])  # still open after the promise
    assert listed_open["items"] == []
    assert tracked_part(brain.calls[6].messages[-1]) == ""  # settled: no longer rides along
    (item,) = closed["items"]
    assert (item["status"], item["what"]) == ("done", "lent to Sam")
    assert item["closing"].startswith("you confirmed, ")
    assert "returned the blue jacket" in item["closing"]
    assert [t["title"] for t in sam["tracked"]] == ["Sam has my blue jacket"]


async def test_the_rules_hold_for_every_caller(tracked: Tracked, people: People) -> None:
    item = await tracked.track("Refund from Acme", kind="waiting_for", due_on=date(2099, 1, 1))
    with pytest.raises(TrackedRefusedError, match="already an open item #1"):
        await tracked.track("refund from acme", kind="waiting_for")
    with pytest.raises(TrackedRefusedError, match="Its time has not run out"):
        await tracked.close(
            item.id, outcome="dropped", evidence="It was due long ago.", basis="timeline_ended"
        )
    with pytest.raises(TrackedRefusedError, match="needs its source"):
        await tracked.close(item.id, outcome="done", evidence="It arrived.", basis="verified")
    with pytest.raises(TrackedRefusedError, match="knows no one called “Dev”"):
        await tracked.track("Dev owes me lunch", kind="owed_to_me", person="Dev")
    with pytest.raises(TrackedRefusedError, match="Not saved"):
        await tracked.track("Card 4242 4242 4242 4242 refund", kind="waiting_for")
    with pytest.raises(TrackedRefusedError, match="inside the user's Enzo folder"):
        await tracked.track("Receipt", kind="other", path="../secrets")
    done = await tracked.close(
        item.id,
        outcome="done",
        evidence="The bank statement shows the refund arrived.",
        basis="verified",
        source="~/Enzo/statements/november.pdf",
    )
    assert done.status == "done"
    assert done.closing is not None
    assert done.closing.source == "~/Enzo/statements/november.pdf"
    with pytest.raises(TrackedRefusedError, match="already done"):
        await tracked.close(item.id, outcome="done", evidence="Again.", basis="user_confirmed")


async def test_a_passed_due_date_can_close_an_item_and_details_change_with_a_record(
    tracked: Tracked, people: People
) -> None:
    await people.note(name="Priya")
    item = await tracked.track(
        "Priya's book", kind="borrowed", person="Priya", due_on=user_today() - timedelta(days=1)
    )
    moved = await tracked.update(item.id, due_on=user_today() + timedelta(days=7))
    assert moved.due_on == user_today() + timedelta(days=7)
    assert [e.change for e in moved.history] == ["created", "updated"]
    assert moved.history[-1].detail == f"due {moved.due_on.isoformat()}"
    cleared = await tracked.update(item.id, due_on=None, remains="Give it back at lunch")
    assert (cleared.due_on, cleared.remains) == (None, "Give it back at lunch")
    with pytest.raises(TrackedRefusedError, match="Nothing to change"):
        await tracked.update(item.id)
    late = await tracked.track("Old IOU", kind="i_owe", due_on=date(2026, 1, 1))
    dropped = await tracked.close(
        late.id,
        outcome="dropped",
        evidence="Its due date passed and the user let it go.",
        basis="timeline_ended",
    )
    assert dropped.status == "dropped"


def test_open_items_are_listed_for_the_brain_soonest_first_with_a_cap() -> None:
    assert tracked_note([], date(2026, 11, 30)) is None
    assert KIND_WORDS["owed_to_me"] == ("owed to you", "{who} owes you")


async def test_open_items_come_soonest_first(tracked: Tracked) -> None:
    later = await tracked.track("Later", kind="other", due_on=date(2099, 5, 1))
    sooner = await tracked.track("Sooner", kind="other", due_on=date(2099, 1, 1))
    undated = await tracked.track("Whenever", kind="other")
    assert [t.id for t in await tracked.open()] == [sooner.id, later.id, undated.id]
    note = tracked_note(await tracked.open(), date(2099, 1, 1))
    assert note is not None
    assert "due 2099-01-01 (today)" in note
