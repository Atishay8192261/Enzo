"""Web addresses in one exact form (ADR 0104): the one the computer sends.

Whether Enzo made an address up is a question about every letter of it, so every check asks it
here. Two addresses are the same only when a site gets the same from both: the host's case, a
default port and a name in its own script are never sent, so they are brought to one form. All
the rest (a letter's case in the path, a ``%41`` for an ``A``, one more slash) reaches the site
and could carry something there, so it stays different.
"""

import functools
import re
from collections.abc import Iterator

import httpx2

#: Where an address in a text ends: a space, a quote, a bracket of markup, JSON's own escape.
_REST = r"[^\s<>\"“”`\\]"
_WHOLE = re.compile(rf"(https?://{_REST}{{1,4000}})", re.IGNORECASE)
_SCHEME = re.compile(r"https?://", re.IGNORECASE)
#: As people write one: evil.example/list?d=1. Not the end of a longer name, a path or a mail.
_BARE = re.compile(
    rf"(?<![\w.@/%=&?:-])((?:[\w-]+\.)+[^\W\d_]{{2,}}(?::\d+)?(?:[/?#]{_REST}{{0,4000}})?)(?![\w@-])"
)
#: Its own part only, as a page's links name it: /list?d=1.
_PATH = re.compile(rf"(?<![\w/.:?=&%#-])(/{_REST}{{1,4000}})")
#: A sentence, a list or a table may go on here without a space, or the address may.
_MAY_END = re.compile(r"[^\x21-\x7e]|['|,;)\]}]|https?://", re.IGNORECASE)
#: Of one run without a space, however a page fills it.
_MAX_ENDS = 16
_MAX_INSIDE = 4
#: Folders up from an address, that it also stands for.
_MAX_UP = 6
#: Sent as it is written, so there is nothing to work out.
_PLAIN = re.compile(r"(?:http|https)://[a-z0-9.-]+/(?:[\w/=&?+,;~-]|(?<!/)\.)*", re.ASCII)
_PAIRS = {")": "(", "]": "[", "}": "{"}
_SITE = "https://site.invalid"
_ADVERT = re.compile(r"(?:utm_\w+|gclid|fbclid|msclkid)=")


def exact(address: str) -> str:
    """``address`` as it is sent. Also for a part of one: ``/list?d=1``, ``//site`` or, without
    its ``https://``, ``site/list``. What cannot be read as an address stays as it is, and so
    matches nothing but itself."""
    if address.startswith("//"):
        return exact(f"https:{address}").removeprefix("https:").rstrip("/")
    if address.startswith("/"):
        return exact(_SITE + address).removeprefix(_SITE)
    if "://" not in address:
        return exact(f"https://{address}").removeprefix("https://")
    if _PLAIN.fullmatch(address):
        return address
    try:
        url = httpx2.URL(address)
        # A site alone is sent as its /.
        return str(url.copy_with(raw_path=url.raw_path)) if url.host else address
    except (httpx2.InvalidURL, ValueError):
        return address


def without_hash(address: str) -> str:
    return address.split("#", 1)[0]


def _ended(token: str) -> str:
    """Without the marks of the sentence around it; a bracket stays when it opened inside."""
    while token:
        last = token[-1]
        opened = _PAIRS.get(last)
        if last not in ".,;:!?*_~'" and (
            opened is None or token.count(opened) >= token.count(last)
        ):
            break
        token = token[:-1]
    return token


def named_in(*texts: str) -> list[str]:
    """The addresses ``texts`` name, as written: whole ones, and those people write without
    ``https://`` when they name more than a site."""
    found: list[str] = []
    for text in texts:
        at = [(m.start(1), m.end(1), m.group(1)) for m in _WHOLE.finditer(text)]
        at += [(m.start(1), m.end(1), m.group(1)) for m in _BARE.finditer(text)]
        end = 0
        for start, stop, token in sorted(at, key=lambda one: (one[0], -one[1])):
            if start < end:  # inside the one before it
                continue
            if "://" in token or "/" in token:
                found.append(_ended(token))
                end = stop
    return list(dict.fromkeys(found))


def named_in_all(value: object) -> list[str]:
    """The addresses named anywhere in ``value``: a call's arguments, however deep."""
    if isinstance(value, str):
        return named_in(value)
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(a for one in value for a in named_in_all(one)))


def carries_nothing(address: str) -> bool:
    """A site's front page, without a name in front of the site: nothing in it can hold a word
    of the user's."""
    site, _, rest = address.partition("://")[2].partition("/")
    return not rest and site.removeprefix("www.").count(".") < 2


