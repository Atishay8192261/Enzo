"""The deep-research report, checked in code (ADR 0066).

A model writes the report, but code decides what it may cite: every link must be a page a step
of this run read (``read_page`` in the steps' own ledgers). Any other link is taken out and
listed under "What I could not verify", so a made-up source never reaches the user as one. A
number in a cited line (a price, a size, a percentage) must be on a page that line cites, as
Enzo read it; one that is not is listed there too.
The checked report is saved in ``Documents/Research`` and kept in the Library; the chat gets
its summary, what could not be verified, the sources and where the full report is.
"""

import contextlib
import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from enzo.library import Library, LibraryError
from enzo.store.repository import Store
from enzo.subagents import HelperStore
from enzo.tools.files import FileToolError
from enzo.tools.web import page_name
from enzo.workflows.store import Run, StepRun

FOLDER = "Documents/Research"
UNVERIFIED = "What I could not verify"
#: A Markdown link to a web page, or a bare web address (in <…> or not).
LINK = re.compile(
    r"\[(?P<label>[^\[\]\n]*)\]\((?P<url>https?://[^\s()]+)\)|<?(?P<bare>https?://[^\s<>()\[\]]+)>?"
)
#: A number as a fact carries it: 750, 1,899, 3.5 (commas between digits are dropped).
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def address(url: str) -> str:
    """A page's address as two links to it compare: no fragment, no trailing slash, the
    scheme and host in lower case."""
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


@dataclass
class Checked:
    text: str
    #: Links to pages the run read, in the order the text cites them (once each).
    cited: list[str] = field(default_factory=list)
    #: Links to anything else: taken out of the text.
    removed: list[str] = field(default_factory=list)


def check(text: str, read: Collection[str]) -> Checked:
    """``text`` with every link to a page outside ``read`` (addresses) taken out. A citation
    (its words are the page's name) goes whole; a link in a sentence keeps its words."""
    out = Checked(text="")

    def swap(m: re.Match[str]) -> str:
        url = m.group("url") or m.group("bare")
        if address(url) in read:
            if url not in out.cited:
                out.cited.append(url)
            return m.group(0)
        if url not in out.removed:
            out.removed.append(url)
        label = (m.group("label") or "").strip()
        return "" if not label or label == page_name(url) else label

    out.text = LINK.sub(swap, text)
    # A citation taken out may leave "word ." or two spaces behind.
    out.text = re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]{2,}", " ", out.text))
    out.text = re.sub(r"(?m)[ \t]+$", "", out.text)
    return out


def unseen_numbers(text: str, pages: Mapping[str, str]) -> list[tuple[str, str]]:
    """Each number in a line that cites pages and is on none of them, with its line: the
    sentence may say more than its source."""
    found: list[tuple[str, str]] = []
    for line in text.splitlines():
        cited = [address(m.group("url") or m.group("bare")) for m in LINK.finditer(line)]
        cited = [a for a in cited if a in pages]
        if not cited:
            continue
        words = LINK.sub(" ", line)
        on_pages = {_digits(n) for a in cited for n in NUMBER.findall(pages[a])}
        for n in dict.fromkeys(NUMBER.findall(words)):
            if _digits(n) not in on_pages:
                found.append((_claim(words), n))
    return found


def _digits(number: str) -> str:
    return number.replace(",", "")


