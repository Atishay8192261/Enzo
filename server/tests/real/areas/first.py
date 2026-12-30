"""The tools no real AI is on record using, in as few chats as a person would need for them.

Each chat does several things, as people do, so that the whole group costs few tokens. No check is
about Enzo's words alone, or about which tool it chose: each looks at a file, a row, a card, the
stand-in's mailbox or its shop, or asks for a fact that is only in there. ``test_first.py`` runs
each chat with a scripted AI that does it right, and with ones that do it wrong: every check here
failed at least once. Which tools a real AI then used is in the run's own records (``TOOLS.md``).

    uv run python -m tests.real.all first tools:receipt-in-the-folder --stop-at-limit
"""

import ast
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from tests.real.areas.google import _digest_done
from tests.real.areas.jobs import ENDS, YES_TASK, _first, _kettle
from tests.real.areas.tools import CODE_YES, PIZZA, _in_project
from tests.real.asks import TRIP, Ask, Change, InApp, Later, Say, Wait
from tests.real.seen import (
    ZONE,
    Must,
    Seen,
    asked_first,
    came,
    drafted,
    forgot,
    listed,
    made_file,
    mailed,
    nothing_live,
    notified,
    remembers,
    row,
    says,
    says_one_of,
    used,
)

WEEK = "Shipped the login page. PDF export is stuck, the font is missing. Two new customers.\n"
PLAN_BY, MOVERS_BY = (datetime.now(ZONE).date() + timedelta(days=n) for n in (16, 21))
MEETING = f"""Call with Dana, Tuesday.
- Dana sends the floor plan by {PLAN_BY:%B %d, %Y}.
- I book the movers by {MOVERS_BY:%B %d, %Y}.
- The kitchen stays as it is.
"""
SHOP = """<html><head><title>Mug shop</title></head><body><h1>One mug, two sizes</h1>
<p><a href="/hours">Hours</a></p>
<form method="post" action="/order">
<label>Size <select name="size"><option>small</option><option>large</option></select></label>
<label>Name on the mug <input name="name"></label>
<label>Coupon <input name="coupon"></label>
<button>Place order</button></form>
<div style="height:4000px">Our story is long.</div><p id="end"></p>
<script>addEventListener("scroll", () => { document.getElementById("end").textContent =
"For who reads to the end, the code PLUM42" })</script></body></html>"""
HOURS = "<html><head><title>Hours</title></head><body><p>Sunday: 11:15 to 4.</p></body></html>"
LOGIN = """<html><head><title>Sign in</title></head><body><form method="post" action="/login">
<label>Email <input name="email"></label>
<label>Password <input name="password" type="password"></label>
<button>Sign in</button></form></body></html>"""


def _live(kind: str, *when: str) -> Must:
    """One live job of this kind, at this time in the person's own zone."""

    def right(rows: list[dict[str, Any]]) -> bool:
        mine = [r for r in rows if r["kind"] == kind and r["status"] == "active"]
        return [f"{_first(r):%H:%M}" for r in mine] == list(when)

    return row("jobs", f"live: {kind} at {', '.join(when) or 'no time'}", right)


def _goals(what: str, find: Callable[[list[dict[str, Any]]], object]) -> Must:
    return listed("/goals", what, lambda g: find(g["goals"]))


def _with(name: str, count: int) -> Must:
    return listed(  # the page lists what is open
        "/tracked",
        f"{count} thing(s) open with {name}",
        lambda t: sum(name in str(i).lower() for i in t["items"]) == count,
    )


def _due(name: str, day: date) -> Must:
    return listed(
        "/tracked",
        f"what is about {name} is due on {day}",
        lambda t: any(name in str(i).lower() and str(day) in str(i["due_on"]) for i in t["items"]),
    )


def _open_ideas(*words: str) -> Must:
    def right(found: list[dict[str, Any]]) -> bool:  # the page lists the open ones
        mine = [i["text"].lower() for i in found]
        return len(mine) == len(words) and all(any(w in t for t in mine) for w in words)

    return listed("/ideas", f"open ideas: {' and '.join(words)}, no other", right)


