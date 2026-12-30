"""Taking control of Enzo's browser (ADR 0111), without a real browser: the rules around the page.
The real page is driven in tests/browser/test_control.py."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from enzo.browser.control import IDLE_S, MAX_S, Clock
from enzo.browser.session import Browsers, BrowserToolError, Session
from enzo.browser.sites import site_of
from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.store.repository import Store
from tests.gateway.test_api import service

SIGN = "".join(["to", "ken"])
SITE = "https://shop.test"
WEB = {"Origin": "http://127.0.0.1:8787"}


class Mouse:
    def __init__(self, done: list[tuple[Any, ...]]) -> None:
        self.done = done

    async def click(self, x: float, y: float, click_count: int = 1) -> None:
        self.done.append(("click", x, y, click_count))

    async def move(self, x: float, y: float) -> None:
        self.done.append(("move", x, y))

    async def wheel(self, dx: float, dy: float) -> None:
        self.done.append(("wheel", dx, dy))


class Keyboard:
    def __init__(self, done: list[tuple[Any, ...]]) -> None:
        self.done = done

    async def type(self, text: str) -> None:
        self.done.append(("type", text))

    async def press(self, key: str) -> None:
        self.done.append(("press", key))


class Fields:
    async def evaluate_all(self, _js: str) -> list[Any]:
        return []

    def nth(self, _i: int) -> "Fields":
        return self


class Page:
    """Only what control uses: a page that records what reached it."""

    def __init__(self) -> None:
        self.url = f"{SITE}/login"
        self.done: list[tuple[Any, ...]] = []
        self.shots: list[dict[str, Any]] = []
        self.mouse = Mouse(self.done)
        self.keyboard = Keyboard(self.done)
        self.frames = [self]

    async def evaluate(self, _js: str) -> list[int]:
        return [800, 600]

    async def go_back(self, **_options: float) -> None:
        self.done.append(("back",))

    def locator(self, _selector: str) -> Fields:
        return Fields()

    async def screenshot(self, **options: Any) -> bytes:
        self.shots.append(options)
        return b"\x89PNG-frame"


class Time:
    def __init__(self) -> None:
        self.now = 1000.0

    def clock(self) -> Clock:
        return Clock(lambda: self.now, lambda: datetime(2026, 12, 18, 10, 2, tzinfo=UTC))


@pytest.fixture
def time() -> Time:
    return Time()


@pytest.fixture
async def chat(store: Store) -> uuid.UUID:
    return await store.create_conversation("main", "shopping")


@pytest.fixture
def browsers(tmp_path: Path) -> Browsers:
    return Browsers(tmp_path / "profile", headless=True)


@pytest.fixture
def page(browsers: Browsers, chat: uuid.UUID, time: Time) -> Page:
    p = Page()
    session = Session(chat, "sign in", [site_of(SITE)], object(), p)  # type: ignore[arg-type]
    session.clock = time.clock()
    browsers._sessions[chat] = session
    return p


async def client(store: Store, browsers: Browsers, tmp_path: Path, *, demo: bool = False) -> Any:
    cfg = Settings(env="test", config_dir=tmp_path, api_token=SecretStr(SIGN), demo=demo)
    app = create_app(cfg, service=service(store, {}))
    app.state.browsers = browsers
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://127.0.0.1:8787",
        headers={"Authorization": f"Bearer {SIGN}"},
    )


@pytest.fixture
async def web(store: Store, browsers: Browsers, tmp_path: Path) -> AsyncIterator[Any]:
    async with await client(store, browsers, tmp_path) as c:
        yield c


def url(chat: uuid.UUID, rest: str = "") -> str:
    return f"/conversations/{chat}/browser/control{rest}"


async def take(web: Any, chat: uuid.UUID) -> str:
    r = await web.post(url(chat), headers=WEB)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["site"] == "shop.test"
    assert (body["idle_s"], body["max_s"]) == (IDLE_S, MAX_S)
    return str(body["control"])


async def test_the_user_drives_the_page_and_enzo_learns_only_when(
    web: Any, browsers: Browsers, chat: uuid.UUID, page: Page
) -> None:
    control = await take(web, chat)
    assert (await web.get(url(chat))).json()["active"] is True
    assert "control" not in (await web.get(url(chat))).json()  # the secret is given once

    # Enzo's own steps wait while the user has control.
    with pytest.raises(BrowserToolError, match="the user has control"):
        browsers.get(chat)

    for event in (
        {"kind": "click", "x": 10, "y": 20},
        {"kind": "type", "text": "ada@example.com"},
        {"kind": "key", "key": "Tab"},
        {"kind": "scroll", "x": 5, "y": 5, "dx": 0, "dy": 300},
        {"kind": "back"},
    ):
        r = await web.post(url(chat, "/input"), json={"control": control, **event}, headers=WEB)
        assert r.status_code == 204, r.text
    assert page.done == [
        ("click", 10, 20, 1),
        ("type", "ada@example.com"),
        ("press", "Tab"),
        ("move", 5, 5),
        ("wheel", 0, 300),
        ("back",),
    ]
    frame = await web.get(url(chat, "/frame"), params={"control": control})
    assert frame.status_code == 200
    assert frame.headers["cache-control"] == "no-store"

    assert (await web.delete(url(chat), headers=WEB)).status_code == 204
    session = browsers.get(chat)  # Enzo's steps go on
    assert session.notes == [
        "The user had control of the browser from 10:02 to 10:02 UTC (they handed it back). "
        "Look at the page again before the next step: it may have changed."
    ]
    assert "ada@example.com" not in repr(session.notes)
    assert (await web.delete(url(chat), headers=WEB)).status_code == 404


async def test_only_the_holder_of_this_control_can_use_it(
    web: Any, chat: uuid.UUID, page: Page
) -> None:
    control = await take(web, chat)
    assert (await web.post(url(chat), headers=WEB)).status_code == 409  # one at a time
    wrong = {"control": "x" * 32, "kind": "type", "text": "hi"}
    assert (await web.post(url(chat, "/input"), json=wrong, headers=WEB)).status_code == 409
    assert (await web.get(url(chat, "/frame"), params={"control": "nope"})).status_code == 409
    await web.delete(url(chat), headers=WEB)
    old = {"control": control, "kind": "type", "text": "hi"}
    assert (await web.post(url(chat, "/input"), json=old, headers=WEB)).status_code == 409
    assert page.done == []


async def test_only_enzos_web_app_takes_control(web: Any, chat: uuid.UUID, page: Page) -> None:
    assert (await web.post(url(chat))).status_code == 403  # the terminal, the SDK, curl
    other = await web.post(url(chat), headers={"Origin": "http://evil.test"})
    assert other.status_code == 403
    assert page.done == []


@pytest.mark.parametrize(
    "event",
    [
        {"kind": "key", "key": "Control+S"},  # save the page
        {"kind": "key", "key": "F12"},
        {"kind": "click", "x": 900, "y": 20},  # outside the page
        {"kind": "type", "text": "x" * 501},
        {"kind": "drag", "x": 1, "y": 1},
    ],
)
async def test_only_plain_input_inside_the_page_is_sent(
    event: dict[str, Any], web: Any, chat: uuid.UUID, page: Page
) -> None:
    control = await take(web, chat)
    r = await web.post(url(chat, "/input"), json={"control": control, **event}, headers=WEB)
    assert r.status_code in (409, 422)
    assert page.done == []


async def test_input_off_the_approved_sites_is_refused_except_back(
    web: Any, chat: uuid.UUID, page: Page
) -> None:
    control = await take(web, chat)
    page.url = "https://evil.test/login"
    typed = {"control": control, "kind": "type", "text": "secret"}
    r = await web.post(url(chat, "/input"), json=typed, headers=WEB)
    assert r.status_code == 409
    assert "not an approved site" in r.json()["detail"]
    frame = await web.get(url(chat, "/frame"), params={"control": control})
    assert frame.status_code == 409  # nothing of another site is shown
    back = {"control": control, "kind": "back"}
    assert (await web.post(url(chat, "/input"), json=back, headers=WEB)).status_code == 204
    assert page.done == [("back",)]


async def test_control_ends_after_idle_or_in_all(
    web: Any, browsers: Browsers, chat: uuid.UUID, page: Page, time: Time
) -> None:
    control = await take(web, chat)
    time.now += IDLE_S - 1
    typed = {"control": control, "kind": "type", "text": "a"}
    assert (await web.post(url(chat, "/input"), json=typed, headers=WEB)).status_code == 204
    time.now += IDLE_S - 1  # input keeps it alive
    assert (await web.get(url(chat))).json()["active"] is True
    time.now += 2
    assert (await web.get(url(chat))).json()["active"] is False
    assert "it timed out" in browsers.get(chat).notes[0]

    control = await take(web, chat)
    for _ in range(int(MAX_S // 100)):
        time.now += 100
        typed = {"control": control, "kind": "type", "text": "a"}
        await web.post(url(chat, "/input"), json=typed, headers=WEB)
    assert (await web.get(url(chat))).json()["active"] is False


async def test_frames_are_paced(web: Any, chat: uuid.UUID, page: Page, time: Time) -> None:
    control = await take(web, chat)
    assert (await web.get(url(chat, "/frame"), params={"control": control})).status_code == 200
    assert (await web.get(url(chat, "/frame"), params={"control": control})).status_code == 429
    time.now += 0.25
    assert (await web.get(url(chat, "/frame"), params={"control": control})).status_code == 200
    # In CSS pixels: a point on the picture is the point the click lands on, on any screen.
    assert [shot["scale"] for shot in page.shots] == ["css", "css"]


async def test_no_task_no_control(web: Any, chat: uuid.UUID) -> None:
    assert (await web.post(url(chat), headers=WEB)).status_code == 404
    assert (await web.post(url(uuid.uuid4()), headers=WEB)).status_code == 404


async def test_off_in_the_demo(
    store: Store, browsers: Browsers, tmp_path: Path, chat: uuid.UUID, page: Page
) -> None:
    async with await client(store, browsers, tmp_path, demo=True) as c:
        r = await c.post(f"/api{url(chat)}", headers=WEB)
        assert r.status_code in (403, 404)
    assert page.done == []


class Context:
    """A browser context that only closes."""

    async def close(self) -> None:
        return None


async def test_take_control_of_a_page_that_gave_way_says_why_not_a_dead_button(
    web: Any, browsers: Browsers, chat: uuid.UUID, page: Page
) -> None:
    kept = browsers._sessions[chat]
    kept.context = Context()  # type: ignore[assignment]
    kept.kept_for_user = True  # its turn ended on a page that asks for a password
    await browsers._make_room()  # another chat's task needs the browser
    r = await web.post(url(chat), headers=WEB)
    assert r.status_code == 409
    assert r.json()["detail"] == (
        "Enzo closed this page because another chat needed the browser before you took control. "
        "Ask Enzo to open it again."
    )
    assert (await web.post(url(uuid.uuid4()), headers=WEB)).status_code == 404  # others: as before


async def test_a_turn_that_ends_leaves_the_page_to_the_user_in_control(
    web: Any, browsers: Browsers, chat: uuid.UUID, page: Page
) -> None:
    await take(web, chat)
    await browsers.turn_ended(chat, "final_answer")
    assert browsers.active(chat)  # kept for the user, closed later if left
    assert chat in browsers._idle


async def test_a_reopened_chat_says_which_site_its_browser_is_on(
    web: Any, browsers: Browsers, chat: uuid.UUID, page: Page
) -> None:
    """A card may ask the user to take control: after a reload the app must find the browser."""
    assert (await web.get(f"/conversations/{chat}")).json()["browser"] == "shop.test"
    browsers._sessions.clear()
    assert (await web.get(f"/conversations/{chat}")).json()["browser"] is None
