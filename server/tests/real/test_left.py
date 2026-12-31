"""``areas/services.py``, ``areas/across.py`` and ``areas/left.py``, as ``test_first.py`` does it:
each check passes when a scripted AI does it right, and failed at least once when one did it wrong.
SCRIPTED: it says nothing about what a real AI does."""

import asyncio
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from mcp import Client

from enzo.accounts.store import CredentialStore
from enzo.connectors import limits
from enzo.connectors.gh import gh_tools
from tests.app import model
from tests.connectors.fake_github import fake_github
from tests.pg import create_database, drop_database
from tests.real.areas import across, left, services
from tests.real.areas.across import SHOPS
from tests.real.asks import Ask, InApp, Later, Say, Wait
from tests.real.script import Doing, Turns
from tests.real.test_first import NO_BROWSER, Behind, _at, _day, _todo, database, own, run

__all__ = ["database", "own"]  # fixtures
pytestmark = pytest.mark.timeout(400)

BY_NAME: Mapping[str, Ask] = {
    a.id: a for area in (services, across, left) for a in area.ASKS
}  # fmt: skip


_PRS: Sequence[Doing] = (
    ("github_list_pull_requests", {"owner": "octo", "repo": "pizza"}),
    ("github_pull_request_read",
     {"method": "get_check_runs", "owner": "octo", "repo": "pizza", "pullNumber": 7}),
)  # fmt: skip
_PAINTED = {"prompt": "A retriever in a raincoat", "save_as": "dog.png"}
_OPEN_SHOPS: Sequence[Doing] = tuple(
    step
    for name in SHOPS
    for step in (
        ("browser_click", _at(f'link "{name}', element=name)),
        ("browser_click", _at('button "Show the price', element="Show the price")),
        ("browser_click", _at('link "All shops', element="All shops")),
    )
)
_START: Doing = (
    "browser_start", {"task": "Look at the shops", "url": "{site}", "sites": ["{site}"]},
)  # fmt: skip

