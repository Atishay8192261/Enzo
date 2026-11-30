"""Search by meaning over people and tracked items (spec §6.3, ADR 0030, ADR 0036): each is
indexed, found by a question in other words, and checked against its record before use, so a
corrected fact never comes back."""

from pathlib import Path

from enzo.people import People, Tracked
from enzo.people.store import NewFact, NewTie
from enzo.semantic import SemanticIndex
from enzo.semantic.tools import kind_of, where
from enzo.store.repository import Store
from tests.semantic.embedders import ConceptEmbedder


async def test_people_and_tracked_items_are_found_by_meaning_and_checked(
    store: Store, tmp_path: Path
) -> None:
    index = SemanticIndex(store.engine, ConceptEmbedder())
    people = People(store.engine, tmp_path / "Enzo", index=index)
    tracked = Tracked(store.engine, index=index)
    sam = (await people.note(name="Sam", relation="manager")).person
    made = await people.note(
        name="Ana",
        facts=[NewFact("food", "allergic to shellfish")],
        ties=[NewTie(sam.id, "sister")],
    )
    await tracked.track("Sam has my rain jacket", kind="lent", person=sam.id)
    await index.sync()

    (hit,) = await index.find("can she eat shrimp", sources={"person"}, limit=3, mode="search")
    assert hit.person_id == made.person.id
    assert "Food: allergic to shellfish" in hit.text
    assert "Ana is Sam's sister" in hit.text
    assert (kind_of(hit), where(hit)) == ("person", f"person #{made.person.id}")
    # Recall by meaning: a message that names no one still brings the right person.
    assert [p.name for p in await people.recall("the lead wants a word")] == ["Sam"]

    (item,) = await index.find("clothes I lent", sources={"tracked"}, limit=3, mode="search")
    assert item.text.startswith("Tracked: Sam has my rain jacket (lent to Sam, open)")
    assert where(item) == "tracked item #1"

    (food,) = made.added[:1]
    await people.note(person="Ana", facts=[NewFact("food", "eats anything", replaces=food.id)])
    hits = await index.find("can she eat shrimp", sources={"person"}, limit=3, mode="search")
    assert all("shellfish" not in h.text for h in hits)  # read again from the record now
    await people.forget("Ana")
    hits = await index.find("can she eat shrimp", sources={"person"}, limit=3, mode="search")
    assert all(h.person_id != made.person.id for h in hits)  # forgotten: gone from the index
