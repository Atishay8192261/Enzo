"""The brain's helper tools (spec §9.5): hand work to a helper, stop one.

There is deliberately no tool to check on a helper: its report comes back by itself (§9.5 "the
parent must not poll in a loop"), and every new message says which helpers are still at work.
Handing work over needs no approval: the helper acts under the same rules, so anything it would
send, buy or delete still waits for the user, and the number working at once is capped.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from enzo.context import current_conversation
from enzo.subagents.manager import READ_WAIT_S, HelperRefusedError, Subagents
from enzo.tools.addresses import named_in
from enzo.tools.focus import HAVE_READ
from enzo.tools.registry import Outgoing, Tool, plain_words, tool


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DelegateParams(_Params):
    title: str = Field(
        min_length=3,
        max_length=60,
        description="A short name the user sees for this work, like “Compare 5 laptops”.",
    )
    task: str = Field(
        min_length=10,
        max_length=4000,
        description=(
            "What the helper should do, as a complete instruction: it sees only this brief, "
            "not this chat."
        ),
    )
    limits: str = Field(
        min_length=2,
        max_length=1000,
        description=(
            "The user's limits for this work, in their words: budget, sites or sources, what "
            "not to do, a deadline. Write “none given” if they gave none."
        ),
    )
    context: str | None = Field(
        default=None,
        max_length=4000,
        description="What it needs to know from this chat: facts, preferences, what was tried.",
    )


class Delegated(BaseModel):
    helper: int
    status: Literal["working"]
    note: str


class StopParams(_Params):
    helper: int = Field(ge=1, description="The number of the helper to stop.")


class StoppedOut(BaseModel):
    helper: int
    status: str


HANDED = (
    "It works in the background in its own chat; its report comes back to this chat by itself, "
    "and you will review it then. Tell the user in one line that a helper is on it, then carry "
    "on. Never wait for it or check on it."
)


type Source = Literal["web", "mail", "drive", "files"]

#: What a reading helper may use for each source: only tools that look things up, and never the
#: web together with something private (ADR 0134).
READING: dict[Source, tuple[str, ...]] = {
    "web": ("web_search", "read_page"),
    "mail": ("gmail_search_threads", "gmail_get_thread"),
    "drive": ("drive_search_files", "drive_read_file_content"),
    "files": ("list_files", "read_file", "read_document"),
}
#: The source in the user's words, for the step the chat shows.
_PLACES: dict[Source, str] = {
    "web": "the web",
    "mail": "your mail",
    "drive": "your Drive",
    "files": "your files",
}


class HaveReadParams(_Params):
    title: str = Field(min_length=3, max_length=60, description="What it reads for, in short.")
    source: Source = Field(description="Where it reads. It gets no other tools.")
    task: str = Field(
        min_length=10,
        max_length=4000,
        description=(
            "What to find and what to write down for each item, complete: it sees only this, "
            "not the chat. Name the addresses, searches, dates or folders to start from. For "
            "the web, never put private details about the user or their family in it."
        ),
    )


class HadRead(BaseModel):
    status: Literal["done", "unfinished"]
    report: str
    #: Written by Enzo's code from the pages that were really read.
    opened: list[str]


def _reading_card(p: HaveReadParams) -> str:
    named = named_in(p.title, p.task)
    where = f", which may open {', '.join(named)}" if named else ""
    return plain_words(f"Read {_PLACES[p.source]} for “{p.title}”{where}", 400)


def _handing_summary(p: DelegateParams) -> str:
    named = named_in(p.title, p.task, p.limits, p.context or "")
    where = f", which may open {', '.join(named)}" if named else ""
    return plain_words(f"Hand “{p.title}” to a helper{where}", 400)


def subagent_tools(helpers: Subagents) -> list[Tool[Any, Any]]:
    def handing(p: DelegateParams) -> str:
        return f"Handing to a helper: {plain_words(p.title, 60)}"

    @tool(
        name="delegate",
        description=(
            "Hand long work to a helper, which does it in the background in its own chat while "
            "you stay free to talk: research and compare several options, read many pages, a "
            "task of many steps. Its report comes back to this chat by itself, and you review it "
            "before telling the user. For work with several parts, hand all of it to one helper, "
            "which splits it among helpers of its own."
        ),
        activity=handing,
        # The helper opens what its brief names, so an address Enzo made up asks here (ADR 0104).
        address=lambda p: named_in(p.title, p.task, p.limits, p.context or ""),
        summary=_handing_summary,
    )
    async def delegate(p: DelegateParams) -> Delegated:
        chat = current_conversation()
        if chat is None:
            msg = "Only a chat can hand work to a helper."
            raise ValueError(msg)
        try:
            made = await helpers.start(
                chat, title=p.title, task=p.task, limits=p.limits, context=p.context
            )
        except HelperRefusedError as exc:
            raise ValueError(str(exc)) from None
        return Delegated(helper=made.id, status="working", note=HANDED)

    def stopping(p: StopParams) -> str:
        return f"Stopping helper #{p.helper}"

    @tool(
        name="stop_helper",
        description=(
            "Stop a helper this chat handed work to, when the user no longer wants it. Its work "
            "stops at once, and so does the work of any helpers it handed parts to."
        ),
        activity=stopping,
    )
    async def stop_helper(p: StopParams) -> StoppedOut:
        try:
            done = await helpers.stop_helper(p.helper, by="parent", asking=current_conversation())
        except HelperRefusedError as exc:
            raise ValueError(str(exc)) from None
        return StoppedOut(helper=done.id, status=done.status)

    return [delegate, stop_helper]


def reading_tool(helpers: Subagents) -> Tool[Any, Any]:
    """Always offered where the chat's company has a lighter model (``Router.has_reader``)."""

    @tool(
        name=HAVE_READ,
        description=(
            "Have a faster, cheaper model read a lot and report the facts with their sources, "
            "while you wait. Use it when the answer needs 3 or more web pages, or many mails, "
            "Drive files or documents; read fewer yourself. For separate questions call it up "
            "to 4 times in one reply: they run at once. It only searches and reads: writing, "
            "deciding and doing stay with you. Before you rely on a fact that decides the "
            "answer, open its source yourself."
        ),
        activity=lambda p: f"Reading {_PLACES[p.source]}: {plain_words(p.title, 60)}",
        timeout_s=READ_WAIT_S + 60,
        untrusted_output=True,
        reads=True,
        # It opens and searches what its task names, so that is checked here (§12.5, ADR 0104).
        outbound=lambda p: (
            [Outgoing(f"{p.title}. {p.task}", "search")] if p.source == "web" else []
        ),
        address=lambda p: named_in(p.title, p.task),
        summary=_reading_card,
    )
    async def have_read(p: HaveReadParams) -> HadRead:
        chat = current_conversation()
        if chat is None:
            msg = "Only a chat can have something read."
            raise ValueError(msg)
        registry = helpers.service.registry
        tools = [n for n in READING[p.source] if (t := registry.get(n)) is not None and t.reads]
        if not tools:
            msg = f"{_PLACES[p.source].capitalize()} cannot be read now: it is not connected."
            raise ValueError(msg)
        if registry.get("read_stored_output") is not None:  # a long result is kept in parts
            tools.append("read_stored_output")
        try:
            read = await helpers.read(chat, title=p.title, task=p.task, tools=tools)
        except HelperRefusedError as exc:
            raise ValueError(str(exc)) from None
        if read.helper.status != "done" and not (read.helper.report or "").strip():
            msg = "It brought nothing back: read it yourself."
            raise ValueError(msg)
        return HadRead(
            status="done" if read.helper.status == "done" else "unfinished",
            report=read.helper.report or "",
            opened=read.opened,
        )

    return have_read
