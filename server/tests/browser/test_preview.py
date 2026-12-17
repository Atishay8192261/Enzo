"""The user's live preview of the browser task (ADR 0099): one read-only picture, never kept."""

import io
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from pydantic import SecretStr

from enzo.browser.session import Browsers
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


async def test_the_preview_is_a_png_that_is_never_kept_or_announced(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    browsers._close_later(chat)
    timer = browsers._idle[chat]
    seen: list[Notice] = []
    notice_var.set(seen.append)
    r = await web.get(preview(chat))
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "no-store"
    with Image.open(io.BytesIO(r.content)) as shot:
        assert shot.format == "PNG"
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


async def test_a_step_in_progress_makes_the_preview_say_busy(
    web: httpx2.AsyncClient,
    browsers: Browsers,
    shop: Running,
    chat: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("enzo.gateway.browser_preview.LOCK_WAIT_S", 0.1)
    session = await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    async with session.lock:
        r = await web.get(preview(chat))
    assert r.status_code == 409
    assert "busy" in r.json()["detail"]


async def test_a_second_preview_within_a_second_is_refused(
    web: httpx2.AsyncClient, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    await browsers.start(chat, "look", [shop.url], f"{shop.url}/checkout")
    assert (await web.get(preview(chat))).status_code == 200
    assert (await web.get(preview(chat))).status_code == 429
