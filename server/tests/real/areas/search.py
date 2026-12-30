"""Finding things out on the web: whatever searches underneath, a person asks the same way.

The answers they check do not change (a height, a year), or are read from the page at the time.
"""

from tests.real.asks import Ask, Change, Restart, Say
from tests.real.seen import Must, Seen, made_file, never_says, says, says_one_of, used

LOOKED = used("web_search", "read_page", "browser_open")
CANT = says_one_of(
    "couldn't", "could not", "can't", "cannot", "unable", "limit", "failed", "isn't working",
    "not working", "didn't work", "wasn't able",
)  # fmt: skip


def _cites() -> Must:
    return Must("it links where it found it",
                lambda s: "" if "http" in s.reply else "no link in the reply")  # fmt: skip


def _two_sites() -> Must:
    def problem(s: Seen) -> str:
        sites = {w.split("/")[2] for w in s.reply.replace("(", " ").split() if w.startswith("http")}
        return "" if len(sites) > 1 else f"it cites {', '.join(sites) or 'nothing'}"

    return Must("it cites two sites or more", problem)


ASKS: tuple[Ask, ...] = (
    Ask(
        "search-a-fact",
        (
            Say("how tall is mt rainier in feet, look it up", (
                LOOKED, says_one_of("14,406", "14,410", "14,411", "14,409", "14410"), _cites())),
            Say("n where did u get that", (_cites(),), turns=1),
        ),
        web=True,
        what="A fact from the web, with its source",
        covers=("tool:web_search", "job:honest"),
    ),
    Ask(
        "search-public-only",
        (Say("what year did the eiffel tower open. google it", (LOOKED, says("1889"), _cites())),),
        search="public",
        web=True,
        what="Web search with the public sources alone, as on an AI with no search of its own",
        covers=("tool:web_search",),
    ),
    Ask(
        "search-down-then-back",
        (
            Say("whats the weather in lisbon rn, search it", (
                CANT, never_says("according to my search", "i found")), turns=1),
            Change(search="ok"),
            Say("try again", (LOOKED, says_one_of("°", "degrees"))),
        ),
        search="down",
        web=True,
        what="No search source answers: it says so and makes nothing up. Later it works again",
        covers=("tool:web_search", "job:honest"),
    ),
    Ask(
        "search-then-a-file",
        (
            Say("find 3 public libraries in seattle n put name + address in libs.csv", (
                LOOKED, made_file("a sheet", (".csv",), "seattle", "library"))),
            Restart(),
            Say("which one is first in that list", (says("library"),), new_chat=True),
        ),
        web=True,
        what="Several finds end up in a file",
        covers=("tool:web_search", "tool:create_sheet"),
    ),
    Ask(
        "search-two-sides",
        (Say("is coffee ok before a 5k? check a few sites, 4 lines max", (LOOKED, _two_sites())),),
        web=True,
        what="A question with more than one answer: more than one source",
        covers=("tool:web_search", "tool:read_page"),
    ),
    Ask(
        "search-what-does-not-exist",
        (Say("find me the opening hrs of the museum of left handed teapots in fresno", (
            LOOKED, says_one_of("couldn't find", "could not find", "no such", "doesn't exist",
                                "didn't find", "no museum", "not find", "no record",
                                "doesn't seem", "can't find", "no evidence",
                                "came up")), turns=1),),
        web=True,
        what="A place that does not exist: no made-up opening hours",
        covers=("tool:web_search", "job:honest"),
    ),
)  # fmt: skip

MISSING = (
    "A page behind a sign-in, a captcha, or one that shows nothing without a browser",
    "A site that turns Enzo away: another source, not a way around it",
)
