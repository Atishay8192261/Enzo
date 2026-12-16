"""Points the user typed (#172, ADR 0029, ADR 0080): coordinates in the user's own words are
theirs, like their street address; a Maps call that sends one asks first. A point Enzo never heard
from the user (one from an earlier Maps result: already Google's) goes without a card."""

import json
import time

import pytest

from enzo.agent.loop import TurnOutcome
from enzo.brain import Message, ToolCall
from enzo.brain.fake import ScriptedBrain
from enzo.connectors.maps import maps_tools
from enzo.privacy import Discretion, Rules
from enzo.privacy.detect import Known, coordinates_in, detect
from enzo.tools import ToolRegistry
from enzo.tools.registry import Channel, Outgoing
from tests.agent.test_loop import run
from tests.connectors.fake_maps import client_for, fake_maps
from tests.fakes import fake_key

HOME = (37.3349, -122.009)


def places(text: str, channel: Channel = "search", known: Known | None = None) -> list[str]:
    found = detect(Outgoing(text, channel), known or Known(places=(HOME,)))
    return [f.words or "" for f in found if f.kind == "location"]


def test_points_are_read_from_the_users_words() -> None:
    assert coordinates_in(
        [
            "I live at 37.3349, -122.0090, by the park",
            "The cabin is at 46.8523° N, 121.7603° W.",
            "Meet at -33.8568,151.2153",
            "Office 51.50 -0.12",
        ]
    ) == [HOME, (46.8523, -121.7603), (-33.8568, 151.2153), (51.5, -0.12)]


@pytest.mark.parametrize(
    "said",
    [
        "Tickets were 12.5, 30.0 and 45.0",  # one decimal: prices, not a point
        "Rated 4.5, 12.99 a month",
        "Costs 12.50, 3.5 with tax",
        "version 3.12, 2.10.4",  # a run of dots: versions
        "release 1.2.34, 5.67",
        "Total 112.34, 56.78",  # never the tail of a longer number
        "Somewhere near 95.1234, 10.1234",  # no latitude is past 90
        "at 45.1234, 190.1234",  # nor a longitude past 180
        "at 37.3349° W, 122.0090° N",  # the letters say longitude first: not a pair
        "37, -122",  # whole numbers say nothing precise
        "Gate 37, -122.25",
    ],
)
def test_other_numbers_are_not_points(said: str) -> None:
    assert coordinates_in([said]) == []


def test_a_point_is_the_users_when_it_rounds_to_theirs() -> None:
    assert places("37.33490, -122.00900") == ["37.33490, -122.00900"]
    assert places("weather at 37.335,-122.009") == ["37.335,-122.009"]  # rounded by the brain
    assert places("37.3358, -122.0081") == ["37.3358, -122.0081"]  # within ~100 m
    assert places("37.3372, -122.0090") == []  # a few hundred metres off: someone else's
    assert places("37.3349, -122.0113") == []
    assert places("37.34, -122.009") == []
    assert places("37.3349, -122.0090", known=Known()) == []  # never the user's: Google's own
    assert places("37.3349, -122.0090", channel="message") == ["37.3349, -122.0090"]


def test_a_point_the_user_typed_with_hemisphere_letters_still_matches() -> None:
    (cabin,) = coordinates_in(["46.8523° N, 121.7603° W"])
    assert places("46.85230, -121.76030", known=Known(places=(cabin,))) == ["46.85230, -121.76030"]
    assert places("46.8523 S, 121.7603 E", known=Known(places=(cabin,))) == []


def test_a_minus_sign_and_a_hemisphere_letter_together_name_one_side() -> None:
    """Devin on #174: "-33.86 S" flipped twice and read as north; the letter names the side."""
    sydney = (-33.8568, 151.2153)
    assert coordinates_in(["-33.8568 S, 151.2153 E"]) == [sydney]
    assert coordinates_in(["\u221233.8568° S, 151.2153° E"]) == [sydney]
    assert coordinates_in(["33.8568 S, -151.2153 W"]) == [(-33.8568, -151.2153)]
    assert coordinates_in(["-33.8568 N, -151.2153 E"]) == [(33.8568, 151.2153)]
    assert coordinates_in(["-33.8568 s, 151.2153 e"]) == [sydney]


def test_a_pasted_maps_link_or_a_typographic_minus_still_gives_the_point() -> None:
    """Devin on #174: a link's encoded comma and a Unicode minus (U+2212) hid the point."""
    link = "https://www.google.com/maps/search/?api=1&query=37.3349%2C-122.0090"
    assert coordinates_in([link]) == [HOME]
    assert coordinates_in([link.replace("%2C", "%2c")]) == [HOME]
    assert coordinates_in(["I'm at 37.3349, \u2212122.0090"]) == [HOME]
    assert coordinates_in(["Sydney: \u221233.8568, 151.2153"]) == [(-33.8568, 151.2153)]
    assert coordinates_in(["Lima: \u201312.0464, \u201377.0428"]) == [(-12.0464, -77.0428)]
    assert places(link) == ["37.3349%2C-122.0090"]  # the words on the card are the link's own
    assert places("37.3349, \u2212122.0090") == ["37.3349, \u2212122.0090"]


def test_a_padded_table_is_read_in_linear_time() -> None:
    """Devin on #174: padding after a decimal made the scan cubic (1,600 spaces took 20 s)."""
    pad = " " * 20_000
    rows = [f"12.34{pad}total", f"12.34{pad}56.78 x", f"12.35 56.79{pad}x"]
    started = time.perf_counter()
    assert coordinates_in(rows) == [(12.34, 56.78), (12.35, 56.79)]
    assert time.perf_counter() - started < 1


# ---------- through a real Maps call ----------

WEATHER_HERE = {"location": {"latLng": {"latitude": 37.335, "longitude": -122.009}}}


async def _weather(
    said: str, rules: Rules
) -> tuple[TurnOutcome, list[tuple[str, dict[str, object]]]]:
    server, state = fake_maps()
    tools = await maps_tools(lambda: fake_key("maps"), connect=lambda: client_for(server))
    call = ToolCall(id="w1", name="maps_lookup_weather", arguments_json=json.dumps(WEATHER_HERE))
    brain = ScriptedBrain([Message.assistant(tool_calls=(call,)), Message.assistant("Sunny.")])
    _, out = await run(brain, ToolRegistry(tools), [Message.user(said)], privacy=Discretion(rules))
    return out, state.calls


async def test_a_maps_call_carrying_a_point_the_user_typed_asks_first(rules: Rules) -> None:
    out, sent = await _weather("What's the weather at my place, 37.3349, -122.0090?", rules)
    assert out.stop == "approval_pending"
    (card,) = out.pending
    assert card.privacy == ("This includes where you live: “37.33500, -122.00900”",)
    assert sent == []  # nothing reached Google before a yes


async def test_a_maps_call_carrying_a_point_from_elsewhere_runs_without_asking(
    rules: Rules,
) -> None:
    out, sent = await _weather("What's the weather at Apple Park?", rules)
    assert out.stop == "final_answer"
    assert sent == [("lookup_weather", WEATHER_HERE)]
