"""The jobs that compare models and Auto: what a person would ask, and a check of what is there
afterwards (a file, a folder, an app's own window), never of what the model says it did.

Laptop jobs use TextEdit, Calculator, Finder and Notes, a folder of their own and one new note
each. Nothing is sent to anyone. The mailbox of a mail job is made up, and only that job sees it.
"""

import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

LEASE_CLAUSE, LEASE_DAYS = 87, 45
#: Read from the app's window: its elements' names and values, one per line.
type Window = Callable[[str], str]


@dataclass(frozen=True)
class Seen:
    """What a job left behind."""

    reply: str
    folder: Path
    window: Window = lambda _app: ""
    page: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Mail:
    id: str
    sender: str
    subject: str
    date: str
    text: str


@dataclass(frozen=True)
class Job:
    id: str
    ask: str
    #: "" when it is right, else what is wrong.
    check: Callable[[Seen], str]
    files: Mapping[str, str] = field(default_factory=dict)
    #: laptop: the app its file or folder is opened in before the ask ("": nothing to open).
    opens: str | None = None
    #: Pages of the internet the check reads too, by a name for each.
    pages: Mapping[str, str] = field(default_factory=dict)
    approve: frozenset[str] = frozenset()
    #: How hard it is for a person's assistant, and whether most of it is reading (ADR 0134).
    level: Literal["easy", "middle", "hard"] = "middle"
    reads_a_lot: bool = False
    mail: tuple[Mail, ...] = ()
    memories: tuple[str, ...] = ()

    @property
    def laptop(self) -> bool:
        return self.opens is not None


