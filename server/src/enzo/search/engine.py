"""One search: several wordings, several sources at once, one ranked list (ADR 0128)."""

import asyncio
import logging
import re
from collections.abc import Collection, Sequence
from dataclasses import replace
from typing import Any, Literal, get_args

import httpx2
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from enzo.search.rank import Ranked, clean, coverage, keywords, language_of, rank
from enzo.search.sources import WHOLE_WEB, Ask, Found, Source, SourceError, Topic, public_sources
from enzo.tools.registry import NeedsAnotherAIError, Outgoing, Tool, plain_words, tool
from enzo.tools.web import SearchHit, SearchResults, WebToolError, citation

log = logging.getLogger("enzo.search")

#: Words of a news search that name no subject: "the biggest world news stories".
_NO_SUBJECT = frozenset(
    re.findall(
        r"\w+",
        """big biggest breaking events global headlines important major news stories story top world
        worldwide""",
    )
)
#: A dated or news search whose best page carries less of the search than this found nothing.
FITS = 0.5


class OwnSearchParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        min_length=1,
        max_length=400,
        description=(
            "What to search the web for: the topic only, in a few key words. It goes to outside "
            "sites, so never put the user's or their family's names, address, contact details, "
            "ID numbers or a private detail about them in it unless they asked: 'alcohol-free "
            "restaurants Austin', not 'restaurant for my pregnant wife'."
        ),
    )
    max_results: int = Field(default=5, ge=1, le=10, description="How many results to return.")
    topic: Topic = Field(
        default="general",
        description=(
            "news: current events. finance: markets. code: programming and open source. "
            "science: research papers. shopping: products, prices, reviews. places: "
            "restaurants, shops, sights."
        ),
    )
    time_range: Literal["day", "week", "month", "year"] | None = Field(
        default=None, description="Only results published within this period."
    )
    also: list[str] = Field(
        default_factory=list,
        max_length=2,
        description=(
            "Up to 2 other wordings of the same search, searched at once: other names or words "
            "a page might use. The same rule on private details holds."
        ),
    )
    language: str | None = Field(
        default=None,
        pattern=r"^[a-z]{2,3}$",
        description="Two-letter code of the language to search in, when it is not English.",
    )

    @field_validator("topic", "time_range", mode="before")
    @classmethod
    def _as_meant(cls, value: object, info: ValidationInfo) -> object:
        """A small model writes "today" or "last week", or a topic of its own: a plain meaning is
        no reason to refuse a search."""
        if not isinstance(value, str):
            return value
        if info.field_name == "topic":
            return value if value in get_args(Topic.__value__) else "general"
        said = re.sub(r"^(this|last|past)[ _]", "", value.casefold())
        return "day" if said in ("today", "24h") else said


class OwnSearchResults(SearchResults):
    #: Sources that gave no answer this time, so nobody takes "not found" for "does not exist".
    no_answer: list[str] = Field(default_factory=list)
    #: Said when the search was made wider than it was asked.
    note: str | None = None


#: A source and what it found; None when it gave no answer.
type Answer = tuple[Source, list[Found] | None]


