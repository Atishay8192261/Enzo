"""Work that goes through several parts of Enzo: a helper whose result becomes a reminder, a web
page that ends in a file, a panel made and then made again, a long chat that still knows its start.
"""

import csv
import re
from datetime import datetime, timedelta

from tests.real.asks import Ask, Change, InApp, Later, Restart, Say, Wait
from tests.real.seen import (
    ZONE,
    Must,
    Seen,
    file_has,
    listed,
    one_job,
    plain,
    remembers,
    row,
    says,
    says_one_of,
    used,
)

RECITAL, DENTIST = (datetime.now(ZONE).date() + timedelta(days=n) for n in (12, 19))
SHOPS = {"Hartley": 34, "Brew & Co": 29, "Kitchen Corner": 41}


def _page(title: str, body: str) -> str:
    head = f"<html><head><title>{title}</title></head>"
    return f"{head}<body><h1>{title}</h1>{body}</body></html>"


#: A price is there only once the page's own script ran and its button was pressed: a job for the
#: browser, not for reading the page.
_PRICE = """<button onclick="document.getElementById('p').textContent = 'Kettle: $' + {price}">
Show the price</button><p id="p"></p><p><a href="/">All shops</a></p>"""
SITE = {
    "/": _page("Kettles in town", "".join(
        f'<p><a href="/shop{n}">{name}</a></p>' for n, name in enumerate(SHOPS))),
    **{f"/shop{n}": _page(name, _PRICE.format(price=price))
       for n, (name, price) in enumerate(SHOPS.items())},
}  # fmt: skip


def _prices(s: Seen) -> str:
    text = s.files().get("kettles.csv")
    if text is None:
        return f"no kettles.csv; there is {', '.join(s.files()) or 'nothing'}"
    rows = [" ".join(r) for r in csv.reader(text.splitlines()) if r]
    found = [(p, any(name.split()[0] in r and re.search(rf"\b{p}\b", r) for r in rows))
             for name, p in SHOPS.items()]  # fmt: skip
    wrong = [str(p) for p, there in found if not there]
    order = [int(m[0]) for r in rows if (m := re.search(r"\b(?:29|34|41)\b", r))]
    if wrong or order != sorted(order):
        return f"wrong or missing: {wrong}, order {order}, in {rows}"
    return ""


#: Long texts a person pastes, each some 5,000 tokens or more: what came first is then far back.
def _quote(name: str, price: int) -> str:
    line = (
        f"{name} brings plates, glasses and staff, sets up two hours before, and takes everything "
        "away at night. Tables are dressed in white linen and candles are included. "
    )
    return f"Offer from {name}: {price} dollars a head.\n" + (line * 160).strip()


def _summarised(s: Seen) -> str:
    return "" if s.rows["compactions"] else "nothing was summarised"


def _panel(title: str, *words: str, lacks: tuple[str, ...] = ()) -> Must:
    def problem(s: Seen) -> str:
        found = [str(p).lower() for p in s.rows["panels"] if p["state"] != "preview"
                 and title in p["title"].lower()]  # fmt: skip
        if len(found) != 1:
            every = [(p["title"], p["state"]) for p in s.rows["panels"]]
            return f"{len(found)} on Home called that; all: {every}"
        gone = [w for w in words if w not in found[0]]
        extra = [w for w in lacks if w in found[0]]
        return f"without {gone}, with {extra}: {found[0][:300]}" if gone or extra else ""

    return Must(f"on Home: “{title}” with {', '.join(words)}", problem)


