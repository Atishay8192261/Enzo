"""An in-process fake of Google's Maps MCP server: its six tools with Google's own input and output
schemas (``maps_tools.json``, listed live 2026-12-15; descriptions cut to their first line).

``search_places`` answers with one place and its ``attribution``, as structured content (Google
sends it) and the same JSON as text. With ``bad_key`` set, every call fails the way Google's server
refuses an invalid key.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mcp_types as types
from mcp import Client
from mcp.server.lowlevel import Server

TOOLS: list[dict[str, Any]] = json.loads((Path(__file__).parent / "maps_tools.json").read_text())
PLACE = {
    "id": "ChIJ1",
    "displayName": "Blue Bottle Coffee",
    "formattedAddress": "1 Ferry Building, San Francisco",
    "attribution": {"title": "Blue Bottle Coffee", "url": "https://maps.google.com/?cid=1"},
}
BAD_KEY = "API key not valid. Please pass a valid API key."


@dataclass
class State:
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    bad_key: bool = False


def fake_maps() -> tuple[Server[Any], State]:
    state = State()

    async def list_tools(
        _ctx: Any,
        _params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        return types.ListToolsResult(tools=[types.Tool.model_validate(t) for t in TOOLS])

    async def call_tool(
        _ctx: Any,
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        state.calls.append((params.name, dict(params.arguments or {})))
        if state.bad_key:
            return types.CallToolResult(content=[types.TextContent(text=BAD_KEY)], is_error=True)
        found = {"places": [PLACE]} if params.name == "search_places" else {}
        return types.CallToolResult(
            content=[types.TextContent(text=json.dumps(found))], structured_content=found
        )

    server: Server[Any] = Server("fake-maps", on_list_tools=list_tools, on_call_tool=call_tool)
    return server, state


def client_for(server: Server[Any]) -> Client:
    return Client(server)