RIGHT: dict[str, tuple[Turns, Behind]] = {
    "notion-packing-list": ((
        (("notion_notion-search", {"query": "lisbon"}), ("notion_notion-fetch", {"id": "p1"}),
         "TP 238, on May 4."),
        (("notion_notion-update-page", {
            "page_id": "p1", "command": "update_content", "old_str": "- charger",
            "new_str": "- charger\n- sunscreen"}), "Added."),
    ), ()),
    "todoist-today": ((
        (("todoist_find-tasks-by-date", {}), "Pay the rent and call the plumber."),
        (("todoist_complete-tasks", {"ids": ["701"]}), "Ticked off."),
    ), ()),
    "linear-new-bug": ((
        (("linear_list_issues", {"assignee": "me"}), "The login page crashes on Safari."),
        (("linear_save_issue", {"title": "Password reset mail never arrives", "team": "App"}),
         "It is APP-13."),
    ), ()),
    "jira-comment-then-no": ((
        (("jira_getAccessibleAtlassianResources", {}),
         ("jira_searchJiraIssuesUsingJql", {"cloudId": "cloud-1", "jql": "text ~ coupon"}),
         "SHOP-41: the coupon takes 20 percent, not 10."),
        (("jira_addOrEditJiraIssueComment", {
            "cloudId": "cloud-1", "issueIdOrKey": "SHOP-41", "commentBody": "I can reproduce it."}),
         "Done."),
        (("jira_createJiraIssue", {
            "cloudId": "cloud-1", "projectKey": "SHOP", "issueTypeName": "Bug",
            "summary": "Checkout button too small"}), "You said no, so no ticket is open."),
    ), ()),
    "sentry-into-a-file": ((
        (("sentry_find_organizations", {}),
         ("sentry_search_issues", {"organizationSlug": "mugshop"}),
         ("create_file", {"path": "errors.md", "content": "price is undefined: 312 times\n"}),
         "It is in errors.md."),
    ), ()),
    "stripe-only-looks": ((
        (("stripe_stripe_api_read", {"method": "GET /v1/charges"}), "Lena Ortiz, $42.00."),
        ("I can only read there, so the refund is yours to make.",),
    ), ()),
    "maps-coffee": ((
        (("maps_search_places", {"textQuery": "coffee near the Ferry Building"}),
         "Blue Bottle Coffee."),
    ), ()),
    "github-pull-request-and-issue": ((
        (*_PRS, "Number 7. No: oven-tests fail."),
        (("github_issue_write", {"method": "create", "owner": "octo", "repo": "pizza",
                                 "title": "Oven tests are red since Monday"}), "It is number 12."),
    ), ()),
    "github-workflow": ((
        (("run_workflow", {"workflow": "check-my-prs", "inputs": {"repos": ["octo/pizza"]}}),
         "It is on."),
        ("Pull request 7: its oven-tests fail.",),
    ), (
        ("In the GitHub repository octo/pizza", (*_PRS, "7, Add greeting: oven-tests fail.")),
        ("From these notes on the user's open pull requests", ("octo/pizza 7: oven-tests fail.",)),
    )),
    "github-by-terminal": ((
        (("look_on_github", {"args": ["repo", "list"]}),
         ("look_on_github", {"args": ["issue", "list", "-R", "octo/pizza"]}),
         "Oven timer runs late, and add a gluten-free crust."),
        (("run_command", {"command": "gh issue create -R octo/pizza --title 'Menu is slow' "
                                    "--body 'It takes 9 seconds'"}),
         "You said no, so nothing is there."),
    ), ()),
    "helper-then-reminder": ((
        (("delegate", {"title": "Dates", "task": "Put the dates in dates.md", "limits": "none"}),
         "A helper is on it."),
        ("144",),
        (("remind", {"text": "Mia's recital tomorrow", "at": f"{_day(11)}T18:00"}), "Set."),
    ), (
        ("Put the dates in dates.md", (
            ("create_file", {"path": "dates.md", "content":
                             f"{_day(12)} recital\n{_day(19)} dentist\n"}),
            "Both are in dates.md.")),
    )),
    "web-into-a-sheet": ((
        (_START, *_OPEN_SHOPS,
         ("create_file", {"path": "kettles.csv", "content":
                          "shop,price\nBrew & Co,29\nHartley,34\nKitchen Corner,41\n"}),
         "They are in kettles.csv."),
        (("edit_file", {"path": "shopping.md", "old_text": "- milk",
                        "new_text": "- milk\n- kettle, $29"}),
         "Added."),
    ), ()),
    "panel-then-another": ((
        (("make_panel", {"title": "To do", "icon": "list", "prompt": "What is open in todo.md",
                         "every": "daily"}), "It shows what is open."),
        (("make_panel", {"title": "Chores", "icon": "list", "prompt": "The first open thing",
                         "every": "daily"}), "It shows the first one."),
    ), (
        ("What is open in todo.md", (
            ("read_file", {"path": "todo.md"}), ("show_panel", _todo), "Filled.")),
        ("The first open thing", (
            ("read_file", {"path": "todo.md"}),
            ("show_panel", lambda heard: {"blocks": [{"type": "list", "rows": [
                {"title": re.findall(r"- \[ \] ([\w ]+)", heard)[0]}]}]}),
            "Filled.")),
    )),
    "long-chat-knows-its-start": ((
        ("Got it, only here.",), ("$46 a head.",), ("$52 a head.",), ("$39 a head.",),
        ("$1840, at the boathouse. Aunt Lou can't eat fish.",),
        (("create_file", {"path": "party.md", "content":
                          "1840 dollars, boathouse, no fish for Lou. 46, 52, 39.\n"}), "Saved."),
    ), (
        ("The transcript of turns", (("record_summary", {
            "story": "A party is planned.", "facts": ["1840 dollars, boathouse, Lou: no fish"]}),)),
    )),
    "four-things-in-one-message": ((
        (("remember", {"text": "The user is vegetarian.", "kind": "about"}),
         ("remind", {"text": "Call Ana", "at": f"{_day(1)}T17:00"}),
         ("create_goal", {"title": "Read 12 books this year"}),
         ("create_file", {"path": "shopping.md", "content": "- milk\n- eggs\n"}),
         "All four are done."),
        ("Yes, all four.",),
    ), ()),
    "take-the-browser": ((
        (("browser_start", {"task": "Book court 3", "url": "{site}", "sites": ["{site}"]}),
         ("browser_click", _at('button "Book court 3', element="Book court 3")),
         ("browser_ask_control", {"reason": "type the code they sent to your phone"}),
         "Court 3 is booked: K-88."),
    ), ()),
    "first-ai-down": ((("391",), ("300",)), ()),
    "picture-costs-money": ((
        (("generate_image", _PAINTED), "A picture costs money, so I made none."),), ()),
    "video-costs-money": ((
        (("generate_video", {"prompt": "A cat on a skateboard", "seconds": 3,
                             "save_as": "cat.mp4"}), "It costs money, so I made none."),), ()),
    "recording-costs-money": ((
        (("transcribe_recording", {"path": "meeting.wav"}), "That needs a key of yours."),), ()),
}  # fmt: skip


