"""Only the tools a task needs (spec §3 step 2, ADR 0040).

Every brain call used to carry every tool: about 14K tokens of schemas for 51 tools, before
connectors. Now a small core set is always offered, and the rest sit in toolboxes the brain loads
by name with ``load_tools``. Its description is the catalog: each toolbox, what it is for, and the
names of its tools, so the brain knows what exists without paying for every schema.

- Stable for the prompt cache: the tool list changes only when a toolbox loads, never per turn.
  What a chat loaded stays loaded (read back from its own history: the ``load_tools`` results it
  still holds), in load order, so the cached prefix holds turn after turn. A summary of older
  turns (spec §5.2) rebuilds the prompt anyway; loads it summarized away are dropped then.
- With tool search (Claude, ADR 0040 #7): every toolbox tool is also sent, deferred, and a load
  result refers to the tools it loads. The tool list then never changes, so nothing cached is
  rewritten when a toolbox loads. Other brains get exactly the list above.
- Safe: a tool that was not offered never runs. A call to one is refused with the exact call to
  make first, like any unknown tool. Approvals and checks are unchanged: a loaded tool is the
  same tool.
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from enzo.brain.models import Message, ToolResult, ToolSpec
from enzo.tools.registry import Tool, ToolRegistry, tool

LOAD_TOOLS = "load_tools"

#: What each toolbox is for, in the catalog the brain reads. A connector's toolbox is its group.
TOOLBOXES: dict[str, str] = {
    "files": "Files in the user's Enzo folder: list, read, create, edit and delete them, undo "
    "Enzo's last change to one; run a command there (git and gh too)",
    "documents": "Documents: read PDFs, Word files, decks and others; make a Word (.docx) or PDF "
    "document from headings, text, lists, tables and images, change one Enzo made, or turn a "
    "Markdown file into one; make or change a PowerPoint deck (.pptx) from slides; make sheets "
    "(CSV) and web pages; keep a file in the user's Library",
    "media": "Make images (and videos where the user's account offers it) with the user's own "
    "connected accounts, with the cost shown first; see or set the daily spending limit; turn a "
    "recording (a meeting, a call) into a transcript and save its action items",
    "browser": "A live browser for pages that need clicks, forms, a cart or a sign-in",
    "computer": "The user's desktop apps (Notes, Mail, Finder, any app): see windows, click, type",
    "schedule": "Tasks Enzo does on its own later or again and again; the user's daily brief (set "
    "it, or show it now) and reply drafts saved in Gmail after it; list or cancel what is "
    "scheduled (reminders included)",
    "watches": "Be told when something changes: a page, new emails, the calendar, a pull "
    "request's checks or comments",
    "goals": "The user's goals: create one, record a step done, close one, list them",
    "panels": "Panels on the user's Home screen: make one (a card of live numbers, a list or a "
    "summary that Enzo refreshes on a schedule), and fill one during its own run",
    "people": "People in the user's life (add someone or add to what you know, find, forget, "
    "birthday reminders) and what is tracked with them (lent, borrowed, owed, waiting for)",
    "helpers": "Hand long work of many steps to a helper working in the background; stop one",
    "workflows": "Built-in plans of several steps (compare products, inbox digest, check my pull "
    "requests): run or stop one",
    "privacy": "The user's discretion rules: save one they state, remove one they lift",
    "chats": "The user's other chats: list them, read one when the user asks about it",
    "cards": "Show options, products, an agenda, an event, trips, links or a checklist as a "
    "card in the chat",
    "code": "The user's own code projects on this computer: grant a project folder, find, "
    "search and read its files, change them (each change shown as a diff), run its tests or "
    "build, git status, diff, log and commit",
    "github": "GitHub: repositories, issues, pull requests, reviews and checks",
    "google": "Gmail, Google Calendar and Google Drive: read, search, write and send email; read "
    "and change events; find and read Drive files, save a new one",
    "maps": "Google Maps: find places (hours, ratings, addresses), work out routes and travel "
    "times, the weather and air quality anywhere",
}


#: Each toolbox in the user's words, for the step the chat shows (never a tool's name, §10.3).
_WORDS = {
    "files": "files",
    "documents": "documents",
    "media": "images, videos and recordings",
    "browser": "the browser",
    "computer": "your apps",
    "schedule": "scheduled tasks",
    "watches": "watches",
    "goals": "goals",
    "panels": "panels",
    "people": "the people you know",
    "helpers": "helpers",
    "workflows": "workflows",
    "privacy": "discretion rules",
    "chats": "your chats",
    "cards": "cards",
    "code": "your code projects",
    "github": "GitHub",
    "google": "Gmail, Calendar and Drive",
    "maps": "Google Maps",
}


def in_toolbox(
    name: str, tools: Iterable[Tool[Any, Any]], *, core: Iterable[str] = ()
) -> list[Tool[Any, Any]]:
    """``tools`` in the toolbox ``name``; those named in ``core`` stay offered every time."""
    always = set(core)
    return [t if t.name in always else replace(t, toolbox=name) for t in tools]


class LoadParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    toolboxes: list[str] = Field(
        min_length=1, max_length=len(TOOLBOXES), description="The toolboxes to load, by name."
    )


class Loaded(BaseModel):
    #: Toolboxes loaded by this call (what a chat has loaded is read back from these).
    loaded: list[str]
    #: Their tools, callable from your next reply on.
    tools: list[str]


#: What the catalog, and loading a connector's toolbox, say when its account is not connected at
#: all: the sign-in command, so the request is picked up after it (ADR 0088).
NOT_CONNECTED = {
    "github": "GitHub is not connected: run /login github",
    "google": "Google is not connected: run /login google",
}


def load_tool(
    catalog: Mapping[str, Sequence[str]],
    unusable: Mapping[str, str] | None = None,
    ready: Mapping[str, Sequence[str]] | None = None,
) -> Tool[LoadParams, Loaded]:
    """The ``load_tools`` tool over ``catalog`` (toolbox → its tools' names, in order).
    ``unusable``: connectors whose account is saved but cannot be used now, and why (#233).
    ``ready``: groups offered already, without loading: asking for one says so."""
    known = {**(ready or {}), **catalog}
    why = {b: r for b, r in (unusable or {}).items() if b not in catalog}
    lines = [
        f"- {box}: {TOOLBOXES.get(box, f'{box} tools')} ({', '.join(names)})"
        for box, names in catalog.items()
    ] + [f"- {box}: {TOOLBOXES.get(box, f'{box} tools')} (cannot load now)" for box in why]
    lines += [
        f"- {box}: {TOOLBOXES[box]} ({how})"
        for box, how in NOT_CONNECTED.items()
        if box not in catalog and box not in why
    ]
    description = (
        "Load more of Enzo's tools. Only the core ones are offered at first; the rest come in "
        "toolboxes, loaded by name, and stay loaded for this chat. Load one as soon as a task "
        "needs a tool listed here, then call that tool in your next reply. Toolboxes:\n"
        + "\n".join(lines)
    )

    def loading(p: LoadParams) -> str:
        what = [_WORDS.get(b, b) for b in dict.fromkeys(p.toolboxes)]
        listed = " and ".join([", ".join(what[:-1]), what[-1]] if len(what) > 1 else what)
        return f"Getting ready to work with {listed}"

    @tool(name=LOAD_TOOLS, description=description, activity=loading, reads=True)
    async def load_tools(p: LoadParams) -> Loaded:
        unknown = list(dict.fromkeys(b for b in p.toolboxes if b not in known))
        if unknown:
            said = [why.get(b) or NOT_CONNECTED.get(b) for b in unknown]
            rest = [b for b, s in zip(unknown, said, strict=True) if s is None]
            if rest:
                said.append(
                    f"No toolbox called {', '.join(rest)}. The toolboxes are: {', '.join(catalog)}."
                )
            raise ValueError(" ".join(s for s in said if s))
        boxes = list(dict.fromkeys(p.toolboxes))
        return Loaded(loaded=boxes, tools=[n for b in boxes for n in known[b]])

    return replace(load_tools, keep_whole=True)


def loaded_toolboxes(messages: Sequence[Message]) -> list[str]:
    """What a chat has loaded, in load order: the ``load_tools`` results its messages hold."""
    out: dict[str, None] = {}
    for message in messages:
        for part in message.parts:
            if isinstance(part, ToolResult) and part.name == LOAD_TOOLS and not part.is_error:
                out.update(dict.fromkeys(_boxes(part.content)))
    return list(out)


def _boxes(content: str) -> list[str]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return []
    boxes = data.get("loaded") if isinstance(data, dict) else None
    return [b for b in boxes if isinstance(b, str)] if isinstance(boxes, list) else []


def focused(registry: ToolRegistry, loaded: Sequence[str]) -> ToolRegistry:
    """What the brain is offered: the core tools, ``load_tools`` with the catalog of every
    toolbox, then the ``loaded`` toolboxes' tools in load order (a stable list for the prompt
    cache). Any other tool is not offered and never runs. A registry without toolboxes (a
    workflow step's own tools, a test's) offers every tool."""
    boxes = registry.toolboxes()
    if not boxes:
        return registry
    tools = registry.all()
    offered = [t for t in tools if t.toolbox is None and t.name != LOAD_TOOLS]
    ready: dict[str, list[str]] = {}
    for t in offered:
        if t.group is not None:
            ready.setdefault(t.group, []).append(t.name)
    offered.append(load_tool(boxes, registry.unusable, ready))
    chosen = [b for b in dict.fromkeys(loaded) if b in boxes]
    offered += [t for b in chosen for t in tools if t.toolbox == b]
    return registry.offering(offered)


def offered_specs(
    registry: ToolRegistry, view: ToolRegistry, *, vision: bool = True
) -> list[ToolSpec]:
    """The specs sent with a focused turn: ``view``'s tools (a loaded toolbox's marked loaded),
    then every toolbox tool ``view`` holds back, marked not loaded, for a brain with tool search
    (any other brain is never sent those: :func:`enzo.brain.models.offered_to`)."""
    boxed = {t.name for t in registry.all() if t.toolbox is not None}
    specs = [
        s.model_copy(update={"loaded": True})
        if s.name in boxed
        else s.model_copy(update={"loads": True})
        if s.name == LOAD_TOOLS
        else s
        for s in view.specs(vision=vision)
    ]
    shown = {s.name for s in specs}
    held = [n for names in registry.toolboxes().values() for n in names if n not in shown]
    return specs + [
        s.model_copy(update={"loaded": False}) for s in registry.specs(held, vision=vision)
    ]


def with_references(messages: Sequence[Message]) -> list[Message]:
    """``messages`` with each successful ``load_tools`` result naming the tools it loaded, so a
    brain with tool search is sent them as references (never stored: set just before a call)."""
    out: list[Message] = []
    for message in messages:
        parts = tuple(
            p.model_copy(update={"references": tuple(_tools(p.content))})
            if isinstance(p, ToolResult) and p.name == LOAD_TOOLS and not p.is_error
            else p
            for p in message.parts
        )
        out.append(
            message.model_copy(update={"parts": parts}) if parts != message.parts else message
        )
    return out


def _tools(content: str) -> list[str]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return []
    names = data.get("tools") if isinstance(data, dict) else None
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []
