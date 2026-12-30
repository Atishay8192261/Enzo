"""Enzo's own search (ADR 0128): what each source is asked, how answers are ranked, and what
happens when a source fails."""

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from enzo.brain import ToolCall
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.search import OwnSearch, OwnSearchParams, own_search_tool
from enzo.search import engine as e
from enzo.search import sources as s
from enzo.search.rank import clean, coverage, keywords, language_of, rank, same_page
from enzo.search.sources import (
    Arxiv,
    Ask,
    CurrentEvents,
    Found,
    Gdelt,
    GitHub,
    OpenMeteo,
    PublicSource,
    Site,
    SourceError,
    Wikipedia,
    public_sources,
)
from enzo.tools import ToolRegistry
from enzo.tools.web import SearchParams, WebToolError, web_tools
from tests.search.answers import WIKIPEDIA, Web


async def search(web: Web, query: str = "PostgreSQL", **params: Any) -> e.OwnSearchResults:
    asked = OwnSearchParams.model_validate({"query": query} | params)
    async with web.client() as http:
        return await OwnSearch(http).search(asked)


# ---------- which sources, and what they are asked ----------


@pytest.mark.parametrize(
    ("params", "hosts"),
    [
        ({}, {"en.wikipedia.org", "www.wikidata.org", "hn.algolia.com"}),
        (
            {"topic": "news"},
            {
                "en.wikipedia.org",
                "www.wikidata.org",
                "hn.algolia.com",
                "api.gdeltproject.org",
                "rss.dw.com",
            },
        ),
        (
            {"topic": "code"},
            {
                "en.wikipedia.org",
                "www.wikidata.org",
                "hn.algolia.com",
                "api.stackexchange.com",
                "api.github.com",
            },
        ),
        (
            {"topic": "science"},
            {"en.wikipedia.org", "www.wikidata.org", "export.arxiv.org"},
        ),
        # Of an encyclopedia, only its page of the week's news is a source for this week.
        (
            {"time_range": "week"},
            {"en.wikipedia.org", "rss.dw.com", "hn.algolia.com", "api.gdeltproject.org"},
        ),
    ],
)
async def test_only_the_sources_that_suit_the_topic_hear_the_query(
    params: dict[str, Any], hosts: set[str]
) -> None:
    web = Web()
    out = await search(web, **params)
    assert web.hosts() == hosts
    assert out.results
    assert out.no_answer == []


async def test_every_request_says_who_asks_and_carries_no_cookie_or_account() -> None:
    web = Web()
    await search(web, topic="code")
    for request in web.asked:
        assert request.method == "GET"
        assert request.headers["user-agent"].startswith("Enzo (")
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers


async def test_a_question_is_asked_by_its_key_words() -> None:
    web = Web()
    await search(web, "What is the latest news about PostgreSQL 19?", topic="news")
    assert web.query("hn.algolia.com", "query") == "PostgreSQL 19"
    # GDELT refuses words of one or two letters.
    assert web.query("api.gdeltproject.org", "query") == "PostgreSQL sourcelang:english"


async def test_other_wordings_are_searched_too_but_not_on_slow_sources() -> None:
    web = Web()
    await search(web, "PostgreSQL", also=["Postgres database"], topic="news")
    asked = [r.url.params["query"] for r in web.asked if r.url.host == "hn.algolia.com"]
    assert set(asked) == {"Postgres database", "PostgreSQL"}
    assert sum(r.url.host == "api.gdeltproject.org" for r in web.asked) == 1


async def test_another_language_asks_that_wikipedia() -> None:
    web = Web(ja_wikipedia_org=WIKIPEDIA, de_wikipedia_org=WIKIPEDIA)
    await search(web, "東京の天気")
    assert "ja.wikipedia.org" in web.hosts()  # read from the writing itself
    assert "hn.algolia.com" not in web.hosts()  # an English site
    await search(web, "Mietpreisbremse Berlin", language="de")
    assert "de.wikipedia.org" in web.hosts()


