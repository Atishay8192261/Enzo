"""People's details are private details (spec §12.5, ADR 0029, ADR 0036): the outbound check
knows the names (and other names) of the people in the user's life and what Enzo knows about
them, in messages, form fields and search queries alike."""

from pathlib import Path

from enzo.brain import Message
from enzo.people import People
from enzo.people.store import NewFact
from enzo.privacy import Discretion, Rules
from enzo.privacy.detect import Person
from enzo.store.repository import Store
from enzo.tools.registry import Outgoing


async def test_the_check_knows_the_people_records(store: Store, tmp_path: Path) -> None:
    people = People(store.engine, tmp_path / "Enzo")
    await people.note(
        name="Saoirse",
        relation="sister",
        aliases=["Seersha", "Mom"],
        facts=[
            NewFact("food", "allergic to tree nuts and shellfish"),
            NewFact("other", "works night shifts at the old mill"),
        ],
    )
    check = Discretion(Rules(store.engine), None, people)
    known = await check.known([Message.user("hi")])
    assert Person("Saoirse", "sister") in known.people
    assert Person("Seersha", "sister") in known.people
    assert all(p.name != "Mom" for p in known.people)  # a word for a relation, not a name

    search = await check.check([Outgoing("birthday cake ideas for Seersha", "search")], [])
    assert search.ask  # a search never carries a name from the user's life unasked
    assert search.lines == (
        "This includes the name of someone in your life: “Seersha” (your sister)",
    )

    topic = await check.check([Outgoing("nut-free birthday cake ideas", "search")], [])
    health = await check.check(
        [Outgoing("A guest is allergic to tree nuts and shellfish.", "message")], []
    )
    assert health.kinds == ("a health detail",)  # what the food fact says is caught too
    assert not topic.ask  # the topic alone says nothing about anyone
    assert topic.lines == ()

    quoted = await check.check(
        [Outgoing("One guest works night shifts at the old mill, so 7pm.", "message")], []
    )
    assert any(
        line.startswith("This includes something Enzo knows about someone in your life")
        and "(about Saoirse)" in line
        for line in quoted.lines
    )
