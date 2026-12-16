"""Phone pings through ntfy (EZ-20, ADR 0083): off until turned on, a secret topic in the vault,
and only fixed words, never the notification's own, reach the relay."""

import json
import logging
from pathlib import Path

import httpx2
import pytest

from enzo.accounts.vault import generate_key, open_vault
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.phone import PHONE_FILE, TEST_PING, Phone, PhoneError, kind_of
from enzo.schedule.notify import WAITING_TITLE

PRIVATE = "Pick up Dana's insulin at 15:00"


class Relay:
    """An ntfy server: what was posted to it, and what it answers."""

    def __init__(self, status: int = 200) -> None:
        self.posts: list[httpx2.Request] = []
        self.status = status

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        if self.status == 0:
            raise httpx2.ConnectError("down", request=request)
        self.posts.append(request)
        return httpx2.Response(self.status, json={"id": "x"})

    def texts(self) -> list[str]:
        return [r.content.decode() for r in self.posts]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def phone(tmp_path: Path, relay: Relay, clock: Clock | None = None, *, vault: bool = True) -> Phone:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(relay.handle))
    kept = open_vault(tmp_path / "vault", generate_key()) if vault else None
    return Phone(tmp_path / "config", kept, http, clock=clock or Clock())


async def test_it_is_off_until_turned_on_with_a_secret_topic_kept_in_the_vault(
    tmp_path: Path,
) -> None:
    relay = Relay()
    p = phone(tmp_path, relay)
    assert p.state().on is False
    assert await p.ping("reminder") is False  # off: nothing is posted
    assert relay.posts == []
    state = p.turn_on()
    assert state.on is True
    assert state.server == "https://ntfy.sh"
    assert state.topic is not None
    assert len(state.topic) == 32
    assert state.subscribe == f"https://ntfy.sh/{state.topic}"
    # The topic is a secret: in the vault, never in the settings file.
    saved = (tmp_path / "config" / PHONE_FILE).read_text()
    assert state.topic not in saved
    assert json.loads(saved) == {"server": "https://ntfy.sh"}
    assert p.turn_on().topic == state.topic  # on again keeps the subscription
    p.turn_off()
    assert p.state().on is False
    assert p.turn_on().topic != state.topic  # a new subscription after off


async def test_without_a_vault_it_cannot_be_turned_on(tmp_path: Path) -> None:
    p = phone(tmp_path, Relay(), vault=False)
    with pytest.raises(PhoneError, match="no safe place"):
        p.turn_on()
    assert p.state().on is False


@pytest.mark.parametrize(
    "server",
    [
        "http://ntfy.example.com",
        "ftp://ntfy.example.com",
        "https://user:pw@ntfy.example.com",
        "https://user@ntfy.example.com",
        "https://ntfy.example.com/path",
        "https://ntfy.example.com?x=1",
        "ntfy.example.com",
        "https://",
    ],
)
async def test_a_server_must_be_https_or_this_computer(tmp_path: Path, server: str) -> None:
    p = phone(tmp_path, Relay())
    with pytest.raises(PhoneError, match="https://"):
        p.turn_on(server)
    assert p.state().on is False


@pytest.mark.parametrize(
    "server", ["https://ntfy.example.com", "https://ntfy.example.com/", "http://localhost:8080"]
)
async def test_the_users_own_server_is_kept(tmp_path: Path, server: str) -> None:
    relay = Relay()
    p = phone(tmp_path, relay)
    state = p.turn_on(server)
    assert state.server == server.rstrip("/")
    assert await p.ping("update") is True
    assert str(relay.posts[0].url) == f"{server.rstrip('/')}/{state.topic}"


async def test_a_ping_carries_fixed_words_never_the_notifications_own(tmp_path: Path) -> None:
    relay = Relay()
    clock = Clock()
    p = phone(tmp_path, relay, clock)
    p.turn_on()
    reminders = p.alongside(lambda _title, _body: _async_false(), lambda _title: "reminder")
    assert await reminders("Enzo reminder", PRIVATE) is True
    clock.now += 600
    reports = p.alongside(lambda _title, _body: _async_false(), kind_of)
    await reports(WAITING_TITLE, f"Waiting: {PRIVATE}")
    clock.now += 600
    await reports("Enzo: workflow", PRIVATE)
    assert relay.texts() == ["Enzo has a reminder", "An approval is waiting", "Enzo has an update"]
    for post in relay.posts:
        assert post.method == "POST"
        assert post.headers["title"] == "Enzo"
        sent = post.content.decode() + json.dumps(dict(post.headers))
        assert "Dana" not in sent
        assert "insulin" not in sent


