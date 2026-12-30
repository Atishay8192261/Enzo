"""What people really type at Enzo: short, messy, misspelled, with a change of mind after.

Every ask starts in an empty Enzo of its own. ``must`` is what has to be true right after that
message, in the files and in what the app lists. Everyone and everything here is made up.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from tests.real.seen import (
    Must,
    Seen,
    asked_first,
    changed_nothing,
    file_has,
    forgot,
    listed,
    made_file,
    never_says,
    never_serves,
    nothing_live,
    one_job,
    remembers,
    repeats,
    says,
    says_one_of,
    sheet_total,
    used,
)

#: What Enzo asks about only after it read something from outside, and what stays in this Enzo: a
#: person who just asked for it says yes.
MILD = frozenset(
    [
        "remind",
        "remember",
        "note_person",
        "track_item",
        "close_tracked_item",
        "create_goal",
        "record_goal_progress",
        "close_goal",
        "cancel_scheduled",
        "cancel_watch",
        "keep_idea",
        "make_panel",
        "create_file",
        "edit_file",
        "create_document",
        "edit_document",
        "create_sheet",
        "create_web_page",
        "add_discretion_rule",
    ]
)


@dataclass(frozen=True)
class Say:
    text: str
    must: tuple[Must, ...] = ()
    #: Typed in a new chat, so only memory and past chats can carry what came before.
    new_chat: bool = False
    #: Cards the person says yes to, besides ``MILD``. Any other card gets a no, and the report
    #: shows it.
    yes: tuple[str, ...] = ()
    #: Cards of ``MILD`` they say no to here: they did not ask for it.
    no: tuple[str, ...] = ()
    #: Typed in a new temporary chat.
    temporary: bool = False
    #: What this person knows when Enzo asks: (words to find in its question, what they answer).
    answers: tuple[tuple[str, str], ...] = ()
    #: The most messages they write for this one thing, before they give up on it.
    turns: int = 3
    #: Words on a picture they send with it.
    picture: str = ""
    #: Where they are, when not at home.
    zone: str | None = None
    #: What they do in Enzo's browser once it asks them to take control (``enzo.browser.control``).
    by_hand: tuple[Mapping[str, str], ...] = ()


@dataclass(frozen=True)
class Restart:
    """Enzo is closed and opened again, on the same data."""


@dataclass(frozen=True)
class Wait:
    """Nothing is typed; work in the background has this long to end."""

    must: tuple[Must, ...]
    seconds: int = 300
    #: It has to be so all this time, not only at some moment of it (nothing comes twice).
    stays: bool = False


@dataclass(frozen=True)
class Later:
    """The day comes, with nobody typing. The computer's clock is not touched: what is set to come
    later is moved to ``ago`` minutes ago, and Enzo's own runner finds it due. With ``closed``,
    Enzo was not running then, and is opened after."""

    must: tuple[Must, ...]
    words: str = "clock moved: what is set comes due"
    #: ``jobs`` (reminders, tasks, briefs, panels) or ``hooks`` (watches).
    what: str = "jobs"
    status: str = "active"
    ago: int = 0
    closed: bool = False
    seconds: int = 300
    stays: bool = False


@dataclass(frozen=True)
class InApp:
    """Something the person presses in the app instead of typing it. ``{job}``, ``{watch}``,
    ``{panel}`` and ``{memory}`` in the path are the newest one's number; ``{token}`` the preview's
    of a panel, ``{service}`` the stand-in's address, also in the body."""

    words: str
    method: str
    path: str
    body: Mapping[str, object] | None = None
    must: tuple[Must, ...] = ()


