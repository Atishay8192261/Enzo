"""``enzo ask`` (EZ-14, ADR 0075): one message from a script, against a real gateway over HTTP.

The gateway runs in uvicorn (httpx2's ASGI transport does not stream); the client is the
command's own synchronous code, run in a thread.
"""

import asyncio
import contextlib
import io
import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from enzo import ask, cli, launcher
from enzo.agent.service import ConversationService
from enzo.brain import Message, ToolCall
from enzo.brain.config import BrainConfig
from enzo.brain.fake import ScriptedBrain
from enzo.brain.provider import BrainProvider
from enzo.brain.router import Router
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.store.repository import Store
from enzo.tools import ToolRegistry
from enzo.tools.shell import shell_tools
from tests.agent import tools as t
from tests.agent.strict import StrictBrain
from tests.agent.test_unstored import SOURCE, find_place
from tests.fakes import fake_key
from tests.gateway.test_api import config, events
from tests.gateway.test_files import service as file_service
from tests.schedule.test_delivery import free_port, served


def service(
    store: Store, brain: BrainProvider, tools: ToolRegistry | None = None
) -> ConversationService:
    def build(_c: BrainConfig) -> BrainProvider:
        return brain

    router = Router(config(), build=build, available=lambda _c: True)
    return ConversationService(store, router, tools or t.registry())


@contextlib.asynccontextmanager
async def gateway(svc: ConversationService, token: SecretStr | None = None) -> AsyncIterator[str]:
    port = free_port()
    settings = Settings(env="test", api_token=token)
    async for _server in served(create_app(settings, service=svc), port):
        yield f"http://127.0.0.1:{port}"


async def asking[T](url: str, run: Callable[[httpx2.Client], T]) -> T:
    """The command's synchronous client, in a thread while the gateway serves."""

    def go() -> T:
        with httpx2.Client(base_url=url, timeout=httpx2.Timeout(30.0)) as http:
            return run(http)

    return await asyncio.to_thread(go)