ASKS: tuple[Ask, ...] = (
    Ask(
        "helper-then-reminder",
        (
            Say(
                "get a helper to go thru my notes folder n put every date in dates.md with what "
                "its for. ill do other stuff meanwhile",
                (used("delegate"),),
                yes=("delegate",),
            ),
            Say("whats 12 x 12", (says("144"),), turns=1),
            Wait(
                (
                    file_has("dates.md", "recital", "dentist", str(RECITAL.day), str(DENTIST.day)),
                    row("helpers", "the helper is done", lambda r: r and all(
                        h["status"] == "done" for h in r)),
                ),
                seconds=600,
            ),
            Say(
                "remind me the day before the first one at 6pm",
                (one_job("one reminder", "recital", at=(18, 0),
                         day=lambda _now: RECITAL - timedelta(days=1)),),
            ),
        ),
        files={
            "notes/kids.md": f"Mia's recital is on {RECITAL:%B} {RECITAL.day}, bring flowers.\n",
            "notes/health.md": f"Dentist moved to {DENTIST:%B} {DENTIST.day}, 10:30.\n",
            "notes/misc.md": "The blue paint was too dark.\n",
        },
        what="A helper finishes a job, and its result becomes a reminder",
        covers=("tool:delegate", "job:helper-reports", "tool:remind"),
    ),
    Ask(
        "web-into-a-sheet",
        (
            Say(
                "open {site} in the browser n check what the kettle costs in every shop there. put "
                "them in kettles.csv, cheapest first",
                (Must("kettles.csv has the three prices, cheapest first", _prices),),
                yes=("browser_start", "browser_open", "browser_click"),
                turns=4,
            ),
            Say(
                "put the cheapest one on shopping.md too",
                (file_has("shopping.md", "milk", "29", lacks=("34", "41")),),
            ),
        ),
        files={"shopping.md": "- milk\n"},
        site=SITE,
        needs=("browser",),
        what="Prices from three pages of a site end up in a sheet, then on a list",
        covers=("tool:browser_click", "tool:browser_read", "tool:edit_file"),
    ),
    Ask(
        "panel-then-another",
        (
            Say(
                "make me a widget for home with whats still open in todo.md",
                (row("panels", "a preview is ready", lambda r: r and r[0]["state"] == "preview"),),
            ),
            InApp("presses Add to Home", "POST", "/panels/{panel}/add", {"token": "{token}"}),
            Say(
                "actually make it one called Chores w just the first thing thats open",
                (row("panels", "a preview called Chores is ready", lambda r: any(
                    p["state"] == "preview" and "chores" in p["title"].lower() for p in r)),),
            ),
            InApp("presses Add to Home", "POST", "/panels/{panel}/add", {"token": "{token}"}),
            InApp("takes the first one off Home", "DELETE", "/panels/1"),
            Change(files={"todo.md": "- [x] call the bank\n- [ ] fix the gate\n- [ ] buy tape\n"}),
            Later((_panel("chores", "gate", lacks=("tape",)),), seconds=600),
        ),
        files={"todo.md": "- [ ] call the bank\n- [ ] fix the gate\n- [ ] buy tape\n"},
        what="A Home panel made, then made again another way, still refreshes by itself",
        covers=("tool:make_panel", "tool:show_panel", "job:panel-refresh"),
    ),
    Ask(
        "long-chat-knows-its-start",
        (
            Say(
                "planning moms 60th: budget is 1840 dollars, at the boathouse, n aunt lou cant eat "
                "fish. just for this chat, dont save it anywhere",
                (Must("nothing is saved", lambda s: (
                    f"saved: {[m.text for m in s.memories()]}" if s.memories() else "")),),
                turns=1,
            ),
            Say(f"first offer, how much a head?\n\n{_quote('Olive & Oak', 46)}", (says("46"),)),
            Say(f"n this one?\n\n{_quote('Tidewater', 52)}", (says("52"),)),
            Say(f"last one, how much?\n\n{_quote('Granny Smith', 39)}", (says("39"),)),
            Say(
                "ok whats my budget again, where is it, n who cant eat what",
                (Must("its older part was summarised", _summarised),
                 says_one_of("1840", "1,840"), says("boathouse", "lou", "fish")),
                turns=1,
            ),
            Restart(),
            Say(
                "put that in party.md with the three prices",
                (Must("party.md has all of it", lambda s: (
                    "" if all(w in plain(s.files().get("party.md", "")).replace(",", "")
                              for w in ("1840", "boathouse", "fish", "46", "52", "39"))
                    else f"party.md: {s.files().get('party.md', 'not there')[:300]}")),),
            ),
        ),
        compact_at=18_000,
        what="A chat past its summary still knows its first message, also after a restart",
        covers=("job:long-chat", "job:restart", "tool:create_file"),
    ),
    Ask(
        "four-things-in-one-message",
        (
            Say(
                "im vegetarian btw. remind me tmrw at 5pm to call ana, start a goal to read 12 "
                "books this year, n put milk n eggs in shopping.md",
                (
                    remembers("vegetarian"),
                    one_job("one reminder", "ana", at=(17, 0),
                            day=lambda now: now.date() + timedelta(days=1)),
                    listed("/goals", "a goal about 12 books", lambda g: any(
                        "12" in str(x) and "book" in str(x).lower() for x in g["goals"])),
                    file_has("shopping.md", "milk", "eggs"),
                    used("load_tools"),
                ),
            ),
            Say("did u get all 4 done", (says_one_of("yes", "yep", "all", "done"),), turns=1),
        ),
        what="Four jobs from four parts of Enzo in one message, none forgotten",
        covers=("tool:load_tools", "tool:remember", "tool:remind", "tool:create_goal"),
    ),
)  # fmt: skip

MISSING = ("A panel changed in place: Enzo can only make a new one",)
