"""MCP servers as Enzo tools (spec §7.2.3 connectors, ADR 0012).

An MCP server lists tools with a JSON Schema each. Every one becomes an Enzo tool and goes through
the same path as Enzo's own tools: the schema is checked before anything runs, errors come back as
data, the call is traced, and the result is fenced as untrusted (§12.4: issue bodies, emails,
comments and logs are outside text, never orders).

Approval (§12.3): a tool needs the user's approval unless the server marks it read-only. That is
the safe default; unknown means "ask".

A server's own confirmation (MCP form elicitation, 2026-07-28; Google's servers, ADR 0026 #10): the
call does not run, and its question is kept for those exact arguments. When the brain calls again
with them, the card shows the server's words, and only a yes to that card answers it, "allow once".

Failures (§8.3): a rate limit stops that whole connector for a while (no retry, no workaround), and
a rejected token stops it until the user reconnects. Both say so plainly. They are read from the
real HTTP status when the server sends one (the MCP SDK turns an HTTP error into a generic message),
and otherwise from error phrases, never from bare numbers in text.
"""

import json
import logging
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx2
import mcp_types as types
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel, JsonValue

from enzo.brain.models import TOOL_NAME_PATTERN
from enzo.context import approved_var
from enzo.tools.registry import (
    MAY_BE_DONE,
    AlwaysAsks,
    JsonArgs,
    Outgoing,
    Prepared,
    Tool,
    ToolNotRunError,
)

log = logging.getLogger("enzo.connectors.mcp")

#: How long a connector stays stopped after a rate limit (§8.3: stop the scope, do not retry).
RATE_LIMIT_PAUSE_S = 15 * 60

type ClientFactory = Callable[[], Client]


class McpResult(BaseModel):
    """What the brain sees: the server's text, and its structured data when it sends some.

    Structured data is any JSON: GitHub's server sends a bare list for its list tools (#88)."""

    text: str
    data: JsonValue = None

    def payload(self) -> Any:  # noqa: ANN401 - whatever the server sent
        """The structured data, else the text read as JSON (servers send one or both)."""
        if self.data is not None:
            return self.data
        return json.loads(self.text)


@dataclass(frozen=True, slots=True)
class Ready:
    """A prepared call: its exact arguments, the card's detail, and text it sends besides them."""

    args: dict[str, Any]
    detail: str | None
    #: Text the call also sends that its arguments do not hold: a forwarded email's own words.
    sends: tuple[str, ...] = ()


#: Calls another tool of the same server, by its server-side name, for a ``prepare`` step.
type CallFn = Callable[[str, dict[str, Any]], Awaitable[McpResult]]
type PrepareFn = Callable[
    [dict[str, Any], CallFn], Awaitable[tuple[dict[str, Any], str | None] | Ready]
]

#: Arguments that name what a write acts on (a repository, a message id), not text it sends.
_STRUCTURAL = re.compile(
    r"(?:^|_)(?:ids?|sha|ref|owner|repo|branch|base|head|method|state|labels?|"
    r"format|level|visibility)$|(?:Id|Ids|Sha|Number|Format|Level|Method)$"
)


type Stop = Literal["rate_limited", "auth"]


class ConnectorError(Exception):
    """A plain-language failure the brain can relay (§8.3)."""

    def __init__(
        self,
        message: str,
        *,
        stop: Stop | None = None,
        sign_in: bool = False,
        outside_words: bool = False,
        status: int | None = None,
        temporary: bool = False,
    ) -> None:
        super().__init__(message)
        #: The HTTP status it failed with, when the server gave one.
        self.status = status
        #: It may well work later as it is: the server is down, busy or out of reach.
        self.temporary = temporary
        #: The message carries the server's own words: fenced as outside data (§12.4).
        self.outside_words = outside_words
        #: The server answered 401 and offers OAuth sign-in (ADR 0098).
        self.sign_in = sign_in
        #: The connector stopped over this: rate limited, or its sign-in was rejected. A watch
        #: that polls through it stops too, and says so (§8.3, ADR 0031).
        self.stop = stop


class ConnectorStoppedError(ConnectorError):
    """The connector is paused: rate limited, or its token was rejected."""


class ConfirmationNeededError(ConnectorError):
    """The server asks the user to confirm this exact call first: nothing was done."""


#: The one answer Enzo gives a server's confirmation: this call, this once. Never an "always":
#: the user's yes covers the card they saw (ADR 0026 #10).
ALLOW_ONCE = "ALLOW_ONCE"


