"""Plan the wording of a search, then merge and rank what the sources found, on this computer.

Ranking is reciprocal rank fusion (each source's own order counts, and a page that several
sources or wordings found rises) weighed by how many of the search's words the title and snippet
carry. Nothing is sent anywhere to rank.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from enzo.search.sources import Found

#: Words that say how something is asked, not what: they would stop a source from matching.
_FILLER = frozenset(
    re.findall(
        r"\w+",
        """a about an and any are as at be best by can could current currently did do does find for
        from get give had has have how i in into is it its latest me my new newest now of on or
        our please recent recently search should show tell than that the their there these they
        this to today was we were what when where which who whom whose why will with would you
        your""",
    )
)
#: Address parts that say where a click came from, never which page it is.
_TRACKING = re.compile(r"(?i)^(utm_\w+|fbclid|gclid|mc_[ce]id|ref|ref_src|cmpid|igshid)$")
#: A writing system that only one of the languages Enzo asks in uses.
_SCRIPTS = (
    ("HIRAGANA", "ja"),
    ("KATAKANA", "ja"),
    ("HANGUL", "ko"),
    ("CJK", "zh"),
    ("CYRILLIC", "ru"),
    ("ARABIC", "ar"),
    ("HEBREW", "he"),
    ("DEVANAGARI", "hi"),
    ("THAI", "th"),
    ("GREEK", "el"),
)
RRF = 60
PER_SITE = 2
#: What a page keeps of its score when none of the search's words show in it: sources match
#: inside pages too, so it may still be right.
FLOOR = 0.25
#: News older than this many days counts half as much as today's.
NEWS_HALF_DAYS = 14.0


def keywords(query: str) -> tuple[str, ...]:
    """The words that carry the meaning, in order, once each."""
    words = re.findall(r"\w[\w.+#'\u2019-]*", query)
    kept = [w.rstrip(".'\u2019-") for w in words]
    out = dict.fromkeys(w for w in kept if w and w.casefold() not in _FILLER)
    return tuple(out)


def language_of(query: str) -> str:
    """The language a query is plainly written in, by its writing system; "en" for Latin
    letters (the brain names the language itself when it is another one)."""
    names = [unicodedata.name(c, "") for c in query if c.isalpha()]
    for script, language in _SCRIPTS:
        if any(n.startswith(script) for n in names):
            return language
    return "en"


def same_page(url: str) -> str:
    """One key for the addresses of one page: no scheme, ``www.``, ``m.``, tracking, fragment."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.").removeprefix("m.")
    host = host.replace(".m.wikipedia.org", ".wikipedia.org")
    kept = [(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k)]
    return urlunsplit(("", host, parts.path.rstrip("/"), urlencode(kept), ""))


def clean(url: str) -> str:
    """``url`` without its tracking parts."""
    parts = urlsplit(url)
    if not any(_TRACKING.match(k) for k, _ in parse_qsl(parts.query)):
        return url
    kept = [(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(kept), parts.fragment))


@dataclass
class Ranked:
    found: Found
    score: float = 0.0
    sources: list[str] = field(default_factory=list)


def rank(
    answers: Sequence[tuple[str, Sequence[Found]]],
    words: Sequence[str],
    *,
    limit: int,
    news: bool = False,
) -> list[Ranked]:
    """``answers``: each source's name and what it found, best first, once per wording."""
    merged: dict[str, Ranked] = {}
    for source, results in answers:
        for place, found in enumerate(results):
            page = merged.setdefault(same_page(found.url), Ranked(found))
            page.score += 1 / (RRF + place)
            if source not in page.sources:
                page.sources.append(source)
            if len(found.snippet) > len(page.found.snippet):
                page.found = found
    for page in merged.values():
        page.score *= FLOOR + (1 - FLOOR) * coverage(page.found, words)
        if news and page.found.published:
            age = max(0.0, (datetime.now(UTC) - page.found.published).total_seconds() / 86_400)
            page.score *= 0.5 + 0.5 * 0.5 ** (age / NEWS_HALF_DAYS)
    best = sorted(merged.values(), key=lambda p: -p.score)
    return _spread(best, limit)


def coverage(found: Found, words: Sequence[str]) -> float:
    """How much of the search the title and snippet carry, 0 to 1: a word in the title counts
    whole, one only in the snippet half."""
    if not words:
        return 1.0
    title, rest = found.title.casefold(), f"{found.snippet} {found.url}".casefold()
    seen = [1.0 if _in(w, title) else 0.5 if _in(w, rest) else 0.0 for w in words]
    return sum(seen) / len(words)


def _in(word: str, text: str) -> bool:
    word = word.casefold()
    if not word.isascii():
        return word in text  # many scripts put no spaces between words
    stem = word[:-1] if len(word) > 4 and word.endswith("s") else word
    return re.search(rf"(?<!\w){re.escape(stem)}", text) is not None


def _spread(best: Sequence[Ranked], limit: int) -> list[Ranked]:
    """The best ``limit``, no site more than twice while another site has something."""
    count: dict[str, int] = {}
    first: list[Ranked] = []
    later: list[Ranked] = []
    for page in best:
        site = same_page(page.found.url).split("/")[2]
        count[site] = count.get(site, 0) + 1
        (first if count[site] <= PER_SITE else later).append(page)
    return [*first, *later][:limit]