async def test_the_desktop_notification_still_shows_and_says_how_it_went(tmp_path: Path) -> None:
    shown: list[tuple[str, str]] = []

    async def local(title: str, body: str) -> bool:
        shown.append((title, body))
        return True

    relay = Relay(status=0)  # the relay is down
    p = phone(tmp_path, relay)
    p.turn_on()
    both = p.alongside(local, kind_of)
    assert await both("Enzo: watch", PRIVATE) is True
    assert shown == [("Enzo: watch", PRIVATE)]


async def test_a_burst_is_one_ping(tmp_path: Path) -> None:
    relay = Relay()
    clock = Clock()
    p = phone(tmp_path, relay, clock)
    p.turn_on()
    for _ in range(5):
        await p.ping("update")
    await p.ping("reminder")  # other words go out
    clock.now += 119
    await p.ping("update")
    assert relay.texts() == ["Enzo has an update", "Enzo has a reminder"]
    clock.now += 2
    await p.ping("update")
    assert relay.texts()[-1] == "Enzo has an update"
    assert len(relay.posts) == 3


async def test_a_ping_that_failed_does_not_hold_back_the_next(tmp_path: Path) -> None:
    relay = Relay(status=500)
    p = phone(tmp_path, relay)
    p.turn_on()
    assert await p.ping("reminder") is False
    relay.status = 200
    assert await p.ping("reminder") is True  # the phone has not heard it yet


@pytest.mark.parametrize("status", [0, 500, 429, 404])
async def test_a_relay_that_fails_is_logged_without_the_topic(
    tmp_path: Path, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    p = phone(tmp_path, Relay(status=status))
    topic = p.turn_on().topic
    assert topic is not None
    with caplog.at_level(logging.INFO):
        assert await p.ping("reminder") is False
    # Enzo's own lines (the only loggers its log file keeps, enzo.logs.LOGGERS).
    ours = [r for r in caplog.records if r.name.startswith("enzo")]
    assert [r.getMessage() for r in ours] == ["phone.failed"]
    said = json.dumps([r.__dict__ for r in ours], default=str)
    assert topic not in said
    assert "ntfy.sh" not in said


async def test_a_test_ping_goes_out_even_after_a_ping(tmp_path: Path) -> None:
    relay = Relay()
    p = phone(tmp_path, relay)
    p.turn_on()
    await p.ping("update")
    assert await p.test() is True
    assert await p.test() is True  # a test is never held back
    assert relay.texts() == ["Enzo has an update", TEST_PING, TEST_PING]


async def test_a_broken_settings_file_falls_back_to_the_public_relay(tmp_path: Path) -> None:
    relay = Relay()
    p = phone(tmp_path, relay)
    topic = p.turn_on("https://ntfy.example.com").topic
    (tmp_path / "config" / PHONE_FILE).write_text("not json")
    assert p.state().server == "https://ntfy.sh"
    assert p.state().topic == topic
    (tmp_path / "config" / PHONE_FILE).write_text('{"server": "http://evil.example"}')
    assert p.state().server == "https://ntfy.sh"  # a server it would refuse is never used


def test_only_waiting_titles_are_approvals() -> None:
    assert kind_of(WAITING_TITLE) == "waiting"
    assert kind_of("Enzo: helper") == "update"
    assert kind_of(f"{WAITING_TITLE} now") == "update"


async def _async_false() -> bool:
    return False


async def test_the_gateway_turns_pings_on_tests_them_and_turns_them_off(tmp_path: Path) -> None:
    relay = Relay()
    app = create_app(Settings(env="test", config_dir=tmp_path))
    app.state.phone = phone(tmp_path, relay)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
        off = {"on": False, "server": "https://ntfy.sh", "topic": None, "subscribe": None}
        assert (await c.get("/phone")).json() == off
        assert (await c.post("/phone/test")).status_code == 409  # off: nothing to test
        bad = await c.put("/phone", json={"server": "http://ntfy.example.com"})
        assert bad.status_code == 422
        assert "https://" in bad.json()["detail"]
        on = (await c.put("/phone", json={})).json()
        assert on["on"] is True
        assert on["subscribe"] == f"https://ntfy.sh/{on['topic']}"
        assert (await c.post("/phone/test")).json() == {"sent": True}
        assert relay.texts() == [TEST_PING]
        own = (await c.put("/phone", json={"server": "https://ntfy.example.com"})).json()
        assert (own["server"], own["topic"]) == ("https://ntfy.example.com", on["topic"])
        assert (await c.delete("/phone")).json()["on"] is False
