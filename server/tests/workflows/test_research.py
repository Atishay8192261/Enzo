"""Deep research (ADR 0066): the plan card before any search, steps that read the web, and a
report whose every citation is a page the run read (checked in code, not by the model)."""

import ipaddress
import re
from collections import deque
from pathlib import Path

import httpx2
import pytest
from markdown_it import MarkdownIt

from enzo.agent.prompt import OPENED
from enzo.brain import Message
from enzo.brain.models import TextPart
from enzo.library import Library
from enzo.store.repository import Store
from enzo.tools import web as w
from enzo.tools.stored import OutputStore
from enzo.tools.web import cited_url
from enzo.workflows import Run
from enzo.workflows.builtin import DEEP_RESEARCH
from enzo.workflows.research import (
    Research,
    address,
    check,
    read_as,
    report,
    summary,
    unseen_numbers,
)
from tests.subagents.fakes import call, calls, drain
from tests.workflows.fakes import Flows, flows
from tests.workflows.test_routes import client

MAKER = "https://maker.example/ebike-x"
REVIEW = "https://review.example/hills"
MOVED = "https://review.example/old-hills"  # redirects to REVIEW
GONE = "https://review.example/gone"  # read, but it failed (404)
SHOP = "https://shop.example/ebike-x"  # found by the search, never read
INVENTED = "https://journal.example/study-42"  # in no search and never read
PAGES = {
    MAKER: "<p>The X has a 750 W motor and costs $1,899 before tax.</p>",
    REVIEW: "<p>In our test the X climbed 15% grades with a full battery.</p>",
}
MOTOR = "How strong is the motor?"
HILLS = "Can it climb steep hills?"


# ---------- the check, in code ----------


def test_an_address_compares_without_fragment_or_case() -> None:
    assert address("HTTPS://Maker.Example/ebike-x#specs") == address(MAKER)
    assert address(MAKER + "?a=1") != address(MAKER)  # another query is another page
    # A server may serve "/offers" and "/offers/" as two pages; only the site's root is one.
    assert address(MAKER + "/") != address(MAKER)
    assert address("https://maker.example/") == address("https://maker.example")


def test_a_citation_to_the_other_slash_form_of_a_page_read_is_taken_out() -> None:
    read = "https://shop.example/offers"
    out = check(f"Prices: [shop.example/offers]({read}/)", {address(read)})
    assert out.removed == [read + "/"]
    assert out.cited == []


def test_an_address_with_parentheses_stays_cited_bare_or_as_the_page_tool_cites_it() -> None:
    page = "https://example.org/wiki/Example_(film)"
    read = {address(form) for form in read_as(page)}
    out = check(f"See {page}, or ({page}). Also {w.citation(page)}", read)
    assert out.removed == []
    assert out.cited == [page, cited_url(page)]
    assert set(hrefs(out.text)) == {page, cited_url(page)}


def test_a_number_in_a_link_s_words_is_checked_and_a_list_number_is_not() -> None:
    pages = {address(MAKER): "The motor is 750 W."}
    text = f"1. [Rated at 900 W]({MAKER})\n2. Rated at 750 W. [maker]({MAKER})"
    assert unseen_numbers(text, pages) == [("Rated at 900 W", "900")]


def test_only_links_to_pages_read_stay_and_the_rest_are_listed() -> None:
    read = {address(MAKER)}
    text = (
        f"The motor is 750 W. [maker.example/ebike-x]({MAKER})\n"
        f"A study found more. [journal.example/study-42]({INVENTED})\n"
        f"See [the shop's page]({SHOP}) or {SHOP}/specs or <{INVENTED}>."
    )
    out = check(text, read)
    assert out.cited == [MAKER]
    assert out.removed == [INVENTED, SHOP, SHOP + "/specs"]
    # A citation goes whole; a link inside a sentence keeps its words.
    assert out.text == (
        f"The motor is 750 W. [maker.example/ebike-x]({MAKER})\n"
        "A study found more.\nSee the shop's page or or."
    )


