"""Results Enzo never keeps (ADR 0080): Google Maps content may not be cached or stored.

A tool marked ``unstored`` answers the turn that called it with its whole result, held only in
memory. What is saved in its place, in the transcript and the tool ledger alike, is a stub: a
line saying it was not kept, and the sources the reply must show (each result's ``attribution``,
title and link). The prompt of every later turn sees the stub, so the brain calls the tool
again when it needs the details again.
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict

from enzo.brain.models import Message, ToolResult
from enzo.tools.fence import unfence

#: Every stub starts with this: nothing a tool returns does (results are fenced JSON).
MARK = "[not kept] "
#: At most this many sources per result, and this long a title: a link list, never content.
MOST_SOURCES = 20
TITLE_CHARS = 200


class Source(BaseModel):
    """One source a reply must show: the service it came from ("Google Maps"), its title as
    the service gave it, and its link."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    service: str
    title: str
    url: str


def stub(result: ToolResult, label: str) -> ToolResult:
    """What is saved instead of ``result``: no content, only its sources."""
    kept = {
        "service": label,
        "sources": [{"title": s.title, "url": s.url} for s in sources(result, label)],
    }
    text = (
        f"{MARK}{label} results are used only for the reply they answered and are never kept. "
        f"Call the tool again for current details. {json.dumps(kept, ensure_ascii=False)}"
    )
    return ToolResult(call_id=result.call_id, name=result.name, content=text, is_error=False)


def is_stub(result: ToolResult) -> bool:
    return result.content.startswith(MARK)


def sources(result: ToolResult, label: str) -> list[Source]:
    """The sources a result (whole, or its stub, which names its own service) names, in
    order, each once; ``label`` is the service of a whole result."""
    if is_stub(result):
        found = _stub_sources(result.content)
    else:
        found = list(_attributions(_json(unfence(result.content)[0]), label))
    seen: dict[str, Source] = {}
    for s in found:
        seen.setdefault(s.url, s)
    return list(seen.values())[:MOST_SOURCES]


def sources_of(messages: Sequence[Message], unstored: Mapping[str, str]) -> list[Source]:
    """Every source that stubs and results of ``unstored`` tools (name to service) in
    ``messages`` name, in order, each once. Other tools' results never count: their JSON may
    hold anything."""
    seen: dict[str, Source] = {}
    for m in messages:
        for p in m.parts:
            if not isinstance(p, ToolResult) or p.is_error:
                continue
            label = unstored.get(p.name)
            if is_stub(p) or label is not None:
                for s in sources(p, label or ""):
                    seen.setdefault(s.url, s)
    return list(seen.values())


def sources_of_turn(messages: Sequence[Message], unstored: Mapping[str, str]) -> list[Source]:
    """The sources of the last turn (from its user message on): they go with its reply."""
    start = max((i for i, m in enumerate(messages) if m.role == "user"), default=0)
    return sources_of(messages[start:], unstored)


def _stub_sources(content: str) -> list[Source]:
    start = content.rfind('{"service": ')
    if start < 0:
        return []
    try:
        kept = json.loads(content[start:])
    except ValueError:
        return []
    label = kept.get("service") if isinstance(kept, dict) else None
    if not isinstance(label, str):
        return []
    found = (_source(x, label) for x in kept.get("sources", []))
    return [s for s in found if s is not None]


def _json(text: str) -> Any:  # noqa: ANN401 - any JSON
    """A tool's JSON result, with an MCP result's own JSON text opened too."""
    try:
        value = json.loads(text)
    except ValueError:
        return None
    if isinstance(value, dict) and isinstance(value.get("text"), str) and value.get("data") is None:
        try:
            return json.loads(value["text"])
        except ValueError:
            return None
    return value


def _attributions(value: Any, label: str) -> Iterator[Source]:  # noqa: ANN401 - any JSON
    """Every ``attribution`` object anywhere in ``value``, depth first, in order."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "attribution" and (found := _source(item, label)) is not None:
                yield found
            else:
                yield from _attributions(item, label)
    elif isinstance(value, list):
        for item in value:
            yield from _attributions(item, label)


def _source(value: Any, label: str) -> Source | None:  # noqa: ANN401 - any JSON
    """A title and an https link, made printable; anything else is no source."""
    if not isinstance(value, dict):
        return None
    title, url = value.get("title"), value.get("url")
    if not isinstance(title, str) or not isinstance(url, str):
        return None
    if urlsplit(url).scheme != "https" or any(not c.isprintable() or c.isspace() for c in url):
        return None
    plain = " ".join("".join(c if c.isprintable() else " " for c in title).split())
    return Source(service=label, title=plain[:TITLE_CHARS] or "Source", url=url)