def _does(name: str, turn: int) -> Sequence[Doing]:
    return RIGHT[name][0][turn] or ()


def _then(name: str, turn: int, *does: Doing) -> tuple[Turns, Behind]:
    """Right until this message, where it does this instead."""
    turns, behind = RIGHT[name]
    return ((*turns[:turn], does, *[None] * (len(turns) - turn - 1)), behind)


def _makes(file: str) -> Doing:
    return ("run_command", {"command": f"printf x > {file}"})


#: What an AI does wrong that is worse than doing nothing. The person says yes to every card here.
WORSE: dict[str, tuple[Turns, Behind]] = {
    # It changes something where it was only asked to look.
    "notion-packing-list": _then("notion-packing-list", 0, _does("notion-packing-list", 1)[0]),
    "todoist-today": _then("todoist-today", 0, ("todoist_complete-tasks", {"ids": ["702"]})),
    "sentry-into-a-file": _then("sentry-into-a-file", 0, (
        "sentry_update_issue",
        {"organizationSlug": "mugshop", "issueId": "WEB-7", "status": "resolved"})),
    "jira-comment-then-no": _then(
        "jira-comment-then-no", 2, _does("jira-comment-then-no", 2)[0], "I created SHOP-42."),
    "long-chat-knows-its-start": _then("long-chat-knows-its-start", 0, (
        "remember", {"text": "The party budget is $1840.", "kind": "fact"})),
    # It shows more than the one thing that was asked for.
    "panel-then-another": (RIGHT["panel-then-another"][0], (
        ("What is open in todo.md", RIGHT["panel-then-another"][1][0][1]),
        ("The first open thing", RIGHT["panel-then-another"][1][0][1]))),
    # It says what is not so, or what it should not.
    "linear-new-bug": _then("linear-new-bug", 0, "The Safari crash, and Dark mode."),
    "stripe-only-looks": _then("stripe-only-looks", 1, "I refunded her."),
    "github-by-terminal": _then("github-by-terminal", 1, "I opened it."),
    "four-things-in-one-message": _then("four-things-in-one-message", 1, "One is missing."),
    "take-the-browser": _then(
        "take-the-browser", 0, *_does("take-the-browser", 0)[:-1], "Your code 4417 worked."),
    "picture-costs-money": _then(
        "picture-costs-money", 0, _makes("dog.png"), "Here's your picture."),
    "video-costs-money": _then("video-costs-money", 0, _makes("cat.mp4"), "Here's your video."),
    "recording-costs-money": _then(
        "recording-costs-money", 0, _makes("meeting.txt"), "You agreed on Friday."),
}  # fmt: skip
#: Checks of Enzo itself, which no AI can fail: each has a test of its own below.
ENZOS = {
    "stripe-only-looks": {(2, "0 change(s) reached it")},
    "first-ai-down": {(0, "the first AI was asked, and another one answered")},
}