@pytest.mark.parametrize("language", ["en.evil.example/", "EN", "e", "../x", "en#"])
def test_a_language_cannot_change_the_address_asked(language: str) -> None:
    with pytest.raises(ValidationError):
        OwnSearchParams(query="x", language=language)


async def test_it_counts_as_looking_something_up_like_the_search_it_replaces() -> None:
    """Cut off, it may simply be done again (ADR 0116); its results are other people's words."""
    async with Web().client() as http:
        own = own_search_tool(OwnSearch(http))
        rented = web_tools(tavily_key=lambda: None, http=http)[0]
    assert own.name == rented.name == "web_search"
    for t in (own, rented):
        assert (t.reads, t.untrusted_output, t.outbound is not None) == (True, True, True)


# ---------- reading the answers ----------


async def test_the_official_site_comes_first_when_the_search_names_it() -> None:
    out = await search(Web(), "PostgreSQL documentation")
    assert out.results[0].url == "https://www.postgresql.org"
    assert out.results[0].cite == "[postgresql.org](https://www.postgresql.org)"


async def test_no_official_site_for_a_page_the_search_does_not_name() -> None:
    web = Web()
    await search(web, "free relational database")
    assert "www.wikidata.org" not in web.hosts()


async def test_answers_are_read_as_plain_words() -> None:
    out = await search(Web(), "PostgreSQL upsert", topic="code", max_results=10)
    by_url = {h.url: h for h in out.results}
    question = by_url["https://stackoverflow.com/q/17267417"]
    assert question.title == 'PostgreSQL "upsert" syntax'
    assert question.snippet == "How do I upsert in PostgreSQL? (2013-06-23)"
    ask = by_url["https://news.ycombinator.com/item?id=4242"]
    assert ask.snippet.startswith("Which one & why?")
    assert "18000 stars" in by_url["https://github.com/postgres/postgres"].snippet


async def test_a_paper_is_read_from_the_feed() -> None:
    async with Web().client() as http:
        (paper,) = await Arxiv().find(Ask("query planning", ("query", "planning")), http)
    assert paper.title == "Query planning in PostgreSQL"
    assert paper.url == "https://arxiv.org/abs/2601.00001v1"
    assert paper.published == datetime(2026, 1, 1, tzinfo=UTC)


async def test_a_feed_cannot_pull_in_a_file() -> None:
    feed = (
        b'<?xml version="1.0"?><!DOCTYPE f [<!ENTITY x SYSTEM "file:///etc/hostname">]>'
        b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1</id>'
        b"<title>T &x;</title></entry></feed>"
    )
    async with Web(export_arxiv_org=feed).client() as http:
        found = await Arxiv().find(Ask("t", ("t",)), http)
    assert [f.title for f in found] == ["T"]


async def test_an_address_that_is_no_web_page_is_left_out() -> None:
    bad = {"articles": [{"title": "x", "url": u} for u in ("javascript:alert(1)", "", None, 7)]}
    async with Web(api_gdeltproject_org=bad).client() as http:
        assert await Gdelt().find(Ask("postgres", ("postgres",)), http) == []


# ---------- ranking ----------

ONE = Wikipedia()


async def test_one_page_from_two_sources_is_one_result_and_rises() -> None:
    out = await search(Web(), "PostgreSQL 19 released", topic="news", max_results=10)
    urls = [h.url for h in out.results]
    assert sum("postgres-19" in u for u in urls) == 1
    assert "postgres-19" in urls[0]
    assert "utm_" not in " ".join(urls)


def test_a_result_about_the_search_beats_one_that_only_came_first() -> None:
    far = Found("Ten best pans", "https://a.example/pans")
    near = Found("PostgreSQL 19 release notes", "https://b.example/notes")
    best = rank([(ONE, [far, near])], ["PostgreSQL", "19"], limit=2)
    assert [p.found for p in best] == [near, far]


