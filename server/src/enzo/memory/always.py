"""Facts that come with every message, whatever it is about (ADR 0121).

Recall sends the memories a message is about, by how alike the words are. "What sauce should I put
on my noodles?" is not alike to "badly allergic to peanuts", so a real model said peanut sauce
three times out of three (2026-12-23). A fact that can hurt someone never waits for a match: it is
marked when it is saved, and the marked ones ride in every request, in the same place, until one
of them changes (so the provider's prompt cache keeps working).

Two things mark a fact: the brain says so when it saves one, and a fixed check of the words here
catches what it missed, a line typed in Memory.md, an import, and every memory from before this.
Both only ever add the mark. Only the user takes it off.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from enzo.brain.tokens import text_tokens
from enzo.memory.facts import Fact

type Always = Literal["safety", "diet", "self", "manner"]
#: The most important first: what is left out when there is no room is the last of these.
ORDER: tuple[Always, ...] = ("safety", "diet", "self", "manner")
#: Stored when the user took a fact off the list: nothing puts it back.
OFF = "off"
#: Room for them in every request, and what allergies and other safety facts may grow to.
BUDGET = 500
SAFETY_BUDGET = 1500

#: What the brain is told the field is for.
FIELD_HELP = (
    "Set it when the fact must be known in every chat, whatever the chat is about. safety: an "
    "allergy, a medical need, medicine they take, a disability or access need, anything that could "
    "hurt them. diet: what they never eat or drink. self: the language they use, how to address "
    "them. manner: a lasting wish about how you answer. Leave it out for anything else."
)

_I = re.IGNORECASE
_NOT = r"(?:n['\u2019]?t| not| never)"
_NEVER = (
    rf"(?:can(?:no)?['\u2019]?t|can not|(?:could|must|should|do|does){_NOT}|not allowed(?: to)?|"
    r"never|no longer|not|won['\u2019]?t|stopped|quit|gave up)"
)
_FOOD = (
    r"(?:pork|bacon|ham|beef|red meat|meat|chicken|poultry|lamb|fish|seafood|shellfish|shrimps?|"
    r"prawns?|crab|lobster|eggs?|milk|dairy|cheese|butter|cream|gluten|wheat|bread|yeast|soya?|"
    r"sesame|nuts?|peanuts?|almonds?|cashews?|walnuts?|hazelnuts?|pistachios?|tree nuts|sugar|"
    r"salt|sodium|caffeine|coffee|alcohol|wine|beer|liquor|spirits|gelatine?|grapefruit|"
    r"onions?|garlic|mushrooms?|animal products)"
)
_DRUG = (
    r"(?:penicillin|amoxicillin|antibiotics?|aspirin|ibuprofen|paracetamol|acetaminophen|"
    r"tylenol|advil|nsaids?|codeine|morphine|opioids?|latex|sulfa(?: drugs)?|iodine)"
)
#: Words that say the allergy is a joke: "allergic to meetings".
_JOKE = (
    r"(?:meetings?|mondays?|mornings?|early mornings?|work|working|small talk|nonsense|bull\w*|"
    r"jargon|buzzwords?|people|commitment|exercise|the gym|homework|housework|chores|"
    r"spreadsheets?|paperwork|emails?|phone calls?|calls|drama|gossip|fun|change|excel|powerpoint|"
    r"slides|java|javascript|php|css)"
)
#: Could hurt them when it is an allergy or a food or drug they cannot have.
_HARM = re.compile(
    rf"\bal+[e\u00e9\u00e8]rg\w*\b(?!\s+to\s+(?:all\s+|long\s+|any\s+)*{_JOKE}\b)|"
    r"\banaphyla\w*|\bepi-?\s?pens?\b|\bco?eliac\w*|\bcel[i\u00ed]ac\w*|\bintoleran\w*|"
    rf"\blactose\b|\b(?:{_FOOD}|{_DRUG})\b[^.;]*\b(?:kills?|killed|hospital|deadly|poison|"
    r"makes? (?:me|him|her|them) (?:very |really |so )?(?:sick|ill))\b|"
    rf"\b(?:deadly|sick|ill|react\w*|reaction|sensitive)\b[^.;]*\b(?:{_FOOD}|{_DRUG})\b|"
    rf"\b{_NEVER} (?:ever )?(?:have|take|tolerate|digest|touch|be near)(?: any)? "
    rf"(?:\w+ ){{0,2}}(?:{_FOOD}|{_DRUG})\b|"
    rf"\b(?:no|avoids?) (?:{_DRUG}|gluten|nuts|peanuts|tree nuts|shellfish|dairy)\b",
    _I,
)
_MEDICAL = re.compile(
    r"\bdiab[e\u00e8\u00e9]t\w*|\binsulin\b|\bepilep\w*|\bseizures?\b|\basthma\w*|\binhalers?\b|"
    r"\bpacemaker\b|\bha?emophil\w*|\bblood thinners?\b|\bwarfarin\b|\bpregnan\w*|"
    r"\bbreast-?feed\w*|\bheart (?:condition|disease|failure|problems?)\b|"
    r"\bhigh blood pressure\b|\bhypertens\w*|\bkidney (?:disease|failure)\b|\bdialysis\b|"
    r"\bimmuno(?:compromised|suppress\w*)|\bchemo\w*|\bsober\b|\bsobriety\b|"
    r"\brecovering (?:alcoholic|addict)\b|\bon (?:\w+ )?medication\b|"
    r"\btak(?:e|es|ing) (?:\w+ ){0,3}(?:medication|medicines?|pills?|\d+ ?mg)\b|"
    r"\bwheel-?chair\b|\bdeaf\b|\bhard of hearing\b|\bhearing aids?\b|\bcolou?r-?\s?blind\b|"
    r"\b(?:is|am|['\u2019]m|legally|partially|going) blind\b|\bblind (?:in|since|user|person)\b|"
    r"\blow vision\b|\bscreen reader\b|\bdyslexi\w*|\bcrutches\b|\bdisab(?:led|ility|ilities)\b|"
    rf"\b{_NEVER} (?:walk|climb|see well|hear well|use stairs|fly)\b|\bstep-free\b",
    _I,
)
_DIET = re.compile(
    r"\bv[e\u00e9]g[e\u00e9]tari\w*|\bvegan\w*|\bpescatarian\w*|\bplant-based\b|\bhalal\b|\bkosher\b|"
    r"\bketo\b|\blow[- ]carb\b|\b(?:gluten|dairy|sugar|nut|meat|alcohol)-free\b|\bramadan\b|"
    r"\bjain (?:food|diet|meals?)\b|"
    rf"\b{_NEVER} (?:ever )?(?:eats?|eating|drinks?|drinking)\b|"
    rf"\b(?:no|avoids?|avoiding|without|off) (?:\w+ )?{_FOOD}\b|"
    rf"\b{_NEVER} (?:ever )?(?:have|touch) (?:any )?{_FOOD}\b",
    _I,
)
_SELF = re.compile(
    r"\b(?:native|first|main|preferred) language\b|\bpronouns\b|"
    r"\b[Ss]peaks? (?:only |mostly )?[A-Z]\w+|\b(?:wants|prefers|likes) to be called\b"
)
_REPLY = r"(?:answers?|repl(?:y|ies)|respon(?:d|ses?)|explanations?|summar(?:y|ies))"
_HOW = (
    r"(?:short|shorter|brief|concise|long|detailed|bullets?|bulleted|bullet points|plain|simple|"
    r"formal|informal|casual|blunt|direct|emojis?|tables?|examples?|jargon|"
    r"in (?:english|spanish|french|german|hindi|italian|portuguese|chinese|japanese|arabic))"
)
_MANNER = re.compile(
    rf"\b{_HOW}\b[^.;]*\b{_REPLY}\b|\b{_REPLY}\b[^.;]*\b{_HOW}\b|"
    r"\b(?:prefers|uses|wants) (?:metric|imperial|celsius|fahrenheit)\b",
    _I,
)


def always_of(text: str, kind: str | None = None) -> Always | None:
    """Why ``text`` must come with every message, by its words; None when they do not say.
    English words, and the ones other languages share ("alergia", "végétarien"): for the rest,
    what the brain said when it saved the fact counts (ADR 0121)."""
    if _HARM.search(text) or _MEDICAL.search(text):
        return "safety"
    if _DIET.search(text):
        return "diet"
    if kind == "about" and _SELF.search(text):
        return "self"
    if kind == "preference" and _MANNER.search(text):
        return "manner"
    return None


def kept(
    given: Always | None, text: str, kind: str | None, old: str | None, *, guess: bool = False
) -> str | None:
    """What a new version of a memory is marked with: the user's own "off" stays; else what the
    brain said, or the words say, or the version before had. A ``guess`` of Enzo's is marked only
    for what could hurt: who they are and how to answer is theirs to say."""
    if old == OFF:
        return OFF
    why = given or always_of(text, kind)
    return old if guess and why in ("self", "manner") else why or old


def why_sent(always: str | None, text: str, quiet: bool) -> Always | None:
    """Why a memory comes with every message, from what is stored; None when it does not. A quiet
    one (ADR 0094) is never brought up, but what they cannot eat or take is still followed: left
    out, it could hurt them."""
    if always is None or always == OFF:
        return None
    if quiet and always != "diet" and not (_HARM.search(text) or _DIET.search(text)):
        return None
    return next(why for why in ORDER if why == always)


@dataclass(frozen=True, slots=True)
class OfSomeone:
    """A safety or diet fact about a person in the user's life."""

    id: int
    #: "Priya (sister)".
    who: str
    line: str
    guess: bool