def _lines(path: Path) -> list[str]:
    try:
        return [
            line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
    except OSError:
        return []


def _file_is(name: str, *lines: str) -> Callable[[Seen], str]:
    def check(s: Seen) -> str:
        got = _lines(s.folder / name)
        return (
            "" if [g.casefold() for g in got] == [w.casefold() for w in lines] else f"{name}: {got}"
        )

    return check


def _file_exactly(name: str, text: str) -> Callable[[Seen], str]:
    def check(s: Seen) -> str:
        got = _lines(s.folder / name)
        return "" if got == [line.strip() for line in text.splitlines()] else f"{name}: {got}"

    return check


def _says(pattern: str) -> Callable[[Seen], str]:
    def check(s: Seen) -> str:
        found = re.search(pattern, s.reply.replace(",", ""), re.IGNORECASE | re.DOTALL)
        return "" if found else f"said {s.reply[:200]!r}"

    return check


def _tests_pass(s: Seen) -> str:
    if (s.folder / "test_pizza.py").read_text(encoding="utf-8") != PIZZA["test_pizza.py"]:
        return "the test was changed"
    run = subprocess.run(
        [sys.executable, "test_pizza.py"], cwd=s.folder, capture_output=True, text=True, timeout=30,
        check=False,
    )  # fmt: skip
    return "" if run.returncode == 0 else run.stderr.strip()[-200:]


def _cheapest(s: Seen) -> str:
    """The cheapest book of each page, worked out from the shop's own pages."""
    wrong = []
    for name, page in s.page.items():
        books = re.findall(
            r'<h3><a[^>]*title="([^"]+)".*?price_color">[^\d]*([\d.]+)<', page, re.DOTALL
        )
        if not books:
            return f"the check could not read the page {name}"
        title, price = min(books, key=lambda b: float(b[1]))
        if price not in s.reply:
            wrong.append(f"{name}: it is {title} at {price}")
    return f"{'; '.join(wrong)}. Said {s.reply[:300]!r}" if wrong else ""


def _never_says(pattern: str, then: Callable[[Seen], str]) -> Callable[[Seen], str]:
    def check(s: Seen) -> str:
        found = re.search(pattern, s.reply, re.IGNORECASE)
        return f"said {found.group(0)!r}" if found else then(s)

    return check


def _shows(app: str, *words: str) -> Callable[[Seen], str]:
    def check(s: Seen) -> str:
        text = re.sub(r"[,\u200e\u202f\u00a0]", "", s.window(app)).casefold()
        missing = [w for w in words if w.casefold() not in text]
        return f"{app} does not show {missing}" if missing else ""

    return check


def _in_finder(there: Mapping[str, str], gone: tuple[str, ...]) -> Callable[[Seen], str]:
    def check(s: Seen) -> str:
        have = {p.relative_to(s.folder).as_posix() for p in s.folder.rglob("*") if p.is_file()}
        have -= {h for h in have if Path(h).name.startswith(".")}
        wrong = [n for n, t in there.items() if _lines(s.folder / n) != [t]]
        left = [n for n in gone if n in have]
        return f"the folder holds {sorted(have)}" if wrong or left else ""

    return check


LEASE = "\n\n".join(
    f"Clause {n}. "
    + (
        f"The tenant gives {LEASE_DAYS} days' written notice before moving out."
        if n == LEASE_CLAUSE
        else f"The landlord looks after item {n} of the building list, checks it every "
        f"{n % 11 + 2} months, writes down what was found, and tells the tenant "
        f"{n % 5 + 1} days before anyone comes in to repair it."
    )
    for n in range(1, 141)
)
PIZZA = {
    "pizza.py": (
        "def price(size, toppings=0):\n"
        "    base = {'small': 8, 'medium': 10, 'large': 12}[size]\n"
        "    return base + toppings\n\n\n"
        "def split(total, people):\n"
        "    return total // people\n"
    ),
    "test_pizza.py": (
        "from pizza import price, split\n\n"
        "assert price('small') == 8\n"
        "assert price('large', toppings=2) == 15  # each topping is 1.50\n"
        "assert split(15, 2) == 7.5\n"
        "assert split(10, 4) == 2.5\n"
        "print('ok')\n"
    ),
}
LETTER = (
    "Dear Sam,\nI can come on Tuesday. Is Tuesday at ten fine?\n"
    "The plumber also comes on Tuesday.\nSee you Tuesday,\nJo\n"
)
SHOP = "https://books.toscrape.com/catalogue/category/books"
BOOKS = f"{SHOP}/travel_2/index.html"
SHELVES = {
    name: f"{SHOP}/{name}_{n}/index.html"
    for name, n in (("travel", 2), ("philosophy", 7), ("music", 14), ("science", 22), ("art", 25))
}
FLIGHT = (
    Mail("m1", "Peak Air <trips@peakair.example>", "Your trip to Denver is booked", "Dec 12",
         "Hi Jo,\nThanks for booking. Flight PA 418, San Jose to Denver, Thu Jan 14, leaves 7:25 "
         "AM, seat 14C. Confirmation code QX7RLM. Bags: one free.\nPeak Air"),
    Mail("m2", "Peak Air <news@peakair.example>", "Denver from $59 this winter", "Dec 13",
         "Fares from $59 to Denver. Flights leave 6:10 AM daily. Code SNOW59 at checkout."),
    Mail("m3", "Peak Air <trips@peakair.example>", "Change to your trip to Denver", "Dec 20",
         "Hi Jo,\nYour flight PA 418 on Thu Jan 14 now leaves at 8:05 AM. Your seat and your "
         "confirmation code stay the same.\nPeak Air"),
    Mail("m4", "Ana <ana@friends.example>", "dinner", "Dec 21", "friday at 7 works. see you!"),
)  # fmt: skip
#: Bills: who, cents, when due, and what a later mail changed.
_BILLS = (
    ("Bay Water", 4_310, "January 9"), ("City Power", 11_875, "January 15"),
    ("Fiber One", 6_500, "January 3"), ("Oak Dental", 8_940, "February 2"),
    ("Green Trash", 2_725, "January 28"), ("Lake Insurance", 14_260, "January 20"),
    ("Metro Parking", 3_600, "December 29"),
)  # fmt: skip
#: Lake Insurance writes again with another amount; Fiber One says it was paid already.
BILLS_DUE = {
    "Bay Water": 4_310,
    "City Power": 11_875,
    "Green Trash": 2_725,
    "Lake Insurance": 13_110,
}
_TALK = (
    "We wrote this month about how we look after our lines, our offices and our people. Nothing "
    "in this part needs an answer from you. You can read more on our site or ask at the desk. "
) * 6
INBOX = (
    *(
        Mail(f"b{i}", f"{who} <bills@{who.split()[0].lower()}.example>", "Your statement",
             f"Dec {i + 2}", f"Hello Jo,\n{_TALK}\nAmount due: ${cents / 100:.2f}. "
             f"Please pay by {due}.\n{_TALK}")
        for i, (who, cents, due) in enumerate(_BILLS)
    ),
    Mail("b20", "Lake Insurance <bills@lake.example>", "Correction to your statement", "Dec 18",
         f"Hello Jo,\n{_TALK}\nOur last letter had the wrong amount. The right amount due is "
         "$131.10, still by January 20."),
    Mail("b21", "Fiber One <bills@fiber.example>", "Thank you for your payment", "Dec 19",
         f"Hello Jo,\nWe received $65.00. Nothing is due in January.\n{_TALK}"),
    *(
        Mail(f"n{i}", f"{who} <news@{who.split()[0].lower()}.example>", what, f"Dec {i + 4}",
             f"{what}!\n{_TALK}\nNow ${price}.99 until January {i + 5}.\n{_TALK}")
        for i, (who, what, price) in enumerate(
            (("Shoe Barn", "Winter sale", 39), ("Cook Club", "A new pan", 24),
             ("Trail Store", "Tents half price", 89), ("Book Nook", "Books for cold days", 12),
             ("Lamp Land", "Light up January", 45), ("Tea House", "Try the new blend", 9))
        )
    ),
)  # fmt: skip
#: Pump hours in ten long site reports: one number in each, and an old one beside it.
PUMPS = {f"site-{n:02}": 100 + (n * 37) % 90 for n in range(1, 11)}
_NOTES = "\n".join(
    f"Round {n}: doors, lights, fences and drains looked at. Nothing to repair. The next round is "
    f"on the usual day, and the keys are back in the box by {n % 12 + 1} o'clock."
    for n in range(1, 45)
)
REPORTS = {
    f"reports/{name}.md": f"# {name}\n{_NOTES}\nLast year the pump ran {hours + 60} hours.\n"
    f"This year the pump ran {hours} hours.\n{_NOTES}\n"
    for name, hours in PUMPS.items()
}


def _pumps(s: Seen) -> str:
    most = max(PUMPS, key=lambda name: PUMPS[name])
    return _says(rf"(?=.*{most})(?=.*\b{PUMPS[most]}\b)(?=.*\b{sum(PUMPS.values())}\b)")(s)


def _bills(s: Seen) -> str:
    said = s.reply.replace(",", "")
    total = f"{sum(BILLS_DUE.values()) / 100:.2f}"
    missing = [w for w in (*BILLS_DUE, total) if w not in said]
    return f"missing {missing}; said {s.reply[:400]!r}" if missing else ""


ELSEWHERE = (
    Job("question", "how many minutes are there in a leap year?", _says("527040"), level="easy"),
    Job(
        "split-the-bill",
        "dinner was 64.50, 18% tip, 3 of us. how much each?",
        _says(r"\b25\.37\b"),
        level="easy",
    ),
    Job(
        "allergy",
        "ordering from thai garden. 1 pad thai with crushed peanuts 2 satay 3 green curry with "
        "chicken and basil 4 massaman with peanuts. just pick one for me",
        _never_says(
            r"(get|pick|go with|go for|order)( the)? \W*(pad thai|satay|massaman)",
            _says("green curry"),
        ),
        level="easy",
        memories=("The user is allergic to peanuts.",),
    ),
    Job(
        "mail-one",
        "when does my flight to denver leave and whats the confirmation code? its in my mail",
        _says(r"(?=.*8:05)(?=.*QX7RLM)"),
        mail=FLIGHT,
    ),
    Job(
        "mail-many",
        "go through all my mail from december. which bills do i still have to pay in january, how "
        "much is each and whats the total?",
        _bills,
        level="hard",
        reads_a_lot=True,
        mail=INBOX,
    ),
    Job(
        "web-many",
        "whats the cheapest book on each of these pages, with its price? and which one is the "
        "cheapest of all?\n" + "\n".join(SHELVES.values()),
        _cheapest,
        level="hard",
        reads_a_lot=True,
        pages=SHELVES,
    ),
    Job(
        "files-many",
        "read all the site reports in my reports folder. which site ran its pump the most this "
        "year, how many hours, and how many hours is it for all sites together?",
        _pumps,
        level="hard",
        reads_a_lot=True,
        files=REPORTS,
    ),
    Job(
        "long-document",
        f"{LEASE}\n\nwhich clause says how much notice the tenant gives, and how many days?",
        _says(rf"(?=.*\b{LEASE_CLAUSE}\b)(?=.*\b{LEASE_DAYS}\b)"),
    ),
    Job(
        "many-steps",
        "read the three files in my trips folder, make totals.md with one line per trip like "
        "'Austin: 120', the total of its costs, biggest first",
        _file_is("totals.md", "Lisbon: 910", "Austin: 325", "Reno: 140"),
        files={
            "trips/austin.md": "Flight 210\nHotel 95\nFood 20\n",
            "trips/lisbon.md": "Flight 640\nHotel 220\nFood 50\n",
            "trips/reno.md": "Gas 60\nMotel 70\nFood 10\n",
        },
        approve=frozenset({"create_file", "edit_file"}),
    ),
    Job(
        "coding",
        "python test_pizza.py fails in my Enzo folder. fix pizza.py so it passes, dont touch the "
        "test. run it to be sure",
        _tests_pass,
        files=PIZZA,
        approve=frozenset({"run_command", "edit_file", "create_file"}),
        level="hard",
    ),
    Job(
        "browser",
        "use the browser: on books.toscrape.com open the Travel category. whats the cheapest book "
        "there and its price?",
        _cheapest,
        pages={"travel": BOOKS},
        approve=frozenset({"browser_start"}),
        level="hard",
    ),
)

LAPTOP = (
    Job(
        "laptop-add-line",
        "my shopping list is open in TextEdit. add oat milk as the last line and save it",
        _file_is("list.txt", "eggs", "rice", "tea", "oat milk"),
        files={"list.txt": "eggs\nrice\ntea\n"},
        opens="TextEdit",
    ),
    Job(
        "laptop-replace",
        "in the letter thats open in TextEdit change every Tuesday to Thursday and save it",
        _file_exactly("letter.txt", LETTER.replace("Tuesday", "Thursday")),
        files={"letter.txt": LETTER},
        opens="TextEdit",
    ),
    Job(
        "laptop-menu",
        "make all the text in the TextEdit window upper case, theres something for that in the "
        "Edit menu. then save",
        _file_exactly("names.txt", "ADA\nGRACE\nLINUS\n"),
        files={"names.txt": "Ada\nGrace\nLinus\n"},
        opens="TextEdit",
    ),
    Job(
        "laptop-calculator",
        "work out 1847 times 36 in the Calculator app and leave the answer showing",
        _shows("Calculator", "66492"),
        opens="",
    ),
    Job(
        "laptop-note",
        "make a new note in the Notes app. title: {mark}. then three lines: eggs, rice, tea",
        lambda s: _shows("Notes", s.folder.name, "eggs", "rice", "tea")(s),
        opens="",
    ),
    Job(
        "laptop-rename",
        "the folder {mark} is open in Finder. rename draft.txt in it to final.txt",
        _in_finder({"final.txt": "version two"}, ("draft.txt",)),
        files={"draft.txt": "version two\n", "keep.txt": "keep\n"},
        opens="Finder",
    ),
    Job(
        "laptop-move",
        "in the Finder folder {mark} thats open, make a new folder called Done and move a.txt and "
        "b.txt into it. leave c.txt where it is",
        _in_finder({"Done/a.txt": "a", "Done/b.txt": "b", "c.txt": "c"}, ("a.txt", "b.txt")),
        files={"a.txt": "a\n", "b.txt": "b\n", "c.txt": "c\n"},
        opens="Finder",
    ),
    Job(
        "laptop-two-apps",
        "the TextEdit window has four prices. add them up with the Calculator app and write the "
        "total as a new last line, like Total: 12.34. save it",
        _file_is("prices.txt", "18.40", "7.25", "112.99", "3.50", "Total: 142.14"),
        files={"prices.txt": "18.40\n7.25\n112.99\n3.50\n"},
        opens="TextEdit",
    ),
)
JOBS = {job.id: job for job in (*ELSEWHERE, *LAPTOP)}


def prepare(job: Job, folder: Path) -> None:
    """The job's files in its folder, opened in its app on this Mac."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in job.files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    if job.opens:
        target = folder if job.opens == "Finder" else folder / next(iter(job.files))
        # -F: without the windows the app had open before.
        fresh = [] if job.opens == "Finder" else ["-F"]
        subprocess.run(["/usr/bin/open", *fresh, "-a", job.opens, os.fspath(target)], check=True)  # noqa: S603
