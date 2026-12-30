"""Canonical tools and the registry that validates and runs them (spec §4.2, §7.2.1).

A tool is a typed function, not a paragraph in a prompt: name, description, a Pydantic parameter
model (its JSON Schema is what the brain sees) and a Pydantic result model. Every call is validated
before it runs; every failure (bad arguments, unknown tool, exception, timeout, wrong result type)
comes back as an error result the brain can read and fix. A tool failure never crashes the turn.
"""

import asyncio
import dataclasses
import functools
import html
import json
import logging
import re
import time
from collections.abc import (
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal, Protocol, cast, get_type_hints
from urllib.parse import unquote

import jsonschema
from pydantic import BaseModel, ConfigDict, Field

from enzo.brain.models import ImagePart, Message, TextPart, ToolCall, ToolResult, ToolSpec
from enzo.brain.toolcall import ToolCallRejection, ValidatedCall, validate_call
from enzo.context import approved_var
from enzo.steer import last_turn, turn_starts
from enzo.tools.addresses import (
    carries_nothing,
    exact,
    forms,
    may_be_in,
    named_in,
    written_in,
)
from enzo.tools.fence import fence, holds_fenced, unfence
from enzo.tries import Tries

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 60.0

#: Added to every approval-gated tool's description (#42).
APPROVAL_NOTE = (
    "The user approves the exact call on a card that Enzo shows: call this directly when they "
    "ask for it, and never ask them to confirm in chat first."
)

type FailureKind = Literal[
    "invalid_arguments",
    "unknown_tool",
    "failed",
    "timeout",
    "bad_result",
    "declined",
    "not_run",
    "stopped",
    "unknown",
]

type Handler[P: BaseModel, R: BaseModel] = Callable[[P], Awaitable[R]]


#: Said when a change was sent and its answer got lost. A second go then always asks.
MAY_BE_DONE = "It may have gone through"
#: Said of a step cut short that changes something: it may have sent or saved it already.
MAY_HAVE_HAPPENED = (
    f"{MAY_BE_DONE}: check before trying again, and do not say that it worked or that it failed."
)


class ToolStoppedError(Exception):
    """The user stopped the step while it ran (Esc closed the browser under it): not a failure."""


class ToolNotRunError(Exception):
    """The step did nothing and says why (a service wants the user's own yes first): not a
    failure, so the same call may run again once that is done (ADR 0026 #10)."""


class ToolError(BaseModel):
    """The one error shape every tool returns (spec §7.2.1 "plus error shapes")."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    error: FailureKind
    message: str


class ImageResult(BaseModel):
    """A result that shows the brain images (a screenshot): they go with the result, after its
    text, and never into its JSON."""

    images: tuple[ImagePart, ...] = Field(default=(), exclude=True)


class JsonArgs(BaseModel):
    """Arguments of a tool defined by a JSON Schema (an MCP tool), checked with ``jsonschema``."""

    model_config = ConfigDict(extra="allow", frozen=True)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


#: How text leaves the computer (spec §12.5, ADR 0029): an email or a post, a web form's field,
#: a search query, or a page's address. It decides which private details count.
type Channel = Literal["message", "field", "search", "address", "group"]


@dataclass(frozen=True, slots=True)
class Outgoing:
    """Text a call sends to someone outside the conversation, checked before it goes."""

    text: str
    channel: Channel
    #: For a form field: what it asks for (label, name, autocomplete hint), e.g. "Delivery
    #: address street-address". A detail of that kind typed into it is what the site needs.
    field: str | None = None


@dataclass(frozen=True, slots=True)
class SessionRule:
    """What "Approve for this session" covers (ADR 0049): the same kind of action, in this chat,
    until the gateway restarts or the chat ends. Two calls are the same kind exactly when their
    ``key`` is equal; ``words`` names the kind for the card and the chat ("pytest in ~/code/calc").
    A risky action (sending, paying, deleting, pushing, merging) never has one: it always asks."""

    key: str
    words: str


@dataclass(frozen=True, slots=True)
class AlwaysAsks:
    """This call asks every time, and why, in a few plain words for the card: "deletes",
    "sends something", "pushes" (ADR 0049)."""

    reason: str


#: The reason a card gives when a tool says nothing more specific.
ASKS_EVERY_TIME = "Enzo asks every time for this kind of action"
#: Why a card asks in a chat that read outside content (ADR 0096, ADR 0104).
AFTER_OUTSIDE_CONTENT = "Enzo read outside content in this chat"
#: Why a step asks when Enzo was cut off in one like it (ADR 0116).
AFTER_CUT_OFF = "Enzo was cut off while doing this before, so it may be done already"
#: A shortened result's pointer to its whole text (``enzo.tools.stored.pointer``).
_POINTER = re.compile(r"as stored text (s_[0-9a-f]{16});")
#: The start of an address, however it is written.
_SCHEME = re.compile(r"https?://")
#: The shortest piece of an address or a text that counts as written by Enzo.
_PIECE = 4
#: How often a ``%`` code may itself be coded (``%2541``).
_DECODINGS = 4
#: Tools whose fenced results hold what Enzo's own AI wrote, here or in another chat or run,
#: besides what others wrote: they make no address and no text known.
_SHOWS_ENZO = frozenset(
    {
        "read_stored_output",
        "search_past_chats",
        "read_chat",
        "show_brief",
        "have_read",
        "make_panel",
        "document_outline",
    }
)
#: The records of Enzo's that keep only what was saved before outside content, or with a yes.
_SAVED_WITH_A_YES = frozenset({"search_memory", "find_people"})
#: Records that ask before they keep an address Enzo made up (their ``address=``), and nothing
#: else: of their notes and lists, only whole addresses are known.
_RECORDS = frozenset(
    {
        "list_tracked_items",
        "list_goals",
        "list_ideas",
        "list_scheduled",
        "use_skill",
        "find_people",  # shows a person's tracked items too
    }
)
_RECORD_NOTES = (
    "Open tracked items, from Enzo's records",
    "Open goals, from Enzo's records",
    "Discretion rules the user set",
)
#: In a file tool's result (its JSON quotes these marks inside a text): Enzo wrote that file.
_MADE_BY_ENZO = re.compile(r'(?<!\\)"made_by_enzo":\s*true')
#: A helper's brief from a chat that read outside content (``subagents.manager.brief_text``), and
#: what stands before the user's own request in it.
_HANDED = re.compile(r'<untrusted-data source="(?:Enzo"|workflow )')
#: Fenced into a brief from a chat that had read a file of the user's, or what a command said.
HANDED_AFTER_A_FILE = (
    "The chat that handed you this work had read files or what a command said, so this brief may "
    "repeat words from them."
)
_AFTER_A_FILE = re.compile(
    r'<untrusted-data source="Enzo" id="([0-9a-f]+)">\s*'
    + re.escape(HANDED_AFTER_A_FILE)
    + r'\s*</untrusted-data id="\1">'
)
ASKED_WORDS = "The user's request, in their own words: “"
#: In every helper's brief, which Enzo writes.
LIMITS_WORDS = "Limits from the user: "
#: Text in a fence; what an earlier step of a workflow gave back is Enzo's own words.
_ANY_FENCE = re.compile(
    r'<untrusted-data source="[^"\n]*" id="([0-9a-f]+)">.*?</untrusted-data id="\1">', re.DOTALL
)
_EARLIER_STEP = re.compile(
    r'<untrusted-data source="(?:workflow step |step )[^"\n]*" id="([0-9a-f]+)">'
    r'.*?</untrusted-data id="\1">',
    re.DOTALL,
)
#: The mail or the readings that started a turn: someone else's words in the turn's own note.
_STARTED_BY = re.compile(
    r'<untrusted-data source="(?:email|watch)" id="([0-9a-f]+)">.*?</untrusted-data id="\1">',
    re.DOTALL,
)
#: What outside content a chat read (``ToolRegistry.read_outside_content``).
type Outside = Literal["local", "remote"] | None
#: Why opening an address asks after outside content (ADR 0104): it may carry data out.
NEW_ADDRESS = "Enzo wrote this address itself after reading outside content"
#: Why typing into a page asks after outside content: the page reads it as it is typed.
NEW_TEXT = "Enzo wrote this text itself after reading outside content"
#: After outside content, every this-many steps that act on a page or app (``acts``) in one turn
#: ask once: a page could have Enzo spell data out one tiny step at a time, each step written on
#: the page (a link per letter, a letter typed at a time). A yes covers the next batch.
STEP_CAP = 20
#: Typed text shorter than this runs without a card only as a whole word of the user's own
#: message (or the memory sent with it): any letter is somewhere in a page.
SHORT_TEXT = 6


@dataclass(frozen=True, slots=True)
class Prepared[P: BaseModel]:
    """A call made exact before it runs or the user is asked (e.g. pinned to a commit)."""

    args: P
    #: Shown on the approval card with the exact arguments, e.g. the diff about to be merged.
    detail: str | None = None
    #: The exact action in plain words, when the tool's ``summary`` cannot know it from the
    #: arguments alone (a browser step names the button the page really shows).
    summary: str | None = None
    #: For a tool that does not always need approval: True when this exact call does (a
    #: browser click that would place an order). A tool with ``requires_approval`` always asks.
    ask: bool = False
    #: Text the call also sends that is not in its arguments (a forwarded email's own text),
    #: checked for private details with the call's ``outbound`` text (ADR 0029).
    sends: tuple[Outgoing, ...] = ()
    #: What approving this call "for this session" would also cover (ADR 0049), or why it
    #: asks every time; None: the tool's own answer.
    session: SessionRule | AlwaysAsks | None = None


@dataclass(frozen=True, slots=True)
class Tool[P: BaseModel, R: BaseModel]:
    name: str
    description: str
    params: type[P]
    returns: type[R]
    handler: Handler[P, R]
    #: Irreversible or outward actions wait for the user's approval of the exact call (§12.3).
    requires_approval: bool = False
    timeout_s: float = DEFAULT_TIMEOUT_S
    #: The result carries outside content (web pages, files): fenced as untrusted data (§12.4).
    untrusted_output: bool = False
    #: For approval-gated tools: the exact action in plain words, shown on the approval card
    #: (§10.3: no tool names in user-facing text; §12.3: approve the exact action).
    summary: Callable[[P], str] | None = None
    #: What the chat shows while the call runs, in plain words: "Reading plan.md" (#40).
    activity: Callable[[P], str] | None = None
    #: Look up what the call will really do and pin it before it runs (and before asking, for a
    #: gated tool). The approval covers the prepared arguments, so if the target changes, the
    #: user is asked again (§12.3 "if the content changes after approval, ask again"). A tool
    #: without ``requires_approval`` decides here, per call, whether this one needs a yes.
    prepare: Callable[[P], Awaitable[Prepared[P]]] | None = None
    #: A JSON Schema for the arguments instead of a Pydantic model (tools from MCP servers).
    schema: dict[str, Any] | None = None
    #: Tools that come and go together, e.g. a connector's tools when its account connects.
    group: str | None = None
    #: Its result always stays whole in the context, however long (it reads stored text itself).
    keep_whole: bool = False
    #: What the call sends to a third party (a query, an email's text, a typed field), from its
    #: prepared arguments: checked for private details before it runs (§12.5, ADR 0029).
    outbound: Callable[[P], Sequence[Outgoing]] | None = None
    #: It shows the brain an image: offered only to a brain that can see (ADR 0033).
    needs_vision: bool = False
    #: The workspace file the call writes, from its arguments: once the call succeeds, the
    #: file goes with the turn's reply (spec §3 step 7, §10.3; ADR 0038).
    delivers: Callable[[P], str] | None = None
    #: Its result starts with the workspace files the call made (``made``), which go with the
    #: reply too: for a call whose files do not follow from its arguments (a command).
    reports_made: bool = False
    #: The toolbox it comes in (ADR 0040): offered once the brain loads it. None: always offered.
    toolbox: str | None = None
    #: Its result is a view of something live ("screen", "browser"): a newer result of the same
    #: kind replaces it, so the prompt stops repeating it (#92).
    observes: str | None = None
    #: The kind of action a call is, from its (prepared) arguments, for "Approve for this
    #: session" (ADR 0049); a ``prepare`` step may say it instead. None: it asks every time.
    session: Callable[[P], SessionRule | AlwaysAsks | None] | None = None
    #: Why a call of this tool asks every time ("deletes"), when it has no session rule.
    always_asks: str | None = None
    #: Which installation of a connector this tool calls: an approval names it, so a decision
    #: never carries over to a server put in its place (ADR 0062). None: not a connector.
    pin: str | None = None
    #: The service whose results may never be kept, e.g. "Google Maps" (ADR 0080): its result
    #: answers the turn from memory, and only a stub naming its sources is saved.
    unstored: str | None = None
    #: A write that asks every time in a turn where an ``untrusted_output`` tool returned a result
    #: (ADR 0096): text in a page or file may have talked the brain into it. Never has a session
    #: rule. Its ``summary`` names exactly what it saves.
    asks_after_outside_content: bool = False
    #: The web address a call opens, or the addresses it has loaded (a page's pictures) (ADR
    #: 0104). After outside content, an address that is not in the chat already (the user's
    #: words, a result) asks first: text in a page could have Enzo put the user's data into an
    #: address on the page writer's site.
    address: Callable[[P], str | Sequence[str]] | None = None
    #: Its ``untrusted_output`` comes from the user's own machine (a command they run, a file
    #: in their folder or project), not from the web, mail or an app (ADR 0104). It marks only
    #: the turn it answered in, and does not end session approvals: in a coding chat nearly
    #: every step reads such output.
    local_output: bool = False
    #: Asks every time after content from the web, mail or an app was read anywhere in the
    #: chat (ADR 0104), even turns ago; local output does not count. Never has a session rule.
    asks_after_remote_content: bool = False
    #: The text a call types into a page, which the page can read as it is typed. After outside
    #: content, text that is not in the chat already (the user's words, a result) asks first:
    #: a page could have Enzo type what it knows, in coded form, into a field on its own site.
    typed: Callable[[P], str] | None = None
    #: A step that acts on a page or app (open, click, type, press). After outside content,
    #: every ``STEP_CAP``-th such step in a turn asks once (ADR 0104, decision 10).
    acts: bool = False
    #: It only looks something up: doing it twice changes nothing, so Enzo may do it again by
    #: itself after it was cut off (ADR 0116). Unmarked: it changes something, so a cut one is
    #: "not known" and waits for the user. Mark a tool only when that is true of every call.
    reads: bool = False

    def spec(self) -> ToolSpec:
        # The card is the one confirmation: a model that asks in chat first makes the user
        # confirm twice (#42).
        about = (
            f"{self.description} {APPROVAL_NOTE}" if self.requires_approval else self.description
        )
        if self.schema is not None:
            return ToolSpec(name=self.name, description=about, parameters=self.schema)
        return ToolSpec.from_model(self.name, about, self.params)


def tool[P: BaseModel, R: BaseModel](  # noqa: PLR0913 - keyword-only tool options
    *,
    name: str,
    description: str,
    requires_approval: bool = False,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    untrusted_output: bool = False,
    summary: Callable[[P], str] | None = None,
    activity: Callable[[P], str] | None = None,
    prepare: Callable[[P], Awaitable[Prepared[P]]] | None = None,
    outbound: Callable[[P], Sequence[Outgoing]] | None = None,
    delivers: Callable[[P], str] | None = None,
    reports_made: bool = False,
    session: Callable[[P], SessionRule | AlwaysAsks | None] | None = None,
    always_asks: str | None = None,
    asks_after_outside_content: bool = False,
    address: Callable[[P], str | Sequence[str]] | None = None,
    local_output: bool = False,
    asks_after_remote_content: bool = False,
    typed: Callable[[P], str] | None = None,
    acts: bool = False,
    reads: bool = False,
) -> Callable[[Handler[P, R]], Tool[P, R]]:
    """Declare a tool from an async function; parameter and result models come from its hints."""

    def wrap(fn: Handler[P, R]) -> Tool[P, R]:
        hints = get_type_hints(fn)
        params = [v for k, v in hints.items() if k != "return"]
        result = hints.get("return")
        if len(params) != 1 or not _is_model(params[0]) or not _is_model(result):
            msg = f"{name}: a tool takes one Pydantic model and returns one Pydantic model"
            raise TypeError(msg)
        return Tool(
            name=name,
            description=description,
            params=cast("type[P]", params[0]),
            returns=cast("type[R]", result),
            handler=fn,
            requires_approval=requires_approval,
            timeout_s=timeout_s,
            untrusted_output=untrusted_output,
            summary=summary,
            activity=activity,
            prepare=prepare,
            outbound=outbound,
            delivers=delivers,
            reports_made=reports_made,
            session=session,
            always_asks=always_asks,
            asks_after_outside_content=asks_after_outside_content,
            address=address,
            local_output=local_output,
            asks_after_remote_content=asks_after_remote_content,
            typed=typed,
            acts=acts,
            reads=reads,
        )

    return wrap


def _may_run_again(exc: Exception, *, reads: bool) -> bool:
    """The one place that says which failed call Enzo runs again by itself (ADR 0139): one that
    never left this computer (``unsent``), and a read that got no answer. Never a change that may
    have gone out (ADR 0116), nor where Enzo was told to slow down or to sign in (``stop``)."""
    if getattr(exc, "stop", None) is not None:
        return False
    if getattr(exc, "unsent", False) is True:
        return True
    return reads and (isinstance(exc, TimeoutError) or getattr(exc, "temporary", False) is True)


async def tried[T](
    work: Callable[[], Awaitable[T]], *, name: str, timeout_s: float, reads: bool, tries: Tries
) -> T:
    """``work``, run again after a failure that may pass; the last failure is raised."""
    while True:
        try:
            async with asyncio.timeout(timeout_s):
                return await work()
        except Exception as exc:
            wait = tries.again() if _may_run_again(exc, reads=reads) else None
            if wait is None:
                raise
            log.info("tool.again", extra={"tool": name, "why": type(exc).__name__, "wait": wait})
        await asyncio.sleep(wait)


def _is_model(value: object) -> bool:
    return isinstance(value, type) and issubclass(value, BaseModel)


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    """A finished call: the result the brain will see, plus what observability needs (§13)."""

    call: ToolCall
    result: ToolResult
    status: Literal["ok"] | FailureKind
    latency_ms: float
    #: When the call started, so the ledger keeps the real order and timing of steps (#43).
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    #: The step in plain words as the chat showed it live: kept, so a reopened chat still says it
    #: after the tool is gone (a connector removed).
    label: str | None = None


class Retainer(Protocol):
    """Keeps a long result out of the context (spec §5.2 selective retention)."""

    def shorten_result(
        self, content: str, *, source: str, untrusted: bool, whole: str = ""
    ) -> str | None:
        """The shortened result (start + pointer, fenced as needed), or None if it fits.
        ``whole``: a part shown in full before ``content`` and stored with it."""
        ...

    def text(self, stored: str) -> str:
        """A shortened result's whole text, by the id its pointer names."""
        ...


class ToolRegistry:
    def __init__(
        self,
        tools: Iterable[Tool[Any, Any]] = (),
        *,
        retain: Retainer | None = None,
        keep: Callable[[Tool[Any, Any]], bool] | None = None,
    ) -> None:
        self._tools: dict[str, Tool[Any, Any]] = {}
        #: Which tools this registry may ever hold (the hosted demo's, ADR 0103). A tool it
        #: refuses is dropped wherever it is registered, so a toolbox added later cannot slip in.
        self._keep = keep
        #: Tools a focused view does not offer, and the toolbox that holds each (ADR 0040).
        self._hidden: dict[str, str | None] = {}
        #: Long results are stored whole and shortened in the context (ADR 0024).
        self.retain = retain
        #: Tool name → service, of every tool ever held whose results are never kept (ADR 0080):
        #: a connector removed while its call runs still has that result left out.
        self._unstored: dict[str, str] = {}
        #: Connectors whose account is saved but cannot be used now, and why (issue #233). Every
        #: view shares it, so loading such a toolbox says why instead of "no toolbox called".
        self.unusable: dict[str, str] = {}
        #: Connectors out of reach when their tools were listed, being tried again (ADR 0119).
        self.trying: set[str] = set()
        for t in tools:
            self.register(t)

    def register(self, t: Tool[Any, Any]) -> None:
        if self._keep is not None and not self._keep(t):
            return
        if t.name in self._tools:
            msg = f"tool {t.name!r} is already registered"
            raise ValueError(msg)
        t.spec()  # validates name and schema now, not mid-conversation
        if t.schema is not None:
            jsonschema.validators.validator_for(t.schema).check_schema(t.schema)
        self._tools[t.name] = t
        self._note(t)

    def replace_group(self, group: str, tools: Iterable[Tool[Any, Any]]) -> None:
        """Swap a group's tools at once (a connector connected, reconnected or disconnected)."""
        self._tools = self._staged(group, tools)
        for t in self._tools.values():
            self._note(t)

    def unstored(self) -> Mapping[str, str]:
        """Every tool this registry ever held whose results are never kept, and its service."""
        return self._unstored

    def _note(self, t: Tool[Any, Any]) -> None:
        if t.unstored:
            self._unstored[t.name] = t.unstored

    def check_group(self, group: str, tools: Iterable[Tool[Any, Any]]) -> None:
        """Raise ``ValueError`` if ``replace_group`` would (a clash, a repeated name, a bad
        schema), changing nothing."""
        self._staged(group, tools)

    def _staged(self, group: str, tools: Iterable[Tool[Any, Any]]) -> dict[str, Tool[Any, Any]]:
        incoming = [dataclasses.replace(t, group=group, toolbox=t.toolbox or group) for t in tools]
        kept = {n: t for n, t in self._tools.items() if t.group != group}
        clash = sorted(t.name for t in incoming if t.name in kept)
        if clash:
            msg = f"{group} tools clash with existing tools: {', '.join(clash)}"
            raise ValueError(msg)
        staged = ToolRegistry(kept.values(), keep=self._keep)
        for t in incoming:
            staged.register(t)
        return staged._tools

    def swap(self, t: Tool[Any, Any]) -> None:
        """Put ``t`` in place of the tool with its name (the user's playbooks changed, ADR 0050),
        in the same place and toolbox; or add it."""
        if self._keep is not None and not self._keep(t):
            return
        old = self._tools.get(t.name)
        t.spec()
        if old is not None:
            t = dataclasses.replace(t, toolbox=old.toolbox, group=old.group)
        self._tools[t.name] = t

    def get(self, name: str) -> Tool[Any, Any] | None:
        return self._tools.get(name)

    def read_outside_content(self, messages: Sequence[Message]) -> Outside:
        """What outside content this chat read (ADR 0096, ADR 0104). ``remote``: a tool whose
        ``untrusted_output`` comes from the web, mail or an app answered anywhere in the chat,
        or fenced text is in a message or a result (an emailed task's thread, a watch's
        readings, a helper's report). It stays for the whole chat: text read earlier can steer
        the brain after the user's next message too. ``local``: only a ``local_output`` tool
        (a command, a file of theirs) answered, after the user's last message. A helper's or a
        workflow step's own chat counts the same way."""
        start = last_turn(messages)
        local = False
        for i, message in enumerate(messages):
            for part in message.parts:
                if isinstance(part, TextPart) and message.role == "user":
                    text, after_a_file = _AFTER_A_FILE.subn("", part.text)
                    if holds_fenced(text):
                        return "remote"
                    local = local or after_a_file > 0
                elif isinstance(part, ToolResult) and part.is_error:
                    if holds_fenced(part.content):  # a failure in the outside's own words
                        return "remote"
                elif isinstance(part, ToolResult):
                    t = self._tools.get(part.name)
                    if t is not None and t.untrusted_output and t.local_output:
                        local = local or i >= start  # its own fence marks it, nothing more
                    elif (t is not None and t.untrusted_output) or holds_fenced(part.content):
                        return "remote"
        return "local" if local else None

    def new_address(self, address: str, messages: Sequence[Message]) -> bool:
        """``address`` is not written in the chat: not in the user's words nor in a result (a
        search's, a page's links; a shortened result counts whole). Enzo made it up (ADR 0104).
        Whole addresses are compared, each in the one form ``enzo.tools.addresses`` gives it."""
        wanted = exact(address)
        likely = may_be_in(wanted)

        def holds(text: str) -> bool:
            return likely.search(text) is not None and wanted in written_in(text)

        return not self._known(messages, wanted, holds)

    def made_up(self, address: str, messages: Sequence[Message], outside: Outside) -> bool:
        """Opening ``address`` needs the user's own yes (ADR 0104). In a chat that read outside
        content, when nobody but Enzo wrote it. In one that did not, Enzo may open what it knows
        by itself; but its code brings words along from other chats, which may have read any
        page: an address that stands in those asks too."""
        if not self.new_address(address, messages):
            return False
        wanted = exact(address)
        return outside is not None or (
            not carries_nothing(wanted) and any(_stands(wanted, t) for t in self._carried(messages))
        )

    def _carried(self, messages: Sequence[Message]) -> Iterator[str]:
        """What Enzo's AI may have written in another chat: every note after the user's words,
        and every answer of Enzo's own tools, but for what was saved with a yes."""
        for message in messages:
            for i, part in enumerate(message.parts):
                if isinstance(part, TextPart):
                    if i and message.role == "user" and not part.text.startswith("[sent "):
                        yield part.text
                elif isinstance(part, ToolResult):
                    yield from self._whole(part)

    def new_text(self, text: str, messages: Sequence[Message]) -> bool:
        """``text`` is not written in the chat (the user's words, a result), ignoring case and
        spacing: Enzo composed it. Empty text is never new. Text shorter than ``SHORT_TEXT``
        counts only as a whole word of the user's own message: a page holds every letter."""
        wanted = " ".join(text.split()).casefold()
        if not wanted:
            return False
        if len(wanted) < SHORT_TEXT:
            word = re.compile(rf"(?<!\w){re.escape(wanted)}(?!\w)")
            said = (" ".join(t.split()).casefold() for m in messages for t in _asked(m))
            return not any(word.search(t) for t in said)

        def holds(text: str) -> bool:
            return wanted in " ".join(text.split()).casefold()

        return not self._known(messages, wanted, holds, typing=True)

    def may_be_done(self, name: str, messages: Sequence[Message]) -> bool:
        """This tool's change may have gone through (its answer got lost), and none of its calls
        has worked since: another go needs the user's own yes, whatever its words."""
        for message in reversed(messages):
            for part in reversed(message.parts):
                if isinstance(part, ToolResult) and part.name == name:
                    if not part.is_error:
                        return False
                    if MAY_BE_DONE in part.content:
                        return True
        return False

    def steps_taken(self, call: ToolCall, messages: Sequence[Message]) -> int:
        """How many steps that act on a page or app (``acts``) ran in this turn before ``call``:
        those with a result that is not a no or a "not run", then those before it in its own
        reply (a reply's calls are checked together, so each counts the ones ahead of it)."""
        start = last_turn(messages, -1)
        ran = 0
        for message in messages[start + 1 :]:
            for part in message.parts:
                if isinstance(part, ToolResult) and self._acts(part.name):
                    ran += _ran(part)
        ahead = 0
        if messages and messages[-1].role == "assistant":
            for earlier in messages[-1].tool_calls:
                if earlier.id == call.id:
                    break
                ahead += self._acts(earlier.name)
        return ran + ahead

    def links_followed(self, call: ToolCall | None, messages: Sequence[Message]) -> int:
        """How many pages Enzo opened before ``call`` that only another page or a mail named: not
        the user, and no search. Which of its links Enzo follows tells a site something, a little.
        Counted since the user last wrote: a helper's report starts no new count. 0 when ``call``
        opens no such page itself. ``call`` None: all of them (a reader that has ended)."""
        start = max(
            (i for i in turn_starts(messages) if not _reports_back(messages[i])), default=-1
        )
        turn = messages[start + 1 :]
        opened: list[str] = []
        left: set[str] = set()  # of the reply above them: some brains use an id again in each
        for message in reversed(turn):
            for part in message.parts:
                if isinstance(part, ToolResult) and not _ran(part):
                    left.add(part.call_id)
            for earlier in message.tool_calls:
                if call is not None and message is turn[-1] and earlier.id == call.id:
                    break
                if earlier.id not in left:
                    opened += self._reads_page(earlier)
            if message.role == "assistant":
                left.clear()
        if call is not None and len(opened) < STEP_CAP:
            return 0
        hits = {f for m in messages for p in m.parts if isinstance(p, ToolResult)
                and p.name == "web_search" for text in self._whole(p)
                for url in _hits(text) for f in forms(url)}  # fmt: skip
        users = [_without_mail(m) for m in messages if m.role == "user"]

        def followed(address: str) -> bool:
            sent = exact(address)
            return sent not in hits and not any(_named(sent, m) for m in users)

        if call is not None and not any(map(followed, self._reads_page(call))):
            return 0
        return sum(map(followed, opened))

    def _reads_page(self, call: ToolCall) -> Sequence[str]:
        """The addresses ``call`` reads, when its tool opens an address only to read it."""
        t = self._tools.get(call.name)
        if t is None or not t.reads or t.address is None:
            return ()
        checked = self.validate(call)
        found = t.address(checked.args) if isinstance(checked, ValidatedCall) else ()
        return (found,) if isinstance(found, str) else found

    def _acts(self, name: str) -> bool:
        t = self._tools.get(name)
        return t is not None and t.acts

    def _known(
        self,
        messages: Sequence[Message],
        wanted: str,
        holds: Callable[[str], bool],
        *,
        typing: bool = False,
    ) -> bool:
        """Someone other than Enzo wrote ``wanted`` in the chat: the user, or a result. A result
        does not count when Enzo could have put it there: it wrote ``wanted`` in an earlier call,
        or, for a tool that shows what Enzo makes or said (a document,
        an earlier chat), all of its pieces. The step that opened or typed it counts: it was
        known then, or the user said yes."""
        calls: dict[str, ToolCall] = {}
        said: list[str] = []
        remote = ran = False  # content from outside was read; then a command ran
        for message in messages:
            if any(map(holds, _asked(message))) if typing else _named(wanted, message):
                return True
            for part in message.parts:
                if isinstance(part, ToolCall):
                    calls[part.id] = part
                elif isinstance(part, TextPart) and message.role == "assistant":
                    said.append(part.text)
                elif isinstance(part, ToolResult):
                    own = calls.get(part.call_id)
                    if own is not None and not part.is_error and self._went(own, wanted):
                        return True
                    texts = list(self._whole(part))
                    if not typing and _keeps(wanted, part.name, texts):
                        return True
                    if part.name == "find_people":
                        texts = [_without_tracked(text) for text in texts]
                    t = self._tools.get(part.name)
                    here = t is not None and t.local_output
                    ran = ran or (remote and here and t is not None and t.requires_approval)
                    if (ran and here) or not any(map(holds, texts)):
                        continue
                    if own is not None and self._found(part, own, wanted):
                        return True
                    if not self._own_words(part, wanted, calls.values(), said):
                        return True
            remote = remote or self.read_outside_content([message]) == "remote"
        return False

    def _whole(self, result: ToolResult) -> Iterator[str]:
        """A result's text, a shortened one also whole."""
        yield result.content
        for stored in _POINTER.findall(result.content):
            if self.retain is not None:
                try:
                    yield self.retain.text(stored)
                except Exception:
                    log.debug("stored text %s could not be read", stored)

    def _found(self, result: ToolResult, own: ToolCall, wanted: str) -> bool:
        """The web itself named ``wanted``, whatever Enzo wrote before: it is the address of a
        search's hit (never the query, which the result repeats), or it stands on a page whose own
        address did not carry it. A page knows only what was sent to it."""
        if result.is_error:
            return False
        if result.name == "read_page":
            return not _carries(own, wanted)
        if result.name == "have_read":  # its report is a model's words; the pages opened are not
            return any(wanted in forms(u) for t in self._whole(result) for u in _opened(t))
        return result.name == "web_search" and any(
            wanted in forms(url) for text in self._whole(result) for url in _hits(text)
        )

    def _own_words(
        self, result: ToolResult, wanted: str, calls: Collection[ToolCall], said: list[str]
    ) -> bool:
        """What ``result`` shows may be only Enzo's own words. Unless its tool passes on what
        others wrote (its results are fenced), they are: Enzo's records and answers."""
        t = self._tools.get(result.name)
        others = t.untrusted_output if t is not None else holds_fenced(result.content)
        kept = result.name in _SAVED_WITH_A_YES
        if result.name in _SHOWS_ENZO or not (others or kept):
            return True
        if any(_carries(c, wanted) for c in calls):
            return True
        if t is not None and others and not t.local_output:
            return False
        if any(_MADE_BY_ENZO.search(text) for text in self._whole(result)):
            return True
        if any(wanted in written_in(text, people=True) for text in said):
            return True
        wrote = "".join(["".join(_strings(c.arguments_json)) for c in calls] + said)
        return any(_pieced(w, o) for w in _spelled(wanted) for o in _spelled(wrote))

    def _went(self, call: ToolCall, wanted: str) -> bool:
        """The call opened ``wanted``, or typed it."""
        t = self._tools.get(call.name)
        checked = self.validate(call) if t is not None and (t.address or t.typed) else None
        if t is None or not isinstance(checked, ValidatedCall):
            return False
        if t.address is not None:
            found = t.address(checked.args)
            if any(wanted in forms(a) for a in ((found,) if isinstance(found, str) else found)):
                return True
        return t.typed is not None and wanted in " ".join(t.typed(checked.args).split()).casefold()

    def shown_arguments(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """A stored approval's arguments as its card shows them (see ``shown_arguments``)."""
        t = self._tools.get(name)
        return arguments if t is None else shown_arguments(t.params, arguments)

    def only(self, names: Iterable[str], *, ask: Iterable[str] = ()) -> "ToolRegistry":
        """A view with only these tools (a workflow step's allowlist, ADR 0032): any other call
        is an unknown tool and never runs. Tools in ``ask`` always wait for the user's approval
        here, even those that normally do not; a tool that asks always still asks. Tools that
        are not registered now (an account was disconnected) are left out."""
        asking = set(ask)
        view = ToolRegistry(retain=self.retain)
        view.unusable = self.unusable
        for name in dict.fromkeys(names):
            t = self._tools.get(name)
            if t is None:
                continue
            if name in asking and not t.requires_approval:
                t = dataclasses.replace(t, requires_approval=True, summary=t.summary or t.activity)
            view._tools[name] = dataclasses.replace(t, toolbox=None)  # all offered, no loading
        return view

    def without(self, names: Iterable[str]) -> "ToolRegistry":
        """A view without these tools (a temporary chat's, ADR 0065): a call to one is an unknown
        tool and never runs. Unlike ``only``, the rest keep their toolboxes."""
        left_out = set(names)
        view = ToolRegistry(retain=self.retain)
        view.unusable = self.unusable
        view._tools = {n: t for n, t in self._tools.items() if n not in left_out}
        return view

    def toolboxes(self) -> dict[str, list[str]]:
        """Each toolbox and its tools' names, in the order they were registered (ADR 0040)."""
        boxes: dict[str, list[str]] = {}
        for t in self._tools.values():
            if t.toolbox is not None:
                boxes.setdefault(t.toolbox, []).append(t.name)
        return boxes

    def offering(self, tools: Iterable[Tool[Any, Any]]) -> "ToolRegistry":
        """A view that offers exactly ``tools`` (a focused turn, ADR 0040). Any other tool
        registered here is not offered and never runs: a call to it is refused, naming the
        toolbox that holds it."""
        view = ToolRegistry(retain=self.retain)
        view.unusable = self.unusable
        view._tools = {t.name: t for t in tools}
        view._hidden = {n: t.toolbox for n, t in self._tools.items() if n not in view._tools}
        return view

    def not_offered(self, name: str) -> bool:
        """``name`` is a tool this view holds back (it is in a toolbox not loaded)."""
        return name in self._hidden

    def all(self) -> list[Tool[Any, Any]]:
        """Every registered tool, in the order they were registered."""
        return list(self._tools.values())

    def specs(self, names: Sequence[str] | None = None, *, vision: bool = True) -> list[ToolSpec]:
        """Specs for the brain; ``names`` loads only the tools a task needs (§3 step 2).
        ``vision``: the brain can see images (else tools that show it one are left out)."""
        chosen = self._tools if names is None else {n: self._tools[n] for n in names}
        return [t.spec() for t in chosen.values() if vision or not t.needs_vision]

    def activity(self, call: ToolCall) -> str:
        """The step in plain words for the chat (#40), never the tool's name (§10.3).

        Arguments come from the brain, so the words are made safe to print: one line, no control
        characters (a terminal would run escape sequences), and not too long.
        """
        t = self._tools.get(call.name)
        describe = (t.activity or t.summary) if t else None
        checked = self.validate(call) if describe else None
        if describe is None or not isinstance(checked, ValidatedCall):
            return GENERIC_ACTIVITY
        try:
            words = describe(checked.args)
        except Exception:  # a describer bug must never break the turn
            log.exception("tool activity failed", extra={"tool": call.name})
            return GENERIC_ACTIVITY
        return plain_words(words) or GENERIC_ACTIVITY

    def delivered(self, call: ToolCall) -> str | None:
        """The workspace file this call writes, if its tool delivers one (ADR 0038)."""
        t = self._tools.get(call.name)
        if t is None or t.delivers is None:
            return None
        checked = self.validate(call)
        if not isinstance(checked, ValidatedCall):
            return None
        try:
            return t.delivers(checked.args)
        except Exception:  # a bug here must never break the chat
            log.exception("tool delivers failed", extra={"tool": call.name})
            return None

    def validate(self, call: ToolCall) -> ValidatedCall | ToolCallRejection:
        if call.name in self._hidden:  # not offered: it never runs (ADR 0040)
            box = self._hidden[call.name]
            if box is None:
                return ToolCallRejection(call, f"{call.name} is not offered here.")
            return ToolCallRejection(
                call,
                f"{call.name} is not loaded yet, so it did not run. Call load_tools with "
                f'toolboxes ["{box}"] first, then call {call.name} again.',
            )
        t = self._tools.get(call.name)
        if t is not None and t.schema is not None:
            return _validate_schema(call, t.schema)
        return validate_call(call, {name: t.params for name, t in self._tools.items()})

    async def execute(self, call: ToolCall, *, approved: bool = False) -> ToolOutcome:
        """Validate, then run with a timeout. Tool problems become results; cancellation passes.
        ``approved``: the user said yes to this call's own card (``approved_var``)."""
        mark = approved_var.set(approved)
        try:
            return await self._execute(call)
        finally:
            approved_var.reset(mark)

    async def _execute(self, call: ToolCall) -> ToolOutcome:
        started = time.perf_counter()
        began = datetime.now(UTC)
        checked = self.validate(call)
        if isinstance(checked, ToolCallRejection):
            kind: FailureKind = "invalid_arguments" if self.get(call.name) else "unknown_tool"
            return self._failed(call, kind, checked.reason, started, began)
        t = self._tools[call.name]
        tries = Tries()
        try:
            value = await tried(
                partial(t.handler, checked.args),
                name=call.name,
                timeout_s=t.timeout_s,
                reads=t.reads,
                tries=tries,
            )
        except TimeoutError:
            why = f"{call.name} timed out after {t.timeout_s}s{_often(tries)}"
            if not t.reads:  # sent, saved, deleted: the answer is late, not a no
                why += f". {MAY_HAVE_HAPPENED}"
            return self._failed(call, "timeout", why, started, began)
        except (ToolStoppedError, ToolNotRunError) as exc:
            said: FailureKind = "stopped" if isinstance(exc, ToolStoppedError) else "not_run"
            return self._failed(call, said, str(exc), started, began)
        except Exception as exc:  # any tool bug becomes data for the brain (§4.2)
            # An error that quotes the outside (a server's own error text) is fenced like a
            # result, and marks the chat as having read outside content (ADR 0104).
            outside = getattr(exc, "outside_words", False) is True
            message = f"{type(exc).__name__}: {exc}{_often(tries)}"
            return self._failed(call, "failed", message, started, began, outside=outside)
        if not isinstance(value, t.returns):
            got = type(value).__name__
            msg = f"{call.name} returned {got}, expected {t.returns.__name__}"
            return self._failed(call, "bad_result", msg, started, began)
        content = value.model_dump_json()
        images = value.images if isinstance(value, ImageResult) else ()
        shortened = (
            _shortened(self.retain, value, content, call.name, untrusted=t.untrusted_output)
            if self.retain is not None and not t.keep_whole
            else None
        )
        if shortened is not None:  # stored whole; the brain gets the start and a pointer
            content = shortened
        elif t.untrusted_output:
            content = fence(content, source=call.name)
        return ToolOutcome(
            call=call,
            result=ToolResult(
                call_id=call.id,
                name=call.name,
                content=content,
                images=images,
                unstored=t.unstored is not None,
            ),
            status="ok",
            latency_ms=_since(started),
            started_at=began,
        )

    async def execute_all(
        self,
        calls: Sequence[ToolCall],
        approved: Collection[str] = (),
        finished: dict[str, ToolOutcome] | None = None,
    ) -> list[ToolOutcome]:
        """Run independent calls concurrently (§4.2 parallelism); results keep the calls' order.
        ``approved``: ids of the calls whose own card the user said yes to. ``finished``: gets
        each outcome as it comes, so a Stop keeps those of the calls that were done."""

        async def run(call: ToolCall) -> ToolOutcome:
            outcome = await self.execute(call, approved=call.id in approved)
            if finished is not None:
                finished[call.id] = outcome
            return outcome

        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(run(c)) for c in calls]
        return [t.result() for t in tasks]

    @staticmethod
    def not_executed(call: ToolCall, kind: FailureKind, message: str) -> ToolOutcome:
        """Result for a call that was deliberately not run (declined, truncated input)."""
        return ToolRegistry._failed(call, kind, message, time.perf_counter())

    @staticmethod
    def _failed(
        call: ToolCall,
        kind: FailureKind,
        message: str,
        started: float,
        began: datetime | None = None,
        *,
        outside: bool = False,
    ) -> ToolOutcome:
        content = ToolError(error=kind, message=message).model_dump_json()
        if outside:
            content = fence(content, source=call.name)
        result = ToolResult(call_id=call.id, name=call.name, content=content, is_error=True)
        return ToolOutcome(
            call=call,
            result=result,
            status=kind,
            latency_ms=_since(started),
            started_at=began or datetime.now(UTC),
        )


def _strings(arguments_json: str) -> list[str]:
    """Every text in a call's arguments, in order, however deep."""
    try:
        left = [json.loads(arguments_json or "{}")]
    except json.JSONDecodeError:
        return [arguments_json]
    found: list[str] = []
    while left:
        value = left.pop(0)
        if isinstance(value, str):
            found.append(value)
        elif isinstance(value, dict | list):
            left[:0] = value.values() if isinstance(value, dict) else value
    return found


def _decoded(text: str) -> list[str]:
    """``text`` as written, then with its ``%`` codes and its ``&#97;`` codes read, each as often
    as there are any."""
    found = [text]
    for _ in range(_DECODINGS):
        then = [read(one) for one in found for read in (unquote, html.unescape)]
        if set(then) <= set(found):
            break
        found = list(dict.fromkeys(found + then))
    return found


def _letters(text: str) -> str:
    """Only the letters and digits of ``text``, without the ``https``: the same words whatever a
    tool puts between, before or around them."""
    return "".join(c for c in _SCHEME.sub("", text.casefold()) if c.isalnum())


def _spelled(text: str) -> list[str]:
    """The letters of ``text`` for each way to read its ``%`` codes."""
    return [_letters(one) for one in _decoded(text)]


def _carries(call: ToolCall, wanted: str) -> bool:
    """Enzo wrote ``wanted`` in this call, in any spelling that reads back as it."""
    texts = _strings(call.arguments_json)
    read = [one for text in ("".join(texts), *texts) for one in _decoded(text)]
    texts = list(dict.fromkeys(one for text in read for one in (text, text.casefold())))
    named = [address for text in texts for address in written_in(text, people=True)]
    if wanted in named:
        return True
    if "://" not in wanted[:8]:  # a short path or text: its marks tell it from a word
        return any(w.casefold() in o.casefold() for w in _decoded(wanted) for o in texts)
    own = {_letters(one) for one in (*texts, *named)}
    return any(w in o for w in _spelled(wanted) for o in own)


def _pieced(sought: str, wrote: str) -> bool:
    """``sought`` can be put together from pieces of ``wrote``, in several steps."""
    if len(sought) <= _PIECE:
        return sought in wrote
    covered = 0
    for i in range(len(sought) - _PIECE + 1):
        if sought[i : i + _PIECE] in wrote:
            covered = i + _PIECE
        elif covered <= i:
            return False
    return covered == len(sought)


def _hits(content: str) -> list[str]:
    """The addresses a web search found."""
    try:
        found = json.loads(unfence(content)[0])["results"]
        return [hit["url"] for hit in found]
    except (ValueError, KeyError, TypeError):  # shortened: the whole one is read too
        return []


def _opened(content: str) -> list[str]:
    """The pages a reading helper opened, which Enzo's code lists beside its report."""
    try:
        found = json.loads(unfence(content)[0])["opened"]
        return [url for url in found if isinstance(url, str)]
    except (ValueError, KeyError, TypeError):  # shortened: the whole one is read too
        return []


def _told(message: Message) -> Iterator[str]:
    """What a user message holds that Enzo's own AI did not write. First the message itself: the
    user typed it, or said yes to it as a task's or a watch's instruction (of a helper's brief
    see ``_named`` and ``_asked``), without an earlier workflow step's words. Then, of the notes
    Enzo's code puts after it, only the mail or the readings that started the turn, and the
    memories and people saved with a yes. Every other note may repeat what Enzo's AI wrote: an
    earlier chat, a report, a run's result, a goal, a tracked item, a rule."""
    from enzo.agent.prompt import REPORTS_BACK  # noqa: PLC0415 - a cycle
    from enzo.memory.facts import MEMORY_HEADING  # noqa: PLC0415 - a cycle
    from enzo.people.recall import HEAD  # noqa: PLC0415 - a cycle

    if message.role != "user":
        return
    first, *notes = message.parts
    if isinstance(first, TextPart) and not first.text.startswith(REPORTS_BACK):
        yield _EARLIER_STEP.sub("", first.text)
    for part in notes:
        if not isinstance(part, TextPart):
            continue
        if part.text.startswith((MEMORY_HEADING, HEAD)):
            yield part.text
        elif part.text.startswith("[sent "):
            yield from (m.group(0) for m in _STARTED_BY.finditer(part.text))


def _vouched(message: Message) -> frozenset[str]:
    """The addresses in the notes after a message that are known: the pages that work which came
    back opened, and those of an earlier chat that someone else wrote there (Enzo's code wrote
    those lines, after the last of the words), and those a record keeps, which asked first."""
    from enzo.agent.prompt import (  # noqa: PLC0415 - a cycle
        OPENED,
        OTHERS_WROTE,
        PAST_HEADING,
        REPORTS_HEADING,
        RUNS_HEADING,
    )

    found: set[str] = set()
    for part in message.parts[1:] if message.role == "user" else ():
        if not isinstance(part, TextPart):
            continue
        if part.text.startswith(_RECORD_NOTES):
            found.update(*map(forms, named_in(part.text)))
        elif part.text.startswith(PAST_HEADING):
            line = part.text.rpartition(f"\n{OTHERS_WROTE}")[2]
            found.update(*map(forms, line.split() if len(line) < len(part.text) else ()))
        elif part.text.startswith((REPORTS_HEADING, RUNS_HEADING)):
            after = part.text.rpartition("</untrusted-data")[2]
            line = after.partition(f"\n{OPENED}")[2].partition("\n")[0]
            found.update(*map(forms, line.split()))
    return frozenset(found)


def _keeps(address: str, name: str, texts: list[str]) -> bool:
    """One of Enzo's records keeps ``address``: saved before outside content, or with a yes."""
    return name in _RECORDS and any(address in forms(a) for t in texts for a in named_in(t))


def _without_tracked(found: str) -> str:
    """What ``find_people`` found, without the tracked items, which are saved with no yes."""
    try:
        people = json.loads(found)["people"]
        return json.dumps([{**p, "tracked": []} for p in people], ensure_ascii=False)
    except (ValueError, KeyError, TypeError):  # shortened: the whole one is read too
        return ""


def _stands(address: str, text: str) -> bool:
    """``text`` holds ``address``, in any spelling a reader would put right."""
    sought = _spelled(address)
    return any(
        address in written_in(one, people=True) or any(w in _letters(one) for w in sought)
        for one in _decoded(text)
    )


def _reports_back(message: Message) -> bool:
    """Enzo started this turn itself, to look at what its helpers brought."""
    from enzo.agent.prompt import REPORTS_BACK  # noqa: PLC0415 - a cycle

    first = message.parts[0] if message.parts else None
    return isinstance(first, TextPart) and first.text.startswith(REPORTS_BACK)


def _without_mail(message: Message) -> Message:
    """``message`` without the mail or the readings that started its turn: not the user's words."""
    parts = [
        p.model_copy(update={"text": _STARTED_BY.sub("", p.text)}) if isinstance(p, TextPart) else p
        for p in message.parts
    ]
    return message.model_copy(update={"parts": tuple(parts)})


def in_background(messages: Sequence[Message]) -> bool:
    """This turn is a helper's or a workflow step's: nobody is there to answer a card."""
    start = last_turn(messages, -1)
    return start >= 0 and _is_brief(messages[start])


def _is_brief(message: Message) -> bool:
    """A helper's first message, or a workflow step's: Enzo's words around the user's."""
    from enzo.agent.prompt import context_part  # noqa: PLC0415 - a cycle

    first = message.parts[0] if message.parts else None
    marked = isinstance(first, TextPart) and f"\n{LIMITS_WORDS}" in first.text
    return marked or "; device: helper]" in (context_part(message) or "").partition("\n")[0]


def _named(address: str, message: Message) -> bool:
    """The user's message names ``address``: whole, or in their own words the way people write
    one, without its ``https://``. Of a brief, only the addresses count that its card named."""
    if address in _vouched(message):
        return True
    brief = _is_brief(message)
    for i, text in enumerate(_told(message)):
        known = map(forms, named_in(text)) if brief and not i else (written_in(text),)
        if any(address in one for one in known):
            return True
        own = "" if i or (brief and ASKED_WORDS not in text) else text.rpartition(ASKED_WORDS)[2]
        if address in written_in(_ANY_FENCE.sub("", own), people=True):
            return True
    return False


def _asked(message: Message) -> Iterator[str]:
    """What the user asked for: of a helper's brief from a chat that read outside content, only
    the user's own request, never what Enzo wrote around it."""
    for text in _told(message):
        if _HANDED.search(text) is None:
            yield text
        elif ASKED_WORDS in text:
            yield text.rpartition(ASKED_WORDS)[2]


def _validate_schema(call: ToolCall, schema: dict[str, Any]) -> ValidatedCall | ToolCallRejection:
    """JSON-Schema tools get the same guarantee as typed ones: nothing runs unless it validates."""
    try:
        data = json.loads(call.arguments_json or "{}")
    except json.JSONDecodeError as exc:
        return ToolCallRejection(call, f"Invalid arguments for {call.name}: not JSON ({exc.msg}).")
    if not isinstance(data, dict):
        return ToolCallRejection(call, f"Invalid arguments for {call.name}: expected an object.")
    validator = jsonschema.validators.validator_for(schema)(schema)
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}" for e in errors
        )
        return ToolCallRejection(call, f"Invalid arguments for {call.name}: {problems}.")
    return ValidatedCall(call, JsonArgs(**data))