def test_newer_news_comes_first() -> None:
    now = datetime.now(UTC)
    old = Found("Storm hits coast", "https://a.example/1", published=now - timedelta(days=60))
    new = Found("Storm hits coast", "https://b.example/2", published=now)
    order = [p.found for p in rank([(ONE, [old, new])], ["storm"], limit=2, news=True)]
    assert order == [new, old]
    assert [p.found for p in rank([(ONE, [old, new])], ["storm"], limit=2)] == [old, new]


def test_no_site_fills_the_list() -> None:
    many = [Found("storm", f"https://a.example/{n}") for n in range(5)]
    other = Found("something else", "https://b.example/")
    best = rank([(ONE, [*many, other])], ["storm"], limit=3)
    assert [same_page(p.found.url).split("/")[2] for p in best] == [
        "a.example",
        "a.example",
        "b.example",
    ]
    assert len(rank([(ONE, many)], ["storm"], limit=5)) == 5  # nothing else: all of them


@pytest.mark.parametrize(
    ("one", "two", "same"),
    [
        ("https://www.a.example/x/", "http://a.example/x#top", True),
        ("https://a.example/x?id=1&utm_source=y", "https://a.example/x?id=1", True),
        ("https://en.m.wikipedia.org/wiki/X", "https://en.wikipedia.org/wiki/X", True),
        ("https://a.example/x?id=1", "https://a.example/x?id=2", False),
        ("https://a.example/x", "https://b.example/x", False),
    ],
)
def test_same_page(one: str, two: str, *, same: bool) -> None:
    assert (same_page(one) == same_page(two)) is same


def test_words() -> None:
    assert keywords("What is the best C++ library for PDF?") == ("C++", "library", "PDF")
    assert keywords("The Who") == ()  # the sources then get the query as it is
    assert (language_of("погода"), language_of("날씨"), language_of("café")) == ("ru", "ko", "en")
    assert clean("https://a.example/x?b=1") == "https://a.example/x?b=1"
    assert coverage(Found("Cats", "https://a.example"), ["cat"]) == 1.0
    assert coverage(Found("Concatenate", "https://a.example"), ["cat"]) == 0.0


async def test_a_search_of_only_filler_words_still_searches() -> None:
    web = Web()
    await search(web, "The Who")
    assert web.query("en.wikipedia.org", "gsrsearch") == "The Who"


# ---------- when a source fails ----------


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(500),
        httpx2.Response(200, content=b"The specified phrase is too short."),
        httpx2.Response(200, content=b"[]"),
        httpx2.Response(302, headers={"location": "http://127.0.0.1/"}),
    ],
)
async def test_one_source_down_is_named_and_the_others_still_answer(
    answer: httpx2.Response,
) -> None:
    out = await search(Web(api_gdeltproject_org=answer), topic="news")
    assert out.no_answer == ["GDELT"]
    assert out.results


#: What Wikipedia really said on Dec 30, 2026, with HTTP 200.
BUSY = {
    "error": {
        "code": "cirrussearch-too-busy-error",
        "info": "Search is currently too busy. Please try again later.",
    }
}
_NO_PAPER = (
    b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Error</title>'
    b"<id>http://arxiv.org/api/errors#incorrect_id</id><summary>oops</summary></entry></feed>"
)


@pytest.mark.parametrize(
    ("host", "name", "topic", "answer"),
    [
        ("en_wikipedia_org", "Wikipedia", "general", BUSY),
        ("api_gdeltproject_org", "GDELT", "news", BUSY),
        ("hn_algolia_com", "Hacker News", "general", {"message": "Too many", "status": 429}),
        ("api_stackexchange_com", "Stack Overflow", "code", {"error_id": 502}),
        ("api_github_com", "GitHub", "code", {"incomplete_results": True, "items": []}),
        ("api_github_com", "GitHub", "code", {"message": "Try later"}),
        ("export_arxiv_org", "arXiv", "science", _NO_PAPER),
    ],
)
async def test_a_failure_inside_a_normal_answer_is_not_nothing_found(
    host: str, name: str, topic: str, answer: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(s, "BUSY_S", 0.0)
    out = await search(Web(**{host: answer}), topic=topic)
    assert out.no_answer == [name]
    assert out.results


@pytest.mark.parametrize(
    "first",
    [
        httpx2.Response(200, json=BUSY),
        httpx2.Response(503, headers={"retry-after": "1"}),
    ],
)
async def test_a_busy_site_is_asked_once_more(
    first: httpx2.Response, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(s, "BUSY_S", 0.0)
    web = Web(en_wikipedia_org=first)

    def answer(request: httpx2.Request) -> httpx2.Response:
        said = web(request)
        if request.url.host == "en.wikipedia.org":
            web.answers["en.wikipedia.org"] = WIKIPEDIA
        return said

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer)) as http:
        found = await Wikipedia().find(Ask("PostgreSQL", ("PostgreSQL",)), http)
    assert found
    assert [r.url.host for r in web.asked].count("en.wikipedia.org") == 2


