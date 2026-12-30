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

#: The page's shape: a box a day, stories in lists, the article each is from as a link outside.
CURRENT_EVENTS = {
    "parse": {
        "title": "Portal:Current events",
        "text": """
<div class="p-current-events">
 <div class="current-events"><div class="current-events-main vevent" id="2026_December_29">
  <span class="summary">December 29, 2026 (<span class="bday dtstart">2026-12-29</span>)</span>
  <div class="current-events-content description">
   <p><b>Business and economy</b></p>
   <ul>
    <li><a href="/wiki/PostgreSQL" title="PostgreSQL">PostgreSQL</a>
     <ul><li>The project releases <a href="/wiki/PostGIS">PostGIS</a> 4.
      <a rel="nofollow" class="external text" href="https://wire.example/postgis-4">(Wire)</a>
     </li></ul></li>
    <li>A bridge opens in Porto.
     <a rel="nofollow" class="external text" href="https://wire.example/bridge">(Wire)</a></li>
    <li>A sentence with no article.</li>
   </ul>
  </div></div></div>
 <div class="current-events"><div class="current-events-main vevent" id="2026_December_24">
  <span class="bday dtstart">2026-12-24</span>
  <ul><li>An election is held.
   <a class="external text" href="https://wire.example/election">(Wire)</a></li></ul>
 </div></div>
</div>""",
    }
}
DEUTSCHE_WELLE = """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
 <channel rdf:about="https://www.dw.com/"><title>DW</title><link>https://www.dw.com/</link></channel>
 <item rdf:about="https://www.dw.com/a-1"><title>Bundestag stimmt ab</title>
  <link>https://www.dw.com/de/bundestag/a-1</link>
  <description>Das Parlament in Berlin, Deutschland, entscheidet.</description>
  <dc:date>2026-12-29T09:00:00Z</dc:date></item>
 <item rdf:about="https://www.dw.com/a-2"><title>PostgreSQL-Konferenz in Köln</title>
  <link>https://www.dw.com/de/konferenz/a-2</link><description></description>
  <dc:date>2026-12-28T09:00:00Z</dc:date></item>
</rdf:RDF>""".encode()

PLACE = {
    "results": [
        {
            "name": "Lisbon",
            "latitude": 38.71667,
            "longitude": -9.13333,
            "country": "Portugal",
            "admin1": "Lisbon District",
        }
    ]
}
FORECAST = {
    "current": {
        "time": "2026-12-30T19:45",
        "temperature_2m": 14.2,
        "apparent_temperature": 12.6,
        "relative_humidity_2m": 81,
        "weather_code": 61,
        "wind_speed_10m": 12.4,
    },
    "daily": {
        "time": ["2026-12-30", "2026-12-31"],
        "weather_code": [61, 0],
        "temperature_2m_max": [15.1, 16.0],
        "temperature_2m_min": [10.0, 8.7],
        "precipitation_probability_max": [90, None],
    },
}

ANSWERS: dict[str, Any] = {
    "geocoding-api.open-meteo.com": PLACE,
    "api.open-meteo.com": FORECAST,
    "current events": CURRENT_EVENTS,
    "rss.dw.com": DEUTSCHE_WELLE,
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
        page = request.url.params.get("page") == "Portal:Current_events"
        answer = self.answers.get("current events" if page else request.url.host, {})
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
