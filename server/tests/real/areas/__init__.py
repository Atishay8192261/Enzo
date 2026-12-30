"""The set, one file for each area, so that two people can write tests without meeting.

To add a test, put an ``Ask`` in the ``ASKS`` of its area's file (or in a new file here: it is
found by itself, and its name is the group). Nothing else has to change.

    Ask(
        "plants-every-other-day",            # its name, used once in the whole set
        (
            Say(
                "water plants every 2 days remind me",        # what a person really types
                (one_job("one reminder", "plant"),),          # what must then be there
                answers=((r"what time", "8 in the morning"),),  # what they know, if Enzo asks
            ),
            Later((came("the reminder came once", "plant"),)),  # the day comes, nobody types
        ),
        what="A repeat with no time given",  # one line for the list of cases
        covers=("tool:remind", "job:reminder-repeats"),         # names from features.py
    )

A ``must`` reads what is there after: files, reminders, memories, what came by itself, the
notifications (``seen.py``). Never check only that Enzo says that it did something. ``MISSING``
in a file lists the cases of that area that have no test yet, so that nobody thinks they do.

Try the script with no AI:

    uv run python -m tests.real.all --scripted jobs:plants-every-other-day
"""

import importlib
import pkgutil
from dataclasses import replace

from tests.real.asks import ASKS as FIRST
from tests.real.asks import Ask

#: The order they run in; a new file comes after these, and the oldest asks last.
ORDER = ("first", "jobs", "memory", "tools", "connectors", "google", "search", "edges", "days")


def _found() -> tuple[tuple[Ask, ...], dict[str, tuple[str, ...]]]:
    names = [m.name for m in pkgutil.iter_modules(__path__)]
    names.sort(key=lambda n: (ORDER.index(n) if n in ORDER else len(ORDER), n))
    asks, missing = list[Ask](), dict[str, tuple[str, ...]]()
    for name in names:
        module = importlib.import_module(f"{__name__}.{name}")
        asks += [replace(a, group=name) for a in module.ASKS]
        missing[name] = getattr(module, "MISSING", ())
    return (*asks, *FIRST), missing


EVERY_ASK, MISSING = _found()
