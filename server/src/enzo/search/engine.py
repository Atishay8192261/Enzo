"""One search: several wordings, several sources at once, one ranked list (ADR 0128)."""

import asyncio
import logging
from collections.abc import Sequence
from typing import Any

import httpx2
from pydantic import Field

from enzo.search.rank import clean, keywords, language_of, rank
from enzo.search.sources import Ask, Found, Source, SourceError, Topic, public_sources
from enzo.tools.registry import Outgoing, Tool, plain_words, tool
from enzo.tools.web import SearchHit, SearchParams, SearchResults, WebToolError, citation

log = logging.getLogger("enzo.search")

#: The search answers with what it has by then: a slow source never holds up the others.
DEADLINE_S = 12.0


class OwnSearchParams(SearchParams):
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
    also: list[str] = Field(
        default_factory=list,
        max_length=2,
        description=(
            "Up to 2 other wordings of the same search, searched at once: other names or words "
            "a page might use. The same rule on private details holds."
        ),
    )
    # Two more topics than the parent's, each with its own sources.
    topic: Topic = Field(  # type: ignore[assignment]
        default="general",
        description=(
            "news: current events. finance: markets. code: programming and open source. "
            "science: research papers."
        ),
    )
    language: str | None = Field(
        default=None,
        pattern=r"^[a-z]{2,3}$",
        description="Two-letter code of the language to search in, when it is not English.",
    )


class OwnSearchResults(SearchResults):
    #: Sources that gave no answer this time, so nobody takes "not found" for "does not exist".
    no_answer: list[str] = Field(default_factory=list)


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
        jobs = {
            asyncio.create_task(source.find(ask, self._http)): source.name
            for turn, ask in enumerate(asks)
            for source in self._sources
            if source.suits(ask) and (turn == 0 or not source.paced)
        }
        if not jobs:
            msg = "no search source covers that; try another topic, or no time_range"
            raise WebToolError(msg)
        try:
            await asyncio.wait(jobs, timeout=DEADLINE_S)
        finally:
            for job in jobs:
                job.cancel()  # does nothing to one that finished
            await asyncio.gather(*jobs, return_exceptions=True)
        answers = [(name, found) for job, name in jobs.items() if (found := _found(job, name))]
        answered = {name for job, name in jobs.items() if _found(job, name) is not None}
        silent = sorted(set(jobs.values()) - answered)
        if not answered:
            msg = f"web search got no answer from {', '.join(silent)}; try again in a minute"
            raise WebToolError(msg)
        words = dict.fromkeys(w for ask in asks[:1] for w in ask.keywords)
        best = rank(
            answers,
            list(words),
            limit=params.max_results,
            news=params.topic == "news" or params.time_range is not None,
        )
        return OwnSearchResults(
            query=params.query,
            results=[_hit(page.found) for page in best],
            no_answer=silent,
        )


def _words(query: str, params: OwnSearchParams) -> tuple[str, ...]:
    """The query's key words. In a news search "news" itself would only have to match."""
    words = keywords(query)
    if params.topic != "news":
        return words
    return tuple(w for w in words if w.casefold() not in ("news", "headlines")) or words


def _found(job: asyncio.Task[list[Found]], name: str) -> list[Found] | None:
    """What a source found; None when it failed or was still working at the deadline."""
    if job.cancelled():
        return None
    error = job.exception()
    if error is None:
        return job.result()
    if not isinstance(error, SourceError):  # a shape nobody expected: say so in the log, go on
        log.warning("search.source_broke", extra={"source": name}, exc_info=error)
    return None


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
        timeout_s=30,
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