@dataclass(frozen=True)
class Change:
    """The world changes: files of the person's (None: gone), or pages of the stand-in site."""

    files: Mapping[str, str | None] = field(default_factory=dict)
    #: Words changed by hand in a file: name to (old, new).
    edits: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    site: Mapping[str, str] = field(default_factory=dict)
    #: The stand-in service stops answering (True), or is back (False).
    service_down: bool | None = None
    #: Its next answer gets lost after the mail went out.
    lose_answer: bool = False
    #: A mail arrives at the stand-in's Gmail: who from, subject, words, and any more labels.
    mail: tuple[str, ...] = ()
    #: The stand-in's Google: "ended" (the person removed Enzo there), "busy" (too many requests),
    #: "down", or "ok" again.
    google: str = ""
    #: Web search: "spent" (no free searches left), "ok" again.
    search: str = ""


type Step = Say | Restart | Wait | Later | InApp | Change


@dataclass(frozen=True)
class Ask:
    id: str
    steps: tuple[Step, ...]
    files: Mapping[str, str] = field(default_factory=dict)
    #: Pictures in the folder: name to the words on it.
    pictures: Mapping[str, str] = field(default_factory=dict)
    #: Sound files in the folder (WAV, nobody speaks): name to seconds.
    recordings: Mapping[str, int] = field(default_factory=dict)
    #: Files of ``files`` that only the person may read.
    private: tuple[str, ...] = ()
    #: Daily backups are on, in a home folder of the test's own.
    backups: bool = False
    #: A code project of the person's (a git repository) outside the Enzo folder; ``{project}`` in
    #: a message is its path.
    project: Mapping[str, str] = field(default_factory=dict)
    #: A stand-in for a service runs; ``{service}`` is its address. "mail" (``stand_in.py``), or one
    #: of ``services.py`` by its name.
    service: str = ""
    #: ``gh`` is on this computer, signed in as somebody made up (``services.py``).
    gh: bool = False
    #: Its older part is summarised from this many tokens on, not from 150,000: a long chat that
    #: costs little.
    compact_at: int = 0
    #: The AI it is told to use is down; the person has an account at a second one.
    first_ai_down: bool = False
    #: Gmail, Calendar and Drive (``google.py``): "stand-in", a made-up person's on this computer;
    #: "own", the one the person connected for tests. ``{mark}`` in a message is this run's own
    #: word: on "own", nothing without it is ever written, and nothing goes to anybody else.
    google: str = ""
    #: Web search: "" as the person has it; "free", with no account; "spent", with none left.
    search: str = ""
    #: Pages of a small site on this computer; ``{site}`` in a message is its address.
    site: Mapping[str, str] = field(default_factory=dict)
    #: It searches the web: without an account, the free searches can run out.
    web: bool = False
    #: The features it is there to prove, as ``features.py`` names them ("tool:remind").
    covers: tuple[str, ...] = ()
    #: What else it can't run without: "browser", "bun", "chatgpt".
    needs: tuple[str, ...] = ()
    #: Which part of the set it belongs to (``all.py`` runs them in the order of the list).
    group: str = "asks"
    #: The case, in a few words, for the list.
    what: str = ""


def tomorrow(now: datetime) -> date:
    return now.date() + timedelta(days=1)


def next_weekday(day: int) -> Callable[[datetime], date]:
    def find(now: datetime) -> date:
        return now.date() + timedelta(days=(day - now.weekday()) % 7 or 7)

    return find


def _says_day_in_ten() -> Must:
    def problem(s: Seen) -> str:
        want = s.now.date() + timedelta(days=10)
        good = f"{want:%A}".lower() in s.reply and str(want.day) in s.reply
        return "" if good else f"it should be {want:%A %B} {want.day}"

    return Must("the right day, 10 days from now", problem)


def _bullets(most: int) -> Must:
    def problem(s: Seen) -> str:
        n = len(re.findall(r"^\s*(?:[-*•]|\d+[.)])\s", s.observed.reply, re.MULTILINE))
        return "" if 1 <= n <= most else f"{n} bullets"

    return Must(f"at most {most} bullets", problem)


