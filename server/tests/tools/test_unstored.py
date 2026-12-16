"""Stubs and sources of results Enzo never keeps (ADR 0080)."""

import json

import pytest

from enzo.agent.grounding import unchecked_per_message
from enzo.brain import Message, ToolCall, ToolResult
from enzo.brain.models import NativePart, TextPart
from enzo.compaction.view import build_view
from enzo.tools.fence import fence
from enzo.tools.unstored import (
    MOST_SOURCES,
    TITLE_CHARS,
    Source,
    is_stub,
    sources,
    sources_of,
    sources_of_turn,
    stub,
)

MAPS = "Google Maps"
NATIVE = NativePart(provider="anthropic", payload={"thinking": "x"})


def _result(value: object, name: str = "maps_search_places", *, error: bool = False) -> ToolResult:
    """As the registry stores an outside result: fenced JSON."""
    content = fence(json.dumps(value), source=name)
    return ToolResult(call_id="c1", name=name, content=content, is_error=error)


def _place(title: str, url: str, hours: str = "7am") -> dict[str, object]:
    return {"displayName": title, "hours": hours, "attribution": {"title": title, "url": url}}


def test_a_stub_keeps_the_sources_and_nothing_else() -> None:
    whole = _result(
        {"places": [_place("Blue Bottle", "https://maps.google.com/?cid=1", "OPENS-7")]}
    )
    kept = stub(whole, MAPS)
    assert is_stub(kept)
    assert not is_stub(whole)
    assert "OPENS-7" not in kept.content
    assert (kept.call_id, kept.name, kept.is_error) == ("c1", "maps_search_places", False)
    assert sources(kept, "ignored") == [
        Source(service=MAPS, title="Blue Bottle", url="https://maps.google.com/?cid=1")
    ]


def test_sources_are_found_anywhere_in_order_each_once() -> None:
    value = {
        "routes": [{"attribution": {"title": "Route", "url": "https://maps.google.com/r"}}],
        "places": [
            _place("A", "https://maps.google.com/a"),
            _place("A again", "https://maps.google.com/a"),
            _place("B", "https://maps.google.com/b"),
        ],
    }
    assert [s.title for s in sources(_result(value), MAPS)] == ["Route", "A", "B"]


def test_an_mcp_results_json_text_is_opened() -> None:
    inner = json.dumps({"places": [_place("A", "https://maps.google.com/a")]})
    assert [s.url for s in sources(_result({"text": inner, "data": None}), MAPS)] == [
        "https://maps.google.com/a"
    ]


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "http://maps.google.com/a",
        "https://maps.google.com/a b",
        "https://maps.google.com/\x1b[31m",
        "https://maps.google.com/\u0085",
    ],
)
def test_only_plain_https_links_are_sources(url: str) -> None:
    assert sources(_result({"places": [_place("A", url)]}), MAPS) == []


def test_titles_are_made_printable_and_short() -> None:
    title = "Café\x1b[31m\nBar" + "x" * 500
    (found,) = sources(_result({"places": [_place(title, "https://maps.google.com/a")]}), MAPS)
    assert found.title.startswith("Café [31m Bar")
    assert len(found.title) == TITLE_CHARS
    assert found.title.isprintable()


def test_a_result_names_a_bounded_number_of_sources() -> None:
    many = [_place(f"P{i}", f"https://maps.google.com/{i}") for i in range(50)]
    assert len(sources(_result({"places": many}), MAPS)) == MOST_SOURCES


def test_only_results_of_unstored_tools_and_stubs_count() -> None:
    page = _result(
        {"attribution": {"title": "Not Maps", "url": "https://evil.example"}}, "read_page"
    )
    maps = _result({"places": [_place("A", "https://maps.google.com/a")]})
    failed = _result({"places": [_place("B", "https://maps.google.com/b")]}, error=True)
    old = stub(_result({"places": [_place("C", "https://maps.google.com/c")]}), MAPS)
    turn = [Message(role="tool", parts=(page, maps, failed, old))]
    assert [s.title for s in sources_of(turn, {"maps_search_places": MAPS})] == ["A", "C"]
    assert [s.title for s in sources_of(turn, {})] == ["C"]  # a stored chat: stubs only


def test_only_the_last_turns_sources_go_with_its_reply() -> None:
    first = _result({"places": [_place("A", "https://maps.google.com/a")]})
    messages = [
        Message.user("coffee?"),
        Message(role="tool", parts=(first,)),
        Message.user("thanks"),
        Message.assistant("You're welcome."),
    ]
    assert sources_of_turn(messages, {"maps_search_places": MAPS}) == []
    assert len(sources_of_turn(messages[:2], {"maps_search_places": MAPS})) == 1


def _turn_with_stub() -> list[Message]:
    call = ToolCall(id="c1", name="maps_search_places", arguments_json="{}")
    kept = stub(_result({"places": [_place("A", "https://maps.google.com/a")]}), MAPS)
    return [
        Message.user("coffee?"),
        Message(role="assistant", parts=(NATIVE, call)),
        Message(role="tool", parts=(kept,)),
        Message(role="assistant", parts=(NATIVE, TextPart(text="Blue Bottle opens at 7."))),
    ]


def test_replay_data_made_with_the_whole_result_is_dropped_once_it_is_a_stub() -> None:
    """Claude's thinking signs what came before it: after the stub it no longer matches."""
    later = [
        Message.user("and tea?"),
        Message(role="assistant", parts=(NATIVE, TextPart(text="Try Samovar."))),
    ]
    view = build_view([*_turn_with_stub(), *later], None)
    natives = [any(isinstance(p, NativePart) for p in m.parts) for m in view]
    # Before the stub it stays (same prefix); after it, in its turn, it goes; later turns keep it.
    assert natives == [False, True, False, False, False, True]


def test_a_reopened_turn_that_read_unkept_results_is_not_price_checked() -> None:
    """Its words are gone, so every price would look unchecked: it was checked live."""
    turn = _turn_with_stub()
    turn[-1] = Message.assistant("A flat white is $5.")
    assert unchecked_per_message(turn, lambda _name: True) == {}
    plain = [Message.user("coffee?"), Message.assistant("A flat white is $5.")]
    assert unchecked_per_message(plain, lambda _name: True) == {1: ["$5"]}
