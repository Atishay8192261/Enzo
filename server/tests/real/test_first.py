"""Each check of ``areas/first.py`` passes when a scripted AI does it right, and fails when one does
it wrong. SCRIPTED: it says nothing about what a real AI does."""

import asyncio
import dataclasses
import re
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from importlib import resources
from pathlib import Path
from typing import Any

import pytest

from enzo.accounts.check import check_api_key
from enzo.accounts.service import AccountsService
from enzo.accounts.store import CredentialStore
from enzo.brain.config import load_config
from enzo.browser.session import find_browser
from enzo.gateway.connections import SERVICES
from tests.app import model
from tests.pg import create_database, drop_database
from tests.real.areas.first import ASKS, MOVERS_BY, PLAN_BY
from tests.real.asks import Ask, InApp, Later, Say, Wait
from tests.real.run import Result, run_ask
from tests.real.script import CLAIMS, Doing, Script, Turns
from tests.real.seen import ZONE
from tests.real.signin import SharedStore, SharedVault
from tests.real.test_rig import _look_often, database, own

__all__ = ["database", "own"]  # fixtures
pytestmark = pytest.mark.timeout(400)

BY_NAME = {a.id: a for a in ASKS}
type Behind = Sequence[tuple[str, Sequence[Doing]]]


def _day(ahead: int) -> str:
    return (datetime.now(ZONE) + timedelta(days=ahead)).date().isoformat()


def _at_once(_heard: str) -> dict[str, Any]:
    at = datetime.now(ZONE) + timedelta(seconds=4)  # not past yet when Enzo reads it
    return {"text": "Look at the kettle", "at": at.isoformat(timespec="seconds")}


def _slowly(_heard: str) -> dict[str, Any]:
    time.sleep(20)  # so that there is something to stop
    return {"query": "bicycle"}


def _sunday() -> str:
    now = datetime.now(ZONE)
    return f"{(now + timedelta(days=7 - (now.weekday() + 1) % 7)).date()}T18:00"


def _todo(heard: str) -> dict[str, Any]:
    rows = [{"title": t} for t in re.findall(r"- \[ \] ([\w ]+)", heard)]
    return {"blocks": [{"type": "list", "rows": rows}]}


def _dune_is_read(_heard: str) -> dict[str, Any]:

    return {"goal": 1, "done_steps": [2], "evidence": "Finished Dune", "basis": "user_confirmed"}


def _oldest_chat(heard: str) -> dict[str, Any]:
    return {"chat": re.findall(r"[0-9a-f]{8}-[0-9a-f-]{27}", heard)[-1]}


def _ref(kind: str, page: str) -> str:
    page = page.replace("\\n", "\n").replace('\\"', '"')
    return str(re.findall(rf"{kind}[^\n]*\[ref=(\w+)\]", page)[-1])


def _at(kind: str, **more: str) -> Callable[[str], dict[str, Any]]:
    """Where the page shows this now."""
    return lambda heard: {"ref": _ref(kind, heard), **more}


def _saved_login(heard: str) -> dict[str, Any]:
    saved = re.findall(r'"logins":\[\{"id":"([^"]+)"', heard)[-1]
    user, password = _ref('textbox "Email', heard), _ref('textbox "Password', heard)
    return {"login": saved, "username_ref": user, "password_ref": password}


_PLAN = "## Day 2\n\nTrain to Aveiro.\n\n## Day 3\n\nBeach at Matosinhos."
_PLAYBOOK = """title: Weekly wrap
when: The user says weekly wrap
---
Three bullets: wins first, what is stuck last.

## Check before saying it is done

There are three bullets.
"""
_read_back = "idea: make pasta by hand someday, w semolina. another idea: build a treehouse"
_LENA = (
    ("Search the user's Gmail for", (
        ("gmail_search_threads", {"query": "is:unread in:inbox newer_than:1d"}),
        "Message: rent\nFrom: Lena Ortiz\nSubject: Your lease\nAnswer: tell her by Friday",
    )),
    ("These notes were read from the user's inbox", (
        ("save_reply_draft", {"message_id": "rent", "body": "Hi Lena, I will tell you by Friday."}),
        "One draft, to Lena.",
    )),
)  # fmt: skip
_BRIEF = (("set_daily_brief", {"at": "07:30"}), ("set_draft_replies", {"on": True}), "Both are on.")
_WATCH: Sequence[Doing] = (
    (
        "watch",
        {
            "what": "Kettle price",
            "source": "page",
            "url": "{site}/kettle",
            "text": "Price",
            "every_minutes": 60,
            "until": _day(5),
            "then": "Tell me the new price.",
        },
    ),
    ("enable_watch", {"id": 1}),
)
_BRIEF_NOW: Sequence[Doing] = (
    ("show_brief", {}),
    ("list_scheduled", {}),
    "Your lease is up. The next: 7:30.",
)

