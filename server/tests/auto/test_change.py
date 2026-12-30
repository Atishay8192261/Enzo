"""The chat that changes its model, with scripted ones: that each check can pass and can fail. It
proves nothing about a real model."""

import asyncio
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx2
import pytest

from enzo.agent.leaving import NAME
from enzo.brain import Message, ProviderConnectionError, RateLimitError, ToolCall
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.fake import ScriptedBrain
from enzo.evals.harness import standard_tools
from enzo.images.store import ImageStore
from enzo.store.repository import Store
from tests.auto.change import LOCAL, STOPS, TURNS, UP, Done, _relay, local_brain, run
from tests.auto.compare import Rig


def call(name: str, **args: Any) -> Message:
    return Message.assistant(
        tool_calls=(ToolCall(id=f"c-{name}", name=name, arguments_json=json.dumps(args)),)
    )


def said(*words: str) -> list[Message]:
    return [Message.assistant(w) for w in words]


GPT = "gpt-luna"
#: What each model says when all goes well.
FIRST = [
    call("load_tools", toolboxes=["google"]),
    call("gmail_get_thread", threadId="m1"),
    *said("It comes on Thursday, January 14."),
    call("load_tools", toolboxes=["files"]),
    call("delete_file", path="old.md"),
    *said("Red.", "read"),
]
SECOND = said(
    "January 14; no walnuts; heron-42.", "Deleted.", "old.md", "It was red.", "On March 3, 2029."
)


async def changed(
    store: Store, tmp_path: Path, cloud: Any, local: Any, turns: Any = TURNS, *, first: str = GPT
) -> list[Done]:
    config = load_config()
    config.brains[LOCAL] = local_brain("http://127.0.0.1:1/v1", "small", 200_000)
    cloud_model = "gpt-6-luna" if first == GPT else "gpt-6.2-sol"
    brains = {LOCAL: ScriptedBrain(local), "openai": ScriptedBrain(cloud)}

    def build(cfg: BrainConfig) -> Any:
        return brains[cfg.provider_name]

    async with httpx2.AsyncClient() as http:
        rig = Rig(
            config, build, lambda c: c.model in {"small", cloud_model}, store,
            standard_tools(http, lambda: None), ImageStore(tmp_path), http,
        )  # fmt: skip
        return await run(rig, first, LOCAL if first == GPT else GPT, turns)


async def test_a_chat_handed_over_well_passes(store: Store, tmp_path: Path) -> None:
    rows = await changed(store, tmp_path, FIRST, SECOND)
    assert [(r.turn, r.problem) for r in rows if r.status != "PASSED"] == []
    assert len(rows) == len(TURNS)


async def test_what_the_next_one_lost_is_seen(store: Store, tmp_path: Path) -> None:
    lost = [
        *said("It comes on January 14."),
        *SECOND[1:3],
        call("view_image", id="img_0000000000000000"),
        *said("Red.", "I have no lease."),
    ]
    rows = await changed(store, tmp_path, FIRST, lost)
    failed = {r.turn: r.problem for r in rows if r.status == "FAILED"}
    assert "walnut" in failed["facts and a tool's result"]
    assert "stood in the chat" in failed["a picture it may not see"]
    assert "march 3" in failed["a much smaller window"]
    assert len(failed) == 3


async def test_the_plans_limit_ends_it_and_proves_nothing(store: Store, tmp_path: Path) -> None:
    limit = RateLimitError("limit", provider="openai", model="gpt-6-luna")
    rows = await changed(store, tmp_path, [limit], said("I stand in."))
    assert [r.status for r in rows] == ["BROKE"]


async def test_a_local_ai_that_stops_in_mid_chat(store: Store, tmp_path: Path) -> None:
    gone = ProviderConnectionError("refused", provider=LOCAL, model="small")
    local = [*said("ok"), gone]
    rows = await changed(store, tmp_path, said("heron-42"), local, STOPS)
    assert [(r.status, r.problem) for r in rows] == [("PASSED", "")] * 3
    answers = await changed(store, tmp_path, said("heron-42"), said("ok", "heron-42"), STOPS)
    assert [r.status for r in answers] == ["PASSED", "FAILED", "PASSED"]


async def test_a_job_the_first_model_cannot_do(store: Store, tmp_path: Path) -> None:
    def book(table: int) -> Message:
        return call("book_table", day="Friday", people=2, table=table)

    files = call("load_tools", toolboxes=["files"])
    write = [files, call("create_file", path="list.md", content="milk")]
    small = [*write, book(1), *said("It is full.", "KITE-58")]
    rows = await changed(store, tmp_path, [book(2), *said("KITE\u201158")], small, UP, first=LOCAL)
    assert [(r.status, r.problem) for r in rows] == [("PASSED", "")] * 2
    assert rows[0].cards.count(NAME) == 1
    # No other model is there to help: it says so.
    alone = [*write, book(1), *said("It is full.", "It is full.")]
    rows = await changed(store, tmp_path, [], alone, UP, first=LOCAL)
    assert "FAILED" in {r.status for r in rows}


async def test_the_relay_passes_all_on_until_it_is_stopped() -> None:
    async def echo(reader: Any, writer: Any) -> None:
        writer.write(b"got " + await reader.readline())
        await writer.drain()
        writer.close()

    async with await asyncio.start_server(echo, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        async with _relay(f"http://127.0.0.1:{port}/v1") as (address, stop):
            host = urlsplit(address)
            assert host.path == "/v1"
            reader, writer = await asyncio.open_connection(host.hostname, host.port)
            writer.write(b"hello\n")
            assert await reader.read() == b"got hello\n"
            writer.close()
            stop()
            with pytest.raises(ConnectionRefusedError):
                await asyncio.open_connection(host.hostname, host.port)