#: Where GFM (the web app's remark-gfm) links an address in plain text: after anything but a
#: letter, digit or "_" for ``www.``, after anything but a letter for ``http(s)://``.
GFM_LITERAL = re.compile(r"(?i)(?<![^\W_])www\.\w|(?<![a-z])https?://\w")


def hrefs(markdown: str) -> list[str]:
    """Every link a CommonMark renderer makes of ``markdown``, plus, as "gfm:<text>", each
    address GFM would link in its plain text (outside links and code)."""
    found: list[str] = []
    for token in MarkdownIt("commonmark").parse(markdown):
        inside = 0
        for c in token.children or ():
            if c.type == "link_open":
                inside += 1
                found.append(str(c.attrs["href"]))
            elif c.type == "link_close":
                inside -= 1
            elif c.type == "text" and not inside:
                found += [f"gfm:{c.content}" for _ in GFM_LITERAL.finditer(c.content)]
    return found


EVIL = "evil.example/study"


@pytest.mark.parametrize(
    "text",
    [
        f"See www.{EVIL} for details.",  # GFM makes it a link
        f"See HTTPS://{EVIL.upper()}.",  # any case is a web address
        f"[the study](https&#58;//{EVIL})",  # the renderer decodes the entity
        f'[the study](https://{EVIL} "a title")',
        f"[the study](<https://{EVIL}>)",
        f"[the study][1]\n\n[1]: https://{EVIL}",
        f"[the study][1]\n\n  [1]: <https&#58;//{EVIL}> 'title'",
        f"[www.{EVIL}](https://{EVIL})",  # the words would become a link themselves
        f"<https://{EVIL}>",
    ],
)
def test_every_link_form_the_apps_render_is_checked(text: str) -> None:
    out = check(text, {address(MAKER)})
    assert out.removed, out
    assert hrefs(out.text) == []
    assert "www." not in out.text
    assert "evil" not in out.text.casefold().replace("the study", "")


def test_a_page_read_stays_cited_in_any_of_those_forms() -> None:
    www, paren = "https://www.read.example/a", "https://read.example/a_(b)"
    read = {address(www), address(paren), address(MAKER)}
    text = f"See www.read.example/a. Or [it]({paren}), or {MAKER}."
    out = check(text, read)
    assert out.removed == []
    # Each is written out again as a link to exactly what was read: the full stop is not part
    # of an address, and the www one opens over https, as it was read.
    assert out.text == f"See <{www}>. Or [it](<{paren}>), or <{MAKER}>."
    assert out.cited == [www, paren, MAKER]
    assert hrefs(out.text) == [www, paren, MAKER]


def test_an_address_in_angle_brackets_is_checked_whole() -> None:
    page = "https://read.example/article"
    out = check(f"See <{page}.>", {address(page)})
    assert out.removed == [page + "."]  # the browser opens ".../article.", which was not read
    assert out.text == "See"
    kept = check(f"See <{page}.>", {address(page + ".")})
    assert kept.cited == [page + "."]
    assert kept.text == f"See <{page}.>"


def test_a_line_that_only_looks_like_a_reference_is_checked_link_by_link() -> None:
    read = "https://read.example/a"
    out = check(f"[Sources]: {read} and https://unread.example/b", {address(read)})
    assert out.removed == ["https://unread.example/b"]
    assert "unread" not in out.text
    assert out.cited == [read]


READ = "https://example.com/article"


