"""The Library: what the user keeps (spec §10.2, ADR 0042)."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.documents.tools import document_tools
from enzo.gateway import library as library_routes
from enzo.library import KeepDelivered, Library, LibraryError
from enzo.store.repository import Store
from enzo.tools.files import file_tools
from enzo.tools.registry import ToolRegistry
from tests.documents.samples import docx, pdf
from tests.gateway.test_api import client, config, events, new_conversation


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """An Enzo folder whose files have names no other test uses (tests share one database)."""
    root = tmp_path / "Enzo"
    (root / (tag := f"t{uuid.uuid4().hex[:8]}")).mkdir(parents=True)
    root.joinpath(".tag").write_text(tag)
    return root


def tagged(folder: Path, name: str) -> str:
    return f"{folder.joinpath('.tag').read_text()}/{name}"


def put(folder: Path, name: str, data: bytes | str) -> str:
    relative = tagged(folder, name)
    path = folder / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data)
    else:
        path.write_bytes(data)
    return relative


async def test_kept_files_are_listed_with_titles_kinds_and_where_they_are(
    store: Store, folder: Path
) -> None:
    library = Library(store.engine, folder)
    plan = put(folder, "plan.md", "# Lisbon trip\n\nDay one: Alfama.")
    lease = put(folder, "lease.pdf", pdf(["Monthly rent 1200"], title="Flat lease"))
    sheet = put(folder, "budget.csv", "Item,Cost\nHotel,300\n")
    page = put(folder, "guide.html", "<html><head><title>Guide</title></head><body>x</body></html>")
    for path in (plan, lease, sheet, page):
        await library.keep(path, origin="marked")
    items = {i.path: i for i in await library.items()}
    assert {p: (items[p].title, items[p].kind) for p in (plan, lease, sheet, page)} == {
        plan: ("Lisbon trip", "document"),
        lease: ("Flat lease", "document"),
        sheet: ("budget.csv", "sheet"),
        page: ("Guide", "web_page"),
    }
    assert items[lease].media_type == "application/pdf"
    assert items[plan].location.endswith(f"Enzo/{plan}")


async def test_search_finds_words_inside_documents_and_word_starts(
    store: Store, folder: Path
) -> None:
    library = Library(store.engine, folder)
    lease = put(folder, "lease.docx", docx())
    plan = put(folder, "plan.md", "# Lisbon\n\nBook the tram.")
    await library.keep(lease, origin="marked")
    await library.keep(plan, origin="marked")
    assert [i.path for i in await library.items("pets consent")] == [lease]
    assert [i.path for i in await library.items("Lisb")] == [plan]  # a word's start is enough
    assert [i.path for i in await library.items("tram", kind="document")] == [plan]
    assert await library.items("tram", kind="sheet") == []
    assert await library.items("nothing-like-this") == []


async def test_removing_moves_the_file_to_the_trash_and_out_of_the_list(
    store: Store, folder: Path
) -> None:
    library = Library(store.engine, folder)
    plan = put(folder, "plan.md", "# Plan")
    item = await library.keep(plan, origin="marked")
    await library.remove(item.id)
    assert not (folder / plan).exists()
    trashed = list((folder / ".enzo" / "trash").rglob("plan.md"))
    assert len(trashed) == 1  # recoverable
    assert all(i.id != item.id for i in await library.items())
    with pytest.raises(LibraryError, match="no item"):
        await library.remove(item.id)
    # The same path can be kept again later, as a new item.
    put(folder, "plan.md", "# Plan again")
    again = await library.keep(plan, origin="marked")
    assert again.id != item.id
    assert [i.id for i in await library.items() if i.path == plan] == [again.id]


async def test_a_file_gone_outside_enzo_is_left_out_until_it_is_back(
    store: Store, folder: Path
) -> None:
    library = Library(store.engine, folder)
    plan = put(folder, "plan.md", "# Plan")
    item = await library.keep(plan, origin="marked")
    moved = (folder / plan).rename(folder / "elsewhere.md")
    assert await library.get(item.id) is None
    moved.rename(folder / plan)
    assert await library.get(item.id) is not None


async def test_keeping_again_refreshes_it_and_a_marked_file_stays_marked(
    store: Store, folder: Path
) -> None:
    library = Library(store.engine, folder)
    plan = put(folder, "plan.md", "# First title")
    first = await library.keep(plan, origin="marked")
    (folder / plan).write_text("# Second title")
    again = await library.keep(plan, origin="delivered")
    assert again.id == first.id
    assert again.title == "Second title"
    assert again.origin == "marked"


@pytest.mark.parametrize("path", ["../outside.md", "/etc/passwd", ".enzo/x.md", "missing.md"])
async def test_only_files_in_the_enzo_folder_can_be_kept(
    store: Store, folder: Path, path: str
) -> None:
    (folder / ".enzo").mkdir(exist_ok=True)
    (folder / ".enzo" / "x.md").write_text("x")
    with pytest.raises(LibraryError):
        await Library(store.engine, folder).keep(path, origin="marked")


def service(store: Store, brain: ScriptedBrain, folder: Path) -> ConversationService:
    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    router = Router(config(), build=build, available=lambda _c: True)
    library = Library(store.engine, folder)
    registry = ToolRegistry([*file_tools(folder), *document_tools(folder, library)])
    s = ConversationService(store, router, registry, workspace=folder)
    s.library = library
    assert s.delivery is not None
    s.add_hook(KeepDelivered(library, s.delivery, store))
    return s


def call(cid: str, name: str, **args: object) -> ToolCall:
    return ToolCall(id=cid, name=name, arguments_json=json.dumps(args))


async def test_what_a_reply_delivers_joins_the_library_with_its_chat(
    store: Store, folder: Path
) -> None:
    sheet = tagged(folder, "budget.csv")
    brain = ScriptedBrain(
        [
            Message(
                role="assistant",
                parts=(
                    call("c_sheet", "create_sheet", path=sheet, columns=["Item"], rows=[["Hotel"]]),
                ),
            ),
            Message.assistant("Your budget is ready."),
        ]
    )
    async with client(service(store, brain, folder)) as c:
        cid = await new_conversation(c)
        r = await c.post(f"/conversations/{cid}/turns", json={"message": "make my budget"})
        assert [f["path"] for f in events(r.text)[-1][1]["files"]] == [sheet]
        listed = (await c.get("/library", params={"q": "hotel"})).json()
        [item] = [i for i in listed["items"] if i["path"] == sheet]
        assert item["origin"] == "delivered"
        assert item["kind"] == "sheet"
        assert item["conversation_id"] == cid
        assert item["chat"] == "make my budget"


async def test_the_library_routes_mark_read_and_remove(store: Store, folder: Path) -> None:
    lease = put(folder, "lease.pdf", pdf(["Monthly rent 1200"]))
    async with client(service(store, ScriptedBrain([]), folder)) as c:
        marked = await c.post("/library", json={"path": lease})
        assert marked.status_code == 201
        item = marked.json()
        assert item["origin"] == "marked"
        text = (await c.get(f"/library/{item['id']}/text")).json()
        assert text["text"] == "[page 1]\nMonthly rent 1200"
        assert text["pages"] == 1
        assert (await c.post("/library", json={"path": "../x.pdf"})).status_code == 404
        gone = await c.delete(f"/library/{item['id']}")
        assert gone.status_code == 200
        assert (await c.get(f"/library/{item['id']}/text")).status_code == 404
        assert not (folder / lease).exists()


async def test_a_dropped_document_is_saved_under_documents_with_a_safe_free_name(
    store: Store, folder: Path
) -> None:
    async with client(service(store, ScriptedBrain([]), folder)) as c:
        sent = []
        for _ in range(2):
            r = await c.post(
                "/documents",
                content=pdf(["hello"]),
                headers={"x-enzo-file-name": "..%2F..%2F.lease%0A%1B.pdf"},
            )
            assert r.status_code == 201, r.text
            sent.append(r.json()["path"])
        # No folders, no hidden file, no control characters; a taken name gets a number.
        assert sent == ["Documents/lease.pdf", "Documents/lease (2).pdf"]
        for p in sent:
            assert (folder / p).read_bytes().startswith(b"%PDF")
        refused = await c.post("/documents", content=b"x", headers={"x-enzo-file-name": "run.sh"})
        assert refused.status_code == 415
        empty = await c.post("/documents", content=b"", headers={"x-enzo-file-name": "a.pdf"})
        assert empty.status_code == 422


async def test_a_dropped_recording_is_saved_for_a_transcript_but_not_kept(
    store: Store, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A recording is saved under Documents/ for transcribe_recording; the Library keeps its
    transcript, not the sound (ADR 0078). Uploads stream to disk and leave nothing behind when
    refused."""
    async with client(service(store, ScriptedBrain([]), folder)) as c:
        sound = b"RIFF" + bytes(range(256)) * 400
        r = await c.post("/documents", content=sound, headers={"x-enzo-file-name": "standup.m4a"})
        assert r.status_code == 201, r.text
        assert r.json()["path"] == "Documents/standup.m4a"
        assert (folder / "Documents/standup.m4a").read_bytes() == sound
        listed = {i["path"] for i in (await c.get("/library")).json()["items"]}
        assert "Documents/standup.m4a" not in listed

        monkeypatch.setattr(library_routes, "MAX_RECORDING_BYTES", 1_000_000)

        async def chunks() -> AsyncIterator[bytes]:  # no length given: refused as it streams
            for _ in range(5):
                yield b"x" * 300_000

        big = await c.post("/documents", content=chunks(), headers={"x-enzo-file-name": "big.mp3"})
        assert big.status_code == 413
        assert big.json()["detail"] == "That file is too big: the most is 1 MB."
        assert sorted(p.name for p in (folder / "Documents").iterdir()) == ["standup.m4a"]


