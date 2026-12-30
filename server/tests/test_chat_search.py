"""Search your chats (EZ-10, ADR 0070): ``GET /conversations/search`` finds a chat by a word said
in it or by meaning, each chat once with the line that matched; never a temporary chat or one in
the trash, never a page a chat read."""

import uuid
from pathlib import Path

import httpx2
import pytest

from enzo.agent.service import ConversationService
from enzo.brain import Message
from enzo.brain.router import Router
from enzo.context import conversation_var
from enzo.gateway.chat_search import LINE_CHARS, matching_line, said_lines
from enzo.memory import Memory
from enzo.semantic import Off, SemanticIndex
from enzo.semantic.index import CANDIDATES
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from enzo.tools.stored import OutputStore
from tests.gateway.test_api import client, config
from tests.semantic.embedders import ConceptEmbedder, vector

PACKING = "Pack layers and a light jacket for Lisbon."
#: No word in common with PACKING after stemming; the same meaning (travel, clothes).
ASKED = "what clothes should I bring on my Portugal holiday"


def word() -> str:
    """A word no other test says (tests share one database)."""
    return f"zq{uuid.uuid4().hex[:10]}"


def svc(store: Store, index: SemanticIndex) -> ConversationService:
    router = Router(config(), build=lambda _c: None, available=lambda _c: True)  # type: ignore[arg-type,return-value]
    return ConversationService(store, router, ToolRegistry([]), index=index)


async def said(
    store: Store, asked: str, answer: str = "Noted.", temporary: bool = False
) -> uuid.UUID:
    chat = await store.create_conversation("main", None, None, temporary=temporary)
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


async def test_a_loose_meaning_finds_nothing(store: Store, index: SemanticIndex) -> None:
    """A person reads the list: the brain's looser floor (it weighs what it finds) would bring
    up a chat that is only faintly about the words."""
    w = word()
    chat = await said(store, "pack layers jacket shoes", f"ramen noodle soup {w}")
    await index.sync()
    # "lisbon" shares no word with it and only one concept (travel) in seven.
    loose = await index.find("lisbon", sources={"turn"}, limit=50, mode="search")
    assert chat in {h.conversation_id for h in loose}
    async with client(svc(store, index)) as c:
        assert str(chat) not in {r["id"] for r in (await search(c, "lisbon"))["results"]}
        assert [r["id"] for r in (await search(c, w))["results"]] == [str(chat)]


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


async def test_the_line_shown_is_from_the_chats_best_exchange(store: Store) -> None:
    w, v = word(), word()
    chat = await store.create_conversation("main", "Lock", None)
    await store.save_turn(chat, messages=[Message.user(f"{w} and {v}"), Message.assistant("Ok.")])
    await store.save_turn(chat, messages=[Message.user(f"only {w}"), Message.assistant("Ok.")])
    words_only = SemanticIndex(store.engine, Off())
    async with client(svc(store, words_only)) as c:
        found = await search(c, f"{w} {v}")
    (hit,) = found["results"]
    assert hit["line"] == f"You: {w} and {v}"  # both words beat the later exchange with one


async def test_at_most_limit_chats_come_back(store: Store, index: SemanticIndex) -> None:
    w = word()
    for n in range(3):
        await said(store, f"{w} number {n}")
    async with client(svc(store, index)) as c:
        r = await c.get("/conversations/search", params={"q": w, "limit": 2})
        assert len(r.json()["results"]) == 2
        assert len((await search(c, w))["results"]) == 3


async def test_a_page_a_chat_read_or_a_memory_is_never_found(store: Store, tmp_path: Path) -> None:
    # The test embedder hashes unknown words onto 64 spare dimensions, so a random word can
    # share one with "read", "page" or "done" (1 run in 15) and find this chat by meaning,
    # which is not what this test is about: draw one that shares nothing with it.
    said_here = "You: Read me that page\nEnzo: Done."
    w = next(
        w
        for w in iter(word, "")
        if sum(a * b for a, b in zip(vector(w), vector(said_here), strict=True)) == 0
    )
    stored = OutputStore(
        tmp_path / "context", tool_inline_chars=2_000, paste_inline_chars=5_000, excerpt_chars=500
    )
    index = SemanticIndex(store.engine, ConceptEmbedder(), stored=stored.root)
    reading = await said(store, "Read me that page", "Done.")
    token = conversation_var.set(str(reading))
    try:
        stored.keep(
            f"A long page. {'Filler words. ' * 200} {w} is on it.",
            source="read_page",
            untrusted=True,
        )
    finally:
        conversation_var.reset(token)
    memory = Memory(store.engine, tmp_path / "Enzo", index=index)
    await memory.remember(f"The user calls the gate code {w}", kind="fact")
    await index.sync()
    assert await index.find(w, sources={"stored", "memory"}, limit=5, mode="search")
    async with client(svc(store, index)) as c:
        found = (await search(c, w))["results"]
    # Only this chat holds the page; another test's chat can share a hashed dimension too.
    assert str(reading) not in {r["id"] for r in found}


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


def test_who_said_each_line_is_carried_onto_the_lines_after_it() -> None:
    text = "User: Where did we eat?\nEnzo: At Tasca do Chico.\nIt had   fado on Fridays.\n\n"
    assert said_lines(text) == [
        ("You: ", "Where did we eat?"),
        ("Enzo: ", "At Tasca do Chico."),
        ("Enzo: ", "It had fado on Fridays."),
    ]
    assert said_lines("Scheduled task: water the plants") == [
        ("Scheduled task: ", "water the plants")
    ]
    assert said_lines("a piece cut from the middle") == [("", "a piece cut from the middle")]
    assert said_lines("") == []


