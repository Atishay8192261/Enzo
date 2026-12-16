"""``enzo ask``: one message from a shell, a script or another agent (EZ-14, ADR 0075).

It talks to the gateway like the apps do: a chat (new, named, or the last one), one turn, its
events read as they stream. Nothing is ever approved from here: a step that needs a yes waits
for its card in the apps, and session approvals given there do not cover these runs (the
gateway knows them by their device, ``cli-ask``).
"""

import contextlib
import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, TextIO
from uuid import UUID

import httpx2

#: The device ``enzo ask`` sends: the service never applies session approvals to its turns.
ASK_DEVICE = "cli-ask"

#: Text piped in on stdin, at most (bytes): larger input is refused, never cut silently.
MAX_PIPED = 100 * 1024

type Status = Literal[
    "done", "waiting_for_approval", "not_connected", "stopped", "rate_limited", "failed"
]

#: Exit codes for scripts: 0 done, 2 no account, 3 waiting for a yes, 4 stopped or rate
#: limited, 1 anything else.
EXIT: dict[Status, int] = {
    "done": 0,
    "failed": 1,
    "not_connected": 2,
    "waiting_for_approval": 3,
    "stopped": 4,
    "rate_limited": 4,
}


class AskError(Exception):
    """The message never reached a reply: said in plain words, exit code 1."""


@dataclass
class Asked:
    """What ``--json`` prints."""

    reply: str
    chat_id: str | None
    model: str | None
    cost_usd: float | None
    status: Status
    #: The approval cards waiting in the apps (their summaries).
    approvals: list[str] = field(default_factory=list)
    plan: bool = False
    files: list[dict[str, Any]] = field(default_factory=list)
    #: Prices the reply gave that nothing Enzo read holds (spec §14, ADR 0079).
    unchecked: list[str] = field(default_factory=list)
    #: Where results Enzo never keeps came from (service, title, url; ADR 0080).
    sources: list[dict[str, Any]] = field(default_factory=list)

    def json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)


def unchecked_words(prices: list[str]) -> str:
    """The line under a reply, as the apps say it (``uncheckedWords`` in ``@enzo/chat``)."""
    them = "it" if len(prices) == 1 else "them"
    return f"Not checked live: {', '.join(prices)}. Ask Enzo to check before you rely on {them}."


def source_lines(sources: list[dict[str, Any]]) -> list[str]:
    """One line per source, the service named first, as Google Maps asks (ADR 0080)."""
    return [f"{s.get('service')}: {s.get('title')} {s.get('url')}" for s in sources]


def message_of(words: str, piped: bytes | None) -> str:
    """The message: the words, then what was piped in (``cat notes.txt | enzo ask …``)."""
    if piped is not None and len(piped) > MAX_PIPED:
        msg = f"What you piped in is over {MAX_PIPED // 1024} KB. Send a shorter part."
        raise AskError(msg)
    try:
        text = piped.decode() if piped else ""
    except UnicodeDecodeError as exc:
        msg = "What you piped in isn't text (UTF-8). Send text, or save it in your Enzo folder."
        raise AskError(msg) from exc
    words = words.strip()
    if not text.strip():
        if not words:
            msg = 'Say what to ask, e.g. enzo ask "what is on my calendar tomorrow?"'
            raise AskError(msg)
        return words
    return f"{words}\n\nPiped in:\n{text}" if words else text


def chat_for(http: httpx2.Client, chat: str | None = None, *, last: bool = False) -> str:
    """The chat to send to: the one named, the last one used, or a new one."""
    if chat is not None:
        try:
            return str(UUID(chat))
        except ValueError as exc:
            msg = "Pass a chat ID from a previous enzo ask --json result."
            raise AskError(msg) from exc
    return _last_chat(http) if last else _new_chat(http)


def ask(
    http: httpx2.Client,
    chat_id: str,
    message: str,
    *,
    timezone: str | None = None,
    out: TextIO | None = None,
) -> Asked:
    """Send the message and read the gateway's final reply and approval events."""
    body = {"message": message, "timezone": timezone, "device": ASK_DEVICE}
    approvals: list[str] = []
    with http.stream("POST", f"/conversations/{chat_id}/turns", json=body) as response:
        if response.status_code != 200:
            response.read()
            raise AskError(_refused(response, chat_id))
        try:
            for event, data in _events(response.iter_lines()):
                if event == "approval_needed":
                    approvals.append(str(data.get("summary") or "Review the action in the chat."))
                elif event == "error":
                    raise AskError(str(data.get("message") or "The reply failed."))
                elif event == "done":
                    status = status_of(data)
                    reply = str(data.get("text") or "")
                    if out is not None and status == "done" and reply:
                        out.write(f"{reply}\n")
                        out.flush()
                    return Asked(
                        reply=reply,
                        chat_id=chat_id,
                        model=data.get("model"),
                        cost_usd=data.get("cost_usd"),
                        status=status,
                        approvals=approvals,
                        plan=data.get("plan") is True,
                        files=data.get("files") or [],
                        unchecked=data.get("unchecked") or [],
                        sources=data.get("sources") or [],
                    )
        except KeyboardInterrupt:
            with contextlib.suppress(httpx2.HTTPError):
                http.post(f"/conversations/{chat_id}/stop", timeout=3.0)
            raise
    msg = "The reply ended early (the connection to Enzo closed). Try again."
    raise AskError(msg)


def status_of(done: dict[str, Any]) -> Status:
    match done.get("stop"), done.get("failure"):
        case "final_answer", _:
            return "done"
        case "approval_pending", _:
            return "waiting_for_approval"
        case "cancelled", _:
            return "stopped"
        case "brain_failure", "not_connected" | "auth":
            return "not_connected"
        case "brain_failure", "rate_limit":
            return "rate_limited"
        case _:
            return "failed"


def _new_chat(http: httpx2.Client) -> str:
    response = http.post("/conversations", json={})
    if response.status_code != 201:
        raise AskError(f"Enzo couldn't start a chat: {_detail(response)}")
    return str(response.json()["id"])


def _last_chat(http: httpx2.Client) -> str:
    response = http.get("/conversations/last")
    if response.status_code == 404:
        msg = "There's no chat to continue yet. Ask without -c to start one."
        raise AskError(msg)
    if response.status_code != 200:
        raise AskError(f"Enzo couldn't find your last chat: {_detail(response)}")
    return str(response.json()["id"])


def _refused(response: httpx2.Response, chat_id: str) -> str:
    if response.status_code == 404:
        return f"There's no chat {chat_id}."
    if response.status_code == 409:
        return "That chat is busy with another reply. Try again when it ends."
    return f"Enzo refused the message: {_detail(response)}"


def _detail(response: httpx2.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    return str(detail) if isinstance(detail, str) else f"HTTP {response.status_code}"


def _events(lines: Iterator[str]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Server-sent events: ``event:`` and ``data:`` lines, a blank line ends each one."""
    event, data = "message", list[str]()
    for line in lines:
        if not line:
            if data:
                yield event, json.loads("\n".join(data))
            event, data = "message", []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
    if data:
        yield event, json.loads("\n".join(data))