async def test_two_uploads_with_the_same_name_at_once_each_keep_their_own_bytes(
    store: Store, folder: Path
) -> None:
    """Uploads run side by side (the web app sends each attachment at once): the second one
    starts while the first still streams, and each file ends up whole under its own name."""
    async with client(service(store, ScriptedBrain([]), folder)) as c:
        halfway = asyncio.Event()
        go_on = asyncio.Event()

        async def slow() -> AsyncIterator[bytes]:
            yield b"A" * 100_000
            halfway.set()
            await go_on.wait()
            yield b"A" * 100_000

        first = asyncio.create_task(
            c.post("/documents", content=slow(), headers={"x-enzo-file-name": "same.m4a"})
        )
        await halfway.wait()
        second = await c.post(
            "/documents", content=b"B" * 50_000, headers={"x-enzo-file-name": "same.m4a"}
        )
        go_on.set()
        one = await first
        assert one.status_code == 201, one.text
        assert second.status_code == 201, second.text
        paths = {one.json()["path"], second.json()["path"]}
        assert paths == {"Documents/same.m4a", "Documents/same (2).m4a"}
        assert (folder / one.json()["path"]).read_bytes() == b"A" * 200_000
        assert (folder / second.json()["path"]).read_bytes() == b"B" * 50_000
        assert sorted(p.name for p in (folder / "Documents").iterdir()) == sorted(
            Path(p).name for p in paths
        )


