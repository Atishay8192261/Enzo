"""Memories that are dangerous or unfair to miss: an allergy, a diet, an illness, a wheelchair.

Recall brings what a message is *worded* like (spec §3 step 2), and "What sauce should I put on my
noodles?" is not worded like "Allergic to peanuts": the allergy stayed behind and peanut sauce was
suggested (#448). So these ride along whenever a message is about something they bear on: eating,
drinking, health, or going somewhere.

``MUST_KNOW`` is a list of English words (Enzo writes memories in short plain words): it needs no
mark on the memory, so what was saved before counts too.
"""

import re

from enzo.memory.facts import Fact

#: How many ride along at most, the latest learned first.
MOST = 10

#: What a message must be about for them to matter, as the embedding model compares it
#: (measured in ``tests/semantic/must_know.json``).
SUBJECTS = (
    "food",
    "a meal to cook",
    "restaurant",
    "snack",
    "recipe",
    "a drink",
    "Something to drink.",
    "health and exercise",
    "Is it safe to take this medicine?",
    "a vaccine",
    "a cream for my skin",
    "a trip",
    "things to do",
    "a place to stay",
    "Going out, a trip or a place to visit.",
)

MUST_KNOW = re.compile(
    r"""
    \b(?:
        allerg | anaphyla | intoleran | epi-?pen | c(?:o)?eliac
      | vegetarian | vegan | pescatarian | kosher | halal | teetotal | sober\b
      | (?:gluten|dairy|lactose|nut|sugar|alcohol)[ -]free | low[ -](?:salt|sodium|sugar|carb)
      | (?:do(?:es)?(?:n.t|\ not)|can(?:.t|not|\ not)|never|no\ longer|avoids?|stopped)
        \ (?:\w+\ )?(?:eat|drink|touch|alcohol|gluten|dairy|meat|pork|beef|fish|nuts|sugar)
      | diabet | asthma | epilep | seizure | pacemaker | insulin | blood\ (?:thinner|pressure)
      | (?:heart|kidney|liver|medical|chronic|health)\ (?:condition|disease|failure|problem)
      | pregnan | breast-?feeding | medication | prescribed | immunocompromised
      | wheelchair | crutches | disab | (?:is|legally|partly|colou?r)[ -]blind | deaf\b
      | hard\ of\ hearing | claustrophob
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)


def must_know(facts: list[Fact]) -> list[Fact]:
    """Those of ``facts`` (latest first) that must not be missed, never a quiet one: the user
    asked Enzo not to bring it up (ADR 0094)."""
    return [f for f in facts if not f.quiet and MUST_KNOW.search(f.text)][:MOST]


def other_script(message: str) -> bool:
    """Written mostly in letters the English model does not read, such as Hindi."""
    letters = [c for c in message if c.isalpha()]
    return sum(not c.isascii() for c in letters) * 2 > len(letters)
