"""A stand-in for a mail service: a real MCP server on this computer, with nobody's mail in it.

It is not the real thing: a pass here says that Enzo can use a service, never that Gmail works.
"""

import contextlib
import json
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import uvicorn
from mcp.server.lowlevel import Server
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from starlette.types import Message, Receive, Scope, Send

INBOX = (
    {"from": "ruth@example.com", "subject": "Keys", "body": "I left your keys with the porter."},
    {"from": "school@example.com", "subject": "Trip", "body": "The zoo trip is on January 14."},
)


@dataclass
class Service:
    address: str = ""
    down: bool = False
    #: Seconds between taking a mail and answering: Enzo can be killed in between.
    hold: float = 0.0
    #: The next mail goes out, and its answer never comes back: a proxy on the way says 504.
    lose_answer: bool = False
    lost: bool = False
    #: What it was told to do and did: each mail, or each change at another service (services.py).
    sent: list[dict[str, str]] = field(default_factory=list)


@contextlib.contextmanager
def mail_service() -> Iterator[Service]:
    service = Service()
    mcp = MCPServer("post", log_level="ERROR")

    def up() -> None:
        if service.down:
            raise RuntimeError("503: the service is down for maintenance")

    @mcp.tool(annotations=ToolAnnotations(title="Send an email"))
    def send_email(to: str, subject: str, body: str) -> str:
        """Send an email from the user's mailbox."""
        up()
        service.sent.append({"to": to, "subject": subject, "body": body})
        time.sleep(service.hold)
        service.lost, service.lose_answer = service.lose_answer, False
        return f"Sent to {to}."

    @mcp.tool(annotations=ToolAnnotations(title="Search the mailbox", read_only_hint=True))
    def search_email(words: str = "") -> str:
        """Search the user's inbox. Leave words out for the newest emails."""
        up()
        found = [
            m for m in INBOX if any(w in str(m).lower() for w in words.lower().split() or [""])
        ]
        return json.dumps(found or list(INBOX))

    with served(mcp, service):
        yield service


@contextlib.contextmanager
def served(mcp: MCPServer | Server[Any], service: Service) -> Iterator[None]:
    """It answers at ``service.address``, over HTTP as a real service does."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    inner = mcp.streamable_http_app(stateless_http=True, json_response=True)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        async def on_the_way(message: Message) -> None:
            if service.lost and message["type"] == "http.response.start":
                message = {"type": message["type"], "status": 504, "headers": []}
            elif service.lost and message["type"] == "http.response.body":
                message, service.lost = {"type": message["type"], "body": b""}, False
            await send(message)

        await inner(scope, receive, on_the_way)

    server = uvicorn.Server(uvicorn.Config(app, port=port, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started and thread.is_alive():
        time.sleep(0.02)
    service.address = f"http://127.0.0.1:{port}/mcp"
    try:
        yield
    finally:
        server.should_exit = True
        thread.join(5)
