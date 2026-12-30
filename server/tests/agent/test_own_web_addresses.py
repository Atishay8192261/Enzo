"""Enzo's own search, its page reader and its research under the rule for addresses (ADR 0104):
what a search found or a page shows may be opened; an address Enzo wrote itself asks first, or is
refused where nobody watches. The real tools here, with a scripted AI and a played web."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime

import httpx2
import pytest
from fpdf import FPDF

from enzo.agent.loop import A_GUESS, TurnOutcome
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextPart, ToolResult
from enzo.search import AccountSearch, OwnSearch, own_search_tool, public_sources
from enzo.search.sources import Ask, Found
from enzo.subagents.manager import brief_text
from enzo.tools import ToolRegistry
from enzo.tools import web as w
from enzo.tools.addresses import written_in
from enzo.tools.web import Fetched, Rendered
from tests.agent.test_loop import run
from tests.search.answers import ANSWERS, Web
from tests.search.test_account import OPENAI, Accounts, openai_answer

#: What the public sources find for "PostgreSQL".
OFFICIAL = "https://www.postgresql.org"
NEWS = "https://www.news.example/postgres-19/"
WIKI = "https://en.wikipedia.org/wiki/PostGIS"
SCRIPTED = "https://app.example/"
PAPER = "https://papers.example/plans.pdf"
WORDS = "The lantern museum opens at nine and closes at five every day but Monday. " * 8


def pdf() -> bytes:
    page = FPDF()
    page.add_page()
    page.set_font("Helvetica", size=11)
    page.multi_cell(0, 6, f"{WORDS} The data is at https://data.example/set/7 for all.")
    return bytes(page.output())


async def shown(_got: Fetched) -> Rendered:
    """The page after its scripts ran: its text and its link are only there now."""
    body = f'<article><p>{WORDS}</p><p>See <a href="/hours">the hours</a>.</p></article>'
    return Rendered(f"<html><body>{body}</body></html>", WORDS)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fine(_url: str) -> None:
        return None

    monkeypatch.setattr(w, "check_public", fine)


class Net(Web):
    """The sources' answers, and pages; ``read``: the pages asked for."""

    def __init__(self) -> None:
        super().__init__()
        kind = {"content-type": "text/html"}
        shell = b"<html><body><div id=app></div><script src=/a.js></script></body></html>"
        plain = f"<html><body><article><p>{WORDS}</p></article></body></html>".encode()
        self.pages = {
            SCRIPTED: httpx2.Response(200, headers=kind, content=shell),
            PAPER: httpx2.Response(200, headers={"content-type": "application/pdf"}, content=pdf()),
        }
        self.plain = httpx2.Response(200, headers=kind, content=plain)
        self.read: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        if request.url.host in ANSWERS and not request.url.path.startswith("/wiki/"):
            return super().__call__(request)
        self.read.append(str(request.url))
        page = self.pages.get(str(request.url), self.plain)
        return httpx2.Response(page.status_code, headers=page.headers, content=page.content)


def helper(work: str) -> Message:
    sent = f"[sent {datetime.now(UTC).isoformat()}; timezone: UTC; device: helper]"
    return Message(
        role="user",
        parts=(TextPart(text=brief_text(work, "a list", None, None)), TextPart(text=sent)),
    )


def script(*steps: tuple[str, dict[str, object]]) -> list[Message]:
    calls = [
        ToolCall(id=f"c{i}", name=name, arguments_json=json.dumps(args))
        for i, (name, args) in enumerate(steps)
    ]
    return [*(Message.assistant(tool_calls=(c,)) for c in calls), Message.assistant("done")]


def look(query: str = "PostgreSQL", **args: object) -> tuple[str, dict[str, object]]:
    return "web_search", {"query": query, **args}


def open_(url: str) -> tuple[str, dict[str, object]]:
    return "read_page", {"url": url}


async def goes(
    net: Net, steps: Sequence[tuple[str, dict[str, object]]], asked: Message, own: OwnSearch | None
) -> tuple[TurnOutcome, list[str]]:
    """The turn, and what each call that did not run was told."""
    async with net.client() as http:
        search = own_search_tool(own or OwnSearch(http))
        tools = w.web_tools(tavily_key=lambda: None, http=http, search_tool=search, render=shown)
        _, out = await run(ScriptedBrain(script(*steps)), ToolRegistry(tools), history=[asked])
    told = [
        p.content for m in out.messages for p in m.parts if isinstance(p, ToolResult) and p.is_error
    ]
    return out, told


