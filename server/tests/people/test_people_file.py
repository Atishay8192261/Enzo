"""People.md edited by hand (spec §11.2, §11.3, ADR 0036): the file and the records are one truth.

A changed, added or removed line is read back before the next message as the user's own
correction; a new heading is someone new; a secret is never kept; an edit Enzo cannot read never
loses anything; an old copy saved over the file never undoes what was learned in chat.
"""

import os
import stat
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest

from enzo.brain import Message
from enzo.brain.fake import ScriptedBrain
from enzo.memory.memory_md import END
from enzo.people import Birthday, People, Tracked
from enzo.people.people_md import parse, render
from enzo.people.store import NewFact, NewTie
from enzo.schedule import Schedule
from enzo.store.repository import Store
from enzo.tools.files import FileToolError, Workspace
from tests.gateway.test_api import client, new_conversation
from tests.people.helpers import edit, part, people_part, service, write


def body(people: People) -> str:
    assert people.file is not None
    return people.file.read_text()


async def test_a_hand_edit_is_what_the_next_message_carries(
    store: Store, people: People, tracked: Tracked, schedule: Schedule
) -> None:
    """Spec §11.3: "Edit a memory file by hand and confirm Enzo uses the edited value on the
    next question", for People.md: the provider's request carries the edited value, said to be
    the user's hand edit, and never the old one."""
    await people.note(name="Priya", relation="sister", facts=[NewFact("food", "vegetarian")])
    edit(people, "- Food: vegetarian", "- Food: vegan")
    brain = ScriptedBrain([Message.assistant("A vegan cake.")])
    async with client(service(store, people, tracked, brain, schedule)) as c:
        chat = await new_conversation(c)
        ask = {"message": "What cake should I bake for Priya?"}
        await c.post(f"/conversations/{chat}/turns", json=ask)
    sent = brain.calls[0].messages[-1]
    carried = people_part(sent)
    assert "Food: vegan (#" in carried
    assert "vegetarian" not in carried  # replaced, never kept alongside
    assert "edited by hand in People.md" in carried
    told = part(sent, "People.md was edited by hand")
    assert "1 changed" in told
    (priya,) = await people.all()
    food = priya.first("food")
    assert food is not None
    assert (food.text, food.said_by, food.edited_by_hand) == ("vegan", "user", True)


async def test_changed_added_and_removed_lines_and_a_new_person(people: People) -> None:
    await people.note(
        name="Priya",
        relation="sister",
        birthday=Birthday(3, 14),
        facts=[NewFact("likes", "dark chocolate"), NewFact("contact", "texts, not calls")],
    )
    edit(people, "- Birthday: 14 March", "- Birthday: 15 March")
    edit(people, "- Likes: dark chocolate", "- Likes: dark chocolate _(x; #3)_\n- Likes: hiking")
    lines = [x for x in body(people).splitlines() if "Contact:" not in x]
    write(people, "\n".join(lines) + "\n\n## Dev\n\nAlso called: Devy\n- Relation: friend\n")
    edits = await people.read_edits()
    assert edits is not None
    assert (edits.changed, edits.added, edits.removed, edits.people_added) == (1, 2, 1, 1)
    dev, priya = await people.all()  # by name
    assert priya.birthday == Birthday(3, 15)
    assert sorted(f.line() for f in priya.facts) == [
        "Birthday: 15 March",
        "Likes: dark chocolate",
        "Likes: hiking",
        "Relation: sister",
    ]
    assert (dev.name, dev.aliases, dev.relation, dev.edited_by_hand) == (
        "Dev",
        ("Devy",),
        "friend",
        True,
    )
    again = body(people)
    assert "## Dev (#2)" in again  # numbered now
    assert "- Contact:" not in again
    assert await people.read_edits() is None  # read once; nothing new


async def test_renaming_and_other_names_edited_in_the_heading(people: People) -> None:
    await people.note(name="Pria", aliases=["Pri"])
    edit(people, "## Pria (#1)", "## Priya (#1)")
    edit(people, "Also called: Pri", "Also called: Pri, Priyanka")
    edits = await people.read_edits()
    assert edits is not None
    assert (edits.renamed, edits.names) == (1, 1)
    (priya,) = await people.all()
    assert (priya.name, priya.aliases) == ("Priya", ("Pri", "Priyanka"))
    edit(people, "Also called: Pri, Priyanka\n", "")
    await people.read_edits()
    assert (await people.resolve("Priya")).aliases == ()


async def test_a_tie_written_by_hand_and_a_tie_to_no_one_known(people: People) -> None:
    await people.note(name="Sam")
    await people.note(name="Priya")
    edit(people, "## Priya (#2)\n", "## Priya (#2)\n\n- Sister of: Sam\n- Head of: marketing\n")
    await people.read_edits()
    priya = await people.resolve("Priya")
    assert sorted(f.line() for f in priya.facts) == ["Note: Head of: marketing", "Sister of: Sam"]
    sam = await people.resolve("Sam")
    assert [sam.tie_words(f) for f in sam.tied_by] == ["Priya is Sam's sister"]


