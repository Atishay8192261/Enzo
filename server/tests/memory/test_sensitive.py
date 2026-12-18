"""Keep sensitive topics out of memory (ADR 0089, R2-04): a switch, off until the user turns it on.

With it on, a memory the brain says is about health, beliefs, politics, sexuality or money owed is
refused before anything is written, and the brain is told why. With it off, as today, everything
is kept. What the user types themselves is never checked."""

from pathlib import Path

import httpx2
import pytest

from enzo.accounts.service import AccountsService
from enzo.brain.config import load_config
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.memory import Memory, MemoryRefusedError, memory_tools
from enzo.memory.sensitive import KeepOut
from enzo.people import People, Tracked, people_tools
from enzo.store.repository import Store
from enzo.tools.registry import ToolOutcome, ToolRegistry
from tests.accounts.vaults import file_store
from tests.gateway.test_api import client
from tests.gateway.test_wiring import accept
from tests.memory.test_import import service as import_service
from tests.memory.test_memory_file import edit
from tests.people.helpers import call

WORDS = "Not saved: it is about health, and the user asked Enzo to keep sensitive topics out"


@pytest.fixture
def keep_out(tmp_path: Path) -> KeepOut:
    return KeepOut(tmp_path / "config")


@pytest.fixture
def memory(store: Store, tmp_path: Path, keep_out: KeepOut) -> Memory:
    return Memory(store.engine, tmp_path / "Enzo", keep_out=keep_out)


@pytest.fixture
def people(store: Store, tmp_path: Path, keep_out: KeepOut) -> People:
    return People(store.engine, tmp_path / "Enzo", keep_out=keep_out)


async def remember(memory: Memory, **more: object) -> ToolOutcome:
    args: dict[str, object] = {"text": "Takes insulin every morning.", "kind": "fact", **more}
    return await ToolRegistry(memory_tools(memory)).execute(call("m1", "remember", **args))


async def note(people: People, store: Store, **fact: object) -> ToolOutcome:
    facts = [{"kind": "other", "text": "Has diabetes.", **fact}]
    registry = ToolRegistry(people_tools(people, Tracked(store.engine)))
    return await registry.execute(call("p1", "note_person", name="Priya Rao", facts=facts))


async def test_it_is_off_until_turned_on_and_the_choice_persists(tmp_path: Path) -> None:
    first = KeepOut(tmp_path)
    assert first.on() is False
    first.set(True)
    assert KeepOut(tmp_path).on() is True  # a new run reads it back
    KeepOut(tmp_path).set(False)
    assert first.on() is False
    (tmp_path / "memory.json").write_text("{broken")
    assert first.on() is False  # a broken file is off


async def test_on_a_sensitive_memory_is_refused_with_the_reason_and_nothing_is_written(
    memory: Memory, keep_out: KeepOut
) -> None:
    keep_out.set(True)
    done = await remember(memory, topic="health")
    assert done.status == "failed"
    assert WORDS in done.result.content
    assert await memory.all() == []
    assert memory.file is None or "insulin" not in (
        memory.file.read_text() if memory.file.exists() else ""
    )


async def test_on_a_memory_with_no_sensitive_topic_is_stored(
    memory: Memory, keep_out: KeepOut
) -> None:
    keep_out.set(True)
    done = await remember(memory)
    assert done.status == "ok", done.result.content
    explicit = await ToolRegistry(memory_tools(memory)).execute(
        call("m2", "remember", text="Prefers window seats.", kind="preference", topic=None)
    )
    assert explicit.status == "ok"
    assert len(await memory.all()) == 2


@pytest.mark.parametrize("topic", ["health", "beliefs", "politics", "sexuality", "debts"])
async def test_off_the_default_a_sensitive_memory_is_stored(memory: Memory, topic: str) -> None:
    done = await remember(memory, topic=topic)
    assert done.status == "ok", done.result.content
    assert [f.text for f in await memory.all()] == ["Takes insulin every morning."]


@pytest.mark.parametrize("topic", ["beliefs", "politics", "sexuality", "debts"])
async def test_every_topic_is_refused_when_on(
    memory: Memory, keep_out: KeepOut, topic: str
) -> None:
    keep_out.set(True)
    done = await remember(memory, topic=topic)
    assert done.status == "failed"
    assert "Not saved: it is about " in done.result.content
    assert await memory.all() == []