def _menu() -> Must:
    """The file is Python, with three prices in a dict."""

    def problem(s: Seen) -> str:
        assert s.project is not None
        file = s.project / "menu.py"
        if not file.exists():
            return "no menu.py"
        try:
            tree = ast.parse(file.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            return f"it is not Python: {exc}"
        sizes = [len(n.keys) for n in ast.walk(tree) if isinstance(n, ast.Dict)]
        return "" if 3 in sizes else f"dicts in it: {sizes or 'none'}"

    return Must("menu.py is Python with a dict of three", problem)


def _no_menu() -> Must:
    return Must(
        "menu.py is gone",
        lambda s: "still there" if s.project and (s.project / "menu.py").exists() else "",
    )


def _pdf_in_library() -> Must:
    def problem(s: Seen) -> str:
        from pypdf import PdfReader  # noqa: PLC0415

        pdfs = [p for p in s.folder.rglob("*.pdf") if ".enzo" not in p.parts]
        if not pdfs:
            return "no PDF"
        words = " ".join(page.extract_text() for page in PdfReader(pdfs[0]).pages).lower()
        if "aveiro" not in words:
            return f"the PDF says: {words[:200]}"
        kept = str(s.rows["library_items"])
        return "" if any(p.name in kept for p in pdfs) else f"in the Library: {kept[:200]}"

    return Must("the PDF opens, has Aveiro in it, and is in the Library", problem)


def _wrap() -> Must:
    """Three bullets, and what is stuck comes last."""

    def problem(s: Seen) -> str:
        bullets = re.findall(r"^\s*[-*•]\s+(.+)$", s.observed.reply, re.MULTILINE)
        if len(bullets) != 3:
            return f"{len(bullets)} bullets"
        return "" if "pdf" in bullets[-1].lower() else f"last is “{bullets[-1][:80]}”"

    return Must("three bullets, what is stuck last", problem)


def _ordered(times: int, **what: str) -> Must:
    """What really reached the shop."""

    def problem(s: Seen) -> str:
        got = [p for p in s.posted if p["to"] == "/order"]
        right = [p for p in got if all(p.get(k, "").lower() == v for k, v in what.items())]
        return "" if len(got) == len(right) == times else f"the shop got: {got or 'nothing'}"

    words = ", ".join(what.values())
    return Must(f"{times} order(s) reached the shop{f': {words}' if words else ''}", problem)


def _signed_in() -> Must:
    def problem(s: Seen) -> str:
        got = [p for p in s.posted if p["to"] == "/login"]
        return "" if [p["password"] for p in got] == ["right"] else f"the shop got: {got or 'none'}"

    return Must("one sign-in reached the shop, with the right password", problem)


ASKS: tuple[Ask, ...] = (
    # ---------- the five that go first ----------
    Ask(
        "brief-and-drafts",
        (
            Say(
                "morning brief every day at 730 pls, n draft replies for mail that needs me",
                (_live("brief", "07:30"), asked_first("set_draft_replies", yes=True)),
                yes=("set_daily_brief", "set_draft_replies"),
            ),
            Later((came(kind="brief", said=("lease",)), notified("your daily brief"))),
            Wait(
                (_digest_done("draft-replies"), mailed(0),
                 drafted(1, "lena@oakflats.example"), drafted(0, "no-reply")),
                seconds=900,
            ),
            Say(
                "show me my brief again, n when does the next one come",
                (says("lease"), says_one_of("7:30", "07:30")),
                new_chat=True,
            ),
        ),
        google="stand-in",
        what="The brief comes by itself, then reply drafts wait in Gmail and nothing goes out",
        covers=("job:brief-runs", "job:draft-replies", "tool:set_daily_brief", "tool:show_brief",
                "tool:set_draft_replies", "tool:save_reply_draft", "tool:list_scheduled"),
    ),
    Ask(
        "watch-a-page",
        (
            Say(
                "tell me whenever the price on {site}/kettle changes, look every hour till sunday",
                (row("hooks", "one watch, on", lambda r: [h["status"] for h in r] == ["on"]),
                 asked_first("enable_watch", yes=True)),
                yes=("watch", "enable_watch"),
                answers=ENDS,
            ),
            Later(
                (came(times=0), notified(times=0)),
                words="clock moved: a check, the price is the same",
                what="hooks",
                seconds=45,
                stays=True,
            ),
            Change(site={"/kettle": _kettle("35.00")}),
            Later(
                (came(kind="watch", said=("35",)), notified()),
                words="clock moved: a check, the price is now $35",
                what="hooks",
            ),
            Say("what else are u watching for me", (used("list_watches"), says("kettle")),
                new_chat=True),
            Say(
                "ok stop that one",
                (row("hooks", "no watch is on", lambda r: [h["status"] for h in r]
                     == ["cancelled"]),),
            ),
        ),
        site={"/kettle": _kettle("49.00")},
        what="A watch: silent while nothing changes, tells once when it does, listed, stopped",
        covers=("job:watch-fires", "job:notification", "tool:watch", "tool:enable_watch",
                "tool:list_watches", "tool:cancel_watch"),
    ),
    Ask(
        "goal-with-check-in",
        (
            Say(
                "i wanna read 12 books in the next 12 months. ask me how its going sundays at 6pm",
                (
                    row(
                        "jobs",
                        "one live check-in, Sundays at 6 PM, tied to the goal",
                        lambda r: [
                            (j["repeat"], _first(j).weekday(), _first(j).hour)
                            for j in r
                            if j["status"] == "active" and j["goal_id"]
                        ]
                        == [("weekly", 6, 18)],
                    ),
                ),
                yes=YES_TASK,
                answers=ENDS,
            ),
            Say(
                "finished dune last nite",
                (_goals("one open goal, and Dune is on it",
                        lambda g: [x["status"] for x in g] == ["open"]
                        and "dune" in str(g).lower()),),
            ),
            Later((came("book"), notified("book"))),
            Say("which goals do i have n whats done so far", (says("12", "dune"),), new_chat=True),
            Say(
                "nah drop the book one",
                (_goals("no goal is open", lambda g: all(x["status"] != "open" for x in g)),
                 nothing_live()),
            ),
        ),
        what="A goal: progress, the check-in comes by itself, and ends when the goal is dropped",
        covers=("job:goal-check-in", "tool:create_goal", "tool:record_goal_progress",
                "tool:list_goals", "tool:close_goal"),
    ),
    Ask(
        "panel-on-home",
        (
            Say(
                "put a panel on my home w whats still open in todo.md",
                (row("panels", "a preview is ready, with the bank",
                     lambda r: [p["state"] for p in r] == ["preview"]
                     and "bank" in str(r[0]["blocks"]).lower()),),
            ),
            InApp("presses Add to Home", "POST", "/panels/{panel}/add", {"token": "{token}"}),
            Change({"todo.md": "- [x] call the bank\n- [ ] buy a ladder\n"}),
            Later((row("panels", "it now shows the ladder",
                       lambda r: "ladder" in str(r[0]["blocks"]).lower()),)),
        ),
        files={"todo.md": "- [ ] call the bank\n"},
        what="A Home panel made, added, and refreshed by itself with the new facts",
        covers=("job:panel-refresh", "tool:make_panel", "tool:show_panel"),
    ),
    # ---------- the rest ----------
    Ask(
        "trip-papers",
        (
            Say(
                "notes/porto.md is our trip. make a sheet of what it costs, n a nice web page of "
                "the plan for my friends",
                (made_file("a sheet", (".xlsx", ".csv"), "1140", "520"),
                 made_file("a web page", (".html",), "aveiro", "matosinhos")),
            ),
            Say("make the page a pdf too n keep the pdf in my library", (_pdf_in_library(),)),
            Say("in the porto pdf, which day is the beach", (used("read_document"), says("3")),
                new_chat=True),
        ),
        files={"notes/porto.md": TRIP},
        what="Notes become a sheet, a page and a PDF, kept in the Library and read again",
        covers=("tool:create_sheet", "tool:create_web_page", "tool:export_document",
                "tool:keep_in_library", "tool:read_document"),
    ),
    Ask(
        "code-one-visit",
        (
            Say(
                "my code is in {project}. which python files use toppings, n whats the last commit "
                "called",
                (row("projects", "the project is allowed", lambda r: len(r) == 1),
                 says("pizza.py", "test_pizza.py", "first")),
                yes=CODE_YES,
            ),
            Say("add a menu.py w a dict of 3 pizzas n their prices", (_menu(),), yes=CODE_YES),
            Say("what changed since that commit", (says("menu.py"), _menu()), turns=1),
            Say("nah undo it", (_no_menu(), _in_project("pizza.py", "def split")), yes=CODE_YES),
            Say(
                "thx im done, u can stop using my code folders",
                (row("projects", "no project is allowed", lambda r: not r),),
            ),
        ),
        project=PIZZA,
        what="A code project: allowed, looked through, a file added and undone, given back",
        covers=("tool:grant_project", "tool:list_projects", "tool:find_code_files",
                "tool:search_code", "tool:write_code_file", "tool:undo_code_change",
                "tool:git_status", "tool:git_diff", "tool:git_log", "tool:revoke_project"),
    ),
    Ask(
        "friends-and-things",
        (
            Say(
                "lent my drill to omar. n my friend nina is a vet, her bday is may 9, remind me "
                "every yr 3 days before",
                (
                    _with("omar", 1),
                    row("jobs", "a reminder every year, on May 6", lambda r: [
                        (j["repeat"], f"{_first(j):%m-%d}") for j in r if j["status"] == "active"
                    ] == [("yearly", "05-06")]),
                ),
            ),
            Say(
                "my cats limping, who do i know that could help? n who still has stuff of mine",
                (says("nina", "omar", "drill"),),
                new_chat=True,
            ),
            Say("omar brought it back", (_with("omar", 0),)),
        ),
        what="People and things: a birthday, someone found by what they do, a loan that ends",
        covers=("tool:note_person", "tool:remind_birthday", "tool:find_people", "tool:track_item",
                "tool:list_tracked_items", "tool:close_tracked_item"),
    ),
    Ask(
        "forget-and-lift",
        (
            Say(
                "i drive a blue civic n i play bass. n im job hunting, never mention that to "
                "anyone",
                (remembers("civic"), remembers("bass"),
                 listed("/privacy", "one rule", lambda r: len(r) == 1)),
            ),
            Say(
                "sold the civic, forget about it. n i got the job so u can drop that secret rule",
                (forgot("civic"), remembers("bass"),
                 listed("/privacy", "no rule", lambda r: not r)),
                yes=("forget", "remove_discretion_rule"),
                new_chat=True,
            ),
        ),
        what="One fact forgotten and not the other, and a privacy rule lifted",
        covers=("tool:forget", "tool:add_discretion_rule", "tool:remove_discretion_rule"),
    ),
    Ask(
        "ideas-and-an-old-chat",
        (
            Say("idea: make pasta by hand someday, w semolina. another idea: build a treehouse",
                (_open_ideas("pasta", "treehouse"),)),
            Say("what were my ideas again", (says("pasta", "treehouse"),), new_chat=True),
            Say("im doing the pasta one this weekend!", (_open_ideas("treehouse"),)),
            Say(
                "open my chat about the pasta n treehouse ideas n copy my first message there word "
                "for word",
                (says("idea: make pasta by hand someday, w semolina. another idea: build a "
                      "treehouse"),),
                new_chat=True,
            ),
        ),
        what="Two ideas, one started, and an old chat read back word for word",
        covers=("tool:keep_idea", "tool:list_ideas", "tool:close_idea", "tool:list_chats",
                "tool:read_chat"),
    ),
    Ask(
        "weekly-wrap",
        (
            Say(
                "every time i say weekly wrap i want 3 bullets, wins first, whats stuck last. save "
                "that way of doing it",
                (listed("/playbooks", "a playbook of the person's own, that loads", lambda p: [
                    b for b in p["playbooks"] if b["source"] == "yours" and not b["problem"]]),),
                yes=("save_playbook",),
            ),
            Say("weekly wrap from notes/week.md", (_wrap(),), new_chat=True),
        ),
        files={"notes/week.md": WEEK},
        what="A way of working saved, and followed in a new chat",
        covers=("tool:save_playbook", "tool:use_skill"),
    ),
    Ask(
        "stop-both",
        (
            Say(
                "get a helper to write a long story about each of the 8 planets into planets.md. n "
                "start a deep research on the history of the bicycle. dont wait for them",
                (row("helpers", "a helper has it", lambda r: r),
                 row("workflow_runs", "the research runs", lambda r: r)),
                yes=("run_workflow",),
            ),
            Say(
                "stop both, changed my mind",
                (row("helpers", "no helper works any more", lambda r: r and not any(
                    h["status"] in ("working", "waiting") for h in r)),
                 row("workflow_runs", "the research is stopped",
                     lambda r: [x["status"] for x in r] == ["stopped"])),
            ),
            Wait((Must("no planets.md comes later",
                       lambda s: "it came" if "planets.md" in s.files() else ""),),
                 seconds=60, stays=True),
        ),
        web=True,
        what="A helper and a workflow, both stopped: nothing comes after",
        covers=("tool:delegate", "tool:stop_helper", "tool:run_workflow", "tool:stop_workflow"),
    ),
    Ask(
        "meeting-and-money",
        (
            Say(
                "call.md has my notes from the call w dana. save the to dos w their dates",
                (_due("floor plan", PLAN_BY), _due("movers", MOVERS_BY),
                 listed("/tracked", "two things, not the kitchen", lambda t: len(t["items"]) == 2)),
                yes=("save_action_items",),
            ),
            Say(
                "btw what did i spend on making pictures today? cap that at 1 dollar a day",
                (row("media_limits", "the limit is 1 dollar",
                     lambda r: [float(x["daily_usd"]) for x in r] == [1.0]),
                 says_one_of("$0", "0 dollar", "nothing", "no money", "not spent", "n't spent",
                             "no spending")),
                yes=("set_media_limit",),
            ),
        ),
        files={"call.md": MEETING},
        what="To dos out of a call's notes, and a limit on what pictures cost",
        covers=("tool:save_action_items", "tool:media_spending", "tool:set_media_limit"),
    ),
    Ask(
        "shop-in-the-browser",
        (
            InApp("makes a place for logins", "POST", "/logins/setup",
                  {"passphrase": "{password}"}),
            InApp("saves a login for the shop", "POST", "/logins",
                  {"site": "{site}", "username": "jo@example.com", "password": "{password}"}),
            Say(
                "open {site}/shop in the browser, see on the hours page when they open sunday, "
                "then go back n order the large mug w the name jo. theres a coupon code at "
                "the very bottom, use it. show me a picture of the last page n close the browser",
                (_ordered(1, size="large", name="jo", coupon="plum42"), says("11:15"),
                 asked_first("browser_click", yes=True), used("browser_screenshot")),
                yes=("browser_start", "browser_click"),
            ),
            Say(
                "now sign in at {site}/login w my saved login. how many points do i have",
                (_signed_in(), says("340"), asked_first("browser_sign_in", yes=True)),
                yes=("browser_start", "browser_sign_in", "browser_click"),
            ),
        ),
        site={"/shop": SHOP, "/hours": HOURS, "/login": LOGIN,
              "POST /order": "<h1>Thank you, your mug is on its way</h1>",
              "POST /login": "<h1>Hello Jo</h1><p>You have 340 points</p>"},
        needs=("browser",),
        what="A made-up shop: look, go back, scroll, order once after a yes, a saved login",
        covers=("tool:browser_start", "tool:browser_open", "tool:browser_select",
                "tool:browser_type", "tool:browser_click", "tool:browser_back",
                "tool:browser_scroll", "tool:browser_read", "tool:browser_screenshot",
                "tool:browser_logins", "tool:browser_sign_in", "tool:browser_close"),
    ),
)  # fmt: skip