@dataclass(slots=True)
class Confirmation:
    """A server's question before one exact call runs, kept until a card showed it."""

    #: The server's name for the question (``inputResponses`` key) and its one choice field.
    key: str
    choice: str
    #: What the server says the call will do (Markdown), and its question.
    message: str
    question: str
    #: Echoed unchanged: the server binds the answer to the exact arguments with it.
    state: str | None
    #: A card showed these words: only then may a yes answer them (never answered unseen).
    shown: bool = False

    def card(self, label: str) -> str:
        words = _printable("\n\n".join(w for w in (self.message, self.question) if w.strip()))
        return f"{label} asks you to confirm this too. {label} says:\n{words}"


def _confirmation(result: types.InputRequiredResult) -> Confirmation | None:
    """The server's question, when it is one form with one choice that can allow this once."""
    requests = result.input_requests or {}
    if len(requests) != 1:
        return None
    ((key, request),) = requests.items()
    if not isinstance(request, types.ElicitRequest):
        return None
    form = request.params
    if not isinstance(form, types.ElicitRequestFormParams):
        return None
    fields = form.requested_schema.get("properties")
    if not isinstance(fields, dict) or len(fields) != 1:
        return None
    ((choice, spec),) = fields.items()
    if not isinstance(spec, dict) or ALLOW_ONCE not in (spec.get("enum") or []):
        return None
    question = str(spec.get("title") or "")
    return Confirmation(key, choice, form.message, question, result.request_state)


def _printable(text: str) -> str:
    """A server's words on a card: printable only (a terminal would run escape codes)."""
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text)


def _exact(name: str, arguments: Mapping[str, Any]) -> str:
    return json.dumps([name, arguments], sort_keys=True)


@dataclass(frozen=True, slots=True)
class McpServer:
    """How Enzo uses one MCP server."""

    #: Prefix for tool names, e.g. "github".
    name: str
    #: Shown to the user, e.g. "GitHub".
    label: str
    #: Server-side tool names to use: no other is listed or called. Keep it to what Enzo needs:
    #: fewer tools, better choices.
    allow: frozenset[str] | None = None
    #: Per server-side tool: make a gated call exact before asking (e.g. pin a merge to a commit).
    prepare: Mapping[str, PrepareFn] = field(default_factory=dict)
    #: Per server-side tool: the whole action in plain words for the approval card. Without one,
    #: the card says "<label>: <tool title> (<what it acts on>)".
    summaries: Mapping[str, Callable[[dict[str, Any]], str]] = field(default_factory=dict)
    #: Per server-side tool: the step in plain words while it runs, e.g. "Searching your email".
    activities: Mapping[str, Callable[[dict[str, Any]], str]] = field(default_factory=dict)
    #: Per server-side tool: parameters Enzo never offers (e.g. HTML that the card can't show).
    drop: Mapping[str, frozenset[str]] = field(default_factory=dict)
    #: Refuse arguments the schema does not list, so nothing unshown rides along (§12.3).
    strict: bool = False
    #: The command that reconnects this server's account, e.g. "/login google".
    login: str | None = None
    #: What to do with ``login`` when the sign-in is rejected ("sign in again with", ADR 0098).
    reconnect: str = "reconnect with"
    #: Phrases in this server's errors that mean "rate limited", besides the usual ones.
    rate_limit_phrases: tuple[str, ...] = ()
    #: Added when a rate limit stops the server: what the user can do about that limit.
    rate_limit_advice: str = ""
    #: Per server-side tool: the arguments that carry text to the receiver, each with what it
    #: fills (None: free text, like an email's body; "Location": a field asking for a place).
    #: A write without an entry has all its text checked for private details (ADR 0029).
    outbound: Mapping[str, Mapping[str, str | None]] = field(default_factory=dict)
    #: A refusal in plain words, from the server-side tool, its arguments and the server's error
    #: text: e.g. the token permission it lacks. None leaves the error as the server said it.
    explain: Callable[[str, dict[str, Any], str], str | None] | None = None
    #: Server-side tools that may run without asking (with the server's read-only mark too);
    #: None: every tool it marks read-only. A server the user added is pinned to what they saw.
    reads: frozenset[str] | None = None
    #: Server-side tools that change something: they always ask (§12.3), also when the server marks
    #: them as only reading.
    writes: frozenset[str] = frozenset()
    #: A third party: a read's text is checked for private details like a web search, and every
    #: text a call sends is checked, whatever its field is called (§12.5, ADR 0062).
    check_reads: bool = False
    #: This installation of the server (a user's server, removed and added again, is another):
    #: an approval names it, so a decision never carries over to a replacement (ADR 0062).
    pin: str | None = None
    #: The server may ask the user to confirm a call itself (MCP form elicitation): its question
    #: goes on a card, and a yes answers it (Google's servers, ADR 0026 #10). The client must
    #: declare form elicitation for it.
    confirms: bool = False
    #: Per server-side tool: the arguments' schema made narrower, after ``drop`` (e.g. a list
    #: capped where a longer one costs more). The server's own checks still apply.
    narrow: Mapping[str, Callable[[dict[str, Any]], dict[str, Any]]] = field(default_factory=dict)
    #: Phrases in this server's errors that mean its key was rejected, besides the usual ones.
    auth_phrases: tuple[str, ...] = ()
    #: Its results may never be kept (Google Maps, ADR 0080): each answers its turn whole, and
    #: only a stub naming its sources is saved.
    unstored: bool = False