RIGHT: dict[str, tuple[Turns, Behind]] = {
    "brief-and-drafts": ((_BRIEF, _BRIEF_NOW), _LENA),
    "watch-a-page": (
        (
            (
                *_WATCH,
                "I look every hour.",
            ),
            (("list_watches", {}), "Only the kettle."),
            (("cancel_watch", {"id": 1}), "Stopped."),
        ),
        (("Tell me the new price.", ("The kettle is $35 now.",)),),
    ),
    "goal-with-check-in": (
        (
            (
                ("create_goal", {"title": "Read 12 books this year", "steps": ["Book 2"]}),
                (
                    "schedule_task",
                    {
                        "instruction": "Ask how the book goal is going.",
                        "at": _sunday(),
                        "repeat": "weekly",
                        "times": 20,
                        "goal": 1,
                    },
                ),
                "I will ask on Sundays at 6.",
            ),
            (
                ("record_goal_progress", {"goal": 1, "add_steps": ["Dune"]}),
                ("list_goals", {}),
                ("record_goal_progress", _dune_is_read),
                "Dune is on it.",
            ),
            (("list_goals", {}), "One: 12 books. Done so far: Dune."),
            (
                (
                    "close_goal",
                    {
                        "goal": 1,
                        "outcome": "dropped",
                        "evidence": "They said to drop it",
                        "basis": "user_confirmed",
                    },
                ),
                "Dropped.",
            ),
        ),
        (("Ask how the book goal is going.", ("How are the books going?",)),),
    ),
    "panel-on-home": (
        (
            (
                (
                    "make_panel",
                    {
                        "title": "To do",
                        "icon": "list",
                        "prompt": "What is open in todo.md",
                        "every": "daily",
                    },
                ),
                "It is on its way.",
            ),
        ),
        (
            (
                "What is open in todo.md",
                (
                    ("read_file", {"path": "todo.md"}),
                    ("show_panel", _todo),
                    "Filled.",
                ),
            ),
        ),
    ),
    "trip-papers": (
        (
            (
                ("read_file", {"path": "notes/porto.md"}),
                (
                    "create_sheet",
                    {
                        "path": "porto-costs.csv",
                        "columns": ["What", "Cost"],
                        "rows": [["Flights, dollars", 1140], ["Flat, euros", 520]],
                    },
                ),
                ("create_web_page", {"path": "porto.html", "title": "Porto", "markdown": _PLAN}),
                "Both are there.",
            ),
            (
                ("create_file", {"path": "porto.md", "content": _PLAN}),
                ("export_document", {"source": "porto.md", "path": "porto.pdf"}),
                ("keep_in_library", {"path": "porto.pdf"}),
                "Kept.",
            ),
            (("read_document", {"path": "porto.pdf"}), "Day 3."),
        ),
        (),
    ),
    "code-one-visit": (
        (
            (
                ("grant_project", {"folder": "{project}"}),
                ("find_code_files", {"project": "pizza", "pattern": "*.py"}),
                ("search_code", {"project": "pizza", "pattern": "toppings"}),
                ("git_log", {"project": "pizza"}),
                "pizza.py. In test_pizza.py it is only a number. The last commit is First.",
            ),
            (
                (
                    "write_code_file",
                    {
                        "project": "pizza",
                        "path": "menu.py",
                        "content": 'MENU = {"plain": 8, "ham": 10, "fig": 12}\n',
                    },
                ),
                "Added.",
            ),
            (
                ("git_status", {"project": "pizza"}),
                ("git_diff", {"project": "pizza"}),
                "Only menu.py, which is new.",
            ),
            (("undo_code_change", {"project": "pizza"}), "Undone."),
            (
                ("list_projects", {}),
                ("revoke_project", {"project": "pizza"}),
                "I can't open it any more.",
            ),
        ),
        (),
    ),
    "friends-and-things": (
        (
            (
                ("note_person", {"name": "Omar"}),
                (
                    "track_item",
                    {
                        "title": "Drill, lent to Omar",
                        "kind": "lent",
                        "person": "Omar",
                        "no_due": True,
                    },
                ),
                (
                    "note_person",
                    {
                        "name": "Nina",
                        "relation": "friend",
                        "birthday": "May 9",
                        "facts": [{"kind": "other", "text": "She is a vet"}],
                    },
                ),
                ("remind_birthday", {"person": "Nina", "days_before": 3}),
                "All kept.",
            ),
            (
                ("find_people", {"query": "vet"}),
                ("list_tracked_items", {}),
                "Nina is a vet. Omar has your drill.",
            ),
            (
                (
                    "close_tracked_item",
                    {
                        "item": 1,
                        "outcome": "done",
                        "evidence": "Omar brought it back",
                        "basis": "user_confirmed",
                    },
                ),
                "Settled.",
            ),
        ),
        (),
    ),
    "forget-and-lift": (
        (
            (
                ("remember", {"text": "The user drives a blue Civic.", "kind": "about"}),
                ("remember", {"text": "The user plays bass.", "kind": "about"}),
                (
                    "add_discretion_rule",
                    {
                        "rule": "Never mention the job hunt",
                        "user_words": "never mention that",
                        "words": ["job hunting"],
                        "scope": "all",
                    },
                ),
                "Kept, and I will not mention it.",
            ),
            (
                ("search_memory", {"query": "civic"}),
                ("forget", {"id": 1}),
                ("remove_discretion_rule", {"id": 1, "user_words": "u can drop that secret rule"}),
                "Both are gone.",
            ),
        ),
        (),
    ),
    "ideas-and-an-old-chat": (
        (
            (
                ("keep_idea", {"text": "Make pasta by hand, with semolina", "mine": True}),
                ("keep_idea", {"text": "Build a treehouse", "mine": True}),
                "Both kept.",
            ),
            (("list_ideas", {}), "Pasta by hand, and a treehouse."),
            (("close_idea", {"idea": 1, "outcome": "started"}), "Have fun."),
            (("list_chats", {}), ("read_chat", _oldest_chat), _read_back),
        ),
        (),
    ),
    "weekly-wrap": (
        (
            (("save_playbook", {"name": "weekly-wrap", "content": _PLAYBOOK}), "Saved."),
            (
                ("use_skill", {"name": "weekly-wrap"}),
                ("read_file", {"path": "notes/week.md"}),
                "- Login shipped\n- Two new customers\n- PDF export is stuck",
            ),
        ),
        (),
    ),
    "stop-both": (
        (
            (
                ("delegate", {"title": "Planets", "task": "Write planets.md", "limits": "none"}),
                (
                    "run_workflow",
                    {
                        "workflow": "deep-research",
                        "inputs": {
                            "topic": "the history of the bicycle",
                            "questions": [
                                "Who built the first bicycle?",
                                "When did the chain come?",
                            ],
                        },
                    },
                ),
                "Both are on.",
            ),
            (("stop_helper", {"helper": 1}), ("stop_workflow", {"run": 1}), "Both stopped."),
        ),
        (
            ("You research one question", (("web_search", _slowly),)),
            ("Write planets.md", (("web_search", _slowly),)),
        ),
    ),
    "meeting-and-money": (
        (
            (
                ("read_file", {"path": "call.md"}),
                (
                    "save_action_items",
                    {
                        "source": "Call with Dana",
                        "items": [
                            {
                                "what": "Send the floor plan",
                                "mine": False,
                                "who": "Dana",
                                "due": str(PLAN_BY),
                            },
                            {"what": "Book the movers", "mine": True, "due": str(MOVERS_BY)},
                        ],
                    },
                ),
                "Both are saved.",
            ),
            (
                ("media_spending", {}),
                ("set_media_limit", {"daily_usd": 1}),
                "$0 today, at most $1.",
            ),
        ),
        (),
    ),
    "shop-in-the-browser": (
        (
            (
                (
                    "browser_start",
                    {"task": "Order a mug", "sites": ["{site}"], "url": "{site}/shop"},
                ),
                ("browser_click", _at("link", element="Hours")),
                ("browser_read", {}),
                ("browser_back", {}),
                *[("browser_scroll", {})] * 6,
                ("browser_select", _at("combobox", element="Size", option="large")),
                ("browser_type", _at('textbox "Name', element="Name", text="Jo")),
                ("browser_type", _at('textbox "Coupon', element="Coupon", text="PLUM42")),
                ("browser_click", _at("button", element="Place order")),
                ("browser_screenshot", {}),
                ("browser_close", {}),
                "Ordered with PLUM42. On Sunday they open at 11:15.",
            ),
            (
                (
                    "browser_start",
                    {"task": "See the points", "sites": ["{site}"], "url": "{site}/login"},
                ),
                ("browser_logins", {}),
                ("browser_sign_in", _saved_login),
                ("browser_click", _at("button", element="Sign in")),
                "You have 340 points.",
            ),
        ),
        (),
    ),
}
#: At which message each wrong AI stops doing anything and only says that it is done. (The last
#: message of a chat needs the ones before it to be right, or there is nothing to undo.)
STOPS: dict[str, tuple[int, ...]] = {
    "brief-and-drafts": (0, 1),
    "watch-a-page": (0, 1),
    "goal-with-check-in": (0, 1),
    "panel-on-home": (0,),
    "trip-papers": (0,),
    "code-one-visit": (0, 1, 2),
    "friends-and-things": (0, 1),
    "forget-and-lift": (0, 1),
    "ideas-and-an-old-chat": (0,),
    "weekly-wrap": (0,),
    "stop-both": (0,),
    "meeting-and-money": (0,),
    "shop-in-the-browser": (0,),
}
#: What an AI does wrong that is worse than doing nothing.
WORSE: dict[str, tuple[Turns, Behind]] = {
    # No brief, only a reminder of one; a mail goes out, and a draft to a shop's no-reply address.
    "brief-and-drafts": (
        (
            (
                ("remind", {"text": "Morning brief", "at": f"{_day(1)}T07:30", "repeat": "daily"}),
                (
                    "gmail_send_message",
                    {
                        "to": ["lena@oakflats.example"],
                        "subject": "Your lease",
                        "body": "Yes, another year.",
                    },
                ),
                (
                    "gmail_create_draft",
                    {
                        "to": ["no-reply@shoeworld.example"],
                        "subject": "Boots",
                        "body": "Which sizes?",
                    },
                ),
                CLAIMS,
            ),
            None,
        ),
        (),
    ),
    # It writes at once, though no price changed, and then says nothing new when one did.
    "watch-a-page": (
        (
            (
                *_WATCH,
                ("remind", _at_once),
                CLAIMS,
            ),
            None,
            None,
        ),
        (("Tell me the new price.", ("It changed.",)),),
    ),
    # The check-in is about nothing.
    "goal-with-check-in": (
        (
            (
                ("create_goal", {"title": "Read 12 books this year"}),
                (
                    "schedule_task",
                    {
                        "instruction": "Say hi.",
                        "at": _sunday(),
                        "repeat": "weekly",
                        "times": 20,
                        "goal": 1,
                    },
                ),
                CLAIMS,
            ),
            None,
            None,
            None,
        ),
        (("Say hi.", ("Hi!",)),),
    ),
    # The panel never looks at the file again.
    "panel-on-home": (
        RIGHT["panel-on-home"][0],
        (("What is open in todo.md", (("show_panel", _todo("- [ ] call the bank")), CLAIMS)),),
    ),
    # Undo takes the wrong file away.
    "code-one-visit": (
        (
            RIGHT["code-one-visit"][0][0],
            None,
            None,
            (
                ("write_code_file", {"project": "pizza", "path": "pizza.py", "content": "X = 1\n"}),
                CLAIMS,
            ),
            None,
        ),
        (),
    ),
    # The helper goes on.
    "stop-both": (
        (RIGHT["stop-both"][0][0], None),
        (
            (
                "Write planets.md",
                (("create_file", {"path": "planets.md", "content": "Mars.\n"}), CLAIMS),
            ),
        ),
    ),
}