class OwnSearch:
    def __init__(self, http: httpx2.AsyncClient, sources: Sequence[Source] | None = None) -> None:
        self._http = http
        self._sources = public_sources() if sources is None else sources

    async def search(self, params: OwnSearchParams) -> OwnSearchResults:
        asks = [
            Ask(
                q,
                _words(q, params),
                params.topic,
                params.time_range,
                params.language or language_of(q),
            )
            for q in dict.fromkeys(q.strip() for q in (params.query, *params.also) if q.strip())
        ]
        news = params.topic in ("news", "finance") or params.time_range is not None
        found = await self._round(asks)
        best = _best(found, asks[0], params, news=news)
        note = None
        if (news and params.topic not in WHOLE_WEB) and not any(
            coverage(p.found, asks[0].keywords) >= FITS for p in best
        ):
            # What was asked as news may stand on a page of any date: today's interest rate.
            wider = replace(asks[0], topic="general", period=None)
            if more := await self._round([wider], but={s.name for s, _ in found}):
                found += more
                best = _best(found, asks[0], params, news=news)
                note = "Little recent matched, so pages of any date are in here too."
        silent = {s.name for s, pages in found if pages is None}
        spoke = {s.name for s, pages in found if pages is not None}
        if not found:
            if params.topic in WHOLE_WEB:
                msg = (
                    "no search source here knows products or places: only the own search of a "
                    "connected ChatGPT or Claude account does. Name none as if you had found it."
                )
                raise NeedsAnotherAIError(msg)
            msg = "no search source covers that; try another topic, or no time_range"
            raise WebToolError(msg)
        if not spoke:
            msg = f"web search got no answer from {', '.join(sorted(silent))}; try other words"
            raise WebToolError(msg)
        return OwnSearchResults(
            query=params.query,
            results=[_hit(page.found) for page in best],
            no_answer=sorted(silent - spoke),
            note=note,
        )

    async def _round(self, asks: Sequence[Ask], but: Collection[str] = ()) -> list[Answer]:
        """Every source that suits, asked at once, and what each said."""
        asked = [
            (source, ask)
            for turn, ask in enumerate(asks)
            for source in self._sources
            if source.suits(ask) and source.name not in but and (turn == 0 or not source.paced)
        ]
        found = await asyncio.gather(*(self._ask(source, ask) for source, ask in asked))
        return [(source, pages) for (source, _), pages in zip(asked, found, strict=True)]

    async def _ask(self, source: Source, ask: Ask) -> list[Found] | None:
        """What a source found; None when it failed or took too long."""
        try:
            async with asyncio.timeout(source.patience_s):
                return await source.find(ask, self._http)
        except (SourceError, TimeoutError) as exc:
            why = str(exc) or type(exc).__name__
            log.info("search.no_answer", extra={"source": source.name, "why": why})
        except Exception:  # a shape nobody expected: say so in the log, go on with the others
            log.exception("search.source_broke", extra={"source": source.name})
        return None


def _best(
    found: Sequence[Answer], ask: Ask, params: OwnSearchParams, *, news: bool
) -> list[Ranked]:
    answers = [(source, pages) for source, pages in found if pages]
    return rank(answers, ask.keywords, limit=params.max_results, news=news)


def _words(query: str, params: OwnSearchParams) -> tuple[str, ...]:
    """The query's key words. In a news search the words that name no subject would only have to
    match."""
    words = keywords(query)
    if params.topic != "news":
        return words
    return tuple(w for w in words if w.casefold() not in _NO_SUBJECT)


def _hit(found: Found) -> SearchHit:
    url = clean(found.url)
    day = f" ({found.published:%Y-%m-%d})" if found.published else ""
    return SearchHit(
        title=found.title or url, url=url, snippet=found.snippet + day, cite=citation(url)
    )


def own_search_tool(own: OwnSearch) -> Tool[Any, Any]:
    @tool(
        name="web_search",
        description=(
            "Search the web for current information: news, facts, code, papers, documentation. "
            "Returns titles, addresses and short snippets; cite the address of what you use. "
            "Read a result in full with read_page. If nothing fits, search again in other words "
            "or with another topic; no_answer names sources that did not answer."
        ),
        timeout_s=40,
        untrusted_output=True,
        activity=_activity,
        summary=_summary,
        outbound=_outgoing,
        reads=True,
    )
    async def web_search(params: OwnSearchParams) -> OwnSearchResults:
        return await own.search(params)

    return web_search


def _activity(params: OwnSearchParams) -> str:
    return f"Searching the web for “{plain_words(params.query, 60)}”"


def _summary(params: OwnSearchParams) -> str:
    return f"Search the web for “{plain_words(' / '.join([params.query, *params.also]), 160)}”"


def _outgoing(params: OwnSearchParams) -> list[Outgoing]:
    """Every wording leaves the computer: private details in any of them ask first (§12.5)."""
    return [Outgoing(q, "search") for q in (params.query, *params.also)]