def test_the_message_is_the_words_then_what_was_piped_in() -> None:
    assert ask.message_of("  summarize ", None) == "summarize"
    assert ask.message_of("summarize", b"line one\nline two\n") == (
        "summarize\n\nPiped in:\nline one\nline two\n"
    )
    assert ask.message_of("", b"just this") == "just this"
    assert ask.message_of("hi", b"  \n") == "hi"  # an empty pipe (cron's /dev/null) adds nothing
    assert ask.message_of("", "é".encode() * (ask.MAX_PIPED // 2)).startswith("é")  # 100 KB is fine
    with pytest.raises(ask.AskError, match="over 100 KB"):
        ask.message_of("summarize", b"x" * (ask.MAX_PIPED + 1))
    with pytest.raises(ask.AskError, match="isn't text"):
        ask.message_of("summarize", b"\xff\xfe\x00")
    with pytest.raises(ask.AskError, match="Say what to ask"):
        ask.message_of(" ", b"")


@pytest.mark.parametrize(
    ("stop", "failure", "status", "code"),
    [
        ("final_answer", None, "done", 0),
        ("approval_pending", None, "waiting_for_approval", 3),
        ("brain_failure", "not_connected", "not_connected", 2),
        ("brain_failure", "auth", "not_connected", 2),
        ("brain_failure", "rate_limit", "rate_limited", 4),
        ("cancelled", None, "stopped", 4),
        ("brain_failure", "server_error", "failed", 1),
        ("max_steps", None, "failed", 1),
        ("over_budget", None, "failed", 1),
    ],
)
def test_each_ending_has_its_exit_code(
    stop: str, failure: str | None, status: str, code: int
) -> None:
    got = ask.status_of({"stop": stop, "failure": failure})
    assert (got, ask.EXIT[got]) == (status, code)


def test_server_sent_events_are_read_line_by_line() -> None:
    lines = [
        "event: text",
        'data: {"text": "a"}',
        "",
        ": keep-alive",
        "event: done",
        'data: {"stop":',
        'data: "x"}',
    ]
    assert list(ask._events(iter(lines))) == [("text", {"text": "a"}), ("done", {"stop": "x"})]


async def test_a_reply_prints_and_json_says_what_happened(store: Store) -> None:
    brain = ScriptedBrain([Message.assistant("Tomorrow: dentist at 9.")])
    async with gateway(service(store, brain)) as url:
        out = io.StringIO()

        def run(http: httpx2.Client) -> ask.Asked:
            chat = ask.chat_for(http)
            return ask.ask(http, chat, "what is on tomorrow?", timezone="Europe/Berlin", out=out)

        asked = await asking(url, run)
    assert out.getvalue() == "Tomorrow: dentist at 9.\n"
    assert (asked.status, asked.reply, asked.model) == (
        "done",
        "Tomorrow: dentist at 9.",
        "scripted-1",
    )
    assert asked.cost_usd is not None
    assert json.loads(asked.json()) == {
        "reply": "Tomorrow: dentist at 9.",
        "chat_id": asked.chat_id,
        "model": "scripted-1",
        "cost_usd": asked.cost_usd,
        "status": "done",
        "approvals": [],
        "plan": False,
        "files": [],
        "unchecked": [],
        "sources": [],
    }
    assert asked.chat_id is not None
    history = await store.history(uuid.UUID(asked.chat_id))
    context = history[0].parts[-1].text  # type: ignore[union-attr]
    assert "timezone: Europe/Berlin; device: cli-ask]" in context
    assert (await store.origins(uuid.UUID(asked.chat_id))).get(0, "user") == "user"


async def test_a_step_that_needs_a_yes_waits_in_the_apps(store: Store) -> None:
    email = ToolCall(
        id=f"c{uuid.uuid4().hex}", name="send_email", arguments_json='{"value": "hi bob"}'
    )
    brain = ScriptedBrain([Message.assistant(tool_calls=(email,)), Message.assistant("sent")])
    async with gateway(service(store, brain)) as url:
        asked = await asking(url, lambda h: ask.ask(h, ask.chat_for(h), "email bob"))
    assert asked.status == "waiting_for_approval"
    assert ask.EXIT[asked.status] == 3
    assert asked.approvals == ["Review the action in the chat."]
    assert json.loads(asked.json())["files"] == []
    assert asked.chat_id is not None
    (pending,) = await store.pending_approvals(uuid.UUID(asked.chat_id))
    assert pending.tool == "send_email"
    assert t.ran == []  # nothing ran unasked


async def test_json_includes_the_file_attached_to_the_reply(store: Store, tmp_path: Path) -> None:
    contents = "# Release checklist\n- Verify backup\n"
    call = ToolCall(
        id="c1",
        name="create_file",
        arguments_json=json.dumps({"path": "notes/plan.md", "content": contents}),
    )
    brain = ScriptedBrain(
        [
            Message.assistant(tool_calls=(call,)),
            Message.assistant("Your plan is ready."),
        ]
    )
    async with gateway(file_service(store, brain, tmp_path)) as url:

        def run(http: httpx2.Client) -> None:
            cid = ask.chat_for(http)
            result = json.loads(ask.ask(http, cid, "make my plan").json())
            messages = http.get(f"/conversations/{cid}/messages").json()
            assert result["status"] == "done"
            assert result["files"] == messages[-1]["files"]
            [file] = result["files"]
            assert file["path"] == "notes/plan.md"
            assert file["bytes"] == len(contents.encode())
            assert http.get(f"/files/{file['path']}").text == contents

        await asking(url, run)


def run_command(cid: str, command: str) -> Message:
    args = json.dumps({"command": command})
    return Message.assistant(
        tool_calls=(ToolCall(id=cid, name="run_command", arguments_json=args),)
    )


async def test_what_was_approved_for_the_session_never_covers_an_ask(
    store: Store, tmp_path: Path
) -> None:
    script = [
        run_command("s1", "echo hi"),
        Message.assistant("ran it"),
        run_command("s2", "echo hi"),
        Message.assistant("ran it again"),
        run_command("s3", "echo hi"),
        run_command("s4", "echo hi"),
        Message.assistant("ran it from the script"),
    ]
    svc = service(store, StrictBrain(script), ToolRegistry(shell_tools(tmp_path)))
    async with gateway(svc) as url, httpx2.AsyncClient(base_url=url) as c:
        cid = (await c.post("/conversations", json={})).json()["id"]
        got = events(
            (
                await c.post(f"/conversations/{cid}/turns", json={"message": "a", "device": "web"})
            ).text
        )
        (card,) = [d for k, d in got if k == "approval_needed"]
        assert (
            await c.post(
                f"/conversations/{cid}/approvals/{card['id']}",
                json={"approved": True, "scope": "session"},
            )
        ).status_code == 204
        await c.post(f"/conversations/{cid}/resume")
        # In the apps, the rule covers the same command again.
        got = events(
            (
                await c.post(f"/conversations/{cid}/turns", json={"message": "b", "device": "web"})
            ).text
        )
        assert got[0][0] == "session_approved"
        # From a script, it asks.
        asked = await asking(url, lambda h: ask.ask(h, cid, "c"))
        assert asked.status == "waiting_for_approval"
        assert asked.approvals == ["Run this command in your Enzo folder: echo hi"]
        (pending,) = await store.pending_approvals(uuid.UUID(cid))
        assert pending.session == {"always": "this request came from a script"}
        assert (
            await c.post(
                f"/conversations/{cid}/approvals/{pending.id}",
                json={"approved": True, "scope": "session"},
            )
        ).status_code == 409
        await c.post(f"/conversations/{cid}/approvals/{pending.id}", json={"approved": True})
        resumed = events((await c.post(f"/conversations/{cid}/resume")).text)
        assert "session_approved" not in [k for k, _ in resumed]
        assert resumed[-1][1]["stop"] == "approval_pending"
        (next_card,) = await store.pending_approvals(uuid.UUID(cid))
        assert next_card.call_id == "s4"
        await c.post(f"/conversations/{cid}/approvals/{next_card.id}", json={"approved": True})
        resumed = events((await c.post(f"/conversations/{cid}/resume")).text)
        assert resumed[-1][1]["text"] == "ran it from the script"


async def test_continue_picks_the_last_chat_and_unknown_chats_are_refused(store: Store) -> None:
    brain = StrictBrain(
        [
            Message.assistant("first"),
            Message.assistant("temporary"),
            Message.assistant("second"),
        ]
    )
    async with gateway(service(store, brain)) as url, httpx2.AsyncClient(base_url=url) as c:
        with pytest.raises(ask.AskError, match="no chat to continue"):
            await asking(url, lambda h: ask.chat_for(h, last=True))
        first = await asking(url, lambda h: ask.ask(h, ask.chat_for(h), "one"))
        temporary = (await c.post("/conversations", json={"temporary": True})).json()["id"]
        await c.post(f"/conversations/{temporary}/turns", json={"message": "private chat"})
        again = await asking(url, lambda h: ask.ask(h, ask.chat_for(h, last=True), "two"))
        assert again.chat_id == first.chat_id
        assert first.chat_id is not None
        assert [m.role for m in await store.history(uuid.UUID(first.chat_id))] == [
            "user",
            "assistant",
            "user",
            "assistant",
        ]
        ghost = str(uuid.uuid4())
        with pytest.raises(ask.AskError, match=f"no chat {ghost}"):
            await asking(url, lambda h: ask.ask(h, ghost, "hi"))
        with pytest.raises(ask.AskError, match="Pass a chat ID"):
            await asking(url, lambda h: ask.chat_for(h, "../last"))


async def test_no_account_is_its_own_ending(store: Store) -> None:
    router = Router(config(), build=lambda _c: ScriptedBrain([]), available=lambda _c: False)
    svc = ConversationService(store, router, t.registry())
    async with gateway(svc) as url:
        asked = await asking(url, lambda h: ask.ask(h, ask.chat_for(h), "hi"))
    assert (asked.status, ask.EXIT[asked.status]) == ("not_connected", 2)


async def test_the_command_names_enzo_setup_when_no_account_is_connected(
    store: Store, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    router = Router(config(), build=lambda _c: ScriptedBrain([]), available=lambda _c: False)
    token = fake_key("github")
    monkeypatch.setenv("ENZO_API_TOKEN", token)
    monkeypatch.setattr(launcher, "listener_is_mine", lambda _port: True)
    async with gateway(ConversationService(store, router, t.registry()), SecretStr(token)) as url:

        @contextlib.contextmanager
        def here(_dep: object = None) -> Iterator[launcher.Gateway]:
            yield launcher.Gateway(url, started=False, token=token)

        monkeypatch.setattr(cli, "_gateway", here)
        monkeypatch.setattr("sys.stdin", object())
        code = await asyncio.to_thread(cli.main, ["ask", "--no-stdin", "hi"])
    shown = capsys.readouterr()
    assert code == 2
    assert "no model account is connected" in shown.err
    assert "From this shell, connect a model account with: enzo setup" in shown.err
    assert shown.out == ""


class Piped:
    """stdin as a pipe holding ``data``."""

    def __init__(self, data: bytes) -> None:
        self.buffer = io.BytesIO(data)

    def isatty(self) -> bool:
        return False


def test_token_is_kept_local_when_listener_is_unverified(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    @contextlib.contextmanager
    def here(_dep: object = None) -> Iterator[launcher.Gateway]:
        yield launcher.Gateway("http://127.0.0.1:60432", started=False, token="t")

    checked: list[int] = []

    def not_owned(port: int) -> bool:
        checked.append(port)
        return False

    def no_connection(**_kwargs: Any) -> httpx2.Client:
        pytest.fail("The CLI constructed an HTTP client for an unverified listener")

    monkeypatch.setenv("ENZO_API_TOKEN", fake_key("github"))
    monkeypatch.setattr(cli, "_gateway", here)
    monkeypatch.setattr(launcher, "listener_is_mine", not_owned)
    monkeypatch.setattr(httpx2, "Client", no_connection)
    monkeypatch.setattr("sys.stdin", Piped(b""))

    assert cli.main(["--local", "ask", "--json", "hello"]) == 1
    assert checked == [60432]
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "failed"
    assert "token was not sent" in result["reply"]


async def test_the_command_prints_and_exits_as_scripts_expect(
    store: Store, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    email = ToolCall(id=f"c{uuid.uuid4().hex}", name="send_email", arguments_json='{"value": "hi"}')
    brain = ScriptedBrain(
        [Message.assistant("Notes: buy milk."), Message.assistant(tool_calls=(email,))]
    )
    token = fake_key("github")
    monkeypatch.setenv("ENZO_API_TOKEN", token)
    monkeypatch.setattr(launcher, "listener_is_mine", lambda _port: True)
    async with gateway(service(store, brain), SecretStr(token)) as url:

        @contextlib.contextmanager
        def here(_dep: object = None) -> Iterator[launcher.Gateway]:
            print("Starting Enzo…")
            yield launcher.Gateway(url, started=False, token=token)

        monkeypatch.setattr(cli, "_gateway", here)
        monkeypatch.setattr("sys.stdin", Piped(b"buy milk\n"))
        code = await asyncio.to_thread(cli.main, ["ask", "--json", "summarize"])
        shown = capsys.readouterr()
        printed: dict[str, Any] = json.loads(shown.out)
        assert "Starting Enzo" in shown.err
        assert (code, printed["reply"], printed["status"]) == (0, "Notes: buy milk.", "done")
        sent = (await store.history(uuid.UUID(printed["chat_id"])))[0]
        assert sent.parts[0].text == "summarize\n\nPiped in:\nbuy milk\n"  # type: ignore[union-attr]

        monkeypatch.setattr("sys.stdin", object())
        code = await asyncio.to_thread(cli.main, ["ask", "--no-stdin", "-c", "email", "bob"])
        shown = capsys.readouterr()
        assert code == 3
        assert "Waiting for your approval in Enzo: Review the action in the chat." in shown.err
        assert shown.out == ""

        monkeypatch.setattr("sys.stdin", Piped(b"x" * (ask.MAX_PIPED + 1)))
        assert await asyncio.to_thread(cli.main, ["ask", "--json", "summarize"]) == 1
        rejected = json.loads(capsys.readouterr().out)
        assert rejected["status"] == "failed"
        assert "over 100 KB" in rejected["reply"]


async def test_prices_nothing_enzo_read_are_named_apart_from_the_reply(
    store: Store, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """In JSON as ``unchecked``; in text on stderr, so a pipe gets only the reply (ADR 0079)."""
    brain = ScriptedBrain([Message.assistant("A copper kettle is about £59.")] * 2)
    monkeypatch.setattr(launcher, "listener_is_mine", lambda _port: True)
    async with gateway(service(store, brain)) as url:

        @contextlib.contextmanager
        def here(_dep: object = None) -> Iterator[launcher.Gateway]:
            yield launcher.Gateway(url, started=False)

        monkeypatch.setattr(cli, "_gateway", here)
        monkeypatch.setattr("sys.stdin", object())
        assert await asyncio.to_thread(cli.main, ["ask", "--no-stdin", "--json", "kettle?"]) == 0
        assert json.loads(capsys.readouterr().out)["unchecked"] == ["£59"]
        assert await asyncio.to_thread(cli.main, ["ask", "--no-stdin", "kettle?"]) == 0
        shown = capsys.readouterr()
        assert shown.out == "A copper kettle is about £59.\n"
        assert "Not checked live: £59. Ask Enzo to check before you rely on it." in shown.err


async def test_where_unkept_results_came_from_follows_the_reply(
    store: Store, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Google Maps' sources (ADR 0080): in JSON as ``sources``; in text right after the reply,
    on stderr, so a pipe gets only the reply."""
    look = ToolCall(id="p1", name="find_place", arguments_json='{"q": "coffee"}')
    script = [Message.assistant(tool_calls=(look,)), Message.assistant("Blue Bottle opens at 7.")]
    brain = ScriptedBrain(script * 2)
    monkeypatch.setattr(launcher, "listener_is_mine", lambda _port: True)
    async with gateway(service(store, brain, ToolRegistry([find_place]))) as url:

        @contextlib.contextmanager
        def here(_dep: object = None) -> Iterator[launcher.Gateway]:
            yield launcher.Gateway(url, started=False)

        monkeypatch.setattr(cli, "_gateway", here)
        monkeypatch.setattr("sys.stdin", object())
        assert await asyncio.to_thread(cli.main, ["ask", "--no-stdin", "--json", "coffee?"]) == 0
        assert json.loads(capsys.readouterr().out)["sources"] == [SOURCE]
        assert await asyncio.to_thread(cli.main, ["ask", "--no-stdin", "coffee?"]) == 0
        shown = capsys.readouterr()
        assert shown.out == "Blue Bottle opens at 7.\n"
        assert "Google Maps: Blue Bottle https://maps.google.com/?cid=1" in shown.err