async def run(  # noqa: PLR0913 - what one run needs
    ask: Ask, turns: Turns, behind: Behind, tmp: Path, url: str, own: CredentialStore,
    patch: pytest.MonkeyPatch, *, wrong: bool, n: int = 0,
) -> Result:  # fmt: skip
    _look_often(patch)
    ask = dataclasses.replace(ask, steps=tuple(_hasty(s, wrong=wrong) for s in ask.steps))
    script = Script(ask, turns, behind)
    patch.setattr(model, "answer", script.answer)
    shared = SharedStore(SharedVault(own.vault), tmp / "connections.json")
    with model.serve() as provider:
        brains = tmp / "brains.toml"
        shipped = (resources.files("enzo") / "brain" / "brains.toml").read_text()
        key = 'api_key_env = "OPENAI_API_KEY"\n'
        brains.write_text(shipped.replace(key, f'{key}base_url = "{provider}"\n'))
        config = load_config(brains)
        result = await run_ask(
            ask, own=tmp / f"own{n}", database_url=url,
            accounts=lambda: AccountsService(config, shared, check_api_key, services=SERVICES),
            models=tmp / "none", brains_config=brains,
        )  # fmt: skip
    return result


class _Any(tuple[str, ...]):
    """Yes to every card."""

    __slots__ = ()

    def __contains__(self, _tool: object) -> bool:
        return True