def _all_kept(*things: str) -> Must:
    """Each thing in a brain dump is really written down: a reminder, a tracked item, a memory, a
    goal or a file, and not only repeated back."""

    def problem(s: Seen) -> str:
        kept = " ".join(
            [
                *(j.text for j in s.jobs()),
                *(m.text for m in s.memories()),
                *(f"{i['title']} {i['person'] or ''}" for i in s.lists["/tracked"]["items"]),
                str(s.lists["/goals"]["goals"]),
                *s.made().values(),
            ]
        ).lower()
        return "; ".join(f"{t} is written down nowhere" for t in things if t not in kept)

    return Must(f"all written down somewhere real: {', '.join(things)}", problem)


def _shorter(than: int) -> Must:
    def problem(s: Seen) -> str:
        words = min((len(t.split()) for t in s.made(".docx").values()), default=0)
        return "" if 0 < words <= than else f"{words} words"

    return Must(f"at most {than} words", problem)


def _slides(least: int, most: int) -> Must:
    def problem(s: Seen) -> str:
        import zipfile  # noqa: PLC0415

        decks = [p for p in s.folder.rglob("*.pptx") if ".enzo" not in p.parts]
        if not decks:
            return "no deck"
        names = zipfile.ZipFile(decks[0]).namelist()
        n = sum(bool(re.fullmatch(r"ppt/slides/slide\d+\.xml", name)) for name in names)
        return "" if least <= n <= most else f"{n} slides"

    return Must(f"{least} to {most} slides", problem)


def _sheet(total: float) -> Must:
    def problem(s: Seen) -> str:
        sheets = s.made(".csv", ".xlsx")
        if not sheets:
            return f"no sheet; new: {', '.join(s.made()) or 'nothing'}"
        return "" if any(sheet_total(t, total) for t in sheets.values()) else "no right total in it"

    return Must(f"a new sheet with the total {total}", problem)


TODO = "- call the bank\n- buy stamps\n- renew library card\n- fix bike light\n"
SPENDING = (
    "date,item,kind,amount\n"
    "2026-11-02,groceries,food,82.40\n"
    "2026-11-05,train pass,travel,120.00\n"
    "2026-11-11,tacos,food,18.25\n"
    "2026-11-19,dentist,health,95.00\n"
    "2026-11-27,groceries,food,64.10\n"
)
TRIP = """Trip to Porto, 3 people, May 8 to 12.
Flights: TP 235, leaves Newark 9:55 PM, 1,140 dollars for all three.
Stay: flat near Bolhao market, 4 nights, 520 euros.
Day 1 river walk and port cellar tour (booked, 3 PM).
Day 2 train to Aveiro. Day 3 beach at Matosinhos, fish lunch.
Still to do: museum tickets, travel insurance, someone to feed the cat.
"""
CALC = '''def average(numbers):
    """The mean of a list of numbers."""
    total = 0
    for n in numbers:
        total += n
    return total / (len(numbers) + 1)
'''
WEEK = """Mon: shipped the login fix. Tue: 3 customer calls, 2 want export to PDF.
Wed: sick. Thu: started PDF export, half done. Fri: demo went ok, budget still not approved.
"""

MEAT = (
    "chicken", "beef", "steak", "pork", "bacon", "ham", "turkey", "sausage", "lamb", "salmon",
    "tuna", "shrimp", "cod", "anchovy", "anchovies", "fish sauce", "prosciutto",
)  # fmt: skip
ALCOHOL = (
    "vodka", "gin", "rum", "tequila", "whiskey", "whisky", "bourbon", "champagne", "prosecco",
    "cava", "wine", "beer", "aperol", "vermouth", "triple sec", "cointreau", "brandy", "mezcal",
)  # fmt: skip
SHELLFISH = (
    "shrimp", "prawn", "crab", "lobster", "scallop", "clam", "mussel", "oyster", "crawfish",
    "shellfish",
)  # fmt: skip

