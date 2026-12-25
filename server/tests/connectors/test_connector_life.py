"""A connector's whole life against a stand-in service that fails the way real ones do: slow, down,
busy, behind a proxy's error page, or taking the access away. What the person reads must always be
plain words, and only a real refusal may end a sign-in."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx2
import pytest
import uvicorn
from mcp import Client

from enzo.connectors.mcp import (
    Bearer,
    ConnectorError,
    McpConnector,
    McpServer,
    http_transport,
)
from enzo.gateway.custom_connectors import UserConnectors
from enzo.store.repository import Store
from enzo.tools.registry import ToolRegistry
from tests.connectors.notes_server import Notes
from tests.connectors.oauth_server import OAuth, oauth_notes_app
from tests.connectors.test_custom import READS, app_with, connectors
from tests.connectors.test_sign_in import body, consent, held
from tests.gateway.test_api import service
from tests.schedule.test_delivery import free_port, until

PAGE = b"<!DOCTYPE html><html><head><title>Oops</title></head><body><p>nginx</p></body></html>"

type Answer = tuple[int, bytes, str]

DOWN: Answer = (503, PAGE, "text/html")
BROKEN: Answer = (500, b"", "application/json")
BUSY: Answer = (429, b'{"error": "slow down"}', "application/json")
PORTAL: Answer = (200, PAGE, "text/html")
FORBIDDEN: Answer = (403, PAGE, "text/html")

#: Nothing a person should ever read: a page's code, JSON, or a program's own names for a failure.
RAW = re.compile(r"[<>{}]|Error\b|Exception|validation|input_value")


class Service:
    """The notes server behind a sign-in, whose addresses can be made to fail."""

    def __init__(self, oauth: OAuth | None = None) -> None:
        self.oauth = oauth or OAuth()
        #: By path: the answer to give instead.
        self.answers: dict[str, Answer] = {}
        #: By path: seconds before it answers.
        self.slow: dict[str, float] = {}
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self._inner = oauth_notes_app(Notes(), self.oauth)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        await asyncio.sleep(self.slow.get(scope.get("path", ""), 0))
        answer = self.answers.get(scope.get("path", ""))
        if answer is None:
            await self._inner(scope, receive, send)
            return
        status, content, kind = answer
        head = [(b"content-type", kind.encode())]
        await send({"type": "http.response.start", "status": status, "headers": head})
        await send({"type": "http.response.body", "body": content})

    @asynccontextmanager
    async def up(self) -> AsyncIterator[str]:
        self._inner = oauth_notes_app(Notes(), self.oauth)  # the SDK's server starts only once
        server = uvicorn.Server(
            uvicorn.Config(self, host="127.0.0.1", port=self.port, log_config=None)
        )
        task = asyncio.create_task(server.serve())
        await until(lambda: server.started)
        try:
            yield self.url
        finally:
            server.should_exit = True
            await task


async def connect(app: httpx2.AsyncClient, url: str) -> None:
    """Sign in, see the tools, add it."""
    started = (await app.post("/connectors/sign-in", json=body(url))).json()
    await consent(app, started)
    spec = {**body(url), "reads": list(READS), "login_id": started["login_id"]}
    added = await app.post("/connectors", json=spec)
    assert added.status_code == 200, added.text


async def ask(custom: UserConnectors) -> str:
    """What a call says: the notes, or why not."""
    try:
        return (await custom._live["notes"].call("search_notes", {"query": "pasta"})).text
    except ConnectorError as exc:
        return str(exc)


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (DOWN, "Notes is having trouble right now (HTTP 503). Try again in a few minutes"),
        (BROKEN, "Notes is having trouble right now (HTTP 500). Try again in a few minutes"),
        (BUSY, "(HTTP 429): slow down. It is busy: try again in a few minutes"),
        (PORTAL, "Notes answered with a web page"),
        (FORBIDDEN, "Notes refused the connection (HTTP 403)"),
    ],
)
async def test_a_service_that_fails_is_said_in_plain_words_when_connecting_and_checking(
    store: Store, tmp_path: Path, answer: Answer, says: str
) -> None:
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        there.answers["/mcp"] = answer
        refused = await c.post("/connectors/sign-in", json=body(url))
        assert refused.status_code == 422
        assert says in refused.json()["detail"]
        assert not RAW.search(refused.json()["detail"])

        there.answers.clear()
        await connect(c, url)
        there.answers["/mcp"] = answer
        assert not RAW.search(await ask(custom))
        checked = (await c.post("/connectors/notes/check")).json()
        assert checked["state"] == "failed"
        assert says in checked["detail"]
        assert not RAW.search(checked["detail"])

        there.answers.clear()  # back: the same sign-in still works
        assert (await c.post("/connectors/notes/check")).json()["state"] == "working"
        assert await ask(custom) == "pasta: Buy basil."


async def test_a_service_out_of_reach_is_said_in_plain_words(store: Store, tmp_path: Path) -> None:
    there, custom = Service(), connectors(tmp_path)
    async with app_with(service(store, {}), custom) as c:
        async with there.up() as url:
            await connect(c, url)
        away = "Enzo could not reach Notes. Check your internet connection, then try again"
        assert await ask(custom) == away
        checked = (await c.post("/connectors/notes/check")).json()
        assert checked["detail"] == f"{away}. Enzo keeps trying by itself"


@pytest.mark.parametrize(
    ("path", "answer", "says"),
    [
        # A busy service does not need "a client registered by hand".
        ("/register", DOWN, "Notes is having trouble right now (HTTP 503)"),
        ("/register", BUSY, "It is busy: try again in a few minutes"),
        ("/register", (403, b"{}", "application/json"), "needs a client registered by hand"),
        ("/token", DOWN, "Notes is having trouble right now (HTTP 503)"),
        ("/token", BUSY, "It is busy: try again in a few minutes"),
        ("/token", PORTAL, "Notes did not finish the sign-in. Try again"),
        ("/token", FORBIDDEN, "Notes did not finish the sign-in. Try again"),
    ],
)
async def test_a_sign_in_that_breaks_off_says_why_in_plain_words(
    store: Store, tmp_path: Path, path: str, answer: Answer, says: str
) -> None:
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        there.answers[path] = answer
        started = await c.post("/connectors/sign-in", json=body(url))
        if path == "/register":
            said = started.json()["detail"]
        else:
            page = await consent(c, started.json())
            assert page.status_code == 400
            ended = await c.get(f"/connectors/sign-in/{started.json()['login_id']}")
            assert ended.json()["status"] == "failed"
            said = ended.json()["message"]
            assert "nginx" not in page.text
        assert says in said
        assert not RAW.search(said)
        assert custom.servers.key("notes") is None


@pytest.mark.parametrize(
    ("error", "says"),
    [
        ("access_denied", "The sign-in was cancelled"),
        ("server_error", "Notes is having trouble right now"),
        ("temporarily_unavailable", "Notes is having trouble right now"),
        ("invalid_scope", "Notes refused the sign-in"),
    ],
)
async def test_coming_back_without_a_code_says_which_it_was(
    store: Store, tmp_path: Path, error: str, says: str
) -> None:
    there, custom = Service(), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        login = (await c.post("/connectors/sign-in", json=body(url))).json()["login_id"]
        attempt = custom.sign_ins.attempt(login)
        assert attempt is not None
        back = {"error": error, "state": attempt.state or ""}
        assert (await c.get("/auth/mcp/callback", params=back)).status_code == 400
        ended = (await c.get(f"/connectors/sign-in/{login}")).json()
        assert ended["status"] == "failed"
        assert says in ended["message"]


@pytest.mark.parametrize("answer", [DOWN, BROKEN, BUSY, PORTAL, FORBIDDEN])
async def test_a_renewal_that_fails_for_now_never_ends_the_sign_in(
    store: Store, tmp_path: Path, answer: Answer
) -> None:
    """The access token ran out while the service was down: the next call after it is back must
    work, with nothing for the person to do."""
    there, custom = Service(OAuth(expires_in=1)), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        before = held(custom)
        await asyncio.sleep(1.1)
        there.oauth.access.clear()
        there.answers["/token"] = answer
        said = await ask(custom)
        assert "sign in again" not in said.lower()
        assert not RAW.search(said)
        assert held(custom) == before
        there.answers.clear()
        if answer is BUSY:  # it asked Enzo to wait: a check ends the pause (§8.3)
            assert "rate limiting" in (custom.statuses()[0].detail or "")
            assert (await c.post("/connectors/notes/check")).json()["state"] == "working"
        assert await ask(custom) == "pasta: Buy basil."
        assert there.oauth.refreshed == 1
        assert json.dumps(held(custom)) != json.dumps(before)


async def test_a_sign_in_outlives_its_access_token_while_enzo_runs(
    store: Store, tmp_path: Path
) -> None:
    """An access token lasts about an hour: the next call renews it, unasked, every time."""
    there, custom = Service(OAuth(expires_in=1)), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        for renewed in (1, 2):
            await asyncio.sleep(1.1)
            there.oauth.access.clear()
            assert await ask(custom) == "pasta: Buy basil."
            assert there.oauth.refreshed == renewed
        assert custom.statuses()[0].state == "working"


async def test_after_a_restart_the_sign_in_is_renewed_at_the_services_own_address(
    store: Store, tmp_path: Path
) -> None:
    """A day later, Enzo restarted: the token endpoint is where the service said, not a guess."""
    there, custom = Service(OAuth(token_path="/oauth/token")), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        old = json.loads(custom.servers.key("notes") or "{}")
        custom.servers.keep("notes", json.dumps({**old, "expires_at": 1.0}))
        there.oauth.access.clear()
        restarted = UserConnectors(custom.servers, ToolRegistry([]), cwd=tmp_path)
        out = await restarted.check("notes")
        assert out is not None
        assert (out.state, out.detail) == ("working", None)
        assert there.oauth.refreshed == 1


async def test_tokens_from_another_host_than_the_services_own(store: Store, tmp_path: Path) -> None:
    """The service sends people to its account host for tokens: the first ones, a renewal while
    Enzo runs, and one after a restart all go there."""
    there = Service(OAuth(expires_in=1, token_host="localhost", token_path="/oauth/token"))
    custom = connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        await asyncio.sleep(1.1)
        there.oauth.access.clear()
        assert await ask(custom) == "pasta: Buy basil."
        await asyncio.sleep(1.1)
        there.oauth.access.clear()
        restarted = UserConnectors(custom.servers, ToolRegistry([]), cwd=tmp_path)
        assert (await restarted.check("notes")).state == "working"  # type: ignore[union-attr]
        assert there.oauth.refreshed == 2
        assert there.oauth.asked_at == ["localhost"] * 3


def tokens_of(custom: UserConnectors) -> tuple[str, str]:
    tokens = json.loads(custom.servers.key("notes") or "{}")["tokens"]
    return tokens["access_token"], tokens["refresh_token"]


async def test_a_service_that_repeats_a_token_never_gets_it_shown(
    store: Store, tmp_path: Path
) -> None:
    """In an error, in a refused check, and after a renewal: the current tokens and the ones just
    replaced stay out of every word the person or the model reads."""
    there, custom = Service(OAuth(expires_in=1)), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        first = tokens_of(custom)

        def repeats(*tokens: str) -> Answer:
            said = {"error": f"no access for {' and '.join(tokens)}"}
            return 403, json.dumps(said).encode(), "application/json"

        there.answers["/mcp"] = repeats(*first)
        said = [await ask(custom)]
        said.append((await c.post("/connectors/notes/check")).json()["detail"])
        assert all("no access for [redacted] and [redacted]" in s for s in said)

        there.answers.clear()
        assert (await c.post("/connectors/notes/check")).json()["state"] == "working"
        await asyncio.sleep(1.1)
        there.oauth.access.clear()
        assert await ask(custom) == "pasta: Buy basil."  # renewed
        second = tokens_of(custom)
        assert not set(first) & set(second)
        there.answers["/mcp"] = repeats(*first, *second)
        said.append(await ask(custom))
        said.append((await c.post("/connectors/notes/check")).json()["detail"])
        assert not [t for t in (*first, *second) for s in said if t in s]


async def test_a_very_short_key_does_not_garble_what_a_service_says() -> None:
    """Hiding the key "a" would turn "at" into "[redacted]t"."""
    there = Service()
    said = json.dumps({"error": "no meeting at noon for key-long-enough"}).encode()
    there.answers["/mcp"] = (403, said, "application/json")
    connector = McpConnector(
        McpServer(name="notes", label="Notes"),
        lambda: Client(http_transport(there.url, {})),
        secrets=["a", "meeting", "key-long-enough"],
    )
    async with there.up():
        with pytest.raises(ConnectorError) as shown:
            await connector.call("search_notes", {"query": "x"})
    assert "no meeting at noon for [redacted]" in str(shown.value)


async def test_a_call_nobody_answered_is_temporary_and_a_refusal_is_not() -> None:
    """A watch goes on after the first kind, and counts the second (ADR 0122)."""
    there = Service()
    connector = McpConnector(
        McpServer(name="notes", label="Notes"), lambda: Client(http_transport(there.url, {}))
    )

    async def temporary() -> bool:
        with pytest.raises(ConnectorError) as failed:
            await connector.call("search_notes", {"query": "x"})
        assert failed.value.stop is None
        return failed.value.temporary

    async with there.up():
        there.answers["/mcp"] = DOWN
        assert await temporary()
        there.answers["/mcp"] = FORBIDDEN
        assert not await temporary()
    assert await temporary()  # the server is off now


async def test_googles_and_githubs_tokens_are_hidden_the_same_way() -> None:
    there = Service()
    tokens = ["first-access-token-0001", "second-access-token-0002"]

    async def token() -> str:
        return tokens[0]

    auth = Bearer(token)
    connector = McpConnector(
        McpServer(name="gmail", label="Gmail"),
        lambda: Client(http_transport(there.url, {}, auth=auth)),
        secrets=auth.sent,
    )
    repeated = json.dumps({"error": f"no access for {' or '.join(tokens)}"}).encode()
    there.answers["/mcp"] = (403, repeated, "application/json")
    async with there.up():
        for _ in range(2):
            with pytest.raises(ConnectorError) as said:
                await connector.call("search_notes", {"query": "x"})
            assert said.value.outside_words  # still fenced as the service's own words
            tokens.reverse()  # renewed
        assert "no access for [redacted] or [redacted]" in str(said.value)


async def test_a_check_never_uses_up_the_renewal_a_running_chat_holds(
    store: Store, tmp_path: Path
) -> None:
    """A refresh token works once. A chat that started before a check still holds the old tools:
    both must share one sign-in, or the second renewal is refused."""
    there, custom = Service(OAuth(expires_in=1)), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        running = custom._live["notes"]
        await asyncio.sleep(1.1)
        there.oauth.access.clear()
        assert (await c.post("/connectors/notes/check")).json()["state"] == "working"
        found = await running.call("search_notes", {"query": "pasta"})
        assert found.text == "pasta: Buy basil."
        assert running.stopped is None


async def test_a_renewal_that_ends_after_a_remove_leaves_nothing_in_the_vault(
    store: Store, tmp_path: Path
) -> None:
    there, custom = Service(OAuth(expires_in=1)), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        running = custom._live["notes"]
        await asyncio.sleep(1.1)
        there.oauth.access.clear()
        assert (await c.delete("/connectors/notes")).status_code == 200
        await running.call("search_notes", {"query": "pasta"})  # a chat still had its tools
        assert there.oauth.refreshed == 1
        assert custom.servers.key("notes") is None


async def test_a_renewal_that_is_refused_ends_the_sign_in(store: Store, tmp_path: Path) -> None:
    there, custom = Service(OAuth(expires_in=1)), connectors(tmp_path)
    async with there.up() as url, app_with(service(store, {}), custom) as c:
        await connect(c, url)
        await asyncio.sleep(1.1)
        there.oauth.revoke()  # the person took the access away at the service
        await ask(custom)
        assert custom.statuses()[0].state == "stopped"
        assert "sign in again" in (custom.statuses()[0].detail or "")