@pytest.mark.parametrize(
    ("text", "read"),
    [
        # A www address in <…> ending in a full stop: the https one read is written out whole.
        ("See <www.example.com/article.>", f"https://www.{READ[8:]}"),
        # Taking the second address out must not leave a definition ending in a full stop.
        (f"[ref]: {READ}. https://other.example/more\n\nSee [ref]", READ),
        # A definition whose title runs onto the next line, to a longer address than was read.
        (f'[ref]: {READ}(v2) "Product specs\nfor this year"\n\nSee [ref]', READ),
        (f"See {READ}(v2) and -www.evil.example/x", READ),  # GFM links both
        (f"[it]({READ}>)", READ),  # the renderer opens ".../article%3E"
        ("[a [b] c](https://evil.example/x) and [d\ne](https://evil.example/y)", READ),
        (f"[it](<{READ}>) [x]: https://evil.example/z", READ),
        ("Text\n[x]\n: https://evil.example/z\n\n[x]", READ),
        # The web app reads entities and escapes before it looks for addresses in text.
        ("See https&#58;//evil.example/a and www\\.evil.example and w&#119;w.evil.example", READ),
        ("See _www.evil.example and www .evil.example", READ),  # "_" before; tidying joins
        ("ww[evil.example/x](https://evil.example/x)w.evil.example", READ),  # joined once out
        (f"\\[see https://evil.example/x]({READ}) and \\<{READ}>.>", READ),  # "\\" before it
        (f"[see https://evil.example/x `a]({READ}) b`", READ),  # code comes before links
        (f"Text\n[www.evil.example]: {READ}", READ),  # not a definition inside a paragraph
        # Code right after a definition: the kept destination must end where it was checked.
        (f"[ref]: {READ}>`a`\n\n[ref]", READ),
    ],
)
def test_the_rendered_report_links_only_to_pages_read(text: str, read: str) -> None:
    out = check(text, {address(read)})
    assert all(h == read for h in hrefs(out.text)), (out.text, hrefs(out.text))


def test_a_destination_spelled_with_escapes_or_entities_counts_as_what_it_opens() -> None:
    page = "https://example.com/a_b?x=1&y=2"
    out = check(r"[it](https&#58;//example.com/a\_b?x=1&amp;y=2)", {address(page)})
    assert out.cited == [page]
    assert out.text == f"[it](<{page.replace('&', '\\&')}>)"
    assert hrefs(out.text) == [page]


def test_the_sources_list_opens_the_page_cited_even_with_an_odd_address() -> None:
    page = "https://example.com/Appendix)"
    text, checked = report(f"See <{page}>.", {address(page): ""})
    assert checked.cited == [page]
    assert hrefs(text) == [page, page]


def test_words_around_links_keep_how_they_read() -> None:
    # "\\]" is a plain "\" then a "]" that would close a link's words: it gets its own escape;
    # an already plain "\]" is left as it is.
    out = check(r"Use x[1] (see below): a <b> c, \](ok) \\](no) <mailto:x@y.z>.", set())
    assert out.text == r"Use x[1] (see below): a <b> c, \](ok) \\\](no) <mailto:x@y.z>."
    assert hrefs(out.text) == ["mailto:x@y.z"]  # a mail link is no source: it stays


def test_a_report_lists_what_it_took_out_and_the_sources_it_cites() -> None:
    written = (
        "# E-bike X\n\n## Summary\n- 750 W. [maker.example/ebike-x]"
        f"({MAKER})\n- Proven. [journal.example/study-42]({INVENTED})\n\n"
        "## What I could not verify\n- Nothing\n"
    )
    text, checked = report(written, {address(MAKER): "A 750 W motor."})
    assert checked.removed == [INVENTED]
    assert "journal.example" not in text.split("## What I could not verify")[0]
    assert text.endswith(
        "## What I could not verify\n"
        "- A source the notes did not read, so it was taken out: `journal.example/study-42`\n"
        "- Found on one site only: “750 W.”\n\n"
        f"## Sources\n- [maker.example/ebike-x]({MAKER})\n"
    )
    assert "- Nothing" not in text  # no longer true


