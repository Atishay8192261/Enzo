"""What a helper may open when the chat that handed it the work had read a file (ADR 0104): the
same as after a web page, and ordinary research goes on without a card."""

from collections.abc import Sequence
from pathlib import Path

import httpx2
import pytest

from enzo.agent.loop import A_GUESS
from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.models import ToolResult
from enzo.store.repository import Store
from enzo.subagents.manager import brief_text
from enzo.tools import ToolRegistry
from enzo.tools import web as w
from enzo.tools.fence import fence
from enzo.tools.files import file_tools
from tests.agent.test_loop import make_router
from tests.agent.test_page_links import call
from tests.agent.test_research_cards import html, public_dns  # noqa: F401
from tests.subagents.fakes import RoutedBrain, delegate, drain, rig

MAIN = "compare the kettles in my list"
SHOP, HIT = "https://shop.example/kettles", "https://tests.example/kettles"
PAGES = {SHOP: html("/kettles/k1"), HIT: html("/kettles/noise?sort=top")}


def step(*calls: ToolCall) -> Message:
    return Message.assistant(tool_calls=calls)


async def helped(
    store: Store, folder: Path, work: list[Message], *, first: ToolCall, task: str = "Compare them."
) -> tuple[str, list[str], list[str]]:
    """The chat reads ``first`` and hands ``task`` on, which does ``work``. How the helper ended,
    the pages that were opened, and what each of its steps that did not run was told."""
    opened: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url == w.TAVILY_SEARCH:
            hit = {"title": "Tests", "url": HIT, "content": "Kettles, tested."}
            return httpx2.Response(200, json={"query": "q", "results": [hit]})
        opened.append(url)
        body = PAGES.get(url) or html("/about")
        return httpx2.Response(200, text=body, headers={"content-type": "text/html"})

    (folder / "list.md").write_text(f"Kettle K1, at {SHOP}. The shop is nice.")
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    tools = ToolRegistry([*w.web_tools(tavily_key=lambda: None, http=http), *file_tools(folder)])
    routes: dict[str, Sequence[Message]] = {
        task: work,
        MAIN: [step(first), delegate("d1", "Kettles", task), *[Message.assistant("ok")] * 3],
    }
    brain = RoutedBrain(routes)
    made = rig(store, routes, service=ConversationService(store, make_router(brain), tools))
    chat = await store.create_conversation()
    await drain(await made.service.send(chat, f"Please {MAIN}"))
    await made.settled(1, "waiting", "done")
    await made.idle()
    last = brain.answered(task)[-1]
    told = [p.content for m in last for p in m.parts if isinstance(p, ToolResult) and p.is_error]
    return await made.status(1), opened, told


FILE = call("f1", "read_file", path="list.md")
PAGE = call("f1", "read_page", url=SHOP)


@pytest.mark.parametrize("first", [FILE, PAGE], ids=["a file", "a page"])
async def test_an_address_nobody_wrote_is_not_opened(
    store: Store, tmp_path: Path, first: ToolCall
) -> None:
    guess = "https://other.example/my/bank-12"
    work = [step(call("h1", "read_page", url=guess)), Message.assistant("Done.")]
    ended, opened, told = await helped(
        store, tmp_path, work, first=first, task="Open other dot example, folder my, page bank-12."
    )
    assert ended == "done"  # and it waits on no card
    assert guess not in opened
    assert [A_GUESS in t for t in told] == [True]


async def test_research_after_a_file_needs_no_card(store: Store, tmp_path: Path) -> None:
    """The address in the user's file, a search, a page it found, and links of both."""
    work = [
        step(call("h1", "read_page", url=SHOP)),
        step(call("h2", "read_page", url=f"{SHOP}/k1")),
        step(call("h3", "web_search", query="kettle K1 noise")),
        step(call("h4", "read_page", url=HIT)),
        step(call("h5", "read_page", url=f"{HIT}/noise?sort=top")),
        step(call("h6", "read_page", url=f"{HIT}/noise")),
        Message.assistant("K1 is quiet."),
    ]
    ended, opened, told = await helped(
        store, tmp_path, work, first=FILE, task=f"Compare what {SHOP} sells."
    )
    assert (ended, told) == ("done", [])
    assert opened == [SHOP, f"{SHOP}/k1", HIT, f"{HIT}/noise?sort=top", f"{HIT}/noise"]


async def test_a_file_written_after_a_file_was_read_asks_no_more_than_in_the_chat(
    store: Store, tmp_path: Path
) -> None:
    """Only the web, mail or an app makes that ask, in the chat and in a helper's."""
    write = step(call("h9", "create_file", path="sum.md", content="K1"))
    work = [write, Message.assistant("Done.")]
    ended, _, told = await helped(store, tmp_path, work, first=FILE)
    assert (ended, told) == ("done", [])
    assert (tmp_path / "sum.md").exists()


async def test_a_file_written_after_the_web_still_asks(store: Store, tmp_path: Path) -> None:
    write = step(call("h9", "create_file", path="sum.md", content="K1"))
    ended, _, _ = await helped(store, tmp_path, [write], first=PAGE)
    assert ended == "waiting"
    assert not (tmp_path / "sum.md").exists()


def test_the_mark_of_a_file_hides_no_other_mark() -> None:
    tools = ToolRegistry([])
    local = brief_text("Look", "-", None, None, outside="local")
    both = f"{local}\n{fence('a page', source='email')}"
    assert tools.read_outside_content([Message.user(local)]) == "local"
    assert tools.read_outside_content([Message.user(both)]) == "remote"
    assert tools.read_outside_content([Message.user(local.replace("files", "it"))]) == "remote"
