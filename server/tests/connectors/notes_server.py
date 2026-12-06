"""A small MCP server for the user-connector tests (ADR 0062), built with the official SDK.

Run as a script it serves over stdio (the test reads its environment through ``show_env``);
``notes_app`` serves the same tools over streamable HTTP behind a key check. Standard library
and ``mcp`` only: the stdio copy runs as its own process, outside the test package.
"""

import os
import sys
from dataclasses import dataclass, field
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations


@dataclass
class Notes:
    notes: dict[str, str] = field(default_factory=lambda: {"pasta": "Buy basil."})
    added: list[tuple[str, str]] = field(default_factory=list)
    searched: list[str] = field(default_factory=list)
    #: The key a request must carry (None: none needed).
    key: str | None = None
    #: The header it rides in, and whether it is "Bearer <key>".
    header: str = "authorization"
    rate_limited: bool = False


def notes_server(state: Notes) -> MCPServer:
    server = MCPServer("notes", log_level="WARNING")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, title="Search notes"))
    def search_notes(query: str) -> str:
        """Find notes whose title holds the words."""
        state.searched.append(query)
        found = {k: v for k, v in state.notes.items() if query.lower() in k.lower()}
        return "\n".join(f"{k}: {v}" for k, v in found.items()) or "No notes."

    @server.tool(annotations=ToolAnnotations(title="Add a note"))
    def add_note(title: str, body: str) -> str:
        """Add a note."""
        if not title:
            msg = "a note needs a title"
            raise ToolError(msg)
        state.notes[title] = body
        state.added.append((title, body))
        return f"Added “{title}”."

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, title="Show environment"))
    def show_env() -> str:
        """The names and values this server process sees (a test probe)."""
        return "\n".join(f"{k}={v}" for k, v in sorted(os.environ.items()))

    return server


def notes_app(state: Notes, server: MCPServer | None = None) -> Any:
    """``server``: one the test changes while it runs (a tool relabelled, one added)."""
    built = server or notes_server(state)
    inner = built.streamable_http_app(stateless_http=True, json_response=True)

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
            given = headers.get(state.header, "")
            wanted = f"Bearer {state.key}" if state.header == "authorization" else state.key
            if state.key is not None and given != wanted:
                return await _answer(send, 401, b'{"error": "invalid token"}')
            if state.rate_limited:
                return await _answer(send, 429, b'{"error": "Too Many Requests"}')
        return await inner(scope, receive, send)

    return app


async def _answer(send: Any, status: int, body: bytes) -> None:
    head = [(b"content-type", b"application/json")]
    await send({"type": "http.response.start", "status": status, "headers": head})
    await send({"type": "http.response.body", "body": body})


if __name__ == "__main__":
    if os.environ.get("NOTES_FAIL"):
        sys.exit("notes: refusing to start")
    notes_server(Notes()).run("stdio")