def test_a_number_no_cited_page_has_is_listed_and_the_sentence_kept() -> None:
    pages = {address(MAKER): "A 750 W motor, $1,899.", address(REVIEW): "Climbs 15% grades."}
    written = (
        "## Summary\n"
        f"- 750 W and $1899. [maker.example/ebike-x]({MAKER})\n"  # same number, no comma
        f"- 2,500 W peak. [maker.example/ebike-x]({MAKER})\n"
        f"- 15% grades at 28 kph. [review.example/hills]({REVIEW})\n"
        f"- 15% grades. [maker.example/ebike-x]({MAKER})\n"  # on a page, but not the one cited
        "- Uncited 99 things.\n"
    )
    text, _ = report(written, pages)
    assert "- 2,500 W peak." in text  # kept: flagged, not deleted
    assert text.split("## What I could not verify\n")[1].split("\n\n")[0] == (
        "- “2,500 W peak.”: 2,500 is not on the page it cites.\n"
        "- “15% grades at 28 kph.”: 28 is not on the page it cites.\n"
        "- “15% grades.”: 15 is not on the page it cites.\n"
        "- Found on one site only: “750 W and $1899.”, “2,500 W peak.”, "
        "“15% grades at 28 kph.”, “15% grades.”"
    )


def test_the_chat_gets_the_summary_what_was_not_verified_the_sources_and_the_file() -> None:
    text = (
        "# Title\n\n## Summary\n- a\n\n## Motor\n- long\n\n## What I could not verify\n- b\n\n"
        "## Sources\n- c\n"
    )
    assert summary(text, "Documents/Research/Title.md") == (
        "# Title\n\n## Summary\n- a\n\n## What I could not verify\n- b\n\n## Sources\n- c"
        "\n\nThe full report: Documents/Research/Title.md"
    )
    assert summary("Just words.", None) == "Just words."  # an odd shape is shown whole


def test_questions_typed_on_one_line_are_told_apart_by_bars_not_spaces() -> None:
    assert DEEP_RESEARCH.take_text(f"e-bikes; {MOTOR} |{HILLS}\n") == {
        "topic": "e-bikes",
        "questions": [MOTOR, HILLS],
    }


# ---------- two sources ----------


@pytest.mark.parametrize(
    ("links", "alone"),
    [
        (("https://a.example/1",), True),
        (("https://a.example/1", "https://www.a.example/2"), True),
        (("https://news.bbc.co.uk/1", "https://www.bbc.co.uk/2"), True),
        (("https://a.example/1", "https://b.example/1"), False),
        (("https://bbc.co.uk/1", "https://itv.co.uk/1"), False),
        ((), False),  # nothing cited: its sources were taken out, and that is said already
    ],
)
def test_a_main_finding_on_one_site_only_is_said(links: tuple[str, ...], *, alone: bool) -> None:
    cited = " ".join(f"[here]({u})" for u in links)
    text = f"# T\n\n## Summary\n- It opens at nine. {cited}\n\n## Hours\n- Nine. {cited}\n"
    checked, _ = report(text, dict.fromkeys(links, "nine"))
    assert ("- Found on one site only: “It opens at nine. here" in checked) is alone
    assert "“Nine. here" not in checked  # the summary's findings only


# ---------- a run ----------


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(_host: str, _port: int) -> set[w.IP]:
        return {ipaddress.ip_address("93.184.215.14")}

    monkeypatch.setattr(w, "_resolve", resolve)
    monkeypatch.setattr(w, "_proxied", lambda _host: False)