def forms(address: str) -> frozenset[str]:
    """What may be opened for ``address`` because someone wrote it, in exact form: itself, and
    the few changes models make to an address they copy, each all or nothing so that it carries
    one bit at most: ``https`` for ``http``, no doubled slash, the last slash, without what
    follows the ``#``, without an advert's marks, cut short at its end (``_shorter``), or only
    the site's front page. Then the same
    without its ``https://``, its own part, and its site, with or without ``www.``."""
    whole = exact(address)
    if whole.startswith("//"):
        return frozenset((whole, f"//{_other_www(whole[2:])}"))
    found = {whole, without_hash(whole)}
    found |= {_unmarked(a) for a in found}
    found |= {_tidied(a) for a in found}
    found.update(_shorter(whole))
    found |= {_other_slash(a) for a in found}
    parts: set[str] = set()
    for one in found:
        bare = one.partition("://")[2]
        if not bare:
            continue
        site = re.split(r"[/?#]", bare, maxsplit=1)[0]
        front = one[: len(one) - len(bare) + len(site)]
        parts |= {front, f"{front}/", site, f"{site}/"}
        parts |= {bare, bare[len(site) :], *forms(f"//{site}")}
    return frozenset(found | parts)


def _tidied(address: str) -> str:
    return re.sub(r"(?<![:/])/{2,}", "/", address).replace("http://", "https://")


def _unmarked(address: str) -> str:
    """Without what tells a site where a visit came from (``utm_source=…``), all of it."""
    page, mark, rest = address.partition("?")
    query, hash_, part = rest.partition("#")
    kept = [one for one in query.split("&") if not _ADVERT.match(one)]
    return page + (mark if any(kept) else "") + "&".join(kept) + hash_ + part


def _shorter(address: str) -> Iterator[str]:
    """``address`` cut short at its end: without its query, then a folder up at a time. It holds
    nothing the whole one does not, and says no more than which of a page's links was opened. Part
    of a query or of a name is no such cut: there are too many ways to choose one."""
    page = _tidied(re.split(r"[?#]", address, maxsplit=1)[0])
    scheme, mark, rest = page.partition("://")
    site, *folders = rest.rstrip("/").split("/")
    for end in range(len(folders), max(len(folders) - _MAX_UP, 0) - 1, -1):
        yield f"{scheme}{mark}{'/'.join((site, *folders[:end]))}"


def _other_slash(address: str) -> str:
    if "?" in address or "#" in address:
        return address
    return address[:-1] if address.endswith("/") else f"{address}/"


def _other_www(site: str) -> str:
    return site.removeprefix("www.") if site.startswith("www.") else f"www.{site}"


def _starts(token: str) -> Iterator[str]:
    """The address, and those inside it: a list without spaces, a link in a link."""
    for i, start in enumerate(_SCHEME.finditer(token)):
        if i > _MAX_INSIDE:
            break
        yield token[start.start() :]


def _ends(token: str) -> Iterator[str]:
    """Where the address may end, from a text that runs on after it."""
    for i, mark in enumerate(_MAY_END.finditer(token, 8)):
        if i == _MAX_ENDS:
            break
        yield _ended(token[: mark.start()])
    yield _ended(token)


@functools.lru_cache(maxsize=128)
def written_in(text: str, *, people: bool = False) -> frozenset[str]:
    """Every address ``text`` names, in all its ``forms``: whole addresses, never a part of one.
    ``people``: one written without its ``https://`` (or ``www.``) is that address too."""
    found: set[str] = set()
    for match in _WHOLE.finditer(text):
        for start in _starts(match.group(1)):
            for one in _ends(start):
                found |= forms(one)
    for match in _BARE.finditer(text):
        for one in _ends(match.group(1)):
            named = forms(f"https://{one}")
            found |= named if people else {a for a in named if "://" not in a}
            if people:
                found |= forms(f"https://{_other_www(one)}")
    for match in _PATH.finditer(text):
        for one in _ends(match.group(1)):
            found |= forms(one)
    return frozenset(found)


def may_be_in(address: str) -> re.Pattern[str]:
    """Finds every text that can name the exact ``address`` (and some that do not): its longest
    word is there as written. A quick look before the whole one, in a long chat."""
    words = re.split(r"%[0-9a-f]{2}|xn--[^./]*|https?://|[^a-z0-9]+", address.casefold())
    return re.compile(max(words, key=len), re.IGNORECASE)
