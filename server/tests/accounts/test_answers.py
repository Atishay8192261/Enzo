"""What the services Enzo signs in to may answer when they are down or busy, or when something in
between answers for them (a hotel's Wi-Fi page, an office proxy): the sign-in stays, and the words
say what happened and the one thing to do."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest

from enzo.accounts.chatgpt import ChatGPTSignIn, host_id
from enzo.accounts.github import GitHubSignIn, SignInError, ThrottledError
from enzo.accounts.google import GoogleSignIn
from enzo.brain.errors import AuthError, BrainError, ProviderServerError, RateLimitError
from tests.accounts.fake_openai_auth import FakeOpenAIAuth
from tests.accounts.test_chatgpt import CALLBACK as CHATGPT_CALLBACK
from tests.accounts.vaults import file_store
from tests.connectors.fake_github_oauth import FakeClock, FakeGitHubOAuth
from tests.connectors.fake_google import CALLBACK, CLIENT, FakeGoogle

type Answer = tuple[int, str, str]

HTML = "text/html; charset=utf-8"
WIFI: Answer = (403, "<html>Sign in to Hotel Wi-Fi</html>", HTML)
ANSWERS: dict[str, tuple[Answer, str]] = {
    "down": ((503, "<html>Service Unavailable</html>", HTML), "is having trouble right now"),
    "broken": ((500, "{}", "application/json"), "is having trouble right now (HTTP 500)"),
    "busy": ((429, "{}", "application/json"), "is busy right now"),
    "wifi": (WIFI, "sign in there first"),
    "wifi 401": ((401, "<html>Log in</html>", HTML), "sign in there first"),
    "wifi 200": ((200, "<html>Welcome</html>", HTML), "sign in there first"),
}


class Between(httpx2.AsyncBaseTransport):
    """The network: passes on to the fake service, or answers in its place."""

    def __init__(self, service: httpx2.AsyncBaseTransport) -> None:
        self.service = service
        self.answer: Answer | None = None

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if self.answer is None:
            return await self.service.handle_async_request(request)
        status, text, kind = self.answer
        return httpx2.Response(status, text=text, headers={"content-type": kind})


@dataclass
class World:
    """One service's sign-in on a network, with its own clock."""

    net: Between
    sign_in: ChatGPTSignIn | GoogleSignIn | GitHubSignIn
    now: list[datetime]
    #: Signs in; the answer (None: the service's own) comes once the user is back from the page.
    enter: Callable[[Answer | None], Awaitable[tuple[str, str]]]


def chatgpt(tmp_path: Path) -> World:
    fake, now = FakeOpenAIAuth(), [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    net = Between(httpx2.MockTransport(fake))
    sign_in = ChatGPTSignIn(
        file_store(tmp_path),
        host_id(tmp_path),
        httpx2.AsyncClient(transport=net),
        on_change=lambda: None,
        now=lambda: now[0],
    )

    async def enter(answer: Answer | None) -> tuple[str, str]:
        attempt = sign_in.start(CHATGPT_CALLBACK)
        back = fake.browser(sign_in.authorize_url(attempt))
        net.answer = answer
        await sign_in.finish(back)
        return attempt.status, attempt.message or ""

    return World(net, sign_in, now, enter)


def google(tmp_path: Path) -> World:
    fake, now = FakeGoogle(), [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    net = Between(fake.transport())
    sign_in = GoogleSignIn(
        file_store(tmp_path),
        httpx2.AsyncClient(transport=net),
        shipped=CLIENT,
        now=lambda: now[0],
    )

    async def enter(answer: Answer | None) -> tuple[str, str]:
        attempt = sign_in.start(CALLBACK)
        back = fake.consent(sign_in.authorize_url(attempt))
        net.answer = answer
        await sign_in.finish(back)
        return attempt.status, attempt.message or ""

    return World(net, sign_in, now, enter)


def github(tmp_path: Path) -> World:
    fake, now = FakeGitHubOAuth(), [datetime(2026, 12, 7, 12, 0, tzinfo=UTC)]
    clock = FakeClock()
    net = Between(fake.transport())
    sign_in = GitHubSignIn(
        file_store(tmp_path),
        fake.client_id,
        httpx2.AsyncClient(transport=net),
        on_change=lambda: None,
        clock=clock.monotonic,
        now=lambda: now[0],
    )

    async def enter(answer: Answer | None) -> tuple[str, str]:
        attempt = await sign_in.start()
        fake.approve_latest()
        net.answer = answer
        while attempt.status == "pending":
            clock.advance(attempt.interval)
            await sign_in.poll(attempt.id)
        return attempt.status, attempt.message or ""

    return World(net, sign_in, now, enter)


WORLDS = [(chatgpt, "OpenAI"), (google, "Google"), (github, "GitHub")]


@pytest.mark.parametrize(("world", "who"), WORLDS)
@pytest.mark.parametrize("answer", list(ANSWERS))
async def test_a_sign_in_that_could_not_be_finished_says_why_and_what_to_do(
    tmp_path: Path, world: Callable[[Path], World], who: str, answer: str
) -> None:
    given, says = ANSWERS[answer]
    status, message = await world(tmp_path).enter(given)
    assert status == "failed"
    assert who in message
    assert says in message
    assert "refused" not in message
    assert "<" not in message
    assert "nothing was connected" in message


@pytest.mark.parametrize("answer", list(ANSWERS))
async def test_a_github_sign_in_that_could_not_start_says_so_too(
    tmp_path: Path, answer: str
) -> None:
    here = github(tmp_path)
    here.net.answer, says = ANSWERS[answer]
    assert isinstance(here.sign_in, GitHubSignIn)
    with pytest.raises((SignInError, ThrottledError)) as raised:
        await here.sign_in.start()
    assert says in str(raised.value)
    assert "refused" not in str(raised.value)


@pytest.mark.parametrize(("world", "who"), WORLDS)
@pytest.mark.parametrize("answer", list(ANSWERS))
async def test_a_renewal_nobody_really_answered_keeps_the_sign_in(
    tmp_path: Path, world: Callable[[Path], World], who: str, answer: str
) -> None:
    """A Wi-Fi page in the way must never sign anyone out."""
    here = world(tmp_path)
    assert (await here.enter(None))[0] == "connected"
    here.now[0] += timedelta(days=1)
    here.net.answer, says = ANSWERS[answer]
    with pytest.raises(BrainError) as raised:
        await here.sign_in.access_token()
    assert says in str(raised.value)
    assert who in str(raised.value)
    # Never an AuthError: that one asks for a new sign-in.
    assert not isinstance(raised.value, AuthError)
    kind = RateLimitError if answer == "busy" else ProviderServerError
    assert isinstance(raised.value, kind)
    here.net.answer = None
    assert await here.sign_in.access_token()  # back on its own