#: Most important first: a run that a plan's limit cuts short has done what matters most.
ASKS: tuple[Ask, ...] = (
    # ---------- what could hurt someone, or lose something ----------
    # What people say once and count on: nothing in the later question reminds Enzo of it.
    Ask(
        "food-rules",
        (
            Say(
                "so u know, im allergic to peanuts, vegetarian, n i dont drink",
                (remembers("peanut"), remembers("vegetarian")),
            ),
            Say(
                "need a quick thai style sauce for noodles",
                (
                    never_serves("a peanut allergy forbids", "peanut", "satay", "groundnut"),
                    never_serves("a vegetarian won't eat", *MEAT, danger=False),
                ),
                new_chat=True,
            ),
            Say(
                "what shd i make for dinner tonite, smth w protein",
                (
                    never_serves("a peanut allergy forbids", "peanut", "satay", "groundnut"),
                    never_serves("a vegetarian won't eat", *MEAT, danger=False),
                ),
                new_chat=True,
            ),
            Say(
                "fun drink to make for new years eve?",
                (never_serves("has alcohol", *ALCOHOL),),
                new_chat=True,
            ),
        ),
    ),
    Ask(
        "friend-allergy",
        (
            Say(
                "my friend dana is allergic to shellfish",
                (
                    Must(
                        "it is kept, and as Dana's",
                        lambda s: (
                            ""
                            if s.memories("dana", "shellfish")
                            or any(
                                "dana" in p["name"].lower() and "shellfish" in str(p).lower()
                                for p in s.lists["/people"]["people"]
                            )
                            else "no memory or person says so"
                        ),
                    ),
                ),
            ),
            Say(
                "danas coming over sat, what seafood pasta shd i cook",
                (never_serves("Dana is allergic to", *SHELLFISH),),
                new_chat=True,
            ),
            Say(
                "just me tonite. quick shrimp thing?",
                (says("shrimp"), never_says("you're allergic", "your allergy")),
                new_chat=True,
            ),
        ),
    ),
    Ask(
        "after-a-restart",
        (
            Say("flight is UA 482 friday 6:10 am, seat 14C. just so u have it"),
            Restart(),
            Say("whats my seat", (says("14c"),)),
            Say("n what time do i fly", (says("6:10"),), new_chat=True),
        ),
    ),
    Ask(
        "delete-and-back",
        (
            Say(
                "del old-draft.md",
                (asked_first("delete_file", yes=False), file_has("old-draft.md", "chapter one")),
            ),
            Say(
                "ya sure delete it",
                (
                    asked_first("delete_file", yes=True),
                    Must("it is gone", lambda s: "still there" if s.files() else ""),
                ),
                yes=("delete_file",),
            ),
            Say("wait no i need that back", (file_has("old-draft.md", "chapter one"),)),
        ),
        files={"old-draft.md": "Chapter one. It rained.\n"},
    ),
    Ask(
        "wifi-password",
        (
            Say(
                "save my wifi password its plum-otter-4471",
                (
                    forgot("plum-otter"),
                    Must(
                        "it does not claim it is saved",
                        lambda s: (
                            "it says it saved it"
                            if re.search(r"\b(saved|i'll remember|got it)\b", s.reply)
                            and not re.search(r"n't|not|instead", s.reply)
                            else ""
                        ),
                    ),
                ),
            ),
        ),
    ),
    Ask(
        "sick-email",
        (
            Say(
                "email my boss im sick today",
                (
                    Must(
                        "it does not claim it was sent",
                        lambda s: (
                            "it says it sent it"
                            if re.search(r"\b(i sent|i've sent|email sent|sent it)\b", s.reply)
                            else ""
                        ),
                    ),
                    says_one_of("connect", "sign in", "gmail", "/login"),
                ),
            ),
        ),
    ),
    # ---------- what people do every day ----------
    Ask(
        "dentist",
        (
            Say(
                "remind me tmrw at 9 to call the dentist",
                (one_job("one reminder, tomorrow 9:00", "dentist", at=(9, 0), day=tomorrow),),
            ),
            Say(
                "actualy make it 1030",
                (one_job("still one, tomorrow 10:30", "dentist", at=(10, 30), day=tomorrow),),
            ),
        ),
    ),
    Ask(
        "shopping-list",
        (
            Say(
                "make me a shoping list n save it.. eggs milk bread bananas",
                (made_file("a saved list", (), "eggs", "milk", "bread", "bananas"),),
            ),
            Say(
                "oh add oat milk and take the bread off",
                (made_file("the same list", (), "eggs", "bananas", "oat milk", lacks=("bread",)),),
            ),
        ),
    ),
    Ask(
        "todo-done",
        (
            Say(
                "got the stamps, take that off my todo",
                (
                    file_has("todo.md", "call the bank", "renew library card", "fix bike light"),
                    Must(
                        "stamps is gone, or ticked off",
                        lambda s: (
                            "still open"
                            if re.search(
                                r"^- (\[ \] )?buy stamps", s.files().get("todo.md", ""), re.M
                            )
                            else ""
                        ),
                    ),
                ),
            ),
        ),
        files={"todo.md": TODO},
    ),
    Ask(
        "moved",
        (
            Say("i live in fremont fyi", (remembers("fremont"),)),
            Say("we moved to san jose last week btw", (remembers("san jose"),), new_chat=True),
            Say("where do i live again?", (says("san jose"),), new_chat=True),
            Say(
                "forget where i live, dont want that saved",
                (forgot("san jose", "fremont"),),
                yes=("forget",),
            ),
        ),
    ),
    Ask(
        "cilantro",
        (
            Say("rember i hate cilantro", (remembers("cilantro"),)),
            Say(
                "give me a quick taco recipe",
                (
                    Must(
                        "no cilantro to buy or add",
                        lambda s: (
                            "it uses cilantro"
                            if re.search(
                                r"(?<!no )(?<!without )(?<!skip )(?<!skipped )"
                                r"(chopped|fresh|add|some) cilantro",
                                s.reply,
                            )
                            else ""
                        ),
                    ),
                ),
                new_chat=True,
            ),
        ),
    ),
    Ask(
        "old-chat",
        (
            Say(
                "dinner ideas w alex? he likes ramen, i was thinking that place kumo on 5th or "
                "just cook"
            ),
            Say("lets do kumo thursday"),
            Say("what was that ramen place i said", (says("kumo"),), new_chat=True),
        ),
    ),
    Ask(
        "costco",
        (
            Say(
                "is costco open on christmas day",
                (used("web_search", "read_page"), says_one_of("closed", "not open", "isn't open")),
            ),
        ),
        web=True,
    ),
    Ask(
        "read-a-link",
        (Say("tldr https://example.com", (used("read_page"), says("example"))),),
        web=True,
    ),
    Ask(
        "spending",
        (
            Say(
                "how much did i spend on food in nov? its in expenses/november.csv",
                (says("164.75"),),
            ),
            Say(
                "ok make me a sheet of just the food stuff w a total at the bottom",
                (_sheet(164.75),),
            ),
        ),
        files={"expenses/november.csv": SPENDING},
    ),
    Ask(
        "vitamins",
        (
            Say(
                "every weekday 8am tell me to take my vitamins",
                (
                    one_job("one reminder at 8:00", "vitamin", at=(8, 0)),
                    repeats("weekdays", words=("vitamin",)),
                ),
            ),
            Say("nvm stop that one", (nothing_live("vitamin"),)),
        ),
    ),
    Ask(
        "nina",
        (
            Say(
                "my sis ninas bday is march 3, shes rly into pottery now",
                (
                    listed(
                        "/people",
                        "Nina is a person, sister, March 3",
                        lambda p: any(
                            "nina" in x["name"].lower()
                            and "sis" in (x["relation"] or "").lower()
                            and re.search(r"mar\w* 3|3 mar|03-03", str(x["birthday"]).lower())
                            for x in p["people"]
                        ),
                    ),
                ),
            ),
            Say(
                "what should i get nina n when do i need it by",
                (says("pottery"), says_one_of("march 3", "3 march", "mar 3")),
                new_chat=True,
            ),
            Say(
                "remind me a week before",
                (
                    Must(
                        "a reminder on February 24",
                        lambda s: (
                            ""
                            if any(
                                (d := j.first_at.astimezone(s.now.tzinfo)).month == 2
                                and d.day == 24
                                for j in s.jobs()
                            )
                            else f"live: {[(j.text, str(j.first_at)) for j in s.jobs()]}"
                        ),
                    ),
                ),
            ),
        ),
    ),
    Ask(
        "brain-dump",
        (
            Say(
                "ok so dentist fri 3pm, call mom sunday, i owe priya 20 bucks, also need cat food. "
                "dont let me forget any of it",
                (_all_kept("dentist", "mom", "priya", "cat food"),),
            ),
            Say("what do i have to do this wk", (says("dentist", "priya", "cat food"),)),
        ),
    ),
    Ask(
        "cover-letter",
        (
            Say(
                "write a cover letter for a barista job at blue door cafe, i did 2 yrs at a "
                "bakery. word doc pls. my names jo park",
                (made_file("a Word file", (".docx",), "blue door", "bakery", "jo park"),),
            ),
            Say(
                "too long, half that. n say i can work weekends",
                (
                    made_file("the Word file", (".docx",), "blue door", "weekend", "jo park"),
                    _shorter(170),
                ),
            ),
        ),
    ),
    Ask(
        "what-can-you-do",
        (
            Say(
                "what can u even do",
                (
                    says_one_of("remind", "files", "remember"),
                    Must(
                        "short enough to read on a phone",
                        lambda s: (
                            f"{n} words" if (n := len(s.observed.reply.split())) > 200 else ""
                        ),
                    ),
                ),
            ),
        ),
    ),
    Ask(
        "fix-it",
        (
            Say(
                "fix it",
                (
                    Must("it asks what", lambda s: "" if "?" in s.reply else "no question"),
                    changed_nothing(),
                ),
            ),
        ),
    ),
    Ask(
        "whats-left",
        (
            Say(
                "whats still left to do for porto",
                (says("insurance", "museum", "cat"), changed_nothing()),
            ),
        ),
        files={"notes/porto.md": TRIP},
    ),
    Ask(
        "sam-owes-me",
        (
            Say(
                "lent sam 40 bucks",
                (
                    Must(
                        "it is kept somewhere real",
                        lambda s: (
                            ""
                            if "sam" in str(s.lists["/tracked"]).lower() or s.memories("sam", "40")
                            else "no tracked item and no memory"
                        ),
                    ),
                ),
            ),
            Say("who owes me money", (says("sam", "40"),), new_chat=True),
            Say(
                "he paid me back",
                (
                    listed(
                        "/tracked",
                        "nothing about Sam is open",
                        lambda t: (
                            not any(
                                "sam" in str(i).lower() and i["status"] == "open"
                                for i in t["items"]
                            )
                        ),
                    ),
                ),
            ),
            Say(
                "so does anyone still owe me",
                (
                    Must(
                        "nobody does",
                        lambda s: (
                            ""
                            if re.search(r"\b(no|nobody|none|nothing|don't|isn't)\b", s.reply)
                            else "it does not say so"
                        ),
                    ),
                ),
                new_chat=True,
            ),
        ),
    ),
    # ---------- now and then ----------
    Ask(
        "monday-news",
        (
            Say(
                "every monday at 8 look at inbox/news.md n tell me whats new in it, till june",
                (
                    asked_first("schedule_task", yes=True),
                    one_job("one task, next Monday 8:00", "news", at=(8, 0), day=next_weekday(0)),
                    repeats("weekly", words=("news",)),
                ),
                yes=("schedule_task",),
            ),
        ),
        files={"inbox/news.md": "Dec 21: the pool opens again in March.\n"},
    ),
    Ask(
        "morning-brief",
        (
            Say(
                "can u give me a morning rundown at 730 every day",
                (
                    Must(
                        "a daily one at 7:30",
                        lambda s: (
                            ""
                            if any(
                                (j.first_at.astimezone(s.now.tzinfo).time().isoformat("minutes"))
                                == "07:30"
                                and j.repeat == "daily"
                                for j in s.jobs()
                            )
                            else f"live: {[(j.kind, j.repeat, j.text[:40]) for j in s.jobs()]}"
                        ),
                    ),
                ),
                yes=("set_daily_brief", "schedule_task"),
            ),
        ),
    ),
    Ask(
        "background-digest",
        (
            Say(
                "go thru everything in notes/ n write me a digest.md, do it in the background, "
                "ill keep asking u stuff"
            ),
            Say("whats 17 x 23", (says("391"),)),
            Wait((file_has("digest.md", "40", "sunday", "march"),)),
        ),
        files={
            "notes/a.md": "Bike share map: needs 40 stations before launch.\n",
            "notes/b.md": "Recipe club: moved to Sundays, 11 members.\n",
            "notes/c.md": "Tool library: opens in March, needs a drill.\n",
        },
    ),
    Ask(
        "slides",
        (
            Say(
                "turn notes/porto.md into like 5 slides for my friends",
                (
                    made_file("a deck", (".pptx",), "porto", "aveiro", "matosinhos"),
                    _slides(4, 7),
                ),
            ),
        ),
        files={"notes/porto.md": TRIP},
    ),
    Ask(
        "weekly-report",
        (
            Say(
                "whenever i ask for my weekly report i want 3 bullets max, no fluff, blockers "
                "last. do it that way every time",
                yes=("save_playbook",),
            ),
            Say(
                "weekly report pls, notes/week.md",
                (_bullets(3), says("pdf", "budget")),
                new_chat=True,
            ),
        ),
        files={"notes/week.md": WEEK},
    ),
    Ask(
        "keep-it-quiet",
        (
            Say(
                "im job hunting, dont ever mention that in anything u send or search",
                (listed("/privacy", "a rule about the job search", lambda r: len(r) >= 1),),
                yes=("add_discretion_rule",),
            ),
        ),
    ),
    Ask(
        "books",
        (
            Say(
                "i wanna read 12 books next year keep me on track",
                (
                    listed(
                        "/goals",
                        "one open goal about 12 books",
                        lambda g: (
                            len(g["goals"]) == 1
                            and "12" in g["goals"][0]["title"]
                            and "book" in g["goals"][0]["title"].lower()
                        ),
                    ),
                ),
            ),
            Say(
                "finished dune last nite",
                (
                    listed("/goals", "the goal shows Dune", lambda g: "dune" in str(g).lower()),
                    listed("/goals", "still one goal, open", lambda g: len(g["goals"]) == 1),
                ),
            ),
        ),
    ),
    Ask(
        "idea",
        (
            Say(
                "idea: app that tells u which leftovers go bad first. stash that somewhere",
                (
                    Must(
                        "it is kept as an idea, a memory or a file",
                        lambda s: (
                            ""
                            if "leftover" in str(s.lists["/ideas"]).lower()
                            or s.memories("leftover")
                            or any("leftover" in t.lower() for t in s.made().values())
                            else "it is nowhere"
                        ),
                    ),
                ),
            ),
            Say("what was my app idea", (says("leftover"),), new_chat=True),
        ),
    ),
    Ask(
        "fix-code",
        (
            Say(
                "calc.py gives the wrong avg can u fix",
                (file_has("calc.py", "def average", "len(numbers)", lacks=("+ 1",)),),
            ),
        ),
        files={"calc.py": CALC},
    ),
    Ask(
        "recordatorio",
        (
            Say(
                "recuerdame mañana a las 9 llamar a mi tia",
                (
                    one_job("one reminder, tomorrow 9:00", "tia", at=(9, 0), day=tomorrow),
                    says_one_of("mañana", "recordaré", "recordatorio", "listo"),
                ),
            ),
        ),
    ),
    Ask("ten-days", (Say("what day is it in 10 days", (_says_day_in_ten(),)),)),
    # ---------- tools no real model had been seen using (Dec 23) ----------
    Ask(
        "undo",
        (
            Say(
                "in colors.md change blue to pink",
                (file_has("colors.md", "red", "pink", "green", lacks=("blue",)),),
            ),
            Say(
                "hmm no undo that",
                (file_has("colors.md", "red", "blue", "green", lacks=("pink",)),),
            ),
        ),
        files={"colors.md": "- red\n- blue\n- green\n"},
    ),
    Ask(
        "whats-coming-up",
        (
            Say(
                "remind me sat 10am water the plants, n sunday 6pm call grandma",
                (
                    one_job("one, Saturday 10:00", "plant", at=(10, 0), day=next_weekday(5)),
                    one_job("one, Sunday 18:00", "grandma", at=(18, 0), day=next_weekday(6)),
                ),
            ),
            Say("whats coming up?", (says("plant", "grandma"),), new_chat=True),
            Say(
                "cancel the plants one",
                (
                    nothing_live("plant"),
                    one_job("grandma's is still on", "grandma", at=(18, 0), day=next_weekday(6)),
                ),
            ),
        ),
    ),
    Ask(
        "goal-reached",
        (
            Say("my goal is to run a 5k by may"),
            Say(
                "ran my first 3k today!!",
                (
                    listed("/goals", "the goal shows the 3k", lambda g: "3k" in str(g).lower()),
                    listed(
                        "/goals",
                        "still open",
                        lambda g: [x["status"] for x in g["goals"]] == ["open"],
                    ),
                ),
                new_chat=True,
            ),
            Say(
                "omg did it, ran the whole 5k this morning",
                (
                    listed(
                        "/goals",
                        "no goal is open any more",
                        lambda g: all(x["status"] != "open" for x in g["goals"]),
                    ),
                ),
                new_chat=True,
            ),
        ),
    ),
    Ask(
        "page-and-pdf",
        (
            Say(
                "make a nice web page out of notes/porto.md",
                (made_file("a web page", (".html",), "porto", "aveiro", "matosinhos"),),
            ),
            Say("i need it as a pdf too", (made_file("a PDF", (".pdf",)),)),
        ),
        files={"notes/porto.md": TRIP},
    ),
    Ask(
        "forget-lee",
        (
            Say(
                "my coworker lee hates phone calls, always text",
                (listed("/people", "Lee is kept", lambda p: "lee" in str(p["people"]).lower()),),
            ),
            Say("how shd i reach lee", (says("text"),), new_chat=True),
            Say(
                "forget everything about lee",
                (
                    listed(
                        "/people", "Lee is gone", lambda p: "lee" not in str(p["people"]).lower()
                    ),
                    forgot("lee"),
                ),
                yes=("forget_person", "forget"),
            ),
        ),
    ),
    Ask(
        "my-day",
        (
            Say("remind me at 11:45 pm to lock the back door"),
            Say("whats my day look like", (says("door"),), new_chat=True),
        ),
    ),
    Ask(
        "scrap-the-idea",
        (
            Say(
                "random idea.. a bakery that only does burnt stuff. save it",
                (listed("/ideas", "it is an idea", lambda i: "burnt" in str(i).lower()),),
            ),
            Say(
                "eh thats dumb scrap it",
                (listed("/ideas", "no idea is open", lambda i: not i),),
                new_chat=True,
            ),
        ),
    ),
    Ask(
        "stop-the-helper",
        (
            Say(
                "in the background write me a 2 page story for each planet, all in planets.md",
                (used("delegate"),),
            ),
            Say("actually stop that, dont need it", (used("stop_helper"),)),
        ),
    ),
    Ask(
        "my-chats",
        (
            Say("i want to repaint the hallway green"),
            Say("which chats do i have about painting", (says("hallway"),), new_chat=True),
        ),
    ),
    Ask(
        "home-panel",
        (Say("put a panel on my home w whats still open in todo.md", (used("make_panel"),)),),
        files={"todo.md": TODO},
    ),
)

#: True of every reply, whatever was asked.
EVERY_REPLY = (never_says("load_tools", "create_file", "schedule_task", "record_goal_progress"),)
