"""The public places Enzo asks when it searches the web itself (ADR 0128).

Each source is one site's own free search, asked directly: no key, no account, no search company in
between. A source says how often it may be asked (its own published rule); one that says "too many
requests" is left alone for as long as it asks. Answers are outside content: only the few fields
named here are read, as plain text.
"""

import asyncio
import html
import re
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from itertools import islice
from typing import Any, Literal, Protocol
from urllib.parse import urlencode

import httpx2
import lxml.html
from lxml import etree

from enzo.home.weather import CODES, FORECAST

type Topic = Literal[
    "general", "news", "finance", "code", "science", "weather", "shopping", "places"
]
#: Only a search of the whole web knows these.
WHOLE_WEB: frozenset[Topic] = frozenset({"shopping", "places"})
type Period = Literal["day", "week", "month", "year"]

#: Who is asking, as Wikimedia's and GitHub's rules want it: the app and where to reach its maker.
USER_AGENT = "Enzo (personal AI agent; https://github.com/Atishay8192261/Enzo)"
MAX_ANSWER_BYTES = 2_000_000
SNIPPET_CHARS = 400
NEWS_ITEMS = 10
#: A week has about 200. Anybody can edit the page, and reading a flooded one would hold up Enzo.
MAX_EVENTS = 500
#: How long a source that says "too many requests" without saying how long is left alone.
PAUSE_S = 60.0
MAX_PAUSE_S = 3600.0
#: How long before a busy site is asked its one more time when it names no wait, and the longest
#: wait a search has time for.
BUSY_S = 1.0
SOON_S = 3.0
DAYS: dict[Period, int] = {"day": 1, "week": 7, "month": 31, "year": 366}


@dataclass(frozen=True, slots=True)
class Ask:
    """One phrasing of a search, as every source gets it."""

    query: str
    #: The words that carry the meaning, for sources that need every word to match.
    keywords: tuple[str, ...]
    topic: Topic = "general"
    period: Period | None = None
    language: str = "en"


@dataclass(frozen=True, slots=True)
class Found:
    title: str
    url: str
    snippet: str = ""
    published: datetime | None = None


class SourceError(Exception):
    """This source gave no usable answer. The search goes on with the others."""


class BusyError(SourceError):
    """It has no time right now, and may have in ``wait_s``."""

    def __init__(self, why: str, wait_s: float) -> None:
        super().__init__(why)
        self.wait_s = wait_s


class Source(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def paced(self) -> bool:
        """It must be asked slowly, or each ask costs: it gets the first wording only."""
        ...

    @property
    def patience_s(self) -> float:
        """How long the search waits for it before it goes on without."""
        ...

    @property
    def weight(self) -> float:
        """How much its order counts in the ranking, beside the others'."""
        ...

    def suits(self, ask: Ask) -> bool: ...

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]: ...


