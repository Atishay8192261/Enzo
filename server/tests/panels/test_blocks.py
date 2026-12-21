"""The blocks a panel is drawn from (ADR 0101 #4): each kind, and the limits that refuse."""

from typing import Any

import pytest
from pydantic import ValidationError

from enzo.panels.blocks import dump_blocks, validate_blocks

VALID: list[dict[str, Any]] = [
    {"type": "summary", "text": "Two parcels arrive **Thursday**."},
    {
        "type": "stat",
        "value": "18°",
        "label": "Paris today",
        "change": {"direction": "up", "text": "3°"},
    },
    {"type": "list", "rows": [{"title": "Boots", "detail": "Courier", "value": "Thu"}]},
    {"type": "table", "columns": ["Day", "High"], "rows": [["Mon", "17"], ["Tue", "19"]]},
    {"type": "bars", "values": [3, 5.5, 2], "first_label": "Mon", "last_label": "Wed"},
    {"type": "progress", "label": "Photos", "value": 1, "max": 3},
    {
        "type": "list",
        "rows": [
            {
                "title": "AAPL",
                "detail": "Apple",
                "value": "$332.67",
                "spark": [340.1, 338, 333.5, 332.67],
                "change": {"direction": "down", "text": "1.77%"},
            }
        ],
    },
    {
        "type": "moves",
        "label": "Today's move",
        "rows": [
            {"label": "AAPL", "value": -1.77, "text": "-1.77%"},
            {"label": "NVDA", "value": 3.07, "text": "+3.07%"},
        ],
    },
]


@pytest.mark.parametrize("block", VALID, ids=lambda b: b["type"])
def test_each_kind_of_block_is_accepted_and_stores_as_plain_json(block: dict[str, Any]) -> None:
    made = validate_blocks([block])
    stored = dump_blocks(made)
    assert stored[0]["type"] == block["type"]
    assert validate_blocks(stored) == made  # what is stored reads back the same


def test_tiles_are_accepted_up_to_four() -> None:
    tile = {"value": "3", "label": "parcels"}
    assert len(validate_blocks([{"type": "tiles", "tiles": [tile] * 4}])) == 1
    with pytest.raises(ValidationError):
        validate_blocks([{"type": "tiles", "tiles": [tile] * 5}])


def test_a_panel_holds_at_most_six_blocks_and_at_least_one() -> None:
    summary = {"type": "summary", "text": "x"}
    assert len(validate_blocks([summary] * 6)) == 6
    with pytest.raises(ValidationError, match="at most 6"):
        validate_blocks([summary] * 7)
    with pytest.raises(ValidationError):
        validate_blocks([])


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "chart", "values": [1]},  # not a kind the apps draw
        {"type": "html", "text": "<b>x</b>"},
        {"text": "no type"},
        {"type": "summary", "text": "x", "color": "red"},  # extra fields are refused
        {
            "type": "stat",
            "value": "1",
            "label": "x",
            "change": {"direction": "sideways", "text": "1"},
        },
        {"type": "list", "rows": [{"title": "x"}] * 9},  # one row too many
        {"type": "list", "rows": []},
        {"type": "table", "columns": list("abcde"), "rows": []},  # five columns
        {"type": "table", "columns": ["a", "b"], "rows": [["1"]] * 9},  # nine rows
        {"type": "table", "columns": ["a", "b"], "rows": [["1", "2", "3"]]},  # a too-long row
        {"type": "table", "columns": ["a", "b"], "rows": [["1"]]},  # a too-short row
        {"type": "bars", "values": [1] * 25},
        {"type": "bars", "values": [float("nan")]},
        {"type": "progress", "label": "x", "value": 4, "max": 3},
        {"type": "progress", "label": "x", "value": 1, "max": 0},
        {"type": "summary", "text": 7},  # no coercing a number into words
        {"type": "list", "rows": [{"title": "x", "spark": [1]}]},  # one point is no line
        {"type": "list", "rows": [{"title": "x", "spark": [1] * 25}]},
        {"type": "list", "rows": [{"title": "x", "spark": [1, float("inf")]}]},
        {"type": "moves", "rows": []},
        {"type": "moves", "rows": [{"label": "x", "value": 1}] * 9},
        {"type": "moves", "rows": [{"label": "x", "value": float("nan")}]},
        {"type": "moves", "rows": [{"label": "x", "value": "up"}]},
    ],
)
def test_anything_else_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        validate_blocks([bad])


def test_text_is_plain_and_cut_to_its_length_not_refused() -> None:
    (made,) = validate_blocks(
        [{"type": "summary", "text": "  Line one\n\tline\x1b[31m two  " + "word " * 100}]
    )
    shown = dump_blocks([made])[0]["text"]
    assert len(shown) == 280
    assert shown.endswith("…")
    assert shown.startswith("Line one line [31m two word")  # no control characters, one line
    assert "\n" not in shown
    # Markdown is not refused: it is text, and only **bold** is markup the apps read.
    (kept,) = validate_blocks([{"type": "summary", "text": "# Hi [link](http://x.test) `code`"}])
    assert dump_blocks([kept])[0]["text"] == "# Hi [link](http://x.test) `code`"
    # An empty required line is refused.
    with pytest.raises(ValidationError):
        validate_blocks([{"type": "summary", "text": "  \n "}])


def test_a_row_without_a_sparkline_or_change_reads_back_as_before() -> None:
    (made,) = validate_blocks([{"type": "list", "rows": [{"title": "Boots"}]}])
    assert dump_blocks([made])[0]["rows"] == [{"title": "Boots", "detail": "", "value": ""}]