# ---------- news, and a search that goes on by itself ----------

DOWN = httpx2.Response(429)


async def test_the_worlds_news_does_not_hang_on_one_source() -> None:
    web = Web(rss_dw_com=DOWN)
    out = await search(web, "What are the biggest world news stories today?", topic="news")
    assert out.no_answer == ["Deutsche Welle"]
    # The others look for a subject, and this has none.
    assert web.hosts() == {"en.wikipedia.org", "rss.dw.com"}
    assert {r.url for r in out.results} == {
        "https://wire.example/postgis-4",
        "https://wire.example/bridge",
        "https://wire.example/election",
    }


async def test_an_event_names_its_story_its_day_and_the_article_it_is_from() -> None:
    async with Web().client() as http:
        (event,) = await CurrentEvents().find(Ask("PostGIS", ("PostGIS",), "news"), http)
    assert event.url == "https://wire.example/postgis-4"
    assert event.title == "The project releases PostGIS 4. (Wire)"
    assert event.snippet.startswith("PostgreSQL: The project releases")
    assert event.published == datetime(2026, 12, 29, tzinfo=UTC)


async def test_news_in_german_comes_from_german_pages() -> None:
    web = Web(api_gdeltproject_org=DOWN)
    out = await search(web, "wichtigste Nachrichten Deutschland", topic="news", language="de")
    assert out.results[0].url == "https://www.dw.com/de/bundestag/a-1"
    assert "current events" not in str([r.url for r in web.asked]).casefold()


@pytest.mark.parametrize(
    ("host", "name"), [("current events", "Wikipedia news"), ("rss_dw_com", "Deutsche Welle")]
)
@pytest.mark.parametrize("answer", [{"parse": {"text": "<p>New look</p>"}}, b"<rss></rss>"])
async def test_a_news_page_that_changed_is_named_not_empty(
    host: str, name: str, answer: object
) -> None:
    out = await search(Web(**{host: answer}), topic="news")
    assert out.no_answer == [name]


@pytest.mark.parametrize("fresh", [{}, {"api_gdeltproject_org": DOWN, "current events": DOWN}])
async def test_a_dated_search_that_finds_nothing_that_fits_looks_at_pages_of_any_date(
    fresh: dict[str, Any],
) -> None:
    out = await search(Web(**fresh), "free relational database", topic="finance", time_range="week")
    assert "https://en.wikipedia.org/wiki/PostgreSQL" in {r.url for r in out.results}
    assert out.note


async def test_a_flooded_news_page_does_not_hold_up_enzo() -> None:
    """Anybody can edit it. Reading this one took seconds, with every chat waiting."""
    leaf = '<li>War <a class="external" href="https://a.example/x">(S)</a></li>'
    long = f"<li><a>{'&lt;' * 100_000}</a><ul>{leaf * 600}</ul></li>"
    web = Web(**{"current events": {"parse": {"text": f'<div class="vevent">{long}</div>'}}})
    began = time.monotonic()
    async with web.client() as http:
        assert await CurrentEvents().find(Ask("war", ("war",), "news"), http)
    assert time.monotonic() - began < 3


async def test_a_dated_search_that_found_what_it_should_stays_dated() -> None:
    web = Web()
    out = await search(web, topic="news", time_range="year")
    assert out.note is None