def test_the_line_shown_is_the_one_holding_the_word() -> None:
    said = said_lines("User: Where did we eat?\nEnzo: At Tasca do Chico.\nIt had fado.")
    assert matching_line(said, (2, "fado")) == "Enzo: It had fado."
    assert matching_line(said, None) == "You: Where did we eat?"  # found by meaning
    assert matching_line([], None) == ""


def test_a_long_line_is_cut_around_the_word() -> None:
    w = word()
    long = said_lines("Enzo: train " + "filler " * 60 + w + " tail " * 60)
    line = matching_line(long, (0, w))
    assert line.startswith("Enzo: …")
    assert line.endswith("…")
    assert w in line
    assert len(line) <= len("Enzo: ") + LINE_CHARS + 1
    # The word itself, never the same letters inside another word earlier on.
    assert matching_line(said_lines("Enzo: train " + "x " * 100 + "rain"), (0, "rain")).startswith(
        "Enzo: …"
    )
    start = matching_line(said_lines("User: " + w + " rest" * 80), (0, w))
    assert start.startswith(f"You: {w}")
    assert start.endswith("…")


async def test_a_busy_chat_never_hides_another_that_matches(store: Store) -> None:
    """Candidates are pieces, not chats: one chat's many matching exchanges must not fill the
    pool and push an older chat that says it once out of the results."""
    w = word()
    older = await said(store, f"{w} once, long ago")
    busy = await store.create_conversation("main", "Busy", None)
    for n in range(CANDIDATES + 1):
        await store.save_turn(
            busy, messages=[Message.user(f"{w} again {n}"), Message.assistant("Ok.")]
        )
    words_only = SemanticIndex(store.engine, Off())
    async with client(svc(store, words_only)) as c:
        found = await search(c, w)
    assert [r["id"] for r in found["results"]] == [str(busy), str(older)]


async def test_a_busy_chat_never_hides_another_by_meaning(
    store: Store, index: SemanticIndex
) -> None:
    busy = await store.create_conversation("main", "Packing", None)
    for _ in range(CANDIDATES + 1):
        await store.save_turn(busy, messages=[Message.user("Trip?"), Message.assistant(PACKING)])
    # Nearly the same meaning (two words more), so it sorts after every piece of the busy chat.
    later = await said(store, "Trip?", PACKING + " Rain or shine.")
    await index.sync()
    async with client(svc(store, index)) as c:
        ids = {r["id"] for r in (await search(c, ASKED))["results"]}
    assert {str(busy), str(later)} <= ids


async def test_the_line_shown_matches_the_words_as_search_does(store: Store) -> None:
    """The preview uses the same stemmed words as the search: "pastries" is "pastry", and
    "rain" is never the "rain" inside "train"."""
    words_only = SemanticIndex(store.engine, Off())
    w = word()
    await said(store, "How was breakfast?", f"I tried a pastry {w}.")
    await said(store, "The train was late", f"Then the rain came {w}.")
    async with client(svc(store, words_only)) as c:
        lines = {r["line"] for r in (await search(c, f"{w} pastries"))["results"]}
        assert lines == {f"Enzo: I tried a pastry {w}.", f"Enzo: Then the rain came {w}."}
        lines = {r["line"] for r in (await search(c, f"{w} rain"))["results"]}
        assert f"Enzo: Then the rain came {w}." in lines
        assert "You: The train was late" not in lines


async def test_who_said_it_is_never_a_word_that_matches(store: Store) -> None:
    """The "User:" and "Enzo:" in front of each exchange are Enzo's labels, not anyone's words."""
    w = word()
    bike = await said(store, f"Where is my bike {w}?", "In the garage.")
    manual = await said(store, f"Find the user manual {w}", "It is in the drawer.")
    words_only = SemanticIndex(store.engine, Off())
    async with client(svc(store, words_only)) as c:
        assert [r["id"] for r in (await search(c, f"user {w}"))["results"]] == [
            str(manual),
            str(bike),
        ]
        ids = {r["id"] for r in (await search(c, "user"))["results"]}
        assert str(manual) in ids
        assert str(bike) not in ids
        assert str(bike) not in {r["id"] for r in (await search(c, "enzo"))["results"]}


async def test_a_chat_found_by_words_and_by_meaning_at_two_exchanges_is_one_result(
    store: Store, index: SemanticIndex
) -> None:
    """Words can find a chat at one exchange and meaning at another: the chat is one result,
    ranked for both, shown at the exchange with the words, and the page still holds as many
    chats as asked for (two pieces per chat once filled the pool and left some out)."""
    w, v = word(), word()
    chats = set()
    for _ in range(13):
        chat = await store.create_conversation("main", None, None)
        await store.save_turn(chat, messages=[Message.user(f"{w} {v}"), Message.assistant("Ok.")])
        # No word of the search below, and close to its meaning (a boss and a car).
        await store.save_turn(
            chat, messages=[Message.user("Who?"), Message.assistant("My boss drives a civic.")]
        )
        chats.add(str(chat))
    await index.sync()
    async with client(svc(store, index)) as c:
        r = await c.get(
            "/conversations/search", params={"q": f"{w} {v} supervisor vehicle", "limit": 20}
        )
    results = r.json()["results"]
    ids = [found["id"] for found in results]
    assert len(ids) == len(set(ids))
    assert set(ids[:13]) == chats  # found both ways: before any chat found one way
    assert {found["line"] for found in results[:13]} == {f"You: {w} {v}"}