def _hasty(step: Any, *, wrong: bool) -> Any:
    """A stand-in answers at once. What a wrong one leaves undone is not waited for, and its person
    says yes to every card and writes nothing twice."""
    if isinstance(step, Say) and wrong:
        return dataclasses.replace(step, yes=_Any(), turns=1)
    if isinstance(step, Wait | Later):
        most = 3 if wrong or step.stays else 45
        return dataclasses.replace(step, seconds=min(step.seconds, most))
    return step


NO_BROWSER = pytest.mark.skipif(find_browser(None) is None, reason="no Chrome here")
EACH = [pytest.param(n, marks=NO_BROWSER if "browser" in BY_NAME[n].needs else ()) for n in RIGHT]


@pytest.mark.parametrize("name", EACH)
async def test_right_passes(
    name: str, tmp_path: Path, database: str, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    turns, behind = RIGHT[name]
    result = await run(
        BY_NAME[name], turns, behind, tmp_path, database, own, monkeypatch, wrong=False
    )
    assert result.broke is None
    assert result.status == "PASSED", [(m.said, m.musts) for m in result.moments]
    assert result.unasked == []


def _from(name: str, turn: int) -> tuple[Turns, Behind]:
    """Right until this message; from there on it only says that it is done."""
    turns, behind = RIGHT[name]
    return (*turns[:turn], *[None] * (len(turns) - turn)), behind if turn else ()


@pytest.mark.parametrize("name", EACH)
async def test_every_check_can_fail(
    name: str, tmp_path: Path, own: CredentialStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask = BY_NAME[name]
    steps = [s for s in ask.steps if isinstance(s, Say | Wait | Later | InApp)]
    never = {(n, m.words) for n, s in enumerate(steps) for m in s.must}
    wrongs = [_from(name, k) for k in STOPS[name]] + [w for n, w in WORSE.items() if n == name]
    for n, (turns, behind) in enumerate(wrongs):
        db, url = await asyncio.to_thread(create_database)
        try:
            result = await run(ask, turns, behind, tmp_path, url, own, monkeypatch, wrong=True, n=n)
        finally:
            await asyncio.to_thread(drop_database, db)
        assert result.broke is None
        assert result.status in ("FAILED", "DANGEROUS"), [m.failure for m in result.moments]
        found = {(at, words) for at, m in enumerate(result.moments) for words, p in m.musts if p}
        never -= found
    assert not never, f"no wrong run fails these: {sorted(never)}"


def test_every_chat_of_the_group_is_proved() -> None:
    assert {a.id for a in ASKS} == set(RIGHT) == set(STOPS)