@pytest.mark.parametrize(
    ("query", "more", "place"),
    [
        ("Lisbon weather right now", {}, "Lisbon"),
        ("weather Lisbon", {"time_range": "day"}, "Lisbon"),
        ("Lisboa", {"topic": "weather"}, "Lisboa"),
        ("weather in San Jose, California today", {}, "San Jose, California"),
    ],
)
async def test_the_weather_of_a_place(query: str, more: dict[str, str], place: str) -> None:
    web = Web()
    out = await search(web, query, **more)
    assert web.query("geocoding-api.open-meteo.com", "name") == place  # and nothing else is told
    now = next(r for r in out.results if "open-meteo.com" in r.url)
    assert now.title == "Weather in Lisbon, Lisbon District, Portugal"
    assert "14°C (58°F), feels like 13°C (55°F), Light rain" in now.snippet
    assert "Thu Dec 31: Clear, 9°C (48°F) to 16°C (61°F)" in now.snippet
    assert "Open-Meteo" in now.snippet  # its licence: named wherever its data is shown


async def test_a_state_without_its_comma_is_still_found() -> None:
    web = Web()

    def answer(request: httpx2.Request) -> httpx2.Response:
        said = web(request)
        unknown = request.url.host.startswith("geo") and "," not in request.url.params["name"]
        return httpx2.Response(200, json={}) if unknown else said

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer)) as http:
        ask = Ask("San Jose California weather", ("San", "Jose", "California", "weather"))
        assert await OpenMeteo().find(ask, http)


async def test_no_such_place_is_nothing_found_and_a_broken_answer_is_no_answer() -> None:
    async with Web(**{"geocoding-api.open-meteo.com": {}}).client() as http:
        assert await OpenMeteo().find(Ask("Xyzzy weather", ("Xyzzy", "weather")), http) == []
    out = await search(Web(**{"api.open-meteo.com": {"current": {}}}), "Lisbon weather")
    assert out.no_answer == ["Open-Meteo"]


def test_only_a_search_for_the_weather_asks_for_it() -> None:
    assert not OpenMeteo().suits(Ask("Lisbon", ("Lisbon",)))
    assert not OpenMeteo().suits(Ask("sales forecast 2027", ("sales", "forecast", "2027")))
    assert not OpenMeteo().suits(Ask("weather app", ("weather", "app"), "code"))


@pytest.mark.parametrize("topic", ["shopping", "places"])
async def test_what_no_free_source_knows_fails_and_a_whole_web_search_answers(topic: str) -> None:
    web = Web()
    async with web.client() as http:
        tools = ToolRegistry([own_search_tool(OwnSearch(http))])
        args = {"query": "ramen San Jose", "topic": topic, "time_range": "year"}
        call = ToolCall(id="c1", name="web_search", arguments_json=json.dumps(args))
        refused = await tools.execute(call)
    assert refused.status == "needs_another_ai"
    assert not web.asked  # nobody hears a question nobody can answer

    class Account(Wikipedia):
        name = "AI account"

        def suits(self, _ask: Ask) -> bool:
            return True

    async with web.client() as http:
        asked = OwnSearchParams.model_validate({"query": "PostgreSQL", "topic": topic})
        out = await OwnSearch(http, [*public_sources(), Account()]).search(asked)
    assert out.results


@pytest.mark.parametrize(
    ("said", "meant"),
    [
        ({"time_range": "today"}, ("general", "day")),
        ({"time_range": "last week"}, ("general", "week")),
        ({"topic": "electronics"}, ("general", None)),
        ({"topic": "news", "time_range": "month"}, ("news", "month")),
    ],
)
def test_a_setting_in_a_models_own_words_is_no_refusal(
    said: dict[str, str], meant: tuple[str, str | None]
) -> None:
    params = OwnSearchParams.model_validate({"query": "x"} | said)
    assert (params.topic, params.time_range) == meant


# ---------- a source that breaks, hangs or asks for a pause ----------