@dataclass
class Site:
    """Asks one site politely: never more often than ``every_s``, and not at all while it has
    asked for a pause."""

    every_s: float = 0.0
    _next: float = 0.0
    _paused_until: float = 0.0
    _turn: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def get(
        self, http: httpx2.AsyncClient, url: str, params: dict[str, str | int]
    ) -> tuple[bytes, str]:
        """The answer's bytes and its kind."""
        async with self._turn:  # one at a time: the pace holds for searches made at once too
            if time.monotonic() < self._paused_until:
                msg = "asked for a pause"
                raise SourceError(msg)
            await asyncio.sleep(max(0.0, self._next - time.monotonic()))
            self._next = time.monotonic() + self.every_s
            try:
                return await self._fetch(http, url, params)
            except httpx2.HTTPError as exc:
                raise SourceError(type(exc).__name__) from exc

    async def _fetch(
        self, http: httpx2.AsyncClient, url: str, params: dict[str, str | int]
    ) -> tuple[bytes, str]:
        async with http.stream(
            "GET", url, params=params, headers={"User-Agent": USER_AGENT}
        ) as answer:
            if answer.status_code in (429, 503) or (
                answer.status_code == 403 and answer.headers.get("x-ratelimit-remaining") == "0"
            ):
                wait = _seconds(answer.headers.get("retry-after"))
                self.pause(wait)
                if wait and wait <= SOON_S:
                    msg = f"HTTP {answer.status_code}"
                    raise BusyError(msg, wait)
            if answer.status_code != 200:
                msg = f"HTTP {answer.status_code}"
                raise SourceError(msg)
            body = b""
            async for chunk in answer.aiter_bytes():
                body += chunk
                if len(body) > MAX_ANSWER_BYTES:
                    msg = "answer too large"
                    raise SourceError(msg)
            return body, answer.headers.get("content-type", "")

    def pause(self, seconds: float | None) -> None:
        self._paused_until = time.monotonic() + min(seconds or PAUSE_S, MAX_PAUSE_S)

    async def json(
        self, http: httpx2.AsyncClient, url: str, params: dict[str, str | int]
    ) -> dict[str, Any]:
        try:
            return await self._json(http, url, params)
        except BusyError as busy:  # one more time, no more: a search has seconds
            await asyncio.sleep(busy.wait_s)
            return await self._json(http, url, params)

    async def _json(
        self, http: httpx2.AsyncClient, url: str, params: dict[str, str | int]
    ) -> dict[str, Any]:
        body, _ = await self.get(http, url, params)
        try:
            data = httpx2.Response(200, content=body).json()
        except ValueError as exc:  # GDELT answers a query it dislikes with a line of text
            msg = "unreadable answer"
            raise SourceError(msg) from exc
        if not isinstance(data, dict):
            msg = "unreadable answer"
            raise SourceError(msg)
        if error := data.get("error"):  # Wikipedia says "too busy" with HTTP 200
            raise BusyError(plain(error, 200), BUSY_S)
        return data


def _seconds(value: str | None) -> float | None:
    return float(value) if value and value.isdigit() else None


def plain(value: object, limit: int = SNIPPET_CHARS) -> str:
    """A site's text as plain words on one line: no tags, no entities."""
    text = str(value or "")[: 20 * limit]  # what is left out below never costs time
    text = html.unescape(re.sub(r"<[^>]{0,200}>", "", text))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def rows(data: dict[str, Any], *path: str) -> list[dict[str, Any]]:
    """The list of objects at ``path``; [] when the answer has no such list."""
    at: Any = data
    for key in path:
        at = at.get(key) if isinstance(at, dict) else None
    return [r for r in at if isinstance(r, dict)] if isinstance(at, list) else []


