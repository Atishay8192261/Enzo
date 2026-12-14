"""Search your chats (EZ-10, ADR 0070): ``GET /conversations/search`` finds a chat by a word said
in it or by meaning, each chat once with the line that matched; never a temporary chat or one in
the trash, never a page a chat read."""

import uuid

import httpx2
import pytest

from enzo.agent.service import ConversationService
from enzo.brain import Message
from enzo.brain.router import Router
from enzo.gateway.chat_search import LINE_CHARS, matching_line
from enzo.semantic import Off, SemanticIndex
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.gateway.test_api import client, config
from tests.semantic.embedders import ConceptEmbedder

PACKING = "Pack layers and a light jacket for Lisbon."
#: No word in common with PACKING after stemming; the same meaning (travel, clothes).
ASKED = "what clothes should I bring on my Portugal holiday"


def word() -> str:
    """A word no other test says (tests share one database)."""
    return f"zq{uuid.uuid4().hex[:10]}"


def svc(store: Store, index: SemanticIndex) -> ConversationService:
    router = Router(config(), build=lambda _c: None, available=lambda _c: True)  # type: ignore[arg-type,return-value]
    return ConversationService(store, router, ToolRegistry([]), index=index)


async def said(store: Store, asked: str, answer: str = "Noted.", **kind: bool) -> uuid.UUID:
    chat = await store.create_conversation("main", None, None, **kind)
    await store.save_turn(chat, messages=[Message.user(asked), Message.assistant(answer)])
    return chat


async def search(c: httpx2.AsyncClient, q: str) -> dict:  # type: ignore[type-arg]
    r = await c.get("/conversations/search", params={"q": q})
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


@pytest.fixture
def index(store: Store) -> SemanticIndex:
    return SemanticIndex(store.engine, ConceptEmbedder())


async def test_a_word_said_moments_ago_finds_its_chat_with_the_line(
    store: Store, index: SemanticIndex
) -> None:
    w = word()
    chat = await said(store, f"Remind me what {w} means", "It is the name of your bike lock.")
    other = await said(store, "Capital of Peru?", "Lima.")
    # No index.sync(): the search chunks what is new itself.
    async with client(svc(store, index)) as c:
        found = await search(c, w)
    assert [r["id"] for r in found["results"]] == [str(chat)]
    (hit,) = found["results"]
    assert hit["line"] == f"You: Remind me what {w} means"
    assert hit["title"] == f"Remind me what {w} means"  # named after its first message
    assert hit["when"]
    assert str(other) not in {r["id"] for r in found["results"]}


async def test_a_paraphrase_finds_the_chat_by_meaning(store: Store, index: SemanticIndex) -> None:
    trip = await said(store, "What should I take on the trip?", PACKING)
    ramen = await said(store, "Best ramen nearby?", "The noodle soup place on the corner.")
    await index.sync()
    async with client(svc(store, index)) as c:
        found = await search(c, ASKED)
    assert found["by_meaning"]
    ids = [r["id"] for r in found["results"]]
    assert ids[0] == str(trip)
    assert str(ramen) not in ids
    # No word matched, so the first line of the exchange is shown.
    assert found["results"][0]["line"] == "You: What should I take on the trip?"


async def test_each_chat_comes_once_at_its_best_exchange(
    store: Store, index: SemanticIndex
) -> None:
    w = word()
    chat = await store.create_conversation("main", "Bike", None)
    await store.save_turn(chat, messages=[Message.user(f"{w} first"), Message.assistant("Ok.")])
    await store.save_turn(chat, messages=[Message.user(f"{w} again"), Message.assistant("Ok.")])
    async with client(svc(store, index)) as c:
        found = await search(c, w)
    (hit,) = found["results"]
    assert hit["id"] == str(chat)
    assert hit["title"] == "Bike"


async def test_temporary_chats_and_the_trash_are_never_found(
    store: Store, index: SemanticIndex
) -> None:
    w = word()
    await said(store, f"{w} in a temporary chat", temporary=True)
    binned = await said(store, f"{w} in a chat I deleted")
    await store.move_to_trash(binned)
    kept = await said(store, f"{w} in a kept chat")
    async with client(svc(store, index)) as c:
        found = await search(c, w)
    assert [r["id"] for r in found["results"]] == [str(kept)]


async def test_words_only_when_search_by_meaning_is_off(store: Store) -> None:
    w = word()
    chat = await said(store, "Anything?", f"Your locker code is {w}.")
    off = SemanticIndex(store.engine, Off())
    async with client(svc(store, off)) as c:
        found = await search(c, w)
        assert (await search(c, ASKED))["results"] == []  # no word in common, no meaning
    assert not found["by_meaning"]
    assert [r["id"] for r in found["results"]] == [str(chat)]
    assert found["results"][0]["line"] == f"Enzo: Your locker code is {w}."


async def test_a_blank_or_missing_question_finds_nothing(
    store: Store, index: SemanticIndex
) -> None:
    async with client(svc(store, index)) as c:
        assert (await search(c, "   "))["results"] == []
        assert (await c.get("/conversations/search")).status_code == 422
        assert (await c.get("/conversations/search", params={"q": "x" * 301})).status_code == 422


def test_the_line_is_the_first_that_holds_a_word_with_who_said_it() -> None:
    text = "User: Where did we eat?\nEnzo: At Tasca do Chico.\nIt had fado on Fridays."
    assert matching_line(text, "fado night") == "Enzo: It had fado on Fridays."
    assert matching_line(text, "TASCA") == "Enzo: At Tasca do Chico."
    assert matching_line(text, "nothing like it") == "You: Where did we eat?"
    assert matching_line("Scheduled task: water the plants", "plants") == (
        "Scheduled task: water the plants"
    )
    assert matching_line("a piece cut from the middle", "middle") == "a piece cut from the middle"
    assert matching_line("", "x") == ""


def test_a_long_line_is_cut_around_the_word() -> None:
    w = word()
    long = "Enzo: " + "filler " * 60 + w + " tail " * 60
    line = matching_line(long, w)
    assert line.startswith("Enzo: …")
    assert line.endswith("…")
    assert w in line
    assert len(line) <= len("Enzo: ") + LINE_CHARS + 1
    start = matching_line("User: " + w + " rest" * 80, w)
    assert start.startswith(f"You: {w}")
    assert start.endswith("…")