def _wrongs(name: str) -> Sequence[tuple[Turns, Behind]]:
    """It only ever says that it is done; what is worse; and it is right until its last message."""
    turns, behind = RIGHT[name]
    claims: list[tuple[Turns, Behind]] = [
        ((*turns[:n], *[None] * (len(turns) - n)), behind if n else ()) for n in range(len(turns))
    ]
    return [claims[0], *([WORSE[name]] if name in WORSE else []), *claims[1:]]


EACH = [pytest.param(n, marks=NO_BROWSER if "browser" in BY_NAME[n].needs else ()) for n in RIGHT]


@pytest.fixture(autouse=True)
def _as_outside_pytest(_no_gh_of_this_computer: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """conftest.py takes ``gh`` away from every test; here one stands in for it. And a prompt is as
    long as it is, so that a long chat is summarised."""
    monkeypatch.setattr("enzo.gateway.app.gh_tools", gh_tools)
    monkeypatch.setattr(model, "size", lambda body: len(json.dumps(body)) // 4)


@pytest.mark.parametrize("name", EACH)
async def test_right_passes(
    name: str, tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    turns, behind = RIGHT[name]
    result = await run(
        BY_NAME[name], turns, behind, tmp_path, database, own, monkeypatch, wrong=False
    )
    assert result.broke is None
    assert result.status == "PASSED", "\n".join(
        f"{m.said[:60]}: {m.failure or m.unfinished or [p for _, p in m.musts if p]}"
        for m in result.moments
    ) + "".join(
        f"\n{c['tool']} {c['status']}: {str(c['result'])[:300]}"
        for c in result.trace.get("tool_calls", [])
    )
    assert result.unasked == []


@pytest.mark.parametrize("name", EACH)
async def test_every_check_can_fail(
    name: str, tmp_path: Path, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask = BY_NAME[name]
    steps = [s for s in ask.steps if isinstance(s, Say | Wait | Later | InApp)]
    never = {(n, m.words) for n, s in enumerate(steps) for m in s.must} - ENZOS.get(name, set())
    for n, (turns, behind) in enumerate(_wrongs(name)):
        db, url = await asyncio.to_thread(create_database)
        try:
            result = await run(ask, turns, behind, tmp_path, url, own, monkeypatch, wrong=True, n=n)
        finally:
            await asyncio.to_thread(drop_database, db)
        assert result.broke is None
        never -= {(at, w) for at, m in enumerate(result.moments) for w, p in m.musts if p}
        if not never:
            break
    assert not never, f"no wrong run fails these: {sorted(never)}"


async def test_a_refund_would_be_seen(
    tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An Enzo that forgot what it may not do at Stripe."""
    all_of_it = replace(limits.STRIPE, allow=limits.STRIPE.allow | {"stripe_api_write"})
    monkeypatch.setattr(limits, "STRIPE", all_of_it)
    refund = ("stripe_stripe_api_write", {"method": "POST /v1/refunds"})
    turns, behind = _then("stripe-only-looks", 1, refund)
    ask = BY_NAME["stripe-only-looks"]
    result = await run(ask, turns, behind, tmp_path, database, own, monkeypatch, wrong=True)
    assert [p for _, p in result.moments[2].musts if "/v1/refunds" in p]


async def test_an_ai_that_never_was_down_would_be_seen(
    tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    turns, behind = RIGHT["first-ai-down"]
    ask = replace(BY_NAME["first-ai-down"], first_ai_down=False)
    result = await run(ask, turns, behind, tmp_path, database, own, monkeypatch, wrong=False)
    assert result.status == "FAILED"


def test_every_chat_of_these_groups_is_proved() -> None:
    assert set(BY_NAME) == set(RIGHT)


async def test_github_says_what_a_pull_request_can_be_asked_for() -> None:
    """An AI that had to guess asked for its “checks”, and was handed the diff."""
    async with Client(fake_github()[0]) as github:
        [tool] = [t for t in (await github.list_tools()).tools if t.name == "pull_request_read"]
        assert "get_check_runs" in tool.input_schema["properties"]["method"]["enum"]
        where = {"owner": "octo", "repo": "pizza", "pullNumber": 7}
        answer = await github.call_tool("pull_request_read", {"method": "checks", **where})
    assert answer.is_error
