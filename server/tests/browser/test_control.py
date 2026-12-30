"""Taking control of Enzo's browser on a real page (ADR 0111): the user's clicks and keys reach the
test shop, the approved-sites rule still holds, and Enzo learns only when control was held."""

import io
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from PIL import Image
from pydantic import SecretStr

from enzo.browser.control import ASK_TOOL
from enzo.browser.session import Browsers
from enzo.browser.tools import AskControlParams, browser_tools
from enzo.config import Settings
from enzo.context import conversation_var
from enzo.gateway.app import create_app
from enzo.store.repository import Store
from tests.browser.shop import Running
from tests.gateway.test_api import service

SIGN = "".join(["to", "ken"])
WEB = {"Origin": "http://127.0.0.1:8787"}


@pytest.fixture
async def chat(store: Store) -> uuid.UUID:
    return await store.create_conversation("main", "shopping")


@pytest.fixture
async def web(store: Store, browsers: Browsers, tmp_path: Path) -> AsyncIterator[Any]:
    cfg = Settings(env="test", config_dir=tmp_path, api_token=SecretStr(SIGN))
    app = create_app(cfg, service=service(store, {}))
    app.state.browsers = browsers
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://127.0.0.1:8787",
        headers={"Authorization": f"Bearer {SIGN}"},
    ) as client:
        yield client


def url(chat: uuid.UUID, rest: str = "") -> str:
    return f"/conversations/{chat}/browser/control{rest}"


async def centre(browsers: Browsers, chat: uuid.UUID, selector: str) -> tuple[float, float]:
    box = await browsers.get(chat).page.locator(selector).bounding_box()
    assert box is not None
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


async def test_the_users_clicks_and_keys_reach_the_page(
    web: Any, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    await browsers.start(chat, "sign in", [shop.url], f"{shop.url}/login")
    x, y = await centre(browsers, chat, "input[name=email]")
    r = await web.post(url(chat), headers=WEB)
    assert r.status_code == 200, r.text
    control = r.json()["control"]

    async def send(**event: Any) -> int:
        reply = await web.post(url(chat, "/input"), json={"control": control, **event}, headers=WEB)
        return int(reply.status_code)

    assert await send(kind="click", x=x, y=y) == 204
    assert await send(kind="type", text="ada@example.com") == 204
    assert await send(kind="key", key="Tab") == 204
    assert await send(kind="type", text="pw-typed-by-hand") == 204
    frame = await web.get(url(chat, "/frame"), params={"control": control})
    assert frame.status_code == 200
    with Image.open(io.BytesIO(frame.content)) as shot:
        assert shot.format == "JPEG"
    assert shop.record.sign_ins == []  # Enter was never pressed

    assert (await web.delete(url(chat), headers=WEB)).status_code == 204
    session = browsers.get(chat)
    assert await session.page.input_value("input[name=email]") == "ada@example.com"
    assert await session.page.input_value("input[name=pw]") == "pw-typed-by-hand"
    view = await session.view()
    assert any(note.startswith("The user had control") for note in view.notes)
    assert "pw-typed-by-hand" not in view.model_dump_json()  # the password field stays hidden


async def test_the_users_own_clicks_stay_on_the_approved_sites(
    web: Any, browsers: Browsers, shop: Running, attacker: Running, chat: uuid.UUID
) -> None:
    await browsers.start(chat, "look", [shop.url], f"{shop.url}/login")
    control = (await web.post(url(chat), headers=WEB)).json()["control"]
    session = browsers.peek(chat)
    assert session is not None
    # A link the user follows to a site the task never approved is blocked like Enzo's own.
    await session.page.evaluate(f"location.href = '{attacker.url}/login'")
    await session.page.wait_for_timeout(500)
    assert not session.page.url.startswith(attacker.url)  # Chrome shows its own error page
    assert not any("/login" in request for request in attacker.record.requests)
    # Off the approved sites, only Back works, and it brings the user back to the shop.
    typed = {"control": control, "kind": "type", "text": "x"}
    assert (await web.post(url(chat, "/input"), json=typed, headers=WEB)).status_code == 409
    back = {"control": control, "kind": "back"}
    assert (await web.post(url(chat, "/input"), json=back, headers=WEB)).status_code == 204
    assert session.page.url.startswith(shop.url)
    assert (await web.post(url(chat, "/input"), json=typed, headers=WEB)).status_code == 204


async def test_the_card_asks_and_the_step_reports_only_the_hand_back(
    web: Any, browsers: Browsers, shop: Running, chat: uuid.UUID
) -> None:
    conversation_var.set(str(chat))
    await browsers.start(chat, "look", [shop.url], f"{shop.url}/login")
    (ask,) = [t for t in browser_tools(browsers) if t.name == ASK_TOOL]
    assert ask.requires_approval
    assert ask.prepare is not None
    ready = await ask.prepare(
        AskControlParams(reason="solve the check that asks if you are a person")
    )
    assert ready.summary is not None
    assert ready.summary.startswith("Take control of the browser on ")
    assert "localhost" in ready.summary  # the page's own site, not the brain's words

    control = (await web.post(url(chat), headers=WEB)).json()["control"]
    assert control
    assert (await web.delete(url(chat), headers=WEB)).status_code == 204
    again = await ask.prepare(
        AskControlParams(reason="solve the check that asks if you are a person")
    )
    assert again.args == ready.args  # the same card after the page changed
    view = await ask.handler(again.args)
    assert any(note.startswith("The user had control") for note in view.notes)
    view = await ask.handler(again.args)
    assert any("did not take control" in note for note in view.notes)