async def test_a_source_that_breaks_never_breaks_the_search() -> None:
    odd = {"query": {"pages": [{"title": "x", "index": "seven", "fullurl": "https://a.example"}]}}
    out = await search(Web(en_wikipedia_org=odd))
    assert out.no_answer == ["Wikipedia"]


async def test_no_answer_at_all_is_a_failure_not_an_empty_web() -> None:
    down = httpx2.Response(500)
    with pytest.raises(WebToolError, match="no answer from Hacker News, Wikipedia"):
        await search(Web(en_wikipedia_org=down, hn_algolia_com=down))


async def test_a_slow_source_does_not_hold_up_the_search() -> None:
    class Slow(PublicSource):
        name = "Slow"
        patience_s = 0.2

        def suits(self, _ask: Ask) -> bool:
            return True

        async def find(self, _ask: Ask, _http: httpx2.AsyncClient) -> list[Found]:
            await asyncio.sleep(60)
            return []

    async with Web().client() as http:
        start = time.monotonic()
        own = OwnSearch(http, [Slow(), Wikipedia()])
        out = await own.search(OwnSearchParams(query="PostgreSQL"))
    assert time.monotonic() - start < 5
    assert out.no_answer == ["Slow"]
    assert out.results


async def test_a_source_that_says_too_many_is_left_alone() -> None:
    web = Web(
        api_github_com=httpx2.Response(
            403, headers={"x-ratelimit-remaining": "0", "retry-after": "120"}
        )
    )
    async with web.client() as http:
        source = GitHub()
        ask = Ask("postgres", ("postgres",), "code")
        for _ in range(2):
            with pytest.raises(SourceError):
                await source.find(ask, http)
    assert len(web.asked) == 1


async def test_a_site_is_never_asked_faster_than_its_rule() -> None:
    web = Web()
    site = Site(every_s=0.2)
    async with web.client() as http:
        start = time.monotonic()
        await asyncio.gather(*(site.json(http, "https://hn.algolia.com/", {}) for _ in range(3)))
    assert time.monotonic() - start >= 0.4


async def test_an_endless_answer_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("enzo.search.sources.MAX_ANSWER_BYTES", 10)
    async with Web().client() as http:
        with pytest.raises(SourceError, match="too large"):
            await Site().json(http, "https://hn.algolia.com/", {})


# ---------- the tool ----------


async def test_results_reach_the_brain_fenced_as_outside_content() -> None:
    async with Web().client() as http:
        registry = ToolRegistry([own_search_tool(OwnSearch(http))])
        call = ToolCall(id="1", name="web_search", arguments_json='{"query": "PostgreSQL"}')
        outcome = await registry.execute(call)
    assert outcome.status == "ok"
    assert outcome.result.content.startswith("<untrusted-data")


def test_every_wording_is_checked_for_private_details() -> None:
    tool = own_search_tool(OwnSearch(httpx2.AsyncClient()))
    params = OwnSearchParams(query="a", also=["b", "c"])
    assert tool.outbound is not None
    assert [(o.text, o.channel) for o in tool.outbound(params)] == [
        ("a", "search"),
        ("b", "search"),
        ("c", "search"),
    ]
    assert tool.summary is not None
    assert tool.summary(params) == "Search the web for “a / b / c”"


def test_every_paced_source_keeps_a_pace() -> None:
    for source in public_sources():
        site = getattr(source, "_site", None)
        if source.paced:
            assert site is not None
            assert site.every_s >= 1


@pytest.mark.parametrize(("chosen", "params"), [("tavily", SearchParams), ("own", OwnSearchParams)])
def test_the_setting_decides_who_searches(
    chosen: Literal["tavily", "own"], params: type, tmp_path: Path, database_url: str
) -> None:
    settings = Settings(
        env="test",
        database_url=database_url,
        config_dir=tmp_path / "config",
        workspace_dir=tmp_path / "Enzo",
        search=chosen,
    )
    app = create_app(settings)
    with TestClient(app):
        searcher = app.state.service.registry.get("web_search")
    assert searcher.params is params
    assert Settings().search == "own"