@pytest.mark.parametrize("watched", [True, False])
@pytest.mark.parametrize(
    ("first", "url", "known"),
    [
        # Enzo's own search.
        (look(), NEWS, True),
        (look(), OFFICIAL, True),
        (look(also=["Postgres database"], topic="code"), WIKI, True),
        (look(), f"{NEWS}?d=my-bank", False),
        (look(), "https://www.news.example/my-bank", False),
        (look(), "https://guess.example/postgres", False),
        # The search repeats what it was asked: that makes no address known.
        (look("https://guess.example/my-bank"), "https://guess.example/my-bank", False),
        (look(also=["guess.example/my-bank"]), "https://guess.example/my-bank", False),
        # A page that needed its scripts: the links it shows are there after they ran.
        (open_(SCRIPTED), f"{SCRIPTED}hours", True),
        (open_(SCRIPTED), f"{SCRIPTED}hours?d=my-bank", False),
        (open_(SCRIPTED), f"{SCRIPTED}hours#my-bank", False),  # its scripts would read that
        (open_(SCRIPTED), f"{SCRIPTED}prices", False),
        # A PDF: the addresses in its text.
        (open_(PAPER), "https://data.example/set/7", True),
        (open_(PAPER), "https://data.example/set/8", False),
    ],
)
async def test_what_the_web_named_opens_and_what_enzo_wrote_does_not(
    first: tuple[str, dict[str, object]], url: str, known: bool, watched: bool
) -> None:
    net = Net()
    work = f"Find out about PostgreSQL. Start at {SCRIPTED} or {PAPER}"
    asked = Message.user(work) if watched else helper(work)
    out, told = await goes(net, [first, open_(url)], asked, None)
    sent = [u.rstrip("/") for u in net.read]
    assert (url.rstrip("/") in sent) == known
    if known:
        assert (out.stop, told) == ("final_answer", [])
    elif watched:
        assert out.stop == "approval_pending"
        assert url in (out.pending[0].summary or "")
    else:  # told to search instead, and the work goes on
        assert out.stop == "final_answer"
        assert [A_GUESS in t for t in told] == [True]


class OnAPlan(AccountSearch):
    """The account's search in a chat that runs on it: the scripted AI's name is no such chat."""

    def _searcher(self) -> str | None:
        return "gpt-luna"


async def test_the_ai_accounts_words_make_no_address_known() -> None:
    """Its pages do, with the address its own search gave."""
    body = json.loads(json.dumps(OPENAI["output"]))
    page = {
        "title": "Best https://guess.example/a keyboards",
        "url": "https://reviews.example/keyboards?more",
        "snippet": "Quiet, says guess.example/b and https://guess.example/c",
    }
    body[2]["content"][0]["text"] = json.dumps(page)
    urls = {
        "https://reviews.example/keyboards": True,
        "https://reviews.example/keyboards?more": False,
        "https://guess.example/a": False,
        "https://guess.example/b": False,
        "https://guess.example/c": False,
    }
    for url, known in urls.items():
        net = Net()
        accounts = Accounts("openai", answer=openai_answer(output=body))
        own = OwnSearch(httpx2.AsyncClient(), [OnAPlan(accounts.router)])
        asked = Message.user("Find quiet keyboards")
        out, _ = await goes(net, [look("quiet keyboard"), open_(url)], asked, own)
        assert (out.stop == "final_answer", net.read == [url]) == (known, known), url


async def test_every_public_source_shows_only_addresses_its_site_gave() -> None:
    """None of them builds one from the words of the search."""
    query = "PostgreSQL guess.example/my-bank"
    async with Net().client() as http:
        found: list[Found] = []
        for source in public_sources():
            ask = Ask(query, ("PostgreSQL", "guess.example/my-bank"), "code")
            found += await source.find(ask, http)
    assert len({f.url for f in found}) >= 6
    named = {a for f in found for a in written_in(f"{f.url} {f.title} {f.snippet}")}
    assert not [a for a in named if "guess" in a or "my-bank" in a]