async def test_a_document_dropped_in_a_temporary_chat_is_saved_but_not_kept(
    store: Store, folder: Path
) -> None:
    """A temporary chat is never found again (ADR 0065): its document is saved for Enzo to read,
    but not put in the Library, where search would find it after the chat is gone."""
    async with client(service(store, ScriptedBrain([]), folder)) as c:
        temp = await c.post(
            "/documents?temporary=true",
            content=pdf(["Biopsy results zyglot"]),
            headers={"x-enzo-file-name": "biopsy.pdf"},
        )
        assert temp.status_code == 201, temp.text
        assert (folder / temp.json()["path"]).read_bytes().startswith(b"%PDF")
        kept = await c.post(
            "/documents", content=pdf(["Lease zyglot"]), headers={"x-enzo-file-name": "lease.pdf"}
        )
        listed = {i["path"] for i in (await c.get("/library")).json()["items"]}
        assert kept.json()["path"] in listed  # an ordinary drop is kept
        assert temp.json()["path"] not in listed


async def test_a_temporary_drop_never_takes_the_place_of_a_hidden_library_file(
    store: Store, folder: Path
) -> None:
    """A kept file deleted outside Enzo stays in the Library, hidden until it is back: a
    temporary drop with the same name must not bring that entry back with its own content."""
    async with client(service(store, ScriptedBrain([]), folder)) as c:
        kept = await c.post(
            "/documents",
            content=pdf(["Quarterly blorptax report"]),
            headers={"x-enzo-file-name": "blorptax.pdf"},
        )
        (folder / kept.json()["path"]).unlink()  # deleted in Finder
        temp = await c.post(
            "/documents?temporary=true",
            content=pdf(["Private blorptax scan"]),
            headers={"x-enzo-file-name": "BLORPTAX.pdf"},  # macOS volumes ignore case
        )
        assert temp.status_code == 201, temp.text
        assert temp.json()["path"].casefold() != kept.json()["path"].casefold()
        listed = {i["path"] for i in (await c.get("/library")).json()["items"]}
        assert kept.json()["path"] not in listed  # still hidden
        assert temp.json()["path"] not in listed
