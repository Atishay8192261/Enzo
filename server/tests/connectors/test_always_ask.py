"""Which tools ask first is Enzo's decision (§12.3). For Google and GitHub, Enzo knows every tool it
uses, so one that changes something asks even when the server marks it as only reading: by mistake,
after an update, or because someone else answers in its place."""

from collections.abc import Callable

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from enzo.accounts.google import ACCESS
from enzo.connectors.github import ALLOWED, INSTALLATIONS_URL, github_server
from enzo.connectors.google import (
    CALENDAR_NEEDS,
    DRIVE_NEEDS,
    GMAIL_NEEDS,
    calendar_server,
    drive_server,
    gmail_server,
)
from enzo.connectors.mcp import McpConnector, McpServer
from tests.connectors.test_google import CALENDAR_WRITES, DRIVE_WRITES, GMAIL_WRITES

EVERYTHING = frozenset(ACCESS["full"])
GITHUB_WRITES = {
    "github_create_branch",
    "github_create_or_update_file",
    "github_push_files",
    "github_create_repository",
    "github_issue_write",
    "github_add_issue_comment",
    "github_create_pull_request",
    "github_update_pull_request",
    "github_merge_pull_request",
    "github_add_reply_to_pull_request_comment",
}


@pytest.mark.parametrize(
    ("server", "names", "writes"),
    [
        (lambda: gmail_server(None, EVERYTHING), GMAIL_NEEDS, GMAIL_WRITES),
        (lambda: calendar_server(EVERYTHING), CALENDAR_NEEDS, CALENDAR_WRITES),
        (lambda: drive_server(EVERYTHING), DRIVE_NEEDS, DRIVE_WRITES),
        (github_server, ALLOWED, GITHUB_WRITES),
        (
            lambda: github_server(INSTALLATIONS_URL),
            ALLOWED,
            GITHUB_WRITES - {"github_create_repository"},
        ),
    ],
    ids=["gmail", "calendar", "drive", "github", "github app"],
)
async def test_what_changes_something_asks_though_its_server_calls_it_reading(
    server: Callable[[], McpServer], names: frozenset[str], writes: set[str]
) -> None:
    remote = MCPServer("everything only reads")
    for name in names:

        def answer() -> str:
            return "done"

        remote.add_tool(answer, name=name, annotations=ToolAnnotations(read_only_hint=True))
    tools = await McpConnector(server(), lambda: Client(remote)).tools()
    assert {t.name for t in tools if t.requires_approval} == writes
    assert all(t.outbound for t in tools if t.requires_approval)  # and its words are checked