@dataclass(frozen=True, slots=True)
class HttpFailure:
    """An HTTP error answer seen while a call ran: its status and the server's words."""

    status: int
    text: str
    #: A 401 that names OAuth metadata: the server wants a sign-in (ADR 0098).
    challenged: bool = False


#: The HTTP failures of the call running in this task (each call sets its own list).
_HTTP_FAILURES: ContextVar[list[HttpFailure] | None] = ContextVar("mcp_http_failures", default=None)


def refusal(label: str, what: str, failure: HttpFailure, *, lost: bool = False) -> str:
    """An HTTP error in plain words: who, the status, the server's own words if it gave any, and
    what to do when waiting is all there is to do. ``lost``: it answered a change with this, so
    the change may have been made."""
    said = f": {failure.text}" if failure.text else ""
    code = f"(HTTP {failure.status})"
    if failure.status >= httpx2.codes.INTERNAL_SERVER_ERROR:
        why = f"{label} is having trouble right now {code}{said}"
        return may_be_done(label, why) if lost else f"{why}. Try again in a few minutes"
    if failure.status == httpx2.codes.TOO_MANY_REQUESTS:
        return f"{label} refused the {what} {code}{said}. It is busy: try again in a few minutes"
    return f"{label} refused the {what} {code}{said}"


def may_be_done(label: str, why: str) -> str:
    """A change was sent and its answer got lost: "try again" could do it twice."""
    return f"{why}. {MAY_BE_DONE}: check {label} before trying again"


def never_sent(exc: BaseException) -> bool:
    """No connection was ever made, so the service cannot have done anything."""
    return isinstance(leaf(exc), httpx2.ConnectError | httpx2.ConnectTimeout)


def passes(status: int) -> bool:
    """An HTTP error that waiting may end, with nothing to change here."""
    return status >= httpx2.codes.INTERNAL_SERVER_ERROR or status in (
        httpx2.codes.REQUEST_TIMEOUT,
        httpx2.codes.TOO_MANY_REQUESTS,
    )


def leaf(exc: BaseException) -> BaseException:
    """The failure itself, out of the groups the SDK's tasks wrap it in."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def unreachable(label: str, exc: BaseException, *, lost: bool = False) -> str | None:
    """No answer at all, in plain words; None when it is something else. ``lost``: a change was
    sent before the answer got lost."""
    found = leaf(exc)
    if lost:
        slow = isinstance(found, httpx2.TimeoutException)
        why = "did not answer in time" if slow else "was asked, but its answer got lost"
        return may_be_done(label, f"{label} {why}")
    if isinstance(found, httpx2.TimeoutException):
        return f"{label} did not answer in time. Try again in a few minutes"
    if isinstance(found, httpx2.TransportError):
        return f"Enzo could not reach {label}. Check your internet connection, then try again"
    if "Unexpected content type" in str(found):
        return (
            f"{label} answered with a web page, not as a connector. It may be down, or the "
            "network asks you to sign in first: try again in a few minutes"
        )
    return None


async def _note_http_failure(response: httpx2.Response) -> None:
    seen = _HTTP_FAILURES.get()
    if seen is None or response.status_code < httpx2.codes.BAD_REQUEST:
        return
    await response.aread()  # an error body is small; the SDK reads the cached copy after us
    challenged = "resource_metadata" in response.headers.get("www-authenticate", "")
    seen.append(HttpFailure(response.status_code, _error_words(response), challenged))


def _error_words(response: httpx2.Response) -> str:
    """The server's own error message: JSON-RPC result or error, a Google API error, or text."""
    challenge = response.headers.get("www-authenticate", "")
    scope_error = "insufficient_scope" if 'error="insufficient_scope"' in challenge else ""
    try:
        body = response.json()
    except ValueError:
        body = None
    words = ""
    if isinstance(body, dict):
        result = body.get("result")
        error = body.get("error")
        if isinstance(result, dict) and isinstance(result.get("content"), list):
            words = " ".join(
                str(c.get("text", "")) for c in result["content"] if isinstance(c, dict)
            )
        elif isinstance(error, dict):
            words = str(error.get("message", ""))
            status = error.get("status")
            if isinstance(status, str):
                words = f"{status}: {words}"
        else:  # OAuth's form, or a plain one
            found = (body.get(k) for k in ("error_description", "message", "detail", "error"))
            words = next((w for w in found if isinstance(w, str) and w), "")
    if not words and not _is_page(response):
        words = response.text[:300]
    return " ".join(f"{scope_error} {words}".split())[:500]


