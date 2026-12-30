"""The user's live view of the browser task (ADR 0099): read-only pictures, never kept."""

import asyncio
import io
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from PIL import Image, ImageChops
from pydantic import SecretStr

from enzo.browser.session import LOOK_GAP_S, STILL_GAP_S, Browsers
from enzo.config import Settings
from enzo.context import Notice, notice_var
from enzo.gateway.app import create_app
from enzo.store.repository import Store
from tests.browser.shop import Running
from tests.gateway.test_api import service

SIGN = "".join(["to", "ken"])


@pytest.fixture
async def chat(store: Store) -> uuid.UUID:
    return await store.create_conversation("main", "shopping")


@pytest.fixture
async def web(
    store: Store, browsers: Browsers, tmp_path: Path
) -> AsyncIterator[httpx2.AsyncClient]:
    cfg = Settings(env="test", config_dir=tmp_path, api_token=SecretStr(SIGN))
    app = create_app(cfg, service=service(store, {}))
    app.state.browsers = browsers
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://enzo",
        headers={"Authorization": f"Bearer {SIGN}"},
    ) as client:
        yield client


def preview(chat: uuid.UUID) -> str:
    return f"/conversations/{chat}/browser/preview"


async def test_the_preview_is_a_picture_that_is_never_kept_or_announced(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    browsers._close_later(chat)
    timer = browsers._idle[chat]
    seen: list[Notice] = []
    notice_var.set(seen.append)
    r = await web.get(preview(chat))
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"] == "no-store"
    with Image.open(io.BytesIO(r.content)) as shot:
        assert shot.format == "JPEG"
    assert seen == []  # the user is the one looking: no "Enzo is using the browser" sign
    assert browsers._idle[chat] is timer  # the idle timer is neither reset nor cancelled
    assert not timer.cancelled()


async def test_the_preview_needs_the_token(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    r = await web.get(preview(chat), headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


async def test_a_chat_without_a_browser_task_has_no_preview(
    web: httpx2.AsyncClient, chat: uuid.UUID
) -> None:
    assert (await web.get(preview(chat))).status_code == 404


async def test_an_unknown_chat_has_no_preview(web: httpx2.AsyncClient) -> None:
    assert (await web.get(preview(uuid.uuid4()))).status_code == 404


async def test_a_chat_in_the_trash_has_no_preview(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID, store: Store
) -> None:
    await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    await store.move_to_trash(chat)
    assert (await web.get(preview(chat))).status_code == 404


async def test_a_page_outside_the_approved_sites_is_not_shown(
    web: httpx2.AsyncClient,
    browsers: Browsers,
    shop: Running,
    chat: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    monkeypatch.setattr(type(session), "on_allowed_page", lambda _self: False)
    r = await web.get(preview(chat))
    assert r.status_code == 409
    assert "not an approved site" in r.json()["detail"]


async def test_a_page_that_leaves_the_approved_sites_while_the_picture_is_taken_is_not_shown(
    web: httpx2.AsyncClient,
    browsers: Browsers,
    shop: Running,
    chat: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    take = session.page.screenshot

    async def leaves(**options: Any) -> bytes:
        shot = await take(**options)
        monkeypatch.setattr(type(session), "on_allowed_page", lambda _self: False)
        return shot

    monkeypatch.setattr(session.page, "screenshot", leaves)
    r = await web.get(preview(chat))
    assert r.status_code == 409
    assert "not an approved site" in r.json()["detail"]


async def test_the_view_keeps_moving_while_a_step_has_the_page(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    async with session.lock:
        assert (await web.get(preview(chat))).status_code == 200


async def test_a_browser_that_is_still_opening_its_first_page_is_not_shown_as_a_white_one(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    await session.page.goto("about:blank")
    r = await web.get(preview(chat))
    assert r.status_code == 409
    assert "still opening" in r.json()["detail"]


async def test_two_windows_share_one_picture(
    web: httpx2.AsyncClient,
    browsers: Browsers,
    shop: Running,
    chat: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    take, taken = session.page.screenshot, 0

    async def counted(**options: Any) -> bytes:
        nonlocal taken
        taken += 1
        return await take(**options)

    monkeypatch.setattr(session.page, "screenshot", counted)
    one, two = await asyncio.gather(web.get(preview(chat)), web.get(preview(chat)))
    assert one.status_code == two.status_code == 200
    assert one.content == two.content
    assert taken == 1


async def test_a_page_that_moves_is_looked_at_faster_than_one_that_stands_still(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")

    async def wait_after_two_pictures() -> float:
        for _ in range(2):
            assert (await web.get(preview(chat))).status_code == 200
        return session._next_look - time.monotonic()

    assert LOOK_GAP_S < await wait_after_two_pictures() <= STILL_GAP_S
    await session.page.evaluate(
        "setInterval(() => { document.body.style.background = `hsl(${Date.now() % 360} 90% 50%)`"
        "}, 5)"
    )
    assert await wait_after_two_pictures() <= LOOK_GAP_S


async def test_a_stop_while_the_picture_is_taken_is_said_plainly(
    web: httpx2.AsyncClient,
    browsers: Browsers,
    shop: Running,
    chat: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    take = session.page.screenshot

    async def stopped(**options: Any) -> bytes:
        await browsers.stop(chat)
        return await take(**options)

    monkeypatch.setattr(session.page, "screenshot", stopped)
    assert (await web.get(preview(chat))).status_code == 409
    assert (await web.get(preview(chat))).status_code == 404


#: The secret boxes are magenta, and nothing else on these pages is: a magenta point in a picture
#: is a secret box that was not blacked out.
BOX = "position:absolute;left:40px;width:220px;height:40px;border:0;background:#f0f;color:#f0f"
#: Password, card and code boxes that jump, one or two at a time: never twice in the same places,
#: so a picture that spans a jump can always be told, however slow the computer.
RESTLESS = f"""<!doctype html><body style="height:3000px"><h1>Sign in</h1><script>
const kinds = [
  ["password", "pw", ""], ["text", "card", "cc-number"], ["text", "otp", "one-time-code"]];
let n = 0;
setInterval(() => {{
  document.querySelectorAll("input").forEach((el) => el.remove());
  for (let more = ++n % 2; more >= 0; more--) {{
    const el = document.createElement("input");
    [el.type, el.name, el.autocomplete] = kinds[(n + more) % 3];
    el.value = "4242424242424242";
    el.style.cssText = "{BOX};top:" + (60 + ((n * 97) % 500) + more * 60) + "px";
    document.body.append(el);
  }}
}}, 130);
</script>"""


def shows_a_secret(picture: bytes) -> bool:
    with Image.open(io.BytesIO(picture)) as shot:
        r, g, b = shot.convert("RGB").split()
    high = r.point(lambda v: 255 if v > 190 else 0), b.point(lambda v: 255 if v > 190 else 0)
    low = g.point(lambda v: 255 if v < 90 else 0)
    return ImageChops.multiply(ImageChops.multiply(*high), low).getbbox() is not None


async def test_no_picture_ever_shows_a_secret_box_that_appears_and_moves(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    await session.page.set_content(RESTLESS)
    pictures, until = [], time.monotonic() + 4
    while time.monotonic() < until:
        r = await web.get(preview(chat))
        if r.status_code == 200:
            pictures.append(r.content)
    assert len(pictures) >= 3
    assert [n for n, picture in enumerate(pictures) if shows_a_secret(picture)] == []
    # The check itself sees one: the same page, taken with nothing blacked out.
    await session.page.locator("input").first.wait_for()
    assert any([shows_a_secret(await session.page.screenshot()) for _ in range(8)])


@pytest.mark.parametrize("change", ["box.hidden = false", "box.style.top = '400px'"])
async def test_a_secret_box_that_appears_or_moves_during_a_picture_is_blacked_out(
    web: httpx2.AsyncClient,
    browsers: Browsers,
    shop: Running,
    chat: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    hidden = "hidden" if "hidden" in change else ""
    await session.page.set_content(f"<input id=box type=password {hidden} style='{BOX};top:80px'>")
    take = session.page.screenshot

    async def changed_just_before(**options: Any) -> bytes:
        await session.page.evaluate(change)
        return await take(**options)

    monkeypatch.setattr(session.page, "screenshot", changed_just_before)
    r = await web.get(preview(chat))
    assert r.status_code == 200
    assert shows_a_secret(await take())
    assert not shows_a_secret(r.content)


async def test_a_secret_box_inside_a_frame_is_blacked_out(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    """A shop's card boxes are often a payment company's frame."""
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    card = f"<input name=card autocomplete=cc-number value=4242 style='{BOX};top:30px'>"
    frame = "margin:50px;width:400px;height:200px"
    await session.page.set_content(f'<h1>Pay</h1><iframe style="{frame}" srcdoc="{card}">')
    await session.page.frame_locator("iframe").locator("input").wait_for()
    assert shows_a_secret(await session.page.screenshot())
    assert not shows_a_secret((await web.get(preview(chat))).content)
    assert not shows_a_secret(await session.screenshot())


async def test_a_frame_that_has_not_loaded_does_not_stop_the_view(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    await session.page.set_content(
        f'<h1>News</h1><div style="height:9000px"></div><iframe loading="lazy" src="{shop.url}">'
    )
    assert (await web.get(preview(chat))).status_code == 200