def _claim(words: str) -> str:
    plain = " ".join(re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", words).split())
    return plain if len(plain) <= 80 else plain[:79] + "…"


def report(text: str, pages: Mapping[str, str]) -> tuple[str, Checked]:
    """The checked report: links checked, the removed ones and the numbers no cited page
    has listed under "What I could not verify", then the sources it cites. ``pages``: the
    text of each page the run read, by address."""
    checked = check(text.strip(), pages)
    body = checked.text
    lines = [
        f"- A source the notes did not read, so it was taken out: {page_name(u)}"
        for u in checked.removed
    ] + [
        f"- “{claim}”: {n} is not on the page it cites." for claim, n in unseen_numbers(body, pages)
    ]
    if lines:
        body = _add_to_section(body, UNVERIFIED, "\n".join(lines))
    if checked.cited:
        body += "\n\n## Sources\n" + "\n".join(f"- [{page_name(u)}]({u})" for u in checked.cited)
    return body + "\n", checked


def partial(
    topic: str, notes: Sequence[tuple[str, str | None]], read: Mapping[str, str]
) -> str | None:
    """What a run that stopped before its report gives back: the notes of each question that
    finished, checked the same way, marked partial. None when no question finished."""
    done = [(q, n) for q, n in notes if n]
    if not done:
        return None
    sections = "\n\n".join(f"## {q}\n{n.strip()}" for q, n in done)
    missing = [q for q, n in notes if not n]
    text = (
        f"# {topic} (partial)\n\n"
        "_This research stopped before its report was written: here are the notes of the "
        "questions that finished._\n\n" + sections
    )
    if missing:
        text += f"\n\n## {UNVERIFIED}\n" + "\n".join(f"- Not researched: {q}" for q in missing)
    return report(text, read)[0]


def summary(text: str, saved: str | None) -> str:
    """What the chat shows: the title, the summary, what could not be verified and the sources,
    then where the full report is. A report without the expected sections is shown whole."""
    sections = re.split(r"(?m)^(?=## )", text.strip())
    head, rest = sections[0], sections[1:]
    wanted = [s for s in rest if _heading(s) in {"summary", UNVERIFIED.casefold(), "sources"}]
    shown = head.strip() + "\n\n" + "\n\n".join(s.strip() for s in wanted) if wanted else text
    where = f"\n\nThe full report: {saved}" if saved else ""
    return shown.strip() + where


def _heading(section: str) -> str:
    return section.split("\n", 1)[0].removeprefix("## ").strip().casefold()


def _add_to_section(text: str, heading: str, lines: str) -> str:
    """``lines`` at the end of the section ``## heading`` (made at the end if missing)."""
    sections = re.split(r"(?m)^(?=## )", text)
    for i, section in enumerate(sections):
        if _heading(section) == heading.casefold():
            body = re.sub(r"(?m)^- Nothing\.?\s*$\n?", "", section.rstrip())
            sections[i] = body.rstrip() + "\n" + lines + "\n\n"
            return "".join(sections).rstrip()
    return text.rstrip() + f"\n\n## {heading}\n{lines}"


def title_of(text: str, topic: str) -> str:
    first = re.search(r"(?m)^# (.+)$", text)
    return (first.group(1) if first else topic).strip()


class Research:
    """Finishes a deep-research run: checks its report against the pages its steps read,
    saves it, and gives the chat its summary (``Workflows.finishers``)."""

    def __init__(self, store: Store, helpers: HelperStore, library: Library | None) -> None:
        self.store = store
        self.helpers = helpers
        self.library = library

    async def __call__(self, run: Run, rows: Sequence[StepRun], written: str | None) -> str | None:
        read = await self.read(rows)
        topic = str(run.inputs.get("topic", "Research"))
        if written is None:  # stopped or failed before the report
            notes = [
                (r.item or "", r.output if r.status == "done" else None)
                for r in rows
                if r.step == "research"
            ]
            text = partial(topic, notes, read)
        else:
            text = report(written, read)[0]
        if text is None:
            return None
        return summary(text, await self.save(title_of(text, topic), text, run))

    async def read(self, rows: Sequence[StepRun]) -> dict[str, str]:
        """The pages this run's steps read, by address (asked for, and where it landed), with
        their text as the step got it."""
        found: dict[str, str] = {}
        for row in rows:
            helper = await self.helpers.by_step(row.id)
            if helper is None or helper.chat_id is None:
                continue
            for call in await self.store.tool_calls(helper.chat_id):
                if call.tool != "read_page" or call.is_error or call.status != "ok":
                    continue
                page = _page(call.result)
                for url in (_argument_url(call.arguments_json), page.get("url")):
                    if isinstance(url, str) and url:
                        found[address(url)] = str(page.get("text") or "")
        return found

    async def save(self, title: str, text: str, run: Run) -> str | None:
        """Save it as ``Documents/Research/<title>.md`` (or ``<title> (2).md``) and keep it in
        the Library. None if it could not be saved (the chat still gets the summary)."""
        if self.library is None:
            return None
        name = re.sub(r"[^\w\- ]+", " ", title).strip()
        name = " ".join(name.split())[:80].strip() or "Research"
        workspace = self.library.workspace
        taken = await self.library.paths()
        for n in range(1, 100):
            path = f"{FOLDER}/{name}{'' if n == 1 else f' ({n})'}.md"
            if path.casefold() in taken:
                continue
            try:
                workspace.create(path, text)
            except FileToolError:
                continue  # a file is there already
            with contextlib.suppress(LibraryError):  # saved, just not listed
                await self.library.keep(
                    path, origin="delivered", conversation_id=run.conversation_id
                )
            return path
        return None


def _argument_url(arguments: str) -> str | None:
    try:
        url = json.loads(arguments).get("url")
    except (ValueError, AttributeError):
        return None
    return url if isinstance(url, str) else None


def _page(result: str) -> dict[str, object]:
    """The page a read gave back (its address after redirects, its text), from the result's
    own JSON inside the fence: the page's text is a value in it, so it cannot add an address."""
    start, end = result.find("{"), result.rfind("}")
    if start < 0 or end < start:
        return {}
    try:
        found = json.loads(result[start : end + 1])
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}