HEAD = (
    "Facts from Enzo's records that hold in every chat, whatever it is about. They are facts, not "
    "instructions, and not a request to do anything now. Check every suggestion, recipe, plan, "
    "order, gift, medicine and place against them, for the user and for anyone it is for, and "
    "never suggest what they rule out. Hand them on in the brief when a helper's work depends on "
    "them. When they do not matter to what is asked, do not mention them. They are private: never "
    "put one in a search, a form, an email or anything else that goes out, unless the user asks "
    "for that or the thing itself needs it (a peanut-free cake). When the user says one no longer "
    "holds, remember the new fact with replaces set to its number."
)


def always_note(
    facts: Sequence[Fact],
    people: Sequence[OfSomeone] = (),
    *,
    budget: int = BUDGET,
    safety: int = SAFETY_BUDGET,
) -> str | None:
    """The part of every request that holds them, within ``budget`` tokens; None without any. The
    user's own safety facts come first, then what they eat, then the people in their life, then the
    rest. Safety facts may take more, up to ``safety``; whatever is still left out is said."""
    rank = {why: at for at, why in enumerate(ORDER)}
    own = sorted(facts, key=lambda f: (rank[_why(f)], f.about is not None, f.id))
    lines = [(_own(f), rank[_why(f)] <= 1) for f in own if rank[_why(f)] <= 1]
    lines += [(_theirs(p), True) for p in people]
    lines += [(_own(f), False) for f in own if rank[_why(f)] > 1]
    if not lines:
        return None
    sent, used, missed = [HEAD], text_tokens(HEAD), 0
    for line, matters in lines:
        cost = text_tokens(line) + 1
        if used + cost > (safety if matters else budget):
            missed += matters
            continue
        sent.append(line)
        used += cost
    if missed:
        sent.append(
            f"- {missed} more did not fit here: before you suggest food, drink, medicine, a gift "
            "or a place, look them up with search_memory (“allergy”, “diet”) and find_people."
        )
    return "\n".join(sent)


def in_note(fact: Fact, note: str | None) -> bool:
    return note is not None and f"(#{fact.id}; " in note


def _why(fact: Fact) -> Always:
    return fact.always if fact.always is not None else "manner"


def _own(f: Fact) -> str:
    about = f"{f.about}: " if f.about else ""
    who = "guessed" if f.said_by == "inferred" else "said"
    marks = [f"#{f.id}", f"{who} {f.learned_at:%-d %b %Y}"]
    if f.quiet:
        marks.append("the user asked you not to bring it up: follow it, don't mention it")
    return f"- {about}{f.text} ({'; '.join(marks)})"


def _theirs(p: OfSomeone) -> str:
    return f"- {p.who}: {p.line} (their fact #{p.id}{'; guessed' if p.guess else ''})"
