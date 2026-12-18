"""Home's weather panel: it asks for a location, then shows Open-Meteo's answer (ADR 0101)."""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr

from enzo.config import Settings
from enzo.gateway.app import create_app
from enzo.home.weather import FRESH_S, RETRY_S, Weather
from enzo.store.repository import Store
from tests.gateway.test_feed import Rig
from tests.subagents.fakes import close_all

FORECAST = {
    "current": {"temperature_2m": 61.4, "apparent_temperature": 58.6, "weather_code": 2},
    "daily": {"sunset": ["2026-12-18T16:54"]},
}


class OpenMeteo:
    def __init__(self, body: object = FORECAST, status: int = 200) -> None:
        self.body, self.status = body, status
        self.asked: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.asked.append(request)
        return httpx2.Response(self.status, content=json.dumps(self.body).encode())


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def rig(store: Store, tmp_path: Path) -> AsyncIterator[Rig]:
    try:
        yield Rig(store, tmp_path / "config")
    finally:
        await close_all()


def client(rig: Rig, weather: Weather | None, *, demo: bool = False) -> httpx2.AsyncClient:
    cfg = Settings(env="test", config_dir=rig.config_dir, demo=demo, api_token=SecretStr("t"))
    app = create_app(
        cfg,
        service=rig.helpers.service,
        background=rig.background,
        helpers=rig.helpers,
        workflows=rig.workflows,
    )
    app.state.weather = weather
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app),
        base_url="http://enzo",
        headers={"Authorization": "Bearer t"},
    )


def weather_of(meteo: OpenMeteo, clock: Clock | None = None) -> Weather:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(meteo.handle))
    return Weather(http, clock=clock or Clock())


async def panel(c: httpx2.AsyncClient) -> dict[str, Any]:
    r = await c.get("/home")
    assert r.status_code == 200, r.text
    found: dict[str, Any] = next(p for p in r.json()["panels"] if p["key"] == "weather")
    return found


async def test_the_panel_asks_for_a_location_and_nothing_is_sent_before(rig: Rig) -> None:
    meteo = OpenMeteo()
    async with client(rig, weather_of(meteo)) as c:
        found = await panel(c)

    assert (found["asks"], found["blocks"], found["builtin"]) == ("location", [], True)
    assert meteo.asked == []


async def test_a_shared_location_is_rounded_kept_and_shown(rig: Rig) -> None:
    meteo = OpenMeteo()
    async with client(rig, weather_of(meteo)) as c:
        r = await c.post(
            "/home/weather/location", json={"latitude": 37.33874, "longitude": -121.88528}
        )
        assert r.status_code == 204, r.text
        found = await panel(c)

    kept = json.loads((rig.config_dir / "home.json").read_text())["weather"]
    assert kept == {"latitude": 37.34, "longitude": -121.89, "unit": "fahrenheit"}
    assert found["asks"] is None
    assert found["blocks"] == [
        {"type": "summary", "text": "Partly cloudy, **61°F** now."},
        {
            "type": "tiles",
            "tiles": [
                {"value": "61°F", "label": "Partly cloudy"},
                {"value": "59°F", "label": "Feels like"},
                {"value": "4:54 PM", "label": "Sunset"},
            ],
        },
    ]
    sent = meteo.asked[0].url
    assert (sent.host, sent.params["latitude"], sent.params["longitude"]) == (
        "api.open-meteo.com",
        "37.34",
        "-121.89",
    )


async def test_celsius_is_asked_for_when_chosen(rig: Rig) -> None:
    meteo = OpenMeteo()
    async with client(rig, weather_of(meteo)) as c:
        await c.post(
            "/home/weather/location", json={"latitude": 51.5, "longitude": -0.12, "unit": "celsius"}
        )
        found = await panel(c)

    assert meteo.asked[0].url.params["temperature_unit"] == "celsius"
    assert found["blocks"][1]["tiles"][0]["value"] == "61°C"


async def test_an_answer_is_kept_for_half_an_hour(rig: Rig) -> None:
    meteo, clock = OpenMeteo(), Clock()
    async with client(rig, weather_of(meteo, clock)) as c:
        await c.post("/home/weather/location", json={"latitude": 1, "longitude": 2})
        await panel(c)
        clock.now = FRESH_S - 1
        await panel(c)
        assert len(meteo.asked) == 1
        clock.now = FRESH_S + 1
        await panel(c)

    assert len(meteo.asked) == 2


async def test_a_service_that_does_not_answer_says_so_and_home_still_loads(rig: Rig) -> None:
    async with client(rig, weather_of(OpenMeteo(status=503))) as c:
        await c.post("/home/weather/location", json={"latitude": 1, "longitude": 2})
        found = await panel(c)

    assert (found["state"], found["reason"], found["blocks"]) == (
        "failed",
        "The weather service did not answer.",
        [],
    )


async def test_a_failure_is_not_asked_again_every_time_home_redraws(rig: Rig) -> None:
    meteo, clock = OpenMeteo(status=503), Clock()
    async with client(rig, weather_of(meteo, clock)) as c:
        await c.post("/home/weather/location", json={"latitude": 1, "longitude": 2})
        for _ in range(3):
            assert (await panel(c))["state"] == "failed"
        assert len(meteo.asked) == 1
        meteo.status, clock.now = 200, RETRY_S + 1
        found = await panel(c)

    assert (found["state"], len(meteo.asked)) == ("on", 2)


async def test_an_odd_answer_fails_the_panel_and_not_home(rig: Rig) -> None:
    async with client(rig, weather_of(OpenMeteo(body={"current": {"weather_code": 1}}))) as c:
        await c.post("/home/weather/location", json={"latitude": 1, "longitude": 2})
        found = await panel(c)

    assert found["state"] == "failed"


async def test_forgetting_the_location_asks_again(rig: Rig) -> None:
    async with client(rig, weather_of(OpenMeteo())) as c:
        await c.post("/home/weather/location", json={"latitude": 1, "longitude": 2})
        r = await c.delete("/home/weather/location")
        assert r.status_code == 204
        found = await panel(c)

    assert found["asks"] == "location"
    assert "weather" not in json.loads((rig.config_dir / "home.json").read_text())


async def test_a_hidden_panel_asks_open_meteo_nothing(rig: Rig) -> None:
    meteo = OpenMeteo()
    async with client(rig, weather_of(meteo)) as c:
        await c.post("/home/weather/location", json={"latitude": 1, "longitude": 2})
        assert (await c.post("/home/panels/weather/hide")).status_code == 204
        found = await panel(c)

    assert (found["hidden"], found["blocks"], meteo.asked) == (True, [], [])


async def test_bad_coordinates_are_refused(rig: Rig) -> None:
    async with client(rig, weather_of(OpenMeteo())) as c:
        r = await c.post("/home/weather/location", json={"latitude": 91, "longitude": 0})

    assert r.status_code == 422


async def test_the_demo_has_no_weather_panel_and_takes_no_location(rig: Rig) -> None:
    async with client(rig, weather_of(OpenMeteo()), demo=True) as c:
        r = await c.get("/home")
        keys = [p["key"] for p in r.json()["panels"]]
        shared = await c.post("/home/weather/location", json={"latitude": 1, "longitude": 2})

    assert "weather" not in keys
    assert shared.status_code == 404
