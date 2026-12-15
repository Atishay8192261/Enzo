import tempfile
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.notes import Notes, NotesError, NoteSource
from enzo.notes.store import MAX_NOTE_BYTES
from enzo.paths import shown
from enzo.semantic import Off, SemanticIndex
from enzo.store.repository import Store
from enzo.store.schema import ChunkRow, NoteFileRow
from tests.gateway.test_api import service
from tests.semantic.embedders import ConceptEmbedder


@pytest.fixture
def home_folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(dir=Path.home(), prefix="enzo-notes-test-") as folder:
        yield Path(folder).resolve()


async def test_notes_find_a_paraphrase_and_refresh_only_the_granted_source(
    store: Store, home_folder: Path
) -> None:
    notes = Notes(store.engine)
    folder = await notes.grant(str(home_folder))
    note = home_folder / "Meals.md"
    note.write_text("Allergic to shellfish.")
    (home_folder / "Travel.md").write_text("Prefers aisle seats on flights.")
    index = SemanticIndex(store.engine, ConceptEmbedder())
    index.notes = notes

    async def search(query: str) -> list[str]:
        hits = await index.find(query, sources={"note"}, limit=4, mode="search")
        assert all(h.untrusted and h.note is not None for h in hits)
        return [h.text for h in hits]

    hits = await index.find(
        "Can I have shrimp scampi tonight?", sources={"note"}, limit=4, mode="search"
    )
    [hit] = hits
    assert hit.text == "Allergic to shellfish."
    assert hit.similarity is not None
    assert hit.note == NoteSource(shown(note), 1)
    assert (
        await index.find(
            "Can I have shrimp scampi tonight?", sources={"note"}, limit=4, mode="recall"
        )
        == []
    )
    note.write_text("Allergic to shellfish. The latest doctor note says to avoid it.")
    assert await search("shrimp allergy") == [
        "Allergic to shellfish. The latest doctor note says to avoid it."
    ]
    assert await notes.revoke(folder.id)
    assert await search("shrimp") == []
    assert note.is_file()
    async with async_sessionmaker(store.engine)() as session:
        assert list(await session.scalars(select(ChunkRow).where(ChunkRow.source == "note"))) == []


async def test_only_the_authenticated_user_can_grant_or_revoke_notes(
    store: Store, home_folder: Path
) -> None:
    app = create_app(
        Settings(env="test", api_token=SecretStr("note-test")), service=service(store, {})
    )
    app.state.notes = Notes(store.engine)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
        body = {"folder": str(home_folder)}
        headers = {"Authorization": "Bearer note-test"}
        assert (await client.post("/note-folders", json=body)).status_code == 401
        assert (
            await client.post(
                "/note-folders", json=body, headers={**headers, "Origin": "http://localhost:3000"}
            )
        ).status_code == 403
        assert (await client.get("/note-folders", headers=headers)).json() == []
        reply = await client.post("/note-folders", json=body, headers=headers)
        assert reply.status_code == 201
        grant = reply.json()
        assert grant["folder"] == shown(home_folder)
        assert (await client.get("/note-folders", headers=headers)).json() == [grant]
        assert (
            await client.delete(f"/note-folders/{grant['id']}", headers=headers)
        ).status_code == 204
        assert (await client.get("/note-folders", headers=headers)).json() == []


async def test_an_unchanged_passage_keeps_its_citation_after_an_offset_shift(
    store: Store, home_folder: Path
) -> None:
    notes = Notes(store.engine)
    await notes.grant(str(home_folder))
    path = home_folder / "Schedule.md"
    body = "a" * 760 + "\n" + "b" * 100 + "\nCobaltHandoff occurs on Tuesday.\n"
    path.write_text(body)
    index = SemanticIndex(store.engine, Off())
    index.notes = notes

    async def match() -> int:
        [hit] = await index.find("CobaltHandoff", sources={"note"}, limit=2, mode="search")
        assert hit.note is not None
        return hit.note.line

    first = await match()
    path.write_text("Extra\n" + body)
    assert await match() == first + 1


async def test_long_notes_and_utf16_notes_are_searchable(store: Store, home_folder: Path) -> None:
    notes = Notes(store.engine)
    await notes.grant(str(home_folder))
    (home_folder / "Journal.md").write_text(" ".join(["entry"] * 30_000) + "\nUltramarineMarker\n")
    (home_folder / "Agenda.txt").write_text("BoardSession on Tuesday.", encoding="utf-16")
    index = SemanticIndex(store.engine, Off())
    index.notes = notes
    for query, filename in (("UltramarineMarker", "Journal.md"), ("BoardSession", "Agenda.txt")):
        [hit] = await index.find(query, sources={"note"}, limit=2, mode="search")
        assert hit.note is not None
        assert hit.note.path.endswith(filename)


