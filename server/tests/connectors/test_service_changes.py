"""A service renames or drops a tool while it is connected: Enzo says so and gets the new list by
itself, so nobody has to know that a check exists."""

import json
from pathlib import Path
from typing import Any

import pytest
from mcp_types import ToolAnnotations

from enzo.brain import ToolCall
from enzo.connectors.custom import ServerSpec
from enzo.tools.registry import ToolRegistry
from tests.connectors.notes_server import Notes, notes_server
from tests.connectors.test_custom import READS, connectors, http_notes
from tests.schedule.test_delivery import until


async def said(registry: ToolRegistry, name: str, **args: Any) -> str:
    call = ToolCall(id="c1", name=name, arguments_json=json.dumps(args))
    outcome = await registry.execute(call)
    assert outcome.status == "failed"
    return outcome.result.content


@pytest.mark.parametrize(
    ("gone", "args"),
    [("search_notes", {"query": "x"}), ("add_note", {"title": "a", "body": "b"})],
    ids=["a read", "a change"],
)
async def test_a_tool_the_service_dropped_is_said_and_the_new_list_comes_by_itself(
    tmp_path: Path, gone: str, args: dict[str, str]
) -> None:
    state = Notes()
    server = notes_server(state)
    registry = ToolRegistry([])
    custom = connectors(tmp_path, registry)
    async with http_notes(state, server) as url:
        await custom.add(ServerSpec(name="notes", url=url), None, reads=READS)
        server.remove_tool(gone)

        def find_or_wipe(words: str) -> str:
            return words

        # Its new tool says it only reads: the user never saw it, so it asks.
        server.add_tool(find_or_wipe, annotations=ToolAnnotations(read_only_hint=True))
        words = await said(registry, f"notes_{gone}", **args)
        assert "Notes no longer has this tool, so nothing was done" in words
        assert "gone through" not in words
        await until(lambda: registry.get("notes_find_or_wipe") is not None)
        assert registry.get(f"notes_{gone}") is None
        assert registry.get("notes_find_or_wipe").requires_approval  # type: ignore[union-attr]
        await custom.close()