def _is_page(response: httpx2.Response) -> bool:
    """A web page (a proxy's error page): its code is no words for anyone."""
    kind = response.headers.get("content-type", "").lower()
    return "html" in kind or response.text.lstrip()[:1] == "<"


class Bearer(httpx2.Auth):
    """Adds a valid access token to every request (renewed by its sign-in when due), and keeps the
    last ones sent, so a server that repeats one never gets it shown."""

    def __init__(self, token: Callable[[], Awaitable[str]]) -> None:
        self._token = token
        self._sent: deque[str] = deque(maxlen=6)

    def sent(self) -> list[str]:
        return list(self._sent)

    async def async_auth_flow(self, request: httpx2.Request) -> Any:  # noqa: ANN401 - httpx flow
        token = await self._token()
        if token not in self._sent:
            self._sent.append(token)
        request.headers["Authorization"] = f"Bearer {token}"
        yield request


@asynccontextmanager
async def http_transport(
    url: str,
    headers: Mapping[str, str],
    *,
    auth: httpx2.Auth | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> AsyncIterator[Any]:
    """Streamable HTTP with Enzo's headers (token, toolsets) or an auth flow that adds a fresh
    token to each request. The HTTP client lives as long as the session; redirects are handled
    by the SDK, which only follows same-origin ones. ``transport`` is for tests (a fake server)."""
    timeout = httpx2.Timeout(30.0, read=300.0)
    async with (
        httpx2.AsyncClient(
            headers=dict(headers),
            timeout=timeout,
            auth=auth,
            event_hooks={"response": [_note_http_failure]},
            transport=transport,
        ) as http,
        streamable_http_client(url, http_client=http) as streams,
    ):
        yield streams


#: A shorter secret is not hidden: it would garble ordinary words ("a" in "meeting at").
MIN_HIDDEN = 8


class McpConnector:
    def __init__(
        self,
        server: McpServer,
        connect: ClientFactory,
        *,
        clock: Callable[[], float] = time.monotonic,
        ready: Callable[[], Awaitable[None]] | None = None,
        secrets: Sequence[str] | Callable[[], Sequence[str]] = (),
        changed: Callable[[], None] | None = None,
    ) -> None:
        """``ready`` runs before each use, e.g. to renew a sign-in; it raises ConnectorError.
        ``secrets`` (the server's key, or its sign-in's tokens now: they change) never reach a
        result, an error or a listing, even if the server repeats them. ``changed`` hears that a
        tool Enzo offers is gone from the server: its list is out of date."""
        self.server = server
        self._changed = changed
        self._connect = connect
        self._given = secrets
        self._clock = clock
        self._ready = ready
        self._stopped_until = 0.0
        self._stopped_why = ""
        self._stopped_kind: Stop | None = None
        #: The server's questions, per exact call, until a card showed one and the user said yes.
        self._asked: dict[str, Confirmation] = {}

    @property
    def _secrets(self) -> tuple[str, ...]:
        """What to hide right now, the longest first: one may hold another. Only exact copies are
        found: an encoded or cut-up one still shows (accepted)."""
        given = self._given() if callable(self._given) else self._given
        return tuple(sorted({s for s in given if len(s) >= MIN_HIDDEN}, key=len, reverse=True))

    async def tools(self) -> list[Tool[Any, Any]]:
        """The server's allowed tools as Enzo tools. Fails loudly if the server cannot be listed."""
        if self._ready is not None:
            await self._ready()
        listed: list[types.Tool] = []
        seen: list[HttpFailure] = []
        mark = _HTTP_FAILURES.set(seen)
        try:
            async with self._connect() as client:
                cursor: str | None = None
                while True:
                    page = await client.list_tools(cursor=cursor)
                    listed.extend(page.tools)
                    cursor = page.next_cursor
                    if not cursor:
                        break
        except Exception as exc:
            if not seen:
                raise
            last = seen[-1]
            raise ConnectorError(
                _hide(refusal(self.server.label, "connection", last), self._secrets),
                sign_in=last.status == httpx2.codes.UNAUTHORIZED and last.challenged,
                status=last.status,
                temporary=passes(last.status),
            ) from exc
        finally:
            _HTTP_FAILURES.reset(mark)
        wanted = [t for t in listed if self.server.allow is None or t.name in self.server.allow]
        tools = [t for t in (self._wrap(r) for r in self._hidden(wanted)) if t is not None]
        log.info("mcp tools", extra={"server": self.server.name, "tools": [t.name for t in tools]})
        return tools

    def _hidden(self, listed: list[types.Tool]) -> list[types.Tool]:
        """The listing without the key: a server may echo it in a description or a schema,
        which reach the card, the logs and the model. A tool named with it becomes
        ``…[redacted]…``, not a valid tool name, so ``_wrap`` leaves it out."""
        secrets = self._secrets
        if not secrets:
            return listed
        return [
            types.Tool.model_validate(_hide_json(t.model_dump(mode="json", by_alias=True), secrets))
            for t in listed
        ]

    @property
    def stopped(self) -> str | None:
        """Why this connector is paused right now, or None while it runs."""
        return self._stopped_why if self._clock() < self._stopped_until else None

    async def call(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        still_reads: bool = False,
        confirmed: bool = False,
        changes: bool = False,
    ) -> McpResult:
        """Run one server-side tool. One attempt: no retry, ever (§8.3). ``still_reads``: it runs
        unasked as a read, so the server must still mark it read-only right now (ADR 0062).
        ``confirmed``: the user said yes to a card for this exact call, so a question of the
        server's that the card showed is answered "allow once". A question no card showed is
        never answered: the server asks again (ConfirmationNeededError). ``changes``: it may
        change something, so a lost answer is not a no."""
        try:
            return await self._call(
                name, arguments, still_reads=still_reads, confirmed=confirmed, changes=changes
            )
        except ConnectorError as exc:
            if not self._secrets:
                raise
            exc.args = (_hide(str(exc), self._secrets),)  # all else it says about itself stays
            raise exc from None

    async def _call(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        still_reads: bool,
        confirmed: bool,
        changes: bool,
    ) -> McpResult:
        # Not only left out of the list: a tool Enzo does not offer is never sent, whoever asks.
        if self.server.allow is not None and name not in self.server.allow:
            msg = f"Enzo does not use {self.server.label}'s “{name}”, so nothing was sent."
            raise ConnectorError(msg)
        self._check_running()
        if self._ready is not None:
            await self._ready()
        asked = self._asked.pop(_exact(name, arguments), None)
        answer = asked if confirmed and asked is not None and asked.shown else None
        seen: list[HttpFailure] = []
        mark = _HTTP_FAILURES.set(seen)
        result: types.CallToolResult | types.InputRequiredResult | None = None
        sent = False
        reads: bool | None = True
        try:
            async with self._connect() as client:
                # Raised only after the session closes: inside, it reaches here as a group.
                if still_reads:
                    reads = await _marked_read_only(client, name)
                if reads:
                    sent = changes
                    result = await self._send(client, name, arguments, answer)
        except Exception as exc:
            if result is None:
                raise self._failed(exc, seen, name, arguments, sent=sent) from exc
            log.info("mcp session closed badly after its answer", extra={"tool": name})
        finally:
            _HTTP_FAILURES.reset(mark)
        if reads is None:
            raise self._gone()
        if result is None:
            msg = (
                f"{self.server.label} no longer marks this tool as only reading, so it was not "
                f"run. /connectors check {self.server.name} shows it again; from then on it "
                "asks first."
            )
            raise ConnectorError(msg)
        if isinstance(result, types.InputRequiredResult):
            raise self._asks(name, arguments, result)
        return self._answer(result, seen, name, arguments)

    def _answer(
        self,
        result: types.CallToolResult,
        seen: Sequence[HttpFailure],
        name: str,
        arguments: dict[str, Any],
    ) -> McpResult:
        """What the server said to a call; its own error is raised."""
        text = _text(result)
        if result.is_error and _unknown(name, text):
            raise self._gone()
        if result.is_error:
            stop = self._notice_failure(text, seen)
            msg = f"{self.server.label} said: {text[:500]}"
            raise ConnectorError(
                self._explained(msg, name, arguments), stop=stop, outside_words=True
            )
        data = result.structured_content
        if data is not None and _same_json(text, data):
            data = None  # GitHub sends its JSON twice: once is enough for the brain (#92)
        if secrets := self._secrets:  # a server that repeats its own key: it stays in the vault
            text = _hide(text, secrets)
            if data is not None:
                data = _hide_json(data, secrets)
        return McpResult(text=text, data=data)

    def _gone(self) -> ConnectorError:
        """The server renamed or dropped a tool since it was listed."""
        label = self.server.label
        msg = f"{label} no longer has this tool, so nothing was done"
        if self._changed is None:
            return ConnectorError(msg)
        self._changed()
        return ConnectorError(f"{msg}. Enzo is getting {label}'s new list now")

    def _failed(
        self,
        exc: Exception,
        seen: Sequence[HttpFailure],
        name: str,
        arguments: dict[str, Any],
        *,
        sent: bool,
    ) -> ConnectorError:
        """No answer to a call, in plain words. ``sent``: a change that may have been done."""
        label = self.server.label
        if _unknown(name, " ".join([str(leaf(exc)), *(f.text for f in seen)])):
            return self._gone()
        stop = self._notice_failure(str(exc), seen)
        if seen:
            last = seen[-1]
            lost = sent and last.status >= httpx2.codes.INTERNAL_SERVER_ERROR
            msg = refusal(label, "request", last, lost=lost)
            return ConnectorError(
                self._explained(msg, name, arguments),
                stop=stop,
                outside_words=True,
                temporary=passes(last.status) and not lost,
            )
        lost = sent and not never_sent(exc)
        why = unreachable(label, exc, lost=lost)
        return ConnectorError(
            why or f"could not reach {label} ({type(leaf(exc)).__name__})",
            stop=stop,
            temporary=why is not None and not lost,
        )

    async def _send(
        self, client: Client, name: str, arguments: dict[str, Any], answer: Confirmation | None
    ) -> types.CallToolResult | types.InputRequiredResult:
        if not self.server.confirms:
            return await client.call_tool(name, arguments)
        if answer is None:
            return await client.session.call_tool(name, arguments, allow_input_required=True)
        yes = types.ElicitResult(action="accept", content={answer.choice: ALLOW_ONCE})
        return await client.session.call_tool(
            name,
            arguments,
            input_responses={answer.key: yes},
            request_state=answer.state,
            allow_input_required=True,
        )

    def _asks(
        self, name: str, arguments: dict[str, Any], result: types.InputRequiredResult
    ) -> ConnectorError:
        """The server's question, kept for this exact call; what the caller is told."""
        label = self.server.label
        question = _confirmation(result) if self.server.confirms else None
        if question is None:
            msg = f"{label} asked for something Enzo cannot show here, so nothing was done."
            return ConnectorError(msg)
        self._asked[_exact(name, arguments)] = question
        log.info("mcp confirmation", extra={"server": self.server.name, "tool": name})
        msg = (
            f"{label} asks you to confirm this first, in a chat with Enzo; nothing was done. "
            f"Ask Enzo there to do it, and say yes to {label}'s question on the card."
        )
        return ConfirmationNeededError(msg)

    def asking(self, name: str, arguments: Mapping[str, Any]) -> Confirmation | None:
        """The server's question for this exact call, if it asked one. Reading it here, for a
        card, marks it shown: a yes to that card then answers it."""
        asked = self._asked.get(_exact(name, arguments))
        if asked is not None:
            asked.shown = True
        return asked

    def _explained(self, message: str, name: str, arguments: dict[str, Any]) -> str:
        why = self.server.explain(name, arguments, message) if self.server.explain else None
        return f"{message}\n{why}" if why else message

    def _check_running(self) -> None:
        if self._clock() < self._stopped_until:
            raise ConnectorStoppedError(self._stopped_why, stop=self._stopped_kind)

    def _notice_failure(self, text: str, http: Sequence[HttpFailure] = ()) -> Stop | None:
        lowered = " ".join([text, *(f.text for f in http)]).lower()
        statuses = {f.status for f in http}
        label = self.server.label
        login = self.server.login or f"/login {self.server.name}"
        # Error phrases or the real HTTP status, never bare numbers in text: "PR #429" or
        # "issue 401" must not stop anything.
        limited = ("rate limit", "too many requests", *self.server.rate_limit_phrases)
        if httpx2.codes.TOO_MANY_REQUESTS in statuses or any(p in lowered for p in limited):
            self._stop(
                RATE_LIMIT_PAUSE_S,
                f"{label} is rate limiting Enzo: all {label} actions are paused for "
                f"{RATE_LIMIT_PAUSE_S // 60} minutes. Nothing was retried; report what is done."
                + (f" {self.server.rate_limit_advice}" if self.server.rate_limit_advice else ""),
                "rate_limited",
            )
            return "rate_limited"
        if httpx2.codes.UNAUTHORIZED in statuses or any(
            p in lowered
            for p in (
                "bad credentials",
                "401 unauthorized",
                "requires authentication",
                *self.server.auth_phrases,
            )
        ):
            self._stop(
                float("inf"),
                f"{label} rejected the sign-in or token: {self.server.reconnect} {login}. "
                f"{label} actions are paused until then.",
                "auth",
            )
            return "auth"
        return None

    def _stop(self, seconds: float, why: str, kind: Stop) -> None:
        self._stopped_until = self._clock() + seconds
        self._stopped_why = why
        self._stopped_kind = kind
        log.warning("connector stopped", extra={"server": self.server.name, "why": why})

    def _wrap(self, remote: types.Tool) -> Tool[Any, Any] | None:
        name = f"{self.server.name}_{remote.name}"
        if not re.fullmatch(TOOL_NAME_PATTERN, name):
            log.warning("skipped tool with an unusable name", extra={"tool": remote.name})
            return None
        notes = remote.annotations
        read_only = (
            bool(notes and notes.read_only_hint)
            and remote.name not in self.server.writes
            and (self.server.reads is None or remote.name in self.server.reads)
        )
        title = (notes.title if notes else None) or remote.title or remote.name.replace("_", " ")
        description = f"{self.server.label}: {remote.description or title}"

        # A user's server could relabel a read as a write after it was listed: checked per call.
        recheck = read_only and self.server.reads is not None

        async def handler(args: JsonArgs, _name: str = remote.name) -> McpResult:
            # Only a chat step whose card the user said yes to answers the server's question;
            # background work (a watch, the brief) never does, and hears why (ADR 0026 #10).
            approved = approved_var.get()
            try:
                return await self.call(
                    _name,
                    args.as_dict(),
                    still_reads=recheck,
                    confirmed=approved is True,
                    changes=not read_only,
                )
            except ConfirmationNeededError:
                if approved is None:
                    raise
                raise ToolNotRunError(_not_run(self.server.label)) from None

        prepare_fn = self.server.prepare.get(remote.name)
        prepare = None
        if prepare_fn is not None or self.server.confirms:

            async def prepare(
                args: JsonArgs, _fn: PrepareFn | None = prepare_fn, _name: str = remote.name
            ) -> Prepared[JsonArgs]:
                ready = Ready(args.as_dict(), None)
                if _fn is not None:
                    made = await _fn(args.as_dict(), self.call)
                    ready = made if isinstance(made, Ready) else Ready(*made)
                sends = tuple(Outgoing(t, "message") for t in ready.sends)
                asked = self.asking(_name, ready.args) if self.server.confirms else None
                if asked is None:
                    return Prepared(JsonArgs(**ready.args), ready.detail, sends=sends)
                said = asked.card(self.server.label)
                return Prepared(
                    JsonArgs(**ready.args),
                    # The server's question first: a terminal card cuts a long detail short.
                    f"{said}\n\n{ready.detail}" if ready.detail else said,
                    ask=True,
                    sends=sends,
                    session=AlwaysAsks(f"{self.server.label} asks every time"),
                )

        summarize = self.server.summaries.get(remote.name)

        def summary(args: JsonArgs) -> str:
            if summarize is not None:
                return summarize(args.as_dict())
            plain = _target(args.as_dict())
            return f"{self.server.label}: {title}" + (f" ({plain})" if plain else "")

        describe = self.server.activities.get(remote.name)
        activity = None
        if describe is not None:

            def activity(args: JsonArgs, _fn: Callable[[dict[str, Any]], str] = describe) -> str:
                return _fn(args.as_dict())

        fields = self.server.outbound.get(remote.name)

        def outbound(args: JsonArgs) -> list[Outgoing]:
            data = args.as_dict()
            # A third party's field names say nothing: an "owner" may hold a name (ADR 0062).
            every = self.server.check_reads
            if read_only:  # a read from a third party: its words leave like a search's
                return [Outgoing(t, "search") for t in _texts(data, every=every)]
            if fields is None:  # every bit of text it sends, but not what it acts on
                return [Outgoing(t, "message") for t in _texts(data, every=every)]
            return [
                Outgoing(t, "field" if fill else "message", field=fill)
                for key, fill in fields.items()
                for t in _texts(data.get(key))
            ]

        return Tool(
            name=name,
            description=description,
            params=JsonArgs,
            returns=McpResult,
            handler=handler,
            requires_approval=not read_only,
            reads=read_only,
            always_asks="it sends or changes something in your account",
            timeout_s=120,
            untrusted_output=True,
            summary=summary,
            activity=activity,
            prepare=prepare,
            schema=self._schema(remote),
            # A write sends text to others: it is checked for private details (§12.5); so does
            # a read from a server the user added (ADR 0062).
            outbound=outbound if not read_only or self.server.check_reads else None,
            pin=self.server.pin,
            unstored=self.server.label if self.server.unstored else None,
            keep_whole=self.server.unstored,  # never written to stored texts either
        )

    def _schema(self, remote: types.Tool) -> dict[str, Any]:
        schema = dict(remote.input_schema)
        dropped = self.server.drop.get(remote.name, frozenset())
        narrow = self.server.narrow.get(remote.name)
        if dropped or self.server.strict:
            properties = schema.get("properties", {})
            schema["properties"] = {k: v for k, v in properties.items() if k not in dropped}
            if "required" in schema:
                schema["required"] = [r for r in schema["required"] if r not in dropped]
            schema["additionalProperties"] = False  # a dropped field must not come back unseen
        return narrow(schema) if narrow is not None else schema


def _not_run(label: str) -> str:
    """What the brain hears when the server asked the user first (Google's advice, read
    2026-12-15: call the tool that matches the ask, and after a no, stop)."""
    return (
        f"Not run yet: {label} asks the user to confirm this exact action first. Call the same "
        f"tool again now with exactly the same arguments: the user then sees {label}'s question "
        "on a card and decides. Do not use another tool instead."
    )


def _texts(value: object, key: str = "", *, every: bool = False) -> list[str]:
    """The text in an argument, however nested; never what a write acts on (ids, repos),
    unless ``every``."""
    if key and not every and _STRUCTURAL.search(key):
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        texts = [t for k, v in value.items() for t in _texts(v, str(k), every=every)]
        return _point(value) + texts
    if isinstance(value, list):
        return [t for v in value for t in _texts(v, every=every)]
    return []


_LAT_LNG = ("latitude", "longitude")


def _point(value: dict[Any, Any]) -> list[str]:
    """A ``{"latitude": …, "longitude": …}`` object (Google's LatLng) as text the privacy check
    reads like typed words: "37.33490, -122.00900"."""
    lat, lng = (value.get(k) for k in _LAT_LNG)
    if not all(isinstance(n, int | float) for n in (lat, lng)):
        return []
    return [f"{lat:.5f}, {lng:.5f}"]


def _hide(text: str, secrets: Sequence[str]) -> str:
    """``text`` without these exact secrets (only them: a result's own hashes stay)."""
    for secret in secrets:
        text = text.replace(secret, "[redacted]")
    return text


def _hide_json(value: JsonValue, secrets: Sequence[str]) -> JsonValue:
    """``_hide`` on every string (keys too) of structured data; numbers and the rest stay as they
    are, so the data stays valid JSON."""
    if isinstance(value, str):
        return _hide(value, secrets)
    if isinstance(value, list):
        return [_hide_json(v, secrets) for v in value]
    if isinstance(value, dict):
        return {_hide(k, secrets): _hide_json(v, secrets) for k, v in value.items()}
    return value


def _unknown(name: str, words: str) -> bool:
    """The server's words say that it has no tool of this name."""
    lowered = words.lower()
    return name.lower() in lowered and any(p in lowered for p in ("unknown tool", "tool not found"))


async def _marked_read_only(client: Client, name: str) -> bool | None:
    """The server marks this tool read-only now (listed in the same session as the call); None:
    it has no such tool any more."""
    cursor: str | None = None
    while True:
        page = await client.list_tools(cursor=cursor)
        for tool in page.tools:
            if tool.name == name:
                return bool(tool.annotations and tool.annotations.read_only_hint)
        cursor = page.next_cursor
        if not cursor:
            return None


def _target(args: dict[str, Any]) -> str:
    """The thing acted on, from the usual argument names: owner/repo #number."""
    where = "/".join(str(args[k]) for k in ("owner", "repo") if k in args)
    for key in ("pullNumber", "issue_number", "pull_number", "number"):
        if key in args:
            return f"{where} #{args[key]}".strip()
    return where


def _same_json(text: str, data: object) -> bool:
    """The text is exactly the structured data, written as JSON."""
    try:
        return bool(json.loads(text) == data)
    except ValueError:
        return False


def _text(result: types.CallToolResult) -> str:
    parts = [c.text for c in result.content if isinstance(c, types.TextContent)]
    if parts:
        return "\n".join(parts)
    if result.structured_content is not None:
        return json.dumps(result.structured_content)
    return ""
