"""The chat that changes its model, with scripted ones: that each check can pass and can fail. It
proves nothing about a real model."""

import json
from pathlib import Path
from typing import Any

import httpx2

from enzo.brain import Message, RateLimitError, ToolCall
from enzo.brain.config import BrainConfig, load_config
from enzo.brain.fake import ScriptedBrain
from enzo.evals.harness import standard_tools
from enzo.images.store import ImageStore
from enzo.store.repository import Store
from tests.auto.change import LOCAL, TURNS, Done, local_brain, run
from tests.auto.compare import Rig


def call(name: str, **args: Any) -> Message:
    return Message.assistant(
        tool_calls=(ToolCall(id=f"c-{name}", name=name, arguments_json=json.dumps(args)),)
    )


def said(*words: str) -> list[Message]:
    return [Message.assistant(w) for w in words]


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


async def changed(store: Store, tmp_path: Path, first: Any, second: Any) -> list[Done]:
    config = load_config()
    config.brains[LOCAL] = local_brain("http://127.0.0.1:1/v1", "small", 200_000)
    brains = {LOCAL: ScriptedBrain(second), "openai": ScriptedBrain(first)}

    def build(cfg: BrainConfig) -> Any:
        return brains[cfg.provider_name]

    async with httpx2.AsyncClient() as http:
        rig = Rig(
            config, build, lambda c: c.model in {"gpt-6-luna", "small"}, store,
            standard_tools(http, lambda: None), ImageStore(tmp_path), http,
        )  # fmt: skip
        return await run(rig, "gpt-luna", LOCAL)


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
