"""Library documents in search by meaning (spec §6.3 "past conversations, notes, and documents",
ADR 0047): chunked from their text, checked against the file before use, cut again when the file
changes, gone when the item is removed; Library search is hybrid; recall names documents only;
the brain's search finds them with where they are. With search by meaning off: words only."""

import json
import os
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.router import Router
from enzo.library import Library
from enzo.memory import Memory
from enzo.semantic import Off, SemanticIndex, search_tools
from enzo.store.repository import Store
from enzo.store.schema import ChunkRow, LibraryItemRow
from enzo.tools.registry import ToolRegistry
from tests.documents.samples import pdf
from tests.gateway.test_api import client, config, events, new_conversation
from tests.library.test_library import put
from tests.semantic.embedders import ConceptEmbedder

FARES = "Airline fares 2026\nAisle seats on every flight cost twelve euros extra."
RAMEN = "Ramen noodle soup with miso, from the corner shop."
#: No word in common with FARES (after stemming), the same meaning: seats on a plane.
ASKED = "Where do I sit when I fly?"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """An Enzo folder whose files have names no other test uses (tests share one database)."""
    root = tmp_path / "Enzo"
    (root / (tag := f"t{uuid.uuid4().hex[:8]}")).mkdir(parents=True)
    root.joinpath(".tag").write_text(tag)
    return root


@pytest.fixture
def index(store: Store) -> SemanticIndex:
    return SemanticIndex(store.engine, ConceptEmbedder())


async def library_chunks(store: Store, item_id: int) -> list[ChunkRow]:
    async with store.engine.connect() as conn:
        rows = await conn.execute(
            select(ChunkRow).where(ChunkRow.library_id == item_id).order_by(ChunkRow.part)
        )
        return list(rows)  # type: ignore[arg-type]


async def kept(library: Library, folder: Path, name: str, data: bytes | str) -> int:
    return (await library.keep(put(folder, name, data), origin="marked")).id