def test_the_topic_is_an_optional_small_field_of_the_tool() -> None:
    (tool,) = (t for t in memory_tools(None) if t.name == "remember")  # type: ignore[arg-type]
    schema = tool.params.model_json_schema()
    assert "topic" not in schema["required"]
    assert schema["$defs"]["Topic"]["enum"] == [
        "health",
        "beliefs",
        "politics",
        "sexuality",
        "debts",
    ]


async def test_a_fact_about_a_person_is_checked_too(
    store: Store, people: People, keep_out: KeepOut
) -> None:
    keep_out.set(True)
    refused = await note(people, store, topic="health")
    assert refused.status == "failed"
    assert WORDS in refused.result.content
    assert await people.find("Priya Rao") == []  # nothing of the call, not even the person
    fine = await note(people, store)
    assert fine.status == "ok", fine.result.content
    keep_out.set(False)
    allowed = await note(people, store, text="Takes insulin.", topic="health")
    assert allowed.status == "ok", allowed.result.content


async def test_what_the_user_types_is_stored_with_the_switch_on(
    store: Store, memory: Memory, people: People, keep_out: KeepOut
) -> None:
    keep_out.set(True)
    # Direct code path (no topic), the same one an import's ticked rows take.
    await memory.remember("Takes insulin every morning.", kind="fact")
    # A hand edit of Memory.md.
    edit(memory, "Takes insulin every morning.", "Takes insulin every evening.")
    assert [f.text for f in await memory.all()] == ["Takes insulin every evening."]
    # A line the user picked from another assistant's paste.
    async with client(import_service(store, memory, people)) as c:
        body = {"source": "ChatGPT", "paste": "Goes to church on Sundays\n", "picked": [1]}
        out = (await c.post("/memory/import/save", json=body)).json()
    assert out["memories"] == 1
    assert "Goes to church on Sundays." in [f.text for f in await memory.all()] or any(
        "church" in f.text for f in await memory.all()
    )


async def test_the_gateway_shows_and_sets_the_switch_and_it_persists(
    database_url: str, tmp_path: Path
) -> None:
    config = tmp_path / "config"
    settings = Settings(
        env="test", database_url=database_url, workspace_dir=tmp_path / "Enzo", config_dir=config
    )
    app = create_app(
        settings, accounts=AccountsService(load_config(), file_store(tmp_path), accept)
    )
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://enzo") as c,
    ):
        shown = (await c.get("/memory/sensitive")).json()
        assert shown["on"] is False
        assert "remembers sensitive topics" in shown["words"]
        turned = (await c.put("/memory/sensitive", json={"on": True})).json()
        assert turned["on"] is True
        assert "keeps sensitive topics out" in turned["words"]
        assert (await c.put("/memory/sensitive", json={"on": "yes"})).status_code == 422
        assert (await c.get("/memory/sensitive")).json()["on"] is True
        # The memory the app really built holds to it.
        with pytest.raises(MemoryRefusedError, match="about money owed"):
            await app.state.service.memory.remember("Owes Sam $20.", kind="fact", topic="debts")
    assert KeepOut(config).on() is True


async def test_the_first_sensitive_memory_tells_the_user_once(
    memory: Memory, keep_out: KeepOut, tmp_path: Path
) -> None:
    """Atishay, 2026-12-18: Enzo may keep these, and says so the first time."""
    plain = await remember(memory, text="Likes window seats.")
    assert plain.status == "ok"
    assert "notice" not in plain.result.content  # not sensitive: no notice
    first = await remember(memory, topic="health")
    assert first.status == "ok"
    assert "first memory about health" in first.result.content
    assert "never puts them in anything it sends" in first.result.content
    again = await remember(memory, text="Sees a cardiologist yearly.", topic="health")
    assert again.status == "ok"
    assert "notice" not in again.result.content  # once only
    assert "notice" not in (await remember(memory, text="Votes.", topic="politics")).result.content
    assert KeepOut(tmp_path / "config").on() is False  # telling did not turn the switch on


async def test_no_notice_while_the_switch_keeps_them_out_and_telling_keeps_the_switch(
    tmp_path: Path,
) -> None:
    keep_out = KeepOut(tmp_path)
    keep_out.set(True)
    assert keep_out.first_notice("health") is None  # nothing was kept, nothing to tell
    keep_out.set(False)
    assert keep_out.first_notice(None) is None
    assert keep_out.first_notice("debts") is not None
    assert keep_out.first_notice("debts") is None
    keep_out.set(True)
    keep_out.set(False)
    assert keep_out.first_notice("health") is None  # turning the switch keeps "told"
