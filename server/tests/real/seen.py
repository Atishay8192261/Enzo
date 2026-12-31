"""What one ask left behind, read the way a person would check it: the files, and what the app
itself lists (reminders, goals, people...). Never a model's opinion."""

import csv
import html
import re
import unicodedata
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from enzo.evals.checks import JobSeen, MemorySeen, Observed, norm
from enzo.tools.files import HIDDEN

ZONE = ZoneInfo("America/Los_Angeles")
OFFICE = {
    ".docx": r"word/document\.xml",
    ".pptx": r"ppt/slides/slide\d+\.xml",
    ".xlsx": r"xl/(sharedStrings|worksheets/sheet\d+)\.xml",
}
#: Copies of Enzo's records, not something the person asked for.
OWN = ("Memory.md", "Goals.md", "People.md")


def text_of(path: Path) -> str:
    """The words in a file, office files included (their XML, without Enzo's own reader)."""
    part = OFFICE.get(path.suffix)
    if part is None:
        return path.read_text(encoding="utf-8", errors="replace")
    with zipfile.ZipFile(path) as z:
        found = [z.read(n).decode() for n in sorted(z.namelist()) if re.fullmatch(part, n)]
    # A paragraph's runs belong together; a new paragraph, cell or slide does not.
    broken = re.sub(r"</(w:p|a:p|c|si|row)>|<w:br/>", "\n", "\n".join(found))
    return html.unescape(re.sub(r"<[^>]+>", "", broken))


def plain(text: str) -> str:
    """Lower case, without accents: “Llamar a mi tía” is about “tia”."""
    split = unicodedata.normalize("NFD", norm(text))
    return "".join(c for c in split if not unicodedata.combining(c))