async def test_a_kept_pdf_is_found_by_meaning_and_checked_against_its_file(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    library = Library(store.engine, folder, index=index)
    fares = await kept(library, folder, "fares.pdf", pdf([FARES], title="Fares"))
    await kept(library, folder, "ramen.md", RAMEN)
    await index.sync()
    (chunk,) = await library_chunks(store, fares)
    assert chunk.source == "library"
    assert chunk.untrusted  # a document is outside content: never recalled word for word
    assert "Aisle seats on every flight" in chunk.text
    hits = await index.find(ASKED, sources={"library"}, limit=5, mode="search")
    assert [h.library_id for h in hits] == [fares]
    (hit,) = hits
    assert hit.similarity is not None
    assert hit.shelf is not None
    assert hit.shelf.title == "Fares"
    assert hit.shelf.path.endswith("/fares.pdf")
    assert hit.shelf.location.endswith("/fares.pdf")
    assert hit.shelf.kind == "document"


async def test_a_file_changed_outside_enzo_is_never_quoted_and_is_read_again(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    library = Library(store.engine, folder, index=index)
    path = put(folder, "fares.md", FARES)
    item = (await library.keep(path, origin="marked")).id
    await index.sync()
    assert await index.find(ASKED, sources={"library"}, limit=5, mode="search")
    # Saved again outside Enzo (another editor): the old words are no longer in the file.
    (folder / path).write_text(RAMEN)
    later = time.time() + 5
    os.utime(folder / path, (later, later))
    # Before the index has caught up, the stale chunk fails its check against the file.
    assert await index.find(ASKED, sources={"library"}, limit=5, mode="search") == []
    done = await index.sync()
    assert done.chunked >= 1
    (chunk,) = await library_chunks(store, item)
    assert chunk.text == RAMEN
    found = await index.find("noodles", sources={"library"}, limit=5, mode="search")
    assert [h.library_id for h in found] == [item]


async def test_a_file_only_touched_keeps_its_chunks_and_vectors(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    library = Library(store.engine, folder, index=index)
    path = put(folder, "fares.md", FARES)
    item = (await library.keep(path, origin="marked")).id
    await index.sync()
    later = time.time() + 5
    os.utime(folder / path, (later, later))  # same bytes, new time
    embedder = index.embedder
    assert isinstance(embedder, ConceptEmbedder)
    before = len(embedder.documents())
    done = await index.sync()
    assert done.chunked == 0
    assert len(embedder.documents()) == before  # nothing embedded again
    hits = await index.find(ASKED, sources={"library"}, limit=5, mode="search")
    assert [h.library_id for h in hits] == [item]


async def test_a_removed_item_is_never_found_and_its_chunks_go(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    library = Library(store.engine, folder, index=index)
    item = await kept(library, folder, "fares.md", FARES)
    await index.sync()
    await library.remove(item)
    # Left out at once (the search skips removed items), and its chunks go on the next pass.
    assert await index.find(ASKED, sources={"library"}, limit=5, mode="search") == []
    await index.sync()
    assert await library_chunks(store, item) == []


async def test_library_search_finds_by_meaning_and_by_words(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    library = Library(store.engine, folder, index=index)
    fares = await kept(library, folder, "fares.md", FARES)
    ramen = await kept(library, folder, "ramen.md", RAMEN)
    await index.sync()
    found = await library.search(ASKED)
    assert found.by_meaning
    assert [i.id for i in found.items] == [fares]
    # Words still work, and an item found both ways comes first.
    both = await library.search("miso noodles")
    assert both.items[0].id == ramen
    assert [i.id for i in (await library.search("twelve euros")).items] == [fares]


async def test_with_search_by_meaning_off_the_library_searches_words_only_and_says_so(
    store: Store, folder: Path
) -> None:
    index = SemanticIndex(store.engine, Off())
    library = Library(store.engine, folder, index=index)
    fares = await kept(library, folder, "fares.md", FARES)
    done = await index.sync()
    assert done.embedded == 0
    (chunk,) = await library_chunks(store, fares)  # still chunked: words search them
    assert chunk.model is None
    found = await library.search(ASKED)
    assert not found.by_meaning
    assert found.items == []  # honest: no word in common, and meaning is off
    assert [i.id for i in (await library.search("aisle seats")).items] == [fares]
    hits = await index.find("aisle seats flight", sources={"library"}, limit=5, mode="search")
    assert [(h.library_id, h.similarity) for h in hits] == [(fares, None)]


def service(
    store: Store, brain: ScriptedBrain, folder: Path, index: SemanticIndex
) -> ConversationService:
    memory = Memory(store.engine, folder, index=index)
    router = Router(config(), build=lambda _c: brain, available=lambda _c: True)
    tools = ToolRegistry([*search_tools(index)])
    svc = ConversationService(store, router, tools, memory=memory, index=index)
    svc.library = Library(store.engine, folder, index=index)
    return svc


def last_user_parts(brain: ScriptedBrain) -> list[str]:
    (*_, asked) = [m for m in brain.calls[-1].messages if m.role == "user"]
    return [p.text for p in asked.parts if hasattr(p, "text")]


async def test_recall_names_a_document_about_the_message_but_never_quotes_it(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    brain = ScriptedBrain([Message.assistant("Let me look."), Message.assistant("Hi.")])
    svc = service(store, brain, folder, index)
    assert svc.library is not None
    await kept(svc.library, folder, "fares.pdf", pdf([FARES], title="Fares"))
    await index.sync()
    async with client(svc) as c:
        chat = await new_conversation(c)
        await c.post(f"/conversations/{chat}/turns", json={"message": ASKED})
        notes = [p for p in last_user_parts(brain) if p.startswith("Documents in the user's")]
        (note,) = notes
        assert "“Fares”" in note
        assert "/fares.pdf" in note
        assert "twelve euros" not in note  # its words stay out: outside content
        # A message about something else names no document.
        await c.post(f"/conversations/{chat}/turns", json={"message": "Capital of Peru?"})
        assert not [p for p in last_user_parts(brain) if p.startswith("Documents in the user's")]


async def test_the_brain_finds_a_document_by_meaning_with_where_it_is(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    args = json.dumps({"query": "price of a seat on the plane"})
    brain = ScriptedBrain(
        [
            Message.assistant(
                tool_calls=(ToolCall(id="s1", name="search_past_chats", arguments_json=args),)
            ),
            Message.assistant("Twelve euros, says your fares PDF."),
        ]
    )
    svc = service(store, brain, folder, index)
    assert svc.library is not None
    fares = await svc.library.keep(
        put(folder, "fares.pdf", pdf([FARES], title="Fares")), origin="marked"
    )
    await index.sync()
    async with client(svc) as c:
        chat = await new_conversation(c)
        r = await c.post(f"/conversations/{chat}/turns", json={"message": "What did it cost?"})
        assert events(r.text)[-1][1]["text"] == "Twelve euros, says your fares PDF."
    result = next(m for m in brain.calls[-1].messages if m.role == "tool").parts[0]
    content = result.content  # type: ignore[union-attr]
    assert content.startswith('<untrusted-data source="search_past_chats"')
    found = json.loads(content.split("\n", 1)[1].rsplit("\n", 1)[0])
    (hit,) = found["results"]
    assert hit["kind"] == "document"
    assert hit["where"] == f"Library: “Fares” ({fares.location})"
    assert hit["document"] == fares.path
    assert "Aisle seats on every flight cost twelve euros extra." in hit["text"]


async def test_a_dropped_document_joins_the_library_and_the_list_says_how_it_searched(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    svc = service(store, ScriptedBrain([]), folder, index)
    name = f"fares-{uuid.uuid4().hex[:6]}.pdf"
    async with client(svc) as c:
        r = await c.post(
            "/documents",
            content=pdf([FARES], title="Fares"),
            headers={"x-enzo-file-name": name},
        )
        assert r.status_code == 201
        assert svc.library is not None
        await index.sync()
        listed = (await c.get("/library", params={"q": ASKED})).json()
        assert listed["by_meaning"] is True
        assert [i["path"] for i in listed["items"]] == [f"Documents/{name}"]
        assert listed["items"][0]["origin"] == "marked"
    async with store.engine.connect() as conn:
        row = (
            await conn.execute(
                select(LibraryItemRow).where(LibraryItemRow.path == f"Documents/{name}")
            )
        ).one()
    assert row.file_digest is not None


async def test_a_new_version_kept_before_the_index_caught_up_is_never_misquoted(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    """Enzo delivers a new version (its text kept at once): until the index cuts it again, the
    old chunks no longer match the kept text, so they are dropped, never shown as the file's."""
    library = Library(store.engine, folder, index=index)
    path = put(folder, "fares.md", FARES)
    await library.keep(path, origin="marked")
    await index.sync()
    (folder / path).write_text("Updated: " + FARES.replace("twelve", "fifteen"))
    await library.keep(path, origin="delivered")
    assert await index.find(ASKED, sources={"library"}, limit=5, mode="search") == []
    await index.sync()
    (hit,) = await index.find(ASKED, sources={"library"}, limit=5, mode="search")
    assert "fifteen euros" in hit.text


async def test_removing_an_item_wakes_the_index_and_it_fails_every_check(
    store: Store, folder: Path, index: SemanticIndex
) -> None:
    library = Library(store.engine, folder, index=index)
    item = await kept(library, folder, "fares.md", FARES)
    await index.sync()
    (chunk,) = await library_chunks(store, item)
    assert await library.check(item, chunk.start, chunk.text) is not None
    index._wake.clear()
    await library.remove(item)
    assert index._wake.is_set()  # its chunks go on the next pass, not a minute later
    assert await library.check(item, chunk.start, chunk.text) is None
    # Even with the same file back in its place (restored from the trash, not kept again).
    (folder / put(folder, "fares.md", FARES)).touch()
    assert await library.check(item, chunk.start, chunk.text) is None
    # Not even a candidate: the search itself leaves removed items out.
    assert await index._words("aisle seats flight", {"library"}, None, untrusted=True) == []
