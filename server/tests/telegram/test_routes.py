"""``/telegram``: the owner pairs with the code the bot showed, and picks where reports go."""

from pathlib import Path

import httpx2

from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.gateway.connections import SERVICES
from enzo.store.repository import Store
from tests.telegram.fake_bot_api import OWNER
from tests.telegram.rig import code_in, rig, settled


async def test_pairing_and_deliveries_over_http(store: Store, tmp_path: Path) -> None:
    async with rig(store, tmp_path) as r:
        app = create_app(Settings(env="test"), service=r.service)
        app.state.telegram = r.bridge
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
            first = (await c.get("/telegram")).json()
            assert first["connected"]
            assert not first["paired"]
            r.fake.says(OWNER, "/start")
            await settled(r)
            assert (await c.get("/telegram")).json()["waiting"] == ["Ana (@ana)"]
            code = code_in(r.fake.texts(OWNER["id"])[-1])

            bad = await c.post("/telegram/pair", json={"code": "12345"})
            assert bad.status_code == 422  # six digits
            wrong = "111111" if code != "111111" else "222222"
            refused = await c.post("/telegram/pair", json={"code": wrong})
            assert refused.status_code == 409
            assert "doesn't match" in refused.json()["detail"]

            ok = await c.post("/telegram/pair", json={"code": code, "timezone": "Asia/Kolkata"})
            assert ok.status_code == 200
            body = ok.json()
            assert (body["paired"], body["owner"], body["deliver"]) == (True, "Ana (@ana)", True)
            assert r.bridge.bot is not None
            assert r.bridge.bot.timezone == "Asia/Kolkata"

            off = await c.put("/telegram/deliver", json={"on": False})
            assert off.json()["deliver"] is False
            gone = await c.delete("/telegram/pairing")
            assert gone.json()["paired"] is False


async def test_without_a_bridge_the_routes_say_so(store: Store, tmp_path: Path) -> None:
    async with rig(store, tmp_path) as r:
        app = create_app(Settings(env="test"), service=r.service)
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://enzo") as c:
            assert (await c.get("/telegram")).status_code == 503


def test_telegram_is_an_account_that_takes_a_bot_token() -> None:
    telegram = SERVICES["telegram"]
    assert telegram.methods == ("api_key",)
    assert "BotFather" in telegram.purpose
