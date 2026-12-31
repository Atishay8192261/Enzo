"""Each source's answer, in the shape its own documentation gives (written by hand, 2026-12-24:
the cloud computers cannot reach these sites; ``scripts/compare_search.py`` checks them live)."""

from collections.abc import Callable
from typing import Any

import httpx2

WIKIPEDIA = {
    "query": {
        "pages": [
            {
                "title": "PostGIS",
                "index": 2,
                "extract": "PostGIS adds geographic objects to PostgreSQL.",
                "fullurl": "https://en.wikipedia.org/wiki/PostGIS",
            },
            {
                "title": "PostgreSQL",
                "index": 1,
                "extract": "PostgreSQL is a free relational database.",
                "fullurl": "https://en.wikipedia.org/wiki/PostgreSQL",
                "pageprops": {"wikibase_item": "Q192490"},
            },
        ]
    }
}
WIKIDATA = {
    "claims": {
        "P856": [{"mainsnak": {"datavalue": {"value": "https://www.postgresql.org", "type": "s"}}}]
    }
}
GDELT = {
    "articles": [
        {
            "url": "https://news.example/postgres-19",
            "title": "PostgreSQL 19 released",
            "seendate": "20261223T101500Z",
            "domain": "news.example",
            "language": "English",
        }
    ]
}
HACKER_NEWS = {
    "hits": [
        {
            "title": "PostgreSQL 19 released",
            "url": "https://www.news.example/postgres-19/?utm_source=hn",
            "points": 812,
            "created_at": "2026-12-23T11:00:00Z",
            "objectID": "1",
        },
        {
            "title": "Ask HN: PostgreSQL or SQLite?",
            "url": None,
            "story_text": "<p>Which one &amp; why?",
            "created_at": "2026-12-01T00:00:00Z",
            "objectID": "4242",
        },
    ]
}
STACK_OVERFLOW = {
    "items": [
        {
            "item_type": "question",
            "title": "PostgreSQL &quot;upsert&quot; syntax",
            "excerpt": 'How do I <span class="highlight">upsert</span> in PostgreSQL?',
            "question_id": 17267417,
            "creation_date": 1372025427,
        }
    ],
    "quota_remaining": 299,
}
GITHUB = {
    "items": [
        {
            "full_name": "postgres/postgres",
            "html_url": "https://github.com/postgres/postgres",
            "description": "Mirror of the PostgreSQL repository",
            "stargazers_count": 18000,
            "pushed_at": "2026-12-24T00:00:00Z",
        }
    ]
}
ARXIV = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2601.00001v1</id>
    <title>Query planning
      in PostgreSQL</title>
    <summary>We study plans.</summary>
    <published>2026-01-01T00:00:00Z</published>
  </entry>
</feed>"""

ANSWERS: dict[str, Any] = {
    "en.wikipedia.org": WIKIPEDIA,
    "www.wikidata.org": WIKIDATA,
    "api.gdeltproject.org": GDELT,
    "hn.algolia.com": HACKER_NEWS,
    "api.stackexchange.com": STACK_OVERFLOW,
    "api.github.com": GITHUB,
    "export.arxiv.org": ARXIV,
}


class Web:
    """Answers for every source, and what was asked. ``change``: other answers, by host."""

    def __init__(self, **change: Any) -> None:
        self.answers = ANSWERS | {k.replace("_", "."): v for k, v in change.items()}
        self.asked: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request)
        answer = self.answers.get(request.url.host, {})
        if isinstance(answer, httpx2.Response):
            return httpx2.Response(
                answer.status_code, headers=answer.headers, content=answer.content
            )
        if isinstance(answer, bytes):
            return httpx2.Response(200, content=answer)
        return httpx2.Response(200, json=answer)

    def hosts(self) -> set[str]:
        return {r.url.host for r in self.asked}

    def query(self, host: str, name: str) -> str:
        return next(r.url.params[name] for r in self.asked if r.url.host == host)

    def client(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(transport=httpx2.MockTransport(self))


type Handler = Callable[[httpx2.Request], httpx2.Response]