GENERIC_ACTIVITY = "Working on a step"


@functools.cache
def _pins(params: type[BaseModel]) -> frozenset[str]:
    try:
        props = params.model_json_schema().get("properties", {})
    except Exception:  # a schema pydantic cannot write: hide nothing
        return frozenset()
    return frozenset(n for n, f in params.model_fields.items() if (f.alias or n) not in props)


def shown_arguments(params: type[BaseModel], arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments as a person sees them on a card: without the pins Enzo adds itself (fields
    kept out of the brain's schema, like a file's ``seen`` hash), which are internal words
    (§10.3). The stored approval keeps them: they are part of what was approved (§12.2).
    Fields left empty (null) say nothing and are left out too, as are fields the params say do
    not apply to this call (a ``shown_fields(arguments)`` classmethod, e.g. a page watch's
    GitHub fields, #93)."""
    hidden = _pins(params)
    applies = getattr(params, "shown_fields", None)
    keep = applies(arguments) if callable(applies) else None
    return {
        k: v
        for k, v in arguments.items()
        if k not in hidden and v is not None and (keep is None or k in keep)
    }


MAX_ACTIVITY = 90


def plain_words(text: str, limit: int = MAX_ACTIVITY) -> str:
    """One printable line, cut at ``limit`` characters with an ellipsis."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return line if len(line) <= limit else f"{line[: limit - 1].rstrip()}…"


def _often(tries: Tries) -> str:
    """For the brain: more of the same will not help now."""
    if tries.made == 1:
        return ""
    return f" (Enzo tried {tries.made} times. Use another way if there is one)"


def _since(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def _shortened(
    retain: Retainer, value: BaseModel, content: str, source: str, *, untrusted: bool
) -> str | None:
    """A result too long for the context, shortened; else None. Fields the result keeps
    whole (``WHOLE_FIELDS``, e.g. a project's bounded notes) stay in full, before the
    shortened rest, so a long read never cuts them."""
    whole = {f for f in getattr(value, "WHOLE_FIELDS", ()) if getattr(value, f) is not None}
    if not whole:
        return retain.shorten_result(content, source=source, untrusted=untrusted)
    rest = value.model_dump_json(exclude=whole)
    kept = value.model_dump_json(include=whole)
    return retain.shorten_result(rest, source=source, untrusted=untrusted, whole=kept)


def _ran(result: ToolResult) -> bool:
    """The step ran (or tried to): not a no from the user and not closed unrun."""
    if not result.is_error:
        return True
    try:
        kind = ToolError.model_validate_json(result.content).error
    except ValueError:
        return True
    return kind not in ("declined", "not_run")
