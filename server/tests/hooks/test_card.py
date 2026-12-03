"""A watch's approval card shows only what applies to that kind of watch (#93)."""

from enzo.hooks.tools import WatchParams
from enzo.tools.registry import shown_arguments

PAGE = {
    "what": "the kettle's price",
    "source": "page",
    "url": "https://shop.example/kettle",
    "selector": ".price",
    "text": None,
    "query": None,
    "days": 7,
    "repo": None,
    "number": None,
    "watch_for": "checks",
    "rule": "below",
    "threshold": 40.0,
    "match": None,
    "every_minutes": 60,
    "until": None,
    "times": 1,
    "then": "Tell me the new price.",
    "local": False,
}


def test_a_page_watch_card_has_no_github_or_empty_fields() -> None:
    shown = shown_arguments(WatchParams, PAGE)
    assert shown == {
        "what": "the kettle's price",
        "source": "page",
        "url": "https://shop.example/kettle",
        "selector": ".price",
        "rule": "below",
        "threshold": 40.0,
        "every_minutes": 60,
        "times": 1,
        "then": "Tell me the new price.",
        "local": False,
    }


def test_a_pull_request_watch_card_keeps_its_own_fields() -> None:
    pr = {**PAGE, "source": "pull_request", "url": None, "selector": None}
    pr |= {"repo": "ana/app", "number": 7, "rule": "changes", "threshold": None}
    shown = shown_arguments(WatchParams, pr)
    assert (shown["repo"], shown["number"], shown["watch_for"]) == ("ana/app", 7, "checks")
    assert "days" not in shown
    assert "url" not in shown