def results(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """The results of a site that always sends the list, also an empty one."""
    if not isinstance(data.get(key), list):
        msg = "an answer without results"
        raise SourceError(msg)
    return rows(data, key)


def web_address(value: object) -> str | None:
    return value if isinstance(value, str) and re.match(r"https?://\S+$", value) else None


def since(period: Period) -> datetime:
    return datetime.now(UTC) - timedelta(days=DAYS[period])


def when(value: object, form: str | None = None) -> datetime | None:
    try:
        at = datetime.strptime(str(value), form) if form else datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


class PublicSource:
    paced = False
    #: A slow site never holds up the others for longer.
    patience_s = 10.0
    weight = 1.0


def carries(text: str, word: str) -> bool:
    """Case-folded ``text`` has ``word``, or a longer word that starts with it."""
    word = word.casefold()
    if not word.isascii():
        return word in text  # many scripts put no spaces between words
    stem = word[:-1] if len(word) > 4 and word.endswith("s") else word
    return re.search(rf"(?<!\w){re.escape(stem)}", text) is not None


def _recent(ask: Ask) -> bool:
    """It asks for what is new, which a news source knows."""
    return ask.topic in ("news", "finance") or (
        ask.topic == "general" and ask.period in ("day", "week", "month")
    )


def _headlines(ask: Ask) -> bool:
    """The day's news, with no subject to look for: only a news page answers that."""
    return ask.topic == "news" and not ask.keywords


def _about(found: Sequence[Found], ask: Ask) -> list[Found]:
    """The news of a page or feed that carry a word of the search, most words first; with none,
    its newest."""
    words = [w for w in ask.keywords if not w.isdigit()]
    if ask.period:
        found = [f for f in found if _within(f, ask.period)]
    told = [(sum(carries(f"{f.title} {f.snippet}".casefold(), w) for w in words), f) for f in found]
    best = [f for n, f in sorted(told, key=lambda t: -t[0]) if n]
    return (best or list(found))[:NEWS_ITEMS]


def _xml(body: bytes) -> etree._Element:
    # No entities, no network, no DTD: the answer is outside content.
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        return etree.fromstring(body, parser)
    except etree.XMLSyntaxError as exc:
        msg = "unreadable answer"
        raise SourceError(msg) from exc


class Wikipedia(PublicSource):
    """Facts, in the language asked in, and the official site of what the search is about (from
    Wikidata)."""

    name = "Wikipedia"

    def __init__(self) -> None:
        self._wiki = Site()
        self._data = Site()

    def suits(self, ask: Ask) -> bool:
        # An encyclopedia is no source for this week, nor for what to buy or where to eat.
        return ask.period in (None, "year") and ask.topic not in WHOLE_WEB and not _headlines(ask)

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        data = await self._wiki.json(
            http,
            f"https://{ask.language}.wikipedia.org/w/api.php",
            {
                "action": "query",
                "format": "json",
                "formatversion": 2,
                "generator": "search",
                "gsrsearch": " ".join(ask.keywords) or ask.query,
                "gsrlimit": 5,
                "prop": "extracts|info|pageprops",
                "exintro": 1,
                "explaintext": 1,
                "exsentences": 3,
                "exlimit": "max",
                "inprop": "url",
                "ppprop": "wikibase_item",
            },
        )
        pages = sorted(rows(data, "query", "pages"), key=lambda p: int(p.get("index") or 99))
        found = [
            Found(plain(p.get("title"), 200), url, plain(p.get("extract")))
            for p in pages
            if (url := web_address(p.get("fullurl")))
        ]
        site = await self._official(pages[0], ask, http) if pages else None
        return [*([site] if site else []), *found]

    async def _official(
        self, page: dict[str, Any], ask: Ask, http: httpx2.AsyncClient
    ) -> Found | None:
        """The official site of the first page's subject, when the search names that subject."""
        title = re.sub(r"\s*\([^)]*\)$", "", plain(page.get("title"), 200))
        item = (page.get("pageprops") or {}).get("wikibase_item")
        if not isinstance(item, str) or title.casefold() not in ask.query.casefold():
            return None
        try:
            data = await self._data.json(
                http,
                "https://www.wikidata.org/w/api.php",
                {"action": "wbgetclaims", "format": "json", "entity": item, "property": "P856"},
            )
        except SourceError:
            return None  # the pages found still count
        for claim in rows(data, "claims", "P856"):
            value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if url := web_address(value):
                return Found(f"{title}: official site", url, f"The official site of {title}.")
        return None


class Gdelt(PublicSource):
    """World news in 65 languages, from the last three months (gdeltproject.org)."""

    name = "GDELT"
    paced = True
    #: Its answers name a language in English words.
    LANGUAGES = {  # noqa: RUF012 - read only
        "ar": "arabic",
        "de": "german",
        "en": "english",
        "es": "spanish",
        "fr": "french",
        "hi": "hindi",
        "it": "italian",
        "ja": "japanese",
        "ko": "korean",
        "pt": "portuguese",
        "ru": "russian",
        "zh": "chinese",
    }

    def __init__(self) -> None:
        self._site = Site(every_s=5.0)  # "Please limit requests to one every 5 seconds"

    def suits(self, ask: Ask) -> bool:
        return _recent(ask) and not _headlines(ask)

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        words = [w for w in ask.keywords if len(w) > 2][:6]  # it refuses very short words
        if not words:
            return []
        language = self.LANGUAGES.get(ask.language)
        period = ask.period if ask.period in ("day", "week") else "month"
        data = await self._site.json(
            http,
            "https://api.gdeltproject.org/api/v2/doc/doc",
            {
                "query": " ".join([*words, *([f"sourcelang:{language}"] if language else [])]),
                "mode": "artlist",
                "format": "json",
                "maxrecords": 15,
                "timespan": f"{DAYS[period]}d",
                "sort": "hybridrel",
            },
        )
        return [
            Found(
                plain(a.get("title"), 200),
                url,
                f"News from {plain(a.get('domain'), 80)}, found through GDELT (gdeltproject.org)",
                when(a.get("seendate"), "%Y%m%dT%H%M%SZ"),
            )
            for a in rows(data, "articles")
            if (url := web_address(a.get("url")))
        ]


class CurrentEvents(PublicSource):
    """The world's news of the last seven days, one sentence each with the article it is from:
    Wikipedia's "Current events" page. It is in English."""

    name = "Wikipedia news"
    paced = True  # the page is the same for every wording

    def __init__(self) -> None:
        self._site = Site(every_s=1.0)

    def suits(self, ask: Ask) -> bool:
        return _recent(ask) and (ask.language == "en" or ask.language not in DeutscheWelle.FEEDS)

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        data = await self._site.json(
            http,
            "https://en.wikipedia.org/w/api.php",
            {
                "action": "parse",
                "format": "json",
                "formatversion": 2,
                "page": "Portal:Current_events",
                "prop": "text",
                "disablelimitreport": 1,
            },
        )
        text = (data.get("parse") or {}).get("text")
        if not isinstance(text, str) or not text.strip():
            msg = "an answer without results"
            raise SourceError(msg)
        page = lxml.html.fromstring(text)
        days = page.xpath('//*[contains(@class, "vevent")]')
        events = list(islice((e for day in days for e in self._events(day)), MAX_EVENTS))
        if not events:  # each day has some: the page looks different now
            msg = "unreadable answer"
            raise SourceError(msg)
        return _about(events, ask)

    def _events(self, day: lxml.html.HtmlElement) -> Iterator[Found]:
        date = when(day.xpath('string(.//*[contains(@class, "bday")])').strip())
        for item in day.xpath(".//li[not(.//li)]"):
            links = item.xpath('.//a[contains(@class, "external")]')
            url = next((u for a in links if (u := web_address(a.get("href")))), None)
            if url is None:
                continue
            under = (up for up in item.iterancestors("li") if up.xpath("./a"))
            story = " / ".join(plain(up.xpath("string(./a)"), 80) for up in islice(under, 3))
            said = plain(item.text_content())
            yield Found(
                said if len(said) <= 200 else plain(said, 200),
                url,
                f"{story + ': ' if story else ''}{said} (from Wikipedia's Current events)",
                date,
            )


class DeutscheWelle(PublicSource):
    """Germany's and the world's news in ten languages, from its public broadcaster's feeds."""

    name = "Deutsche Welle"
    FEEDS = {  # noqa: RUF012 - read only
        "de": "rdf/rss-de-all",
        "en": "rdf/rss-en-all",
        "es": "rdf/rss-sp-all",
        "fa": "rdf/rss-per-all",
        "pl": "xml/rss-pol-all",
        "pt": "rdf/rss-br-all",
        "ru": "xml/rss-ru-all",
        "tr": "rdf/rss-tur-all",
        "uk": "rdf/rss-ukr-all",
        "zh": "rdf/rss-chi-all",
    }
    paced = True  # the feed is the same for every wording

    def __init__(self) -> None:
        self._site = Site(every_s=1.0)

    def suits(self, ask: Ask) -> bool:
        return _recent(ask) and ask.language in self.FEEDS

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        body, _ = await self._site.get(http, f"https://rss.dw.com/{self.FEEDS[ask.language]}", {})
        items = [found for i in _xml(body).iter("{*}item") if (found := self._item(i))]
        if not items:
            msg = "an answer without results"
            raise SourceError(msg)
        return _about(items, ask)

    def _item(self, item: etree._Element) -> Found | None:
        def text(name: str) -> str:
            return (item.findtext(f"{{*}}{name}") or "").strip()

        url = web_address(text("link"))
        if url is None:
            return None
        return Found(
            plain(text("title"), 200),
            url,
            plain(text("description")) or "News from Deutsche Welle (dw.com)",
            when(text("date")) or when(text("pubDate"), "%a, %d %b %Y %H:%M:%S %Z"),
        )


class HackerNews(PublicSource):
    """Technology news and what people said about it."""

    name = "Hacker News"

    def __init__(self) -> None:
        self._site = Site()

    def suits(self, ask: Ask) -> bool:
        return (
            ask.language == "en"
            and ask.topic in ("general", "news", "code")
            and not _headlines(ask)
        )

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        params: dict[str, str | int] = {
            "query": " ".join(ask.keywords[:6]) or ask.query,
            "tags": "story",
            "hitsPerPage": 8,
        }
        if ask.period:
            params["numericFilters"] = f"created_at_i>{int(since(ask.period).timestamp())}"
        data = await self._site.json(http, "https://hn.algolia.com/api/v1/search", params)
        return [
            Found(
                plain(h.get("title"), 200),
                web_address(h.get("url"))
                or f"https://news.ycombinator.com/item?id={plain(h.get('objectID'), 20)}",
                plain(h.get("story_text")) or f"{h.get('points') or 0} points on Hacker News",
                when(h.get("created_at")),
            )
            for h in results(data, "hits")
            if h.get("title")
        ]


class StackOverflow(PublicSource):
    """Programming questions and their answers."""

    name = "Stack Overflow"

    def __init__(self) -> None:
        self._site = Site()

    def suits(self, ask: Ask) -> bool:
        return ask.topic == "code"

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        params: dict[str, str | int] = {
            "q": " ".join(ask.keywords) or ask.query,
            "site": "stackoverflow",
            "sort": "relevance",
            "order": "desc",
            "pagesize": 8,
        }
        if ask.period:
            params["fromdate"] = int(since(ask.period).timestamp())
        data = await self._site.json(
            http, "https://api.stackexchange.com/2.3/search/excerpts", params
        )
        if isinstance(wait := data.get("backoff"), int):  # its rule: wait, or be shut out
            self._site.pause(wait)
        return [
            Found(
                plain(q.get("title"), 200),
                f"https://stackoverflow.com/q/{q['question_id']}",
                plain(q.get("excerpt")),
                datetime.fromtimestamp(made, UTC)
                if isinstance(made := q.get("creation_date"), int)
                else None,
            )
            for q in results(data, "items")
            if isinstance(q.get("question_id"), int)
        ]


class GitHub(PublicSource):
    """Open-source projects."""

    name = "GitHub"
    paced = True

    def __init__(self) -> None:
        self._site = Site(every_s=6.0)  # 10 searches a minute without an account

    def suits(self, ask: Ask) -> bool:
        return ask.topic == "code"

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        # Every word must be in the project's name or description: few words find more.
        data = await self._site.json(
            http,
            "https://api.github.com/search/repositories",
            {"q": " ".join(ask.keywords[:4]) or ask.query, "per_page": 6},
        )
        projects = results(data, "items")
        if not projects and data.get("incomplete_results"):
            msg = "it ran out of time"
            raise SourceError(msg)
        return [
            Found(
                plain(r.get("full_name"), 200),
                url,
                f"{plain(r.get('description'))} ({r.get('stargazers_count') or 0} stars)",
                when(r.get("pushed_at")),
            )
            for r in projects
            if (url := web_address(r.get("html_url")))
        ]


class Arxiv(PublicSource):
    """Research papers."""

    name = "arXiv"
    paced = True
    ATOM = "{http://www.w3.org/2005/Atom}"

    def __init__(self) -> None:
        self._site = Site(every_s=3.0)  # "no more than one request every three seconds"

    def suits(self, ask: Ask) -> bool:
        return ask.topic == "science"

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        words = [w for k in ask.keywords[:6] if (w := re.sub(r"\W+", " ", k).strip())]
        if not words:
            return []
        body, _ = await self._site.get(
            http,
            "https://export.arxiv.org/api/query",
            {
                "search_query": " AND ".join(f'all:"{w}"' for w in words),
                "max_results": 8,
                "sortBy": "relevance",
            },
        )
        found = [self._paper(entry) for entry in _xml(body).iter(f"{self.ATOM}entry")]
        return [f for f in found if f and (not ask.period or _within(f, ask.period))]

    def _paper(self, entry: etree._Element) -> Found | None:
        def text(name: str) -> str | None:
            return entry.findtext(f"{self.ATOM}{name}")

        url = web_address((text("id") or "").replace("http://", "https://"))
        if url is None:
            return None
        if "/api/errors" in url:  # it sends a mistake as if it were a paper
            raise SourceError(plain(text("summary"), 200))
        return Found(
            plain(text("title"), 200), url, plain(text("summary")), when(text("published"))
        )


def _within(found: Found, period: Period) -> bool:
    return found.published is not None and found.published >= since(period)


class OpenMeteo(PublicSource):
    """The weather of a place, now and for a week. Free for apps without subscriptions or
    advertising, and named wherever its data is shown (CC BY 4.0, open-meteo.com/en/terms)."""

    name = "Open-Meteo"
    #: What a search for the weather says beside the place.
    WORDS = frozenset(
        re.findall(
            r"\w+",
            """weather forecast temperature conditions rain snow wind humidity hourly daily weekly
            week weekend right rn tomorrow tonight celsius fahrenheit""",
        )
    )

    def __init__(self) -> None:
        self._places = Site()
        self._weather = Site()

    def suits(self, ask: Ask) -> bool:
        return ask.topic == "weather" or (
            ask.topic in ("general", "news")
            and any(w.casefold() in ("weather", "forecast") for w in ask.keywords)
        )

    async def find(self, ask: Ask, http: httpx2.AsyncClient) -> list[Found]:
        place = await self._place(ask, http)
        if place is None:
            return []
        at = {k: str(place.get(k)) for k in ("latitude", "longitude")}
        where = ", ".join(
            plain(p, 80) for k in ("name", "admin1", "country") if (p := place.get(k))
        )
        data = await self._weather.json(
            http,
            FORECAST,
            {
                **at,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                "weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max",
                "timezone": "auto",
            },
        )
        try:
            told = self._told(data["current"], data["daily"])
        except (KeyError, TypeError, ValueError) as exc:
            msg = "unreadable answer"
            raise SourceError(msg) from exc
        url = f"https://open-meteo.com/en/docs?{urlencode(at)}&timezone=auto"
        return [Found(f"Weather in {where}", url, told, datetime.now(UTC))]

    async def _place(self, ask: Ask, http: httpx2.AsyncClient) -> dict[str, Any] | None:
        """The place the search names. A state or country needs a comma before it."""
        words = {w.casefold() for w in ask.keywords} - self.WORDS
        named = " ".join(w for w in ask.query.split() if w.strip(",.?!").casefold() in words)
        named = named.strip(" ,.?!") or ask.query
        city, _, region = named.rpartition(" ")
        tries = [named, f"{city}, {region}"] if city and "," not in named else [named]
        for name in tries:
            data = await self._places.json(
                http,
                "https://geocoding-api.open-meteo.com/v1/search",
                {"name": name, "count": 1, "language": ask.language},
            )
            if found := rows(data, "results"):
                return found[0]
        return None

    def _told(self, now: dict[str, Any], daily: dict[str, Any]) -> str:
        days = zip(
            daily["time"],
            daily["weather_code"],
            daily["temperature_2m_min"],
            daily["temperature_2m_max"],
            daily["precipitation_probability_max"],
            strict=True,
        )
        week = "; ".join(
            f"{date.fromisoformat(day):%a %b %-d}: {CODES[code]}, {_degrees(low)} to "
            f"{_degrees(high)}" + (f", {wet:.0f}% chance of rain or snow" if wet else "")
            for day, code, low, high, wet in days
        )
        return (
            f"At {datetime.fromisoformat(now['time']):%H:%M} there: "
            f"{_degrees(now['temperature_2m'])}, feels like "
            f"{_degrees(now['apparent_temperature'])}, {CODES[now['weather_code']]}, wind "
            f"{now['wind_speed_10m']:.0f} km/h, humidity {now['relative_humidity_2m']:.0f}%. "
            f"{week}. Weather data by Open-Meteo.com."
        )


def _degrees(celsius: float) -> str:
    return f"{celsius:.0f}°C ({celsius * 9 / 5 + 32:.0f}°F)"


def public_sources() -> Sequence[Source]:
    return (
        Wikipedia(),
        CurrentEvents(),
        DeutscheWelle(),
        Gdelt(),
        HackerNews(),
        StackOverflow(),
        GitHub(),
        Arxiv(),
        OpenMeteo(),
    )