async def test_removing_someones_whole_section_forgets_them(
    people: People, schedule: Schedule
) -> None:
    await people.note(name="Sam", birthday=Birthday(6, 2))
    await people.note(name="Priya")
    link = await people.remind_birthday(
        "Sam", at=time(9), days_before=0, timezone="America/Los_Angeles"
    )
    text = body(people)
    write(people, f"{text[: text.index('## Sam (#1)')]}{END}\n")
    edits = await people.read_edits()
    assert edits is not None
    assert edits.people_removed == 1
    assert [p.name for p in await people.all()] == ["Priya"]
    job = await schedule.get(link.id)
    assert job is not None
    assert job.status == "cancelled"  # their birthday reminder stops with them


async def test_a_lost_heading_never_moves_or_forgets_someones_facts(people: People) -> None:
    await people.note(name="Ana", facts=[NewFact("likes", "tea")])
    await people.note(name="Sam", facts=[NewFact("likes", "jazz")])
    edit(people, "## Sam (#2)\n", "")  # Sam's lines now sit under Ana's heading
    edits = await people.read_edits()
    assert edits is not None
    ana, sam = await people.all()
    assert [f.text for f in ana.facts] == ["tea"]
    assert [f.text for f in sam.facts] == ["jazz"]  # still Sam's
    assert any("heading for Sam (#2) was missing" in n for n in edits.notes)
    assert "## Sam (#2)" in body(people)  # written back


async def test_secrets_typed_into_the_file_are_never_kept(people: People) -> None:
    await people.note(name="Ana", facts=[NewFact("other", "lives in Austin")])
    edit(people, "- Note: lives in Austin", "- Note: lives in Austin\n- Note: pin is 4471")
    edits = await people.read_edits()
    assert edits is not None
    assert edits.added == 0
    assert any("was not saved: it looks like a password or code" in n for n in edits.notes)
    again = body(people)
    # The secret's words, not its digits: the file's timestamp can hold "4471" by chance.
    assert "pin is 4471" not in again  # taken out of the file too
    assert "was not saved" in again  # with a dated note in "Not saved"


async def test_lines_enzo_cannot_read_are_kept_and_a_bad_birthday_changes_nothing(
    people: People,
) -> None:
    await people.note(name="Ana", birthday=Birthday(1, 5))
    edit(people, "- Birthday: 5 January", "- Birthday: sometime in spring")
    with_prose = body(people).replace("# People in your life", "# People in your life\n\nhello")
    write(people, with_prose)
    edits = await people.read_edits()
    assert edits is not None
    assert (await people.resolve("Ana")).birthday == Birthday(1, 5)
    again = body(people)
    assert "## Not saved" in again
    assert "- Birthday: sometime in spring" in again  # kept word for word
    assert "hello" in again


async def test_a_deleted_file_is_written_again_and_nobody_is_forgotten(people: People) -> None:
    await people.note(name="Ana")
    assert people.file is not None
    people.file.unlink()
    edits = await people.read_edits()
    assert edits is not None
    assert "was missing" in edits.notes[0]
    assert [p.name for p in await people.all()] == ["Ana"]
    assert people.file.exists()


async def test_a_file_that_is_not_text_is_set_aside(people: People, tmp_path: Path) -> None:
    await people.note(name="Ana")
    assert people.file is not None
    people.file.write_bytes(b"\xff\xfe\x00garbage")
    edits = await people.read_edits()
    assert edits is not None
    assert "not saved as plain text" in edits.notes[0]
    kept = list((tmp_path / "Enzo").glob("People (unreadable copy *).md"))
    assert len(kept) == 1
    assert "## Ana (#1)" in body(people)


async def test_without_the_copy_line_nothing_is_removed(people: People) -> None:
    await people.note(name="Ana", facts=[NewFact("likes", "tea")])
    await people.note(name="Sam")
    lines = [x for x in body(people).splitlines() if "Enzo wrote this copy" not in x]
    write(people, "\n".join(x for x in lines if "Sam" not in x and "tea" not in x) + "\n")
    edits = await people.read_edits()
    assert edits is not None
    assert edits.removed == edits.people_removed == 0
    assert [p.name for p in await people.all()] == ["Ana", "Sam"]
    assert any("nothing was removed" in n for n in edits.notes)


async def test_an_old_copy_never_undoes_what_was_learned_in_chat(people: People) -> None:
    """An editor kept an old copy open while Enzo learned something in chat, then saved it."""
    made = await people.note(name="Ana", facts=[NewFact("likes", "tea")])
    old_copy = body(people)
    (tea,) = made.added
    await people.note(person="Ana", facts=[NewFact("likes", "coffee", replaces=tea.id)])
    await people.note(name="Sam")  # learned after that copy was written
    write(people, old_copy)
    await people.read_edits()
    ana, sam = await people.all()
    assert [f.text for f in ana.facts] == ["coffee"]  # the correction stands
    assert sam.name == "Sam"  # not "removed" by its absence from the old copy