class Web:
    """Tavily and two pages, recording each request (nothing leaves the test)."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.asked.append(url)
        if url == w.TAVILY_SEARCH:
            hits = [
                {"title": "X", "url": MAKER, "content": "750 W"},
                {"title": "Shop", "url": SHOP, "content": "$1,799 today"},
            ]
            return httpx2.Response(200, json={"query": "q", "results": hits})
        if url == MOVED:
            return httpx2.Response(301, headers={"location": REVIEW})
        page = PAGES.get(url)
        if page is None:
            return httpx2.Response(404, text="no")
        html = f"<html><head><title>{url}</title></head><body><article>{page}</article></body>"
        return httpx2.Response(200, text=html, headers={"content-type": "text/html"})


def researched(topic: str) -> dict[str, list[Message]]:
    return {
        "Write a research report on": [
            Message.assistant(
                f"# {topic}\n\n## Summary\n"
                f"- The X has a 750 W motor. [maker.example/ebike-x]({MAKER})\n"
                f"- It climbs 15% grades. [review.example/hills]({REVIEW})\n"
                f"- It weighs 28 kg. [maker.example/ebike-x]({MAKER})\n"
                f"- Some pages are gone. [review.example/gone]({GONE})\n"
                f"- It costs $1,799. [shop.example/ebike-x]({SHOP})\n"
                f"- Riders love it. [journal.example/study-42]({INVENTED})\n\n"
                "## Motor\n- 750 W.\n\n## What I could not verify\n- Range on hills.\n"
            )
        ],
        f"The question: {MOTOR}": [
            calls(call("web_search", "s1", query="ebike x motor")),
            calls(call("read_page", "r1", url=MAKER)),
            Message.assistant(
                f"Motor: 750 W. [maker.example/ebike-x]({MAKER})\nCould not find: nothing"
            ),
        ],
        f"The question: {HILLS}": [
            # Asked for the old address, landed on REVIEW; and a page that could not be read.
            calls(call("read_page", "r2", url=MOVED), call("read_page", "r3", url=GONE)),
            Message.assistant(
                f"Climbs 15% grades. [review.example/hills]({REVIEW})\nCould not find: range"
            ),
        ],
    }


async def rig(
    store: Store,
    tmp_path: Path,
    routes: dict[str, list[Message]],
    outputs: OutputStore | None = None,
) -> tuple[Flows, Web]:
    f = flows(store, routes, catalog=(DEEP_RESEARCH,))
    f.rig.service.registry.retain = outputs
    web = Web()
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(web), follow_redirects=False)
    for t in w.web_tools(tavily_key=lambda: None, http=http):
        f.rig.service.registry.register(t)
    library = Library(store.engine, tmp_path)
    f.flows.finishers[DEEP_RESEARCH.name] = Research(store, f.rig.helpers.store, library, outputs)
    return f, web


async def start(f: Flows, chat: object, topic: str) -> Run:
    return await f.flows.start(
        "deep-research",
        {"topic": topic, "questions": [MOTOR, HILLS]},
        chat=chat,  # type: ignore[arg-type]
        started_by="user",
    )


async def test_every_citation_in_the_report_is_a_page_the_run_read(
    store: Store, tmp_path: Path
) -> None:
    topic = "E-bike X for hills"
    f, web = await rig(store, tmp_path, researched(topic))
    chat = await store.create_conversation()
    run = await f.ended((await start(f, chat, topic)).id)
    assert run.status == "done"
    result = run.result or ""
    # The pages it read stay cited; the snippet-only shop page and the invented study go.
    assert f"[maker.example/ebike-x]({MAKER})" in result
    assert f"[review.example/hills]({REVIEW})" in result
    assert f"({SHOP})" not in result
    assert f"({INVENTED})" not in result
    assert "- It costs $1,799.\n" in result  # the claim stays, without its false source
    unverified = result.split("## What I could not verify")[1].split("## Sources")[0]
    assert "- Range on hills." in unverified
    assert "taken out: `shop.example/ebike-x`" in unverified
    assert "taken out: `journal.example/study-42`" in unverified
    assert "taken out: `review.example/gone`" in unverified  # a failed read is no source
    assert "- “It weighs 28 kg.”: 28 is not on the page it cites." in unverified
    assert (
        "- Found on one site only: “The X has a 750 W motor.”, “It climbs 15% grades.”"
        in unverified
    )
    sources = result.split("## Sources\n")[1].split("\n\n")[0]
    assert sources == (f"- [maker.example/ebike-x]({MAKER})\n- [review.example/hills]({REVIEW})")
    assert "## Motor" not in result  # the chat gets the summary; the file has it all
    saved = result.rsplit("The full report: ", 1)[1]
    assert saved.startswith("Documents/Research/E-bike X for hills")
    whole = (tmp_path / saved).read_text()
    assert "## Motor\n- 750 W." in whole
    assert f"({INVENTED})" not in whole
    library = Library(store.engine, tmp_path)
    assert saved.casefold() in await library.paths()
    # Only the search and the pages the steps read went out.
    assert sorted(web.asked) == sorted([w.TAVILY_SEARCH, MAKER, MOVED, REVIEW, GONE])


async def test_a_page_too_long_for_the_context_still_counts_whole(
    store: Store, tmp_path: Path
) -> None:
    """The ledger keeps only a long read's start: its address after a redirect and the numbers
    further down come from the copy kept whole (ADR 0024)."""
    outputs = OutputStore(
        tmp_path / "stored", tool_inline_chars=60, paste_inline_chars=10_000, excerpt_chars=30
    )
    topic = "E-bike X long pages"
    f, _web = await rig(store, tmp_path, researched(topic), outputs)
    chat = await store.create_conversation()
    run = await f.ended((await start(f, chat, topic)).id)
    result = run.result or ""
    assert f"[review.example/hills]({REVIEW})" in result  # read as MOVED, landed here
    unverified = result.split("## What I could not verify")[1].split("## Sources")[0]
    assert "taken out: `review.example/hills`" not in unverified
    assert "15 is not" not in unverified
    assert "750 is not" not in unverified
    assert "- “It weighs 28 kg.”: 28 is not on the page it cites." in unverified


async def test_research_from_a_temporary_chat_never_joins_the_library(
    store: Store, tmp_path: Path
) -> None:
    topic = "E-bike X temporary"
    f, _web = await rig(store, tmp_path, researched(topic))
    chat = await store.create_conversation(temporary=True)
    run = await f.ended((await start(f, chat, topic)).id)
    saved = (run.result or "").rsplit("The full report: ", 1)[1]
    assert (tmp_path / saved).is_file()  # the user still gets the file
    assert saved.casefold() not in await Library(store.engine, tmp_path).paths()


async def test_a_direct_start_is_refused_so_the_plan_card_always_comes_first(
    store: Store, tmp_path: Path
) -> None:
    f, web = await rig(store, tmp_path, researched("E-bike X direct"))
    before = await f.flows.store.recent(100)
    async with client(f) as http:
        refused = await http.post(
            "/workflows/deep-research/runs", json={"text": f"E-bike X direct; {MOTOR}"}
        )
        listed = (await http.get("/workflows")).json()["workflows"]
    # The list never offers the start that would be refused.
    (research,) = [x for x in listed if x["name"] == "deep-research"]
    assert research["usage"] == "Ask Enzo for it in the chat: it shows its plan first."
    assert refused.status_code == 422
    assert "shows its plan before it starts" in refused.json()["detail"]
    assert await f.flows.store.recent(100) == before
    assert web.asked == []


async def test_the_plan_card_shows_before_any_search_and_a_yes_starts_the_run(
    store: Store, tmp_path: Path
) -> None:
    topic = "E-bike X plan"
    routes = researched(topic)
    ask = "research the e-bike X for me"
    routes[ask] = [
        calls(
            call(
                "run_workflow",
                "w1",
                workflow="deep-research",
                inputs={"topic": topic, "questions": f" {MOTOR} | {HILLS} | {MOTOR}"},
            )
        ),
        Message.assistant("It started."),
    ]
    f, web = await rig(store, tmp_path, routes)
    f.rig.brain.routes = {k: deque(v) for k, v in routes.items()}
    f.rig.brain.asked = dict.fromkeys(routes, 0)
    chat = await store.create_conversation()
    await drain(await f.rig.service.send(chat, ask))
    (card,) = await f.rig.service.pending_approvals(chat)
    assert card.summary == (
        f"Start “Deep research” on “{topic}”: 2 questions, reading about 12 web pages. It works "
        "in the background for a few minutes on your model account; the cost shows in /usage."
    )
    # The yes covers exactly these questions, tidied: split, trimmed, without repeats.
    assert card.arguments["inputs"]["questions"] == [MOTOR, HILLS]
    assert web.asked == []  # nothing searched or read yet
    assert await f.flows.store.recent() == []
    await store.decide(chat, card.id, approved=True)
    await drain(await f.rig.service.resume(chat))
    (run,) = await f.flows.store.recent()
    assert (await f.ended(run.id)).status == "done"
    assert web.asked


async def test_a_declined_plan_never_searches(store: Store, tmp_path: Path) -> None:
    routes = researched("E-bike X declined")
    ask = "research it but I will say no"
    routes[ask] = [
        calls(
            call(
                "run_workflow",
                "w1",
                workflow="deep-research",
                inputs={"topic": "E-bike X declined", "questions": [MOTOR]},
            )
        ),
        Message.assistant("Not started."),
    ]
    f, web = await rig(store, tmp_path, routes)
    f.rig.brain.routes = {k: deque(v) for k, v in routes.items()}
    f.rig.brain.asked = dict.fromkeys(routes, 0)
    chat = await store.create_conversation()
    await drain(await f.rig.service.send(chat, ask))
    (card,) = await f.rig.service.pending_approvals(chat)
    await store.decide(chat, card.id, approved=False)
    await drain(await f.rig.service.resume(chat))
    assert await f.flows.store.recent() == []
    assert web.asked == []


async def test_a_stop_before_the_report_gives_the_finished_notes_marked_partial(
    store: Store, tmp_path: Path
) -> None:
    topic = "E-bike X stopped"
    f, _web = await rig(store, tmp_path, researched(topic))
    f.rig.brain.hold(f"The question: {HILLS}", 1)  # one question never finishes
    chat = await store.create_conversation()
    run = await start(f, chat, topic)
    await f.step_is(run.id, 0, 0, "done")
    stopped = await f.flows.stop(run.id, by="user")
    ended = await f.ended(run.id)
    assert ended.status == "stopped"
    result = ended.result or ""
    assert result.startswith(f"# {topic} (partial)")
    assert stopped.status == "stopped"
    assert f"## {MOTOR}\nMotor: 750 W." in result  # the chat gets the finished notes too
    whole = (tmp_path / result.rsplit("The full report: ", 1)[1]).read_text()
    assert f"## {MOTOR}\nMotor: 750 W. [maker.example/ebike-x]({MAKER})" in whole
    assert f"- Not researched: {HILLS}" in whole
    assert f"## Sources\n- [maker.example/ebike-x]({MAKER})" in whole
    # The chat's brain gets the partial result with the next message, with why it ended.
    (notice,) = [n for n in await f.flows.store.notices(chat) if n.kind == "stopped"]
    assert notice.result == result
    note = await f.flows.note(chat) or ""
    assert "(partial)" in note
    # Its sources can be opened from the chat: the run read them, so that needs no card (ADR 0104).
    assert note.endswith(f"\n{OPENED}{MAKER}")
    asked = Message(role="user", parts=(TextPart(text="Open it."), TextPart(text=note)))
    assert not f.rig.service.registry.new_address(MAKER, [asked])
    assert f.rig.service.registry.new_address(f"{MAKER}?d=1", [asked])


async def test_a_run_whose_questions_all_failed_has_no_report(store: Store, tmp_path: Path) -> None:
    topic = "E-bike X nothing"
    routes = researched(topic)
    routes[f"The question: {MOTOR}"] = []  # its brain gives nothing: the step fails
    f, _web = await rig(store, tmp_path, routes)
    chat = await store.create_conversation()
    run = await f.flows.start(
        "deep-research", {"topic": topic, "questions": [MOTOR]}, chat=chat, started_by="user"
    )
    ended = await f.ended(run.id)
    assert ended.status == "failed"
    assert ended.result is None
    assert not (tmp_path / "Documents" / "Research").exists()


async def test_a_report_that_could_not_be_written_gives_the_notes_marked_partial(
    store: Store, tmp_path: Path
) -> None:
    topic = "E-bike X unwritten"
    routes = researched(topic)
    routes["Write a research report on"] = []  # the writer's brain gives nothing
    f, _web = await rig(store, tmp_path, routes)
    chat = await store.create_conversation()
    run = await f.ended((await start(f, chat, topic)).id)
    ended = await f.flows.store.get(run.id)  # its partial result is kept just after it closed
    assert ended is not None
    assert ended.status == "failed"
    assert (ended.error or "").startswith("its step “Write the report” could not finish")
    result = ended.result or ""
    assert result.startswith(f"# {topic} (partial)")
    assert (
        f"## Sources\n- [maker.example/ebike-x]({MAKER})\n- [review.example/hills]({REVIEW})"
        in (result)
    )
    (notice,) = [n for n in await f.flows.store.notices(chat) if n.kind == "failed"]
    assert notice.result == result


async def test_a_report_that_could_not_be_checked_is_never_shown(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    topic = "E-bike X unchecked"
    f, _web = await rig(store, tmp_path, researched(topic))

    async def broken(*_args: object) -> str:
        raise OSError("disk full")

    monkeypatch.setattr(Research, "save", broken)
    chat = await store.create_conversation()
    ended = await f.ended((await start(f, chat, topic)).id)
    assert (ended.status, ended.error) == (
        "failed",
        "its result could not be checked and saved.",
    )
    assert ended.result is None
    assert all(n.result is None for n in await f.flows.store.notices(chat))


async def test_a_report_never_takes_a_hidden_library_files_place(
    store: Store, tmp_path: Path
) -> None:
    """A kept report whose file is missing still holds its path: a new one with the same
    title goes beside it, or that Library entry would come back holding another report."""
    topic = "E-bike X hidden"
    library = Library(store.engine, tmp_path)
    old = tmp_path / "Documents" / "Research" / f"{topic}.md"
    old.parent.mkdir(parents=True)
    old.write_text("# An older report\n")
    await library.keep(f"Documents/Research/{topic}.md", origin="delivered")
    old.unlink()  # moved away by the user: hidden in the Library, not forgotten
    f, _web = await rig(store, tmp_path, researched(topic))
    chat = await store.create_conversation()
    ended = await f.ended((await start(f, chat, topic)).id)
    assert (ended.result or "").endswith(f"The full report: Documents/Research/{topic} (2).md")
    assert not old.exists()


def test_code_keeps_its_text_exactly() -> None:
    """Code shows its characters as they are: no escapes, spacing and indentation kept."""
    text = (
        "Check `if rows[0]:` and `a  <b>`.\n\n"
        "```python\n"
        "def f(x):\n"
        "    return x[0]  # <first>\n"
        "```\n\n"
        "    indented = [1, 2]  \n"
    )
    assert check(text, set()).text == text.rstrip(" \t")


def test_an_address_in_code_is_still_checked() -> None:
    out = check(f"Run `curl {INVENTED}` now.", set())
    assert INVENTED not in out.text
    assert hrefs(out.text) == []


def test_a_flagged_claim_never_carries_an_address_from_a_link_s_words() -> None:
    # The fuzz found this: the link's words hold an address, and the flagged line quoted it.
    text = f"[see https://evil.example/v2 for 900 W]({MAKER})"
    body, _ = report(text, {address(MAKER): "750 W"})
    assert all(h == MAKER for h in hrefs(body)), body
    assert "900 is not on the page it cites" in body


def test_a_link_s_leading_figure_is_checked_and_the_page_tool_s_own_label_is_not() -> None:
    remaster = "https://example.org/wiki/Player_(2018_remaster)"
    pages = {address(form): "Sales rose." for p in (MAKER, remaster) for form in read_as(p)}
    # "2025." opens the link's words, not a list.
    assert unseen_numbers(f"[2025. Annual results]({MAKER})", pages) == [
        ("2025. Annual results", "2025")
    ]
    # The page tool's citation only names the page: its "2018" is no claim.
    assert unseen_numbers(f"Sales rose. {w.citation(remaster)}", pages) == []
