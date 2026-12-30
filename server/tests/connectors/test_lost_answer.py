"""A change whose answer got lost: the service may have done it. Enzo says that, and never "try
again", which would send the email or make the event twice (§8.3)."""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, cast

import httpx2
import pytest
from mcp import Client

from enzo.brain import ToolCall, ToolResult
from enzo.connectors.github import rest_tools
from enzo.connectors.mcp import ClientFactory, McpConnector, McpServer, http_transport
from enzo.tools import ToolRegistry
from tests.connectors.notes_server import Notes, notes_server
from tests.connectors.test_custom import http_notes
from tests.connectors.test_github import TOKEN

PAGE = "<!DOCTYPE html><html><body>502 Bad Gateway</body></html>"
MAY = "It may have gone through"

type Fault = Callable[[httpx2.Request], httpx2.Response]


def drops(error: type[httpx2.TransportError]) -> Fault:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise error("gone", request=request)

    return fail


def answers(status: int, kind: str = "text/html") -> Fault:
    return lambda request: httpx2.Response(
        status, text=PAGE, headers={"content-type": kind}, request=request
    )


#: The service did it; then the answer is lost on the way back.
LOST: dict[str, Fault] = {
    "too slow": drops(httpx2.ReadTimeout),
    "wifi gone": drops(httpx2.ReadError),
    "cut off": drops(httpx2.RemoteProtocolError),
    "a proxy's 502": answers(502),
    "a proxy's 504": answers(504),
    "a wifi page": answers(200),
}
#: It never got there, or was refused: nothing was done, and trying again is right.
NOT_DONE: dict[str, Fault] = {
    "offline": drops(httpx2.ConnectError),
    "no connection in time": drops(httpx2.ConnectTimeout),
    "refused": answers(403),
    "busy": answers(429),
}


class Wire(httpx2.AsyncBaseTransport):
    """The real way to the server; ``fault`` replaces what a request with ``on`` in it gets
    back, while there are ``left`` of them."""

    def __init__(self, fault: Fault, left: list[None], *, arrives: bool, on: bytes) -> None:
        self._real = httpx2.AsyncHTTPTransport()
        self._fault, self._left, self._arrives, self._on = fault, left, arrives, on

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if self._on not in await request.aread() or not self._left:
            return await self._real.handle_async_request(request)
        self._left.pop()
        if self._arrives:
            await (await self._real.handle_async_request(request)).aread()
        return self._fault(request)

    async def aclose(self) -> None:
        await self._real.aclose()


@asynccontextmanager
async def notes(
    fault: Fault, *, arrives: bool, times: int = 99, on: bytes = b'"tools/call"'
) -> AsyncIterator[tuple[ToolRegistry, Notes]]:
    state = Notes()
    left: list[None] = []

    def client() -> Client:
        return Client(http_transport(url, {}, transport=Wire(fault, left, arrives=arrives, on=on)))

    async with http_notes(state) as url:
        connector = McpConnector(McpServer(name="notes", label="Notes"), client)
        registry = ToolRegistry(await connector.tools())
        left.extend([None] * times)
        yield registry, state


async def ran(registry: ToolRegistry, name: str, **args: Any) -> ToolResult:
    call = ToolCall(id="c1", name=name, arguments_json=json.dumps(args))
    return (await registry.execute(call)).result


@pytest.mark.parametrize("why", LOST)
async def test_a_change_whose_answer_got_lost_may_have_gone_through(why: str) -> None:
    async with notes(LOST[why], arrives=True) as (registry, state):
        result = await ran(registry, "notes_add_note", title="Rent", body="Pay it")
    assert state.added == [("Rent", "Pay it")]  # it really was done
    assert result.is_error
    assert f"{MAY}: check Notes before trying again" in result.content
    assert "Try again in a few minutes" not in result.content
    assert "Bad Gateway" not in result.content


@pytest.mark.parametrize("why", NOT_DONE)
async def test_a_change_that_never_got_there_does_not_say_it_may_have(why: str) -> None:
    async with notes(NOT_DONE[why], arrives=False) as (registry, state):
        result = await ran(registry, "notes_add_note", title="Rent", body="Pay it")
    assert state.added == []
    assert result.is_error
    assert MAY not in result.content


async def test_an_answer_that_came_counts_though_the_goodbye_failed() -> None:
    state = Notes()

    @asynccontextmanager
    async def hangs_up_badly() -> AsyncIterator[Client]:
        async with Client(notes_server(state)) as client:
            yield client
        msg = "gone"
        raise httpx2.ReadError(msg)

    connector = McpConnector(
        McpServer(name="notes", label="Notes"), cast("ClientFactory", hangs_up_badly)
    )
    result = await connector.call("add_note", {"title": "Rent", "body": "Pay it"}, changes=True)
    assert "Added" in result.text


@pytest.mark.parametrize("why", LOST)
async def test_a_read_whose_answer_got_lost_is_done_again_by_itself(why: str) -> None:
    async with notes(LOST[why], arrives=True, times=2) as (registry, state):
        result = await ran(registry, "notes_search_notes", query="pasta")
    assert "Buy basil." in result.content
    assert state.searched == ["pasta"] * 3


async def test_a_read_nobody_answers_ends_after_three_tries() -> None:
    async with notes(LOST["too slow"], arrives=True) as (registry, state):
        result = await ran(registry, "notes_search_notes", query="pasta")
    assert state.searched == ["pasta"] * 3
    assert "Notes did not answer in time (Enzo tried 3 times" in result.content
    assert MAY not in result.content


@pytest.mark.parametrize("why", ["refused", "busy"])
async def test_a_service_that_says_no_or_slow_down_is_asked_once(why: str) -> None:
    asked = []

    def says(request: httpx2.Request) -> httpx2.Response:
        asked.append(why)
        return NOT_DONE[why](request)

    async with notes(says, arrives=False) as (registry, _):
        result = await ran(registry, "notes_search_notes", query="pasta")
    assert result.is_error
    assert asked == [why]


async def test_a_change_goes_out_once_the_connection_is_back() -> None:
    """Offline before anything was sent: the yes is still good, and nothing can happen twice."""
    async with notes(drops(httpx2.ConnectError), arrives=False, times=2, on=b"") as (reg, state):
        result = await ran(reg, "notes_add_note", title="Rent", body="Pay it")
    assert "Added" in result.content
    assert state.added == [("Rent", "Pay it")]


@pytest.mark.parametrize("why", ["too slow", "wifi gone", "a proxy's 502"])
async def test_a_github_release_whose_answer_got_lost_may_be_out(why: str) -> None:
    def github(request: httpx2.Request) -> httpx2.Response:
        return LOST[why](request)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(github)) as http:
        registry = ToolRegistry(rest_tools(lambda: TOKEN, http))
        result = await ran(
            registry, "github_create_release", owner="o", repo="r", tag="v1", notes="n"
        )
    assert f"{MAY}: check GitHub before trying again" in result.content