async def test_a_newer_change_in_chat_wins_over_an_older_hand_edit(people: People) -> None:
    made = await people.note(name="Ana", facts=[NewFact("likes", "tea")])
    (tea,) = made.added
    old_copy = body(people).replace("- Likes: tea", "- Likes: green tea")
    assert people.file is not None
    await people.note(person="Ana", facts=[NewFact("likes", "coffee", replaces=tea.id)])
    people.file.write_text(old_copy)
    past = (datetime.now(UTC) - timedelta(hours=1)).timestamp()  # saved before the chat change
    os.utime(people.file, (past, past))
    edits = await people.read_edits()
    assert edits is not None
    assert [f.text for f in (await people.resolve("Ana")).facts] == ["coffee"]
    assert any("Enzo learned a newer version in chat" in n for n in edits.notes)


def test_the_file_reads_back_as_it_was_written() -> None:
    sam_tie = parse("## Priya (#2)\n\n- Older sister of: Sam _(you said; #9)_\n")
    (line,) = sam_tie.sections[0].lines
    assert (line.kind, line.text, line.other, line.id) == ("tie", "older sister", "Sam", 9)
    out = render([], written_at=datetime(2026, 11, 30, tzinfo=UTC))
    assert "No one yet." in out
    assert parse(out).written_at == datetime(2026, 11, 30, tzinfo=UTC)
    assert parse(out).sections == []
    assert parse(out).kept == []  # Enzo's own words are never read as the user's


async def test_the_file_is_the_users_only_and_file_tools_never_change_it(
    people: People, tmp_path: Path
) -> None:
    await people.note(name="Ana", ties=[])
    assert people.file is not None
    assert stat.S_IMODE(people.file.stat().st_mode) == 0o600
    files = Workspace(tmp_path / "Enzo")
    for spelling in ("People.md", "people.md", "PEOPLE.MD"):
        with pytest.raises(FileToolError, match="note_person"):
            files._writable(spelling)
    await people.note(name="Sam", ties=[NewTie("Ana", "friend")])


async def test_a_file_that_was_cut_short_makes_enzo_forget_no_one(people: People) -> None:
    """Half a People.md (a full disk, a sync tool) removed everyone below the cut."""
    for name in ("Ana", "Ben", "Cleo"):
        await people.note(name=name, facts=[NewFact("likes", f"{name} likes long walks")])
    whole = body(people)
    write(people, whole[:-20])  # only Enzo's own last line is cut
    assert await people.read_edits() is None
    for cut in (whole.index("## Ana"), whole.index("Ben likes long") + 9):
        write(people, whole[:cut])
        edits = await people.read_edits()
        assert [(p.name, len(p.facts)) for p in await people.all()] == [
            ("Ana", 1),
            ("Ben", 1),
            ("Cleo", 1),
        ]
        assert edits is not None
        assert any("cut short" in note for note in edits.notes)
        assert "Cleo likes long walks" in body(people)


async def _known(people: People) -> list[tuple[object, ...]]:
    return [
        (p.id, p.name, tuple(p.aliases), tuple(f.line() for f in p.facts))
        for p in await people.all()
    ]


async def test_a_cut_at_any_place_adds_and_changes_no_one(people: People) -> None:
    """A cut inside "## Ben (#2)" made someone new called "Be", or "Ben ("."""
    await people.note(name="Ana", relation="sister", facts=[NewFact("likes", "long walks")])
    await people.note(name="Ben", aliases=["Benji", "B"], ties=[NewTie("Ana", "friend")])
    before = await _known(people)
    whole = body(people)
    for cut in range(len(whole)):
        write(people, whole[:cut])
        assert await _known(people) == before, whole[max(0, cut - 40) : cut]


async def test_someone_added_by_hand_at_the_end_of_a_whole_file_is_added(people: People) -> None:
    await people.note(name="Ana", facts=[NewFact("likes", "long walks")])
    whole = body(people)
    write(people, whole + "\n## Zoe\n")  # below Enzo's last line
    assert [p.name for p in await people.all()] == ["Ana", "Zoe"]
    write(people, body(people).replace(f"\n{END}", f"\n## Max\n\n- Likes: jazz\n\n{END}"))
    assert [p.name for p in await people.all()] == ["Ana", "Max", "Zoe"]


async def test_the_first_start_writes_the_last_line(people: People) -> None:
    await people.note(name="Ana", facts=[NewFact("likes", "long walks")])
    await people.note(name="Ben", facts=[NewFact("likes", "tea")])
    old = body(people).replace("this line and the last one as they are: they", "this line: it")
    write(people, old.replace(f"\n{END}\n", ""))
    await people.renew_file()
    assert body(people).endswith(f"{END}\n")
    assert await people.read_edits() is None
    whole = body(people)
    write(people, whole[: whole.index("## Ben")])
    assert [p.name for p in await people.all()] == ["Ana", "Ben"]