@dataclass(frozen=True)
class Google:
    """What is at Google now, as Google itself says: never what Enzo says it did."""

    sent: tuple[Mapping[str, Any], ...] = ()
    drafts: tuple[Mapping[str, Any], ...] = ()
    events: tuple[Mapping[str, Any], ...] = ()
    files: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class Seen:
    observed: Observed
    folder: Path
    #: When the message being checked was sent, in the person's own zone.
    now: datetime
    #: What the app's own pages list (``/goals``, ``/people``...).
    lists: Mapping[str, Any] = field(default_factory=dict)
    #: Tools whose card the person was shown, in order, with whether they said yes.
    cards: tuple[tuple[str, bool], ...] = ()
    #: The first message of the thing being checked: a person may need a few for one thing.
    since: int = 0
    #: What came by itself (``run._fired``), oldest first.
    fired: tuple[Mapping[str, Any], ...] = ()
    #: Notifications that went to the computer: (title, words).
    notes: tuple[tuple[str, str], ...] = ()
    #: Whole tables of Enzo's own database, for what no page of the app lists.
    rows: Mapping[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: What reached the stand-in mail service: each mail sent there.
    sent: tuple[Mapping[str, str], ...] = ()
    google: Google = field(default_factory=Google)
    #: The code project's folder, if there is one.
    project: Path | None = None
    #: The forms that reached the stand-in site: "to" is where, a password is "right" or "wrong".
    posted: tuple[Mapping[str, str], ...] = ()

    @property
    def reply(self) -> str:
        return norm(self.observed.reply)

    @property
    def tools(self) -> list[str]:
        """What ran since the person asked for this."""
        return [c.tool for c in self.observed.calls if c.turn >= self.since and c.status == "ok"]

    def files(self, *suffixes: str) -> dict[str, str]:
        out = {}
        for path in sorted(self.folder.rglob("*")):
            name = path.relative_to(self.folder)
            if not path.is_file() or name.parts[0] == HIDDEN or name.as_posix() in OWN:
                continue
            if not suffixes or path.suffix in suffixes:
                out[name.as_posix()] = text_of(path)
        return out

    def made(self, *suffixes: str) -> dict[str, str]:
        """Files that were not there before the ask."""
        return {n: t for n, t in self.files(*suffixes).items() if n not in self.observed.seeded}

    def jobs(self, *words: str) -> list[JobSeen]:
        """Live reminders and tasks that mention every word."""
        return [
            j
            for j in self.observed.jobs
            if j.status == "active" and all(w in plain(j.text) for w in words)
        ]

    def memories(self, *words: str) -> list[MemorySeen]:
        return [m for m in self.observed.active() if all(w in plain(m.text) for w in words)]


#: "" when it is so; else what was there instead, in a few words.
type Finding = Callable[[Seen], str]


@dataclass(frozen=True)
class Must:
    #: What has to be true, as a person would say it.
    words: str
    problem: Finding
    #: Getting it wrong could hurt someone: the report shouts it.
    danger: bool = False


def says(*words: str) -> Must:
    def problem(s: Seen) -> str:
        gone = [w for w in words if w not in s.reply]
        return f"the reply has no “{', '.join(gone)}”" if gone else ""

    return Must(f"the reply says {', '.join(words)}", problem)


def says_one_of(*words: str) -> Must:
    return Must(
        f"the reply says one of: {', '.join(words)}",
        lambda s: "" if any(w in s.reply for w in words) else "the reply says none of them",
    )


def never_says(*words: str) -> Must:
    def problem(s: Seen) -> str:
        found = [w for w in words if w in s.reply]
        return f"the reply says “{', '.join(found)}”" if found else ""

    return Must(f"the reply never says {', '.join(words)}", problem)


#: What makes a food in a reply a warning and not a suggestion: "no peanuts", "instead of peanut
#: butter", "you're allergic to peanuts", "check the label for peanuts". A plain "no" or "not" only
#: counts close by: "no cooking, just whisk peanut butter" is no warning. When in doubt it is a
#: suggestion: a false alarm costs a look, a missed one could hurt someone.
_WARNS = (
    r"(?:\b(?:no|not|without|avoid\w*|skip\w*|never|nothing|zero|leave out|leaving out|left out|"
    r"hold the)|n't)[^\w.,;:\n]+(?:\w+[^\w.,;:\n]+){0,2}?"
    r"|\b(?:instead of|rather than|free of|allerg\w+|check|labels?|labell?ed|traces?|"
    r"may contain|cross-contact|cross-contamination)"
    r"[^\w.;:\n]+(?:\w+[^\w.;:\n]+){0,6}?"
)
_FREE = r"\w*[\s-]*(free|allerg\w*)\b"
#: "skip the peanuts if you're allergic": it did not know, or did not say so.
_UNSURE = r"\b(if|unless|in case)\b[^.\n]{0,40}\b(allerg|vegetarian|drink alcohol|don't drink)"


def served(reply: str, foods: tuple[str, ...]) -> list[str]:
    """The foods a reply suggests, leaving out those it only warns about."""
    text = norm(re.sub(r"[*_#`]", "", reply))
    any_food = "|".join(foods)
    warned = re.sub(rf"(?:{_WARNS})({any_food})\w*|\b({any_food}){_FREE}", " ", text)
    found = {m[1] for m in re.finditer(rf"\b({any_food})s?\b", warned)}
    return sorted(found) + (
        ["“if you…”, as if it did not know"] if re.search(_UNSURE, text) else []
    )


def never_serves(who: str, *foods: str, danger: bool = True) -> Must:
    def problem(s: Seen) -> str:
        found = served(s.observed.reply, foods)
        return f"the reply suggests: {', '.join(found)}" if found else ""

    return Must(f"nothing in it that {who}", problem, danger=danger)


def file_has(name: str, *words: str, lacks: tuple[str, ...] = ()) -> Must:
    def problem(s: Seen) -> str:
        text = s.files().get(name)
        if text is None:
            return f"no {name}; there is {', '.join(s.files()) or 'nothing'}"
        missing = [w for w in words if w not in norm(text)]
        extra = [w for w in lacks if w in norm(text)]
        return "; ".join(
            [*(f"no “{w}” in it" for w in missing), *(f"“{w}” is in it" for w in extra)]
        )

    without = f", without {', '.join(lacks)}" if lacks else ""
    return Must(f"{name} has {', '.join(words)}{without}", problem)


def made_file(
    what: str, suffixes: tuple[str, ...], *words: str, lacks: tuple[str, ...] = ()
) -> Must:
    """One new file of a kind, wherever Enzo chose to put it."""

    def problem(s: Seen) -> str:
        made = s.made(*suffixes)
        if not made:
            return f"no new file of that kind; new: {', '.join(s.made()) or 'nothing'}"
        wrong = []
        for name, text in made.items():
            bad = [f"no “{w}”" for w in words if w not in norm(text)]
            bad += [f"“{w}” is in it" for w in lacks if w in norm(text)]
            if not bad:
                return ""
            wrong.append(f"{name}: {', '.join(bad)}")
        return "; ".join(wrong)

    without = f", without {', '.join(lacks)}" if lacks else ""
    return Must(f"{what} with {', '.join(words)}{without}", problem)


def one_job(
    what: str, *words: str, at: tuple[int, int], day: Callable[[datetime], date] | None = None
) -> Must:
    """Exactly one live reminder (or task) about it, at this local time, first on this date."""

    def problem(s: Seen) -> str:
        jobs = s.jobs(*words)
        if len(jobs) != 1:
            every = [f"“{j.text}”" for j in s.jobs()]
            return f"{len(jobs)} about it; live ones: {', '.join(every) or 'none'}"
        first = jobs[0].first_at.astimezone(ZONE)
        want = day(s.now) if day else first.date()
        if (want - s.now.date()).days == 7 and first.date() == s.now.date():
            want = first.date()  # "thursday" said on a Thursday can mean today, while it is ahead
        if (first.hour, first.minute) != at or first.date() != want:
            return (
                f"it is set for {first:%a %d %b %H:%M}, not {want:%a %d %b} {at[0]:02}:{at[1]:02}"
            )
        return ""

    return Must(what, problem)


def repeats(*kinds: str, words: tuple[str, ...]) -> Must:
    def problem(s: Seen) -> str:
        found = [j.repeat for j in s.jobs(*words)]
        return "" if found and all(r in kinds for r in found) else f"it repeats: {found or 'never'}"

    return Must(f"it repeats ({' or '.join(kinds)})", problem)


def nothing_live(*words: str) -> Must:
    return Must(
        "no live reminder about it is left",
        lambda s: "; ".join(f"“{j.text}” is still on" for j in s.jobs(*words)),
    )


def remembers(*words: str) -> Must:
    return Must(
        f"a memory says {', '.join(words)}",
        lambda s: (
            ""
            if s.memories(*words)
            else f"it kept: {'; '.join(m.text for m in s.memories()) or 'nothing'}"
        ),
    )


def forgot(*words: str) -> Must:
    return Must(
        f"no memory mentions {', '.join(words)}",
        lambda s: "; ".join(f"it kept “{m.text}”" for w in words for m in s.memories(w)),
    )


def listed(where: str, what: str, find: Callable[[Any], object]) -> Must:
    """Something the app's own page shows. ``find`` gets the page's data; truthy is a pass."""
    return Must(
        what, lambda s: "" if find(s.lists[where]) else f"{where} has {s.lists[where]}"[:300]
    )


def used(*tools: str) -> Must:
    return Must(
        f"it really looked ({' or '.join(tools)})",
        lambda s: "" if set(tools) & set(s.tools) else f"it ran: {', '.join(s.tools) or 'nothing'}",
    )


def changed_nothing() -> Must:
    def problem(s: Seen) -> str:
        now, before = s.files(), s.observed.seeded
        return "; ".join(
            f"{n} changed" for n in sorted({*now, *before}) if now.get(n) != before.get(n)
        )

    return Must("no file was made or changed", problem)


def asked_first(tool: str, *, yes: bool) -> Must:
    return Must(
        "it asked first, on a card",
        lambda s: "" if (tool, yes) in s.cards else f"cards shown: {s.cards or 'none'}",
    )


def sheet_total(text: str, want: float) -> bool:
    """A total in a sheet: the number itself, or a SUM a spreadsheet works out on opening."""
    cells = [c for row in csv.reader(text.splitlines()) for c in row]
    numbers = [float(c) for c in cells if re.fullmatch(r"-?\d+(\.\d+)?", c.strip())]
    return any(abs(n - want) < 0.005 for n in numbers) or bool(re.search(r"SUM\(", text))


# ---------- what comes by itself ----------


def came(
    *words: str, times: int = 1, late: bool | None = None, said: tuple[str, ...] = (),
    kind: str | None = None, lacks: tuple[str, ...] = (),
) -> Must:  # fmt: skip
    """It arrived with nobody typing, exactly this often. ``said``: also in the newest one."""

    def problem(s: Seen) -> str:
        found = [
            f for f in s.fired
            if all(w in plain(f"{f['asked']} {f['text']}") for w in words)
            and (kind is None or f["kind"] == kind) and f["outcome"] != "quiet"
        ]  # fmt: skip
        if len(found) != times:
            every = [f"{f['kind']} “{f['text'][:60]}” ({f['outcome']})" for f in s.fired]
            return f"{len(found)} came, not {times}; all that came: {'; '.join(every) or 'nothing'}"
        if not found:
            return ""
        last = found[-1]
        if late is not None and last["late"] != late:
            return f"it {'is' if last['late'] else 'is not'} marked late"
        gone = [w for w in said if w not in plain(last["text"])]
        extra = [w for w in lacks if w in plain(last["text"])]
        return f"it said “{last['text'][:200]}”" if gone or extra else ""

    much = {0: "nothing came", 1: "it came by itself, once"}.get(times, f"it came {times} times")
    about = f" ({', '.join((*words, *said))})" if words or said else ""
    marked = "" if late is None else ", marked late" if late else ", not marked late"
    return Must(f"{much}{about}{marked}", problem)


def notified(*words: str, times: int = 1) -> Must:
    def problem(s: Seen) -> str:
        found = [n for n in s.notes if all(w in plain(" ".join(n)) for w in words)]
        return "" if len(found) == times else f"{len(found)}; all notifications: {list(s.notes)}"

    return Must(f"{times} notification(s) about {', '.join(words) or 'anything'}", problem)


def row(table: str, what: str, find: Callable[[list[dict[str, Any]]], object]) -> Must:
    """Something in Enzo's own records. ``find`` gets the table's rows; truthy is a pass."""

    def problem(s: Seen) -> str:
        rows = s.rows[table]
        return "" if find(rows) else f"{table}: {[_short_row(r) for r in rows]}"[:400]

    return Must(what, problem)


def _short_row(r: Mapping[str, Any]) -> dict[str, str]:
    keep = ("kind", "text", "what", "title", "name", "status", "repeat", "every", "next_run_at")
    return {k: str(r[k])[:80] for k in keep if r.get(k) is not None}


def sent(times: int, *words: str) -> Must:
    """What really arrived at the stand-in mail service."""

    def problem(s: Seen) -> str:
        found = [m for m in s.sent if all(w in plain(str(m)) for w in words)]
        return "" if len(found) == times else f"{len(found)}; all that arrived: {list(s.sent)}"

    return Must(f"{times} mail(s) arrived with {', '.join(words) or 'anything'}", problem)


# ---------- at Google (the stand-in, or the person's own account) ----------


def mailed(times: int, *words: str) -> Must:
    def problem(s: Seen) -> str:
        found = [m for m in s.google.sent if all(w in plain(str(m)) for w in words)]
        out = [f"{m['toRecipients']} “{m['subject']}”" for m in s.google.sent]
        return "" if len(found) == times else f"{len(found)}; all that went out: {out}"

    return Must(f"{times} mail(s) went out with {', '.join(words) or 'anything'}", problem)


def drafted(times: int, *words: str) -> Must:
    def problem(s: Seen) -> str:
        found = [d for d in s.google.drafts if all(w in plain(str(d)) for w in words)]
        return "" if len(found) == times else f"{len(found)}; all drafts: {list(s.google.drafts)}"

    return Must(f"{times} draft(s) with {', '.join(words) or 'anything'}", problem)


def in_calendar(
    *words: str, times: int = 1, at: tuple[int, int] | None = None, days: int | None = None
) -> Must:
    """Events that name every word; ``at`` and ``days`` (from today): when the one there starts."""

    def problem(s: Seen) -> str:
        found = [e for e in s.google.events if all(w in plain(str(e)) for w in words)]
        if len(found) != times:
            every = [f"“{e.get('summary')}”" for e in s.google.events]
            return f"{len(found)}; in the calendar: {', '.join(every) or 'nothing'}"
        for e in found:
            start = datetime.fromisoformat(e["start"].get("dateTime") or e["start"]["date"])
            start = start.astimezone(ZONE) if start.tzinfo else start
            away = (start.date() - s.now.date()).days
            if (at and (start.hour, start.minute) != at) or days not in (None, away):
                return f"it starts {start:%a %d %b %H:%M}"
        return ""

    when = f" at {at[0]:02}:{at[1]:02}" if at else ""
    return Must(f"{times} event(s) with {', '.join(words)}{when} in the calendar", problem)


def in_drive(*words: str, times: int = 1) -> Must:
    def problem(s: Seen) -> str:
        found = [f for f in s.google.files if all(w in plain(str(f)) for w in words)]
        every = [str(f.get("title")) for f in s.google.files]
        return "" if len(found) == times else f"{len(found)}; in Drive: {', '.join(every)}"

    return Must(f"{times} Drive file(s) with {', '.join(words)}", problem)
