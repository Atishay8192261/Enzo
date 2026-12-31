"""How often ordinary research stops for a card (ADR 0104). The model here is a script that goes
about it as ChatGPT did on real pages: it opens a link it was shown, often cut short, and where it
was shown none it writes the address itself. Real AI is tried on the user's own computer."""

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest

from enzo.agent.loop import TurnDone, run_turn
from enzo.brain import BrainResponse, Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.brain.models import TextPart, ToolResult
from enzo.subagents.manager import brief_text
from enzo.tools import ToolRegistry
from enzo.tools import web as w
from tests.agent.test_loop import make_router

SHOPS = [f"https://shop{i}.example" for i in range(3)]
SITES = [f"https://site{i}.example" for i in range(4)]


def html(*links: str) -> str:
    """A page whose text holds these links, as a site writes its own: without its name."""
    told = "".join(f'<p>More about it is in <a href="{to}">part {to}</a>.</p>' for to in links)
    return (
        "<html><head><title>T</title></head><body><nav><a href='/'>Home</a></nav><article>"
        f"<p>This page says a few plain things about its subject, at some length.</p>{told}"
        "</article></body></html>"
    )


PAGES = {"https://peps.example/pep-0008/": html("/pep-0257/", "/pep-0020/")}
PAGES |= {f"{s}/x1": html("/x1/specs", "/x1/reviews?sort=top&page=1", "/help/x1") for s in SHOPS}
PAGES |= {f"{s}/topic": html("/topic/history", "/data/2026/table?id=4", "/faq/") for s in SITES}


class Researcher(ScriptedBrain):
    """Searches, then opens each of ``wants``: as the chat shows it, else a guess."""

    def __init__(self, wants: Sequence[str], *, searches: bool) -> None:
        super().__init__([])
        self._wants = list(wants)
        self._searches = searches
        self._after: str | None = None

    async def chat(self, messages: Sequence[Message], **kw: Any) -> BrainResponse:
        results = [p for m in messages for p in m.parts if isinstance(p, ToolResult)]
        last = results[-1].content if results else ""
        n = str(len(results))
        if self._searches or "Not run" in last:  # told so: it searches for that page instead
            self._searches = False
            made: ToolCall | None = ToolCall(
                id=f"s{n}", name="web_search", arguments_json='{"query": "x1"}'
            )
        elif self._wants:
            url = self._wants.pop(0)
            if url not in "".join(p.content for p in results):
                url = url.partition("?")[0]
            made = ToolCall(id=f"r{n}", name="read_page", arguments_json=json.dumps({"url": url}))
        else:
            made = None
        self._script.append(
            Message.assistant(tool_calls=(made,)) if made else Message.assistant("ok")
        )
        return await super().chat(messages, **kw)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fine(_url: str) -> None:
        return None

    monkeypatch.setattr(w, "check_public", fine)


def background(work: str) -> Message:
    sent = f"[sent {datetime.now(UTC).isoformat()}; timezone: UTC; device: helper]"
    brief = brief_text(work, "a list", None, None)
    return Message(role="user", parts=(TextPart(text=brief), TextPart(text=sent)))


def shown(site: str, *links: str) -> list[str]:
    return [f"{site}{link}" for link in links]


JOBS = {
    "a page and the two it links": (
        Message.user("Read https://peps.example/pep-0008/ and the two PEPs it links first"),
        shown("https://peps.example", "/pep-0008/", "/pep-0257/", "/pep-0020/"),
        [],
    ),
    "a helper compares three laptops": (
        background("Compare 3 budget laptops from at least 4 pages"),
        [u for s in SHOPS for u in shown(s, "/x1", "/x1/specs", "/x1/reviews", "/help", "/x2")],
        [f"{s}/x1" for s in SHOPS],
    ),
    "deep research": (
        background("You research one question for a report. The question: how it began"),
        [u for s in SITES for u in shown(s, "/topic", "/topic/history", "/data/2026", "/faq")],
        [f"{s}/topic" for s in SITES],
    ),
}


async def cards_of(job: str) -> tuple[int, list[str]]:
    """The cards this job stops for, each answered with a yes, and the pages that were read."""
    ask, wants, hits = JOBS[job]
    read: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url == w.TAVILY_SEARCH:
            found = [{"title": "T", "url": u, "content": "s"} for u in hits]
            return httpx2.Response(200, json={"query": "q", "results": found})
        read.append(url)
        body = PAGES.get(url) or html("/about")
        return httpx2.Response(200, text=body, headers={"content-type": "text/html"})

    http = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    registry = ToolRegistry(w.web_tools(tavily_key=lambda: None, http=http))
    router = make_router(Researcher(wants, searches=bool(hits)))
    chat, yes, cards = [ask], dict[str, bool](), 0
    while True:
        events = [e async for e in run_turn(router, registry, chat, decisions=yes, max_steps=90)]
        assert isinstance(events[-1], TurnDone)
        out = events[-1].outcome
        if out.stop != "approval_pending":
            assert out.stop == "final_answer", out.text
            return cards, read
        cards += len(out.pending)
        chat, yes = list(out.messages), {r.id: True for r in out.pending}


@pytest.mark.parametrize("job", list(JOBS))
async def test_ordinary_research_stops_for_no_card(job: str) -> None:
    cards, read = await cards_of(job)
    print(f"\n{job}: {cards} cards, {len(read)} pages read")
    assert cards == 0
    assert len(read) >= 3
    assert not re.search(r"/x2", "".join(read))  # a page nobody named was never asked for