async def test_check_reads_the_live_note_and_refresh_tracks_changes(
    store: Store, home_folder: Path
) -> None:
    notes = Notes(store.engine)
    folder = await notes.grant(str(home_folder))
    assert await notes.grant(str(home_folder)) == folder
    assert await notes.folders() == [folder]
    path = home_folder / "Launch.md"
    path.write_text("# Launch\nShip after the rehearsal.\n")
    assert await notes.refresh() == 1
    async with async_sessionmaker(store.engine)() as session:
        note_id = await session.scalar(select(NoteFileRow.id))
    assert note_id is not None
    first_line_offset = len("# Launch\n")
    assert await notes.check(note_id, first_line_offset, "Ship after the rehearsal.") == NoteSource(
        shown(path), 2
    )
    assert await notes.check(note_id, first_line_offset, "Ship before the rehearsal.") is None
    path.write_text("# Launch\nShip before the rehearsal.\n")
    assert await notes.check(note_id, first_line_offset, "Ship after the rehearsal.") is None
    assert await notes.refresh() == 1
    assert await notes.refresh() == 0
    assert await notes.check(
        note_id, first_line_offset, "Ship before the rehearsal."
    ) == NoteSource(shown(path), 2)
    path.unlink()
    assert await notes.check(note_id, first_line_offset, "Ship before the rehearsal.") is None
    await notes.refresh()
    async with async_sessionmaker(store.engine)() as session:
        assert await session.get(NoteFileRow, note_id) is None


async def test_scan_ignores_hidden_secret_linked_and_non_text_files(
    store: Store, home_folder: Path
) -> None:
    root = home_folder / "Notes"
    root.mkdir()
    outside = home_folder / "Other"
    outside.mkdir()
    foreign = outside / "Private.md"
    foreign.write_text("This folder was not granted.")
    (root / "out.txt").symlink_to(foreign)
    (root / "linked-dir").symlink_to(outside, target_is_directory=True)
    (root / ".obsidian").mkdir()
    (root / ".obsidian" / "config.md").write_text("Hidden app configuration.")
    (root / "credentials.md").write_text("Private data.")
    (root / "large.md").write_bytes(b"X" * (MAX_NOTE_BYTES + 1))
    (root / "binary.md").write_bytes(b"foo\x00bar")
    (root / "unsupported.csv").write_text("a,b,c")
    valid = root / "Meetings"
    valid.mkdir()
    (valid / "Team.MD").write_text("# Team\nA useful note.")

    notes = Notes(store.engine, private=[outside])
    with pytest.raises(NotesError):
        await notes.grant(str(outside))
    with pytest.raises(NotesError):
        await notes.grant(str(root / "linked-dir"))
    with pytest.raises(NotesError):
        await notes.grant(str(Path.home()))
    await notes.grant(str(root))
    assert await notes.refresh() == 1
    async with async_sessionmaker(store.engine)() as session:
        assert list(await session.scalars(select(NoteFileRow.path))) == ["Meetings/Team.MD"]


async def test_revocation_removes_indexed_text_but_keeps_the_original(
    store: Store, home_folder: Path
) -> None:
    notes = Notes(store.engine)
    folder = await notes.grant(str(home_folder))
    note = home_folder / "Agenda.txt"
    note.write_text("Plan a meeting.")
    assert await notes.refresh() == 1
    async with async_sessionmaker(store.engine)() as session:
        note_id = await session.scalar(select(NoteFileRow.id))
    assert note_id is not None
    assert await notes.revoke(folder.id)
    assert not await notes.revoke(folder.id)
    assert await notes.folders() == []
    assert await notes.check(note_id, 0, "Plan a meeting.") is None
    assert note.read_text() == "Plan a meeting."
    async with async_sessionmaker(store.engine)() as session:
        assert await session.get(NoteFileRow, note_id) is None


@pytest.mark.parametrize("swap_root", [True, False])
async def test_a_replaced_directory_is_never_followed(
    store: Store, home_folder: Path, swap_root: bool
) -> None:
    root = home_folder / "Notes"
    nested = root / "Nested"
    nested.mkdir(parents=True)
    (nested / "Decision.md").write_text("Keep this safe.")
    outside = home_folder / "Outside"
    other_nested = outside / "Nested"
    other_nested.mkdir(parents=True)
    (other_nested / "Decision.md").write_text("Keep this safe.")
    notes = Notes(store.engine)
    await notes.grant(str(root))
    assert await notes.refresh() == 1
    async with async_sessionmaker(store.engine)() as session:
        note_id = await session.scalar(select(NoteFileRow.id))
    assert note_id is not None
    swapped, target = (root, outside) if swap_root else (nested, other_nested)
    swapped.rename(home_folder / "Old")
    swapped.symlink_to(target, target_is_directory=True)
    assert await notes.check(note_id, 0, "Keep this safe.") is None
    assert await notes.refresh() == 0
    async with async_sessionmaker(store.engine)() as session:
        assert await session.get(NoteFileRow, note_id) is None
