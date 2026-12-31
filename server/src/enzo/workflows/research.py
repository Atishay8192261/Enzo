"""The deep-research report, checked in code (ADR 0066).

A model writes the report, but code decides what it may cite: every link must be a page a step
of this run read (``read_page`` in the steps' own ledgers). Any other link is taken out and
listed under "What I could not verify", so a made-up source never reaches the user as one. A
number in a cited line (a price, a size, a percentage) must be on a page that line cites, as
Enzo read it; one that is not is listed there too, and so is a main finding that only one site
backs.
The checked report is saved in ``Documents/Research`` and kept in the Library; the chat gets
its summary, what could not be verified, the sources and where the full report is.
"""

import contextlib
import html
import json
import re
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from markdown_it import MarkdownIt

from enzo.context import conversation_var
from enzo.library import Library, LibraryError
from enzo.store.repository import Store
from enzo.subagents import HelperStore
from enzo.tools.files import FileToolError
from enzo.tools.stored import OutputStore, StoredTextError
from enzo.tools.web import cited_url, page_name
from enzo.workflows.store import Run, StepRun

FOLDER = "Documents/Research"
UNVERIFIED = "What I could not verify"
#: A bare address ends before trailing punctuation, as GFM's autolinks do.
_CHAR = r"[^\s<>()\[\]]"
# Balanced parentheses belong to an address ("…/Example_(film)"), as remark-gfm reads them.
_TAIL = rf"(?:{_CHAR}|\({_CHAR}*\))*(?:[^\s<>()\[\].,;:!?'\"*_~]|\({_CHAR}*\))"
_TITLE = r"(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\))"
#: Every way a report can make a link the apps render: a Markdown link (any destination, so
#: one spelled with entities like ``https&#58;//`` is caught too), a reference definition (a
#: line that is only that: anything more makes it prose), an address in <…> (whole, as
#: CommonMark takes it), a web address in any case and a GFM ``www.`` address (the web app
#: links one after anything but a letter or digit, "_" and "@" included).
#: A match is only where checking starts: ``check`` writes every link it keeps out again in one
#: plain form and makes the text between them unable to form a link (``_LINKING``).
LINK = re.compile(
    r"\[(?P<label>[^\[\]\n]*)\]\(\s*<?(?P<url>(?:[^\s()<>]|\([^\s()<>]*\))*)>?"
    rf"(?:\s+{_TITLE})?\s*\)"
    r"|(?m:^ {0,3}\[(?P<ref>[^\[\]\n]+)\]:[ \t]*<?(?P<refurl>[^\s<>]*)>?"
    rf"(?:[ \t]+{_TITLE})?[ \t]*$)"
    r"|<(?P<angle>(?i:https?://)[^\s<>]*)>"
    rf"|(?P<bare>(?i:https?://){_TAIL})"
    rf"|(?<![^\W_])(?P<www>(?i:www\.){_TAIL})"
)
#: A number as a fact carries it: 750, 1,899, 3.5 (commas between digits are dropped).
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
#: The note that ends a result too long for the context (``enzo.tools.stored.pointer``): after
#: the fenced excerpt, so a page's own text cannot write it.
POINTER = re.compile(
    r"\n\[Enzo kept this whole \([^\n]*\) as stored text (s_[0-9a-f]{16});[^\n]*\]\Z"
)


def read_as(url: str) -> tuple[str, ...]:
    """The forms a page read is cited in: as read, and as the page tool cited it to the step
    (parentheses and spaces %-encoded, ``enzo.tools.web.cited_url``)."""
    return (url, cited_url(url))


def address(url: str) -> str:
    """A page's address as two links to it compare: no fragment, the scheme and host in lower
    case. A trailing slash stays: a server may serve "/offers" and "/offers/" as two pages."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:  # "http://[x": not an address any page has
        return url.strip()
    path = "" if parts.path == "/" else parts.path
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
    (its words are the page's name) goes whole; a link in a sentence keeps its words. A link
    kept is written out again in one plain form, and nothing else in the text can make one:
    what the apps open is then exactly what was checked, however the renderer reads the rest."""
    out = Checked(text="")
    kept: list[str] = []

    def swap(m: re.Match[str]) -> str:
        url = _known(m, read)
        if url is not None:
            if url not in out.cited:
                out.cited.append(url)
            kept.append(_written(m, url))
            return f"{_HOLD[0]}{len(kept) - 1}{_HOLD[1]}"
        url = _target(m)
        if url and url not in out.removed:
            out.removed.append(url)
        label = (m.group("label") or "").strip()
        # The words stay, checked again: "[www.example.org](…)" would become a link itself.
        return "" if not label or label == page_name(url) else LINK.sub(swap, label)

    def checked(part: str, prose: bool) -> str:
        # Until no address is left: taking one out may join the words around it into another
        # ("ww" + a citation + "w.example.org"), and so may tidying the spaces.
        tidy = _tidy if prose else (lambda t: t)
        while LINK.search(part := tidy(_spelled_out(part))):
            part = LINK.sub(swap, part)
        return _escaped(_LINKING, part) if prose else part

    # Code keeps its spaces and gets no escapes, which would show in it. Its addresses are
    # still checked: taking a link out can turn the line after it into code or out of it.
    free = "".join(
        checked(part, kind == "prose") for kind, part in _parts(re.sub(f"[{_HOLD}]", "", text))
    ).rstrip(" \t")
    # A "\\" the model put before a link would make it plain text: it is shown as typed instead.
    out.text = re.sub(
        rf"((?<!\\)(?:\\\\)*\\)?{_HOLD[0]}(\d+){_HOLD[1]}",
        lambda h: (h.group(1) or "") + ("\\" if h.group(1) else "") + kept[int(h.group(2))],
        free,
    )
    return out


#: An inline code span: a run of backticks to the next run as long, within one paragraph.
_CODE_SPAN = re.compile(r"(?<![\\`])(`+)(?!`)((?:(?!\n[ \t]*\n).)+?)(?<!`)\1(?!`)", re.S)


def _parts(text: str) -> list[tuple[str, str]]:
    """``text`` cut into code blocks ("block", as CommonMark finds them), inline code spans
    ("code") and everything else ("prose"), in order."""
    blocks: set[int] = set()
    for token in MarkdownIt("commonmark").parse(text):
        if token.type in ("fence", "code_block") and token.map:
            blocks.update(range(*token.map))
    runs: list[tuple[bool, str]] = []
    for i, line in enumerate(text.splitlines(keepends=True)):
        if runs and runs[-1][0] == (i in blocks):
            runs[-1] = (runs[-1][0], runs[-1][1] + line)
        else:
            runs.append((i in blocks, line))
    parts: list[tuple[str, str]] = []
    for block, run in runs:
        if block:
            parts.append(("block", run))
            continue
        at = 0
        for span in _CODE_SPAN.finditer(run):
            parts += [("prose", run[at : span.start()]), ("code", span.group(0))]
            at = span.end()
        parts.append(("prose", run[at:]))
    return parts


def _tidy(text: str) -> str:
    """No "word ." or two spaces, which a citation taken out may leave behind."""
    text = re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]{2,}", " ", text))
    return re.sub(r"[ \t]+(?=\n)", "", text)


#: A run of address characters, some spelled as entities or backslash escapes.
_RUN = re.compile(r"(?:[\w.:/-]|\\[.:/_-]|&#?[0-9A-Za-z]+;)+")
_ADDRESS = re.compile(r"(?i)https?://|www\.")


def _spelled_out(text: str) -> str:
    """``text`` with each address spelled with entities or escapes (``https&#58;//``,
    ``www\\.``) written plainly: the web app reads them before it looks for addresses."""

    def plain(run: re.Match[str]) -> str:
        read = _ESCAPE.sub(lambda e: _address_char(e) or e.group(0), run.group(0))
        return read if _ADDRESS.search(read) else run.group(0)

    return _RUN.sub(plain, text)


def _address_char(e: re.Match[str]) -> str | None:
    char = e.group(1) or html.unescape(e.group(0))
    return char if re.fullmatch(r"[\w.:/-]", char) else None


#: Marks where a kept link goes back once the text around it is made inert (private use).
_HOLD = "\ue000\ue001"
#: An autolink's "<", but a mail link's: it opens no page, and the web app keeps it working.
_SCHEME = r"<(?![Mm][Aa][Ii][Ll][Tt][Oo]:)(?=[A-Za-z][A-Za-z0-9+.-]{1,31}:)"
#: What lets text form a link once the links checked are out of it: a "]" that closes a link's
#: words ("](") or a reference definition's label ("]:"), and a "<" that opens an autolink.
_LINKING = re.compile(rf"(?<!\\)((?:\\\\)*)(\](?=[(:])|{_SCHEME})")
#: In a link's words, what could end them or take the link apart: a bracket, a backtick (code
#: comes before links) and a "<" (an autolink or HTML does too).
_WORDS = re.compile(r"(?<!\\)((?:\\\\)*)([\[\]`<])")


def _escaped(rx: re.Pattern[str], text: str) -> str:
    """``text`` with a backslash before each ``rx`` match not already made plain by one."""
    return rx.sub(lambda m: m.group(1) + "\\" + m.group(2), text)


def _written(m: re.Match[str], url: str) -> str:
    """A link to a page read, written so every renderer opens exactly ``url``."""
    if m.group("label") is not None:
        return f"[{_words(m.group('label'))}]({_destination(url)})"
    if m.group("ref") is not None and not _ADDRESS.search(_spelled_out(m.group("ref"))):
        # (A label that is itself an address would show as one if the line is not a definition.)
        indent = m.group(0)[: len(m.group(0)) - len(m.group(0).lstrip(" "))]
        # In <…>: the address ends where it was checked, whatever follows (code may, untouched).
        return f"{indent}[{_words(m.group('ref'))}]: {_destination(url, angled=True)}"
    return f"<{url}>"  # an autolink: its text is its address, nothing decoded or extended


def _words(text: str) -> str:
    """A link's words, unable to end or break it."""
    return _escaped(_WORDS, text)


def _destination(url: str, *, angled: bool = False) -> str:
    """``url`` as a link destination the renderer reads back unchanged."""
    if not angled and re.fullmatch(r"[^\s()<>\\&]+", url):
        return url
    return "<" + re.sub(r"[\\&<>]", lambda c: "\\" + c.group(0), url) + ">"


def _target(m: re.Match[str]) -> str:
    """Where a ``LINK`` match points, as the apps open it: a destination with its backslash
    escapes and entities read, a ``www.`` address over http."""
    if m.group("www"):
        return "http://" + m.group("www")
    for name in ("url", "refurl"):
        if m.group(name) is not None:
            return _decoded(m.group(name))
    return m.group("angle") or m.group("bare") or ""


#: A backslash escape or an entity, as CommonMark reads them in a link destination.
_ESCAPE = re.compile(
    r"\\([!-/:-@\[-`{-~])|&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});"
)


def _decoded(destination: str) -> str:
    return _ESCAPE.sub(lambda e: e.group(1) or html.unescape(e.group(0)), destination)


def _known(m: re.Match[str], read: Collection[str]) -> str | None:
    """The link's address if it is a page the run read (a ``www.`` one read over https too)."""
    url = _target(m)
    if re.search(r"[\s\x00-\x1f<>]", url):  # no page read has one: it cannot be written back
        return None
    tried = [url, "https://" + m.group("www")] if m.group("www") else [url]
    return next((u for u in tried if address(u) in read), None)


def unseen_numbers(text: str, pages: Mapping[str, str]) -> list[tuple[str, str]]:
    """Each number in a line that cites pages and is on none of them, with its line: the
    sentence may say more than its source."""
    found: list[tuple[str, str]] = []
    for line in text.splitlines():
        known = [_known(m, pages) for m in LINK.finditer(line)]
        cited = [address(u) for u in known if u is not None]
        if not cited:
            continue
        # As a reader sees it: a link's own words (any address in them taken out), no list number.
        words = LINK.sub(_shown_words, _LIST_MARK.sub("", line))
        on_pages = {_digits(n) for a in cited for n in NUMBER.findall(pages[a])}
        for n in dict.fromkeys(NUMBER.findall(words)):
            if _digits(n) not in on_pages:
                found.append((_claim(words), n))
    return found


def one_site(text: str, read: Collection[str]) -> list[str]:
    """The main findings (the summary's bullets) that cite pages of one site only."""
    found: list[str] = []
    for section in re.split(r"(?m)^(?=## )", text):
        if _heading(section) != "summary":
            continue
        for line in section.splitlines():
            known = [_known(m, read) for m in LINK.finditer(line)]
            if len({_owner(u) for u in known if u is not None}) == 1:
                found.append(_claim(LINK.sub(_shown_words, _LIST_MARK.sub("", line))))
    return found


#: Endings under which each name is someone else's: bbc.co.uk is a site, co.uk is not.
_SHARED_ENDING = re.compile(r"\.(?:com?|org|net|ac|gov|edu|gob|gouv|or|ne|go)\.[a-z]{2}$")


def _owner(url: str) -> str:
    """Whose page it is: ``news.bbc.co.uk`` and ``www.bbc.co.uk`` are both ``bbc.co.uk``."""
    host = (urlsplit(url).hostname or "").rstrip(".")
    return ".".join(host.split(".")[-3 if _SHARED_ENDING.search(host) else -2 :])


_LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def _shown_words(m: re.Match[str]) -> str:
    """What a reader sees of a link: its words, unless they only name the page."""
    label = m.group("label")
    url = _target(m)
    # The page tool names a page from its address as read, before %-encoding it (``cited_url``).
    names = {
        page_name(url),
        page_name(url.replace("%28", "(").replace("%29", ")").replace("%20", " ")),
    }
    return f" {LINK.sub(' ', label)} " if label and label not in names else " "


def _digits(number: str) -> str:
    return number.replace(",", "")


def _claim(words: str) -> str:
    plain = " ".join(words.split())
    return plain if len(plain) <= 80 else plain[:79] + "…"


def report(text: str, pages: Mapping[str, str]) -> tuple[str, Checked]:
    """The checked report: links checked, the removed ones and the numbers no cited page
    has listed under "What I could not verify", then the sources it cites. ``pages``: the
    text of each page the run read, by address."""
    checked = check(text.strip(), pages)
    body = checked.text
    lines = [
        f"- A source the notes did not read, so it was taken out: {_code(page_name(u))}"
        for u in checked.removed
    ] + [
        f"- “{claim}”: {n} is not on the page it cites." for claim, n in unseen_numbers(body, pages)
    ]
    if alone := one_site(body, pages):
        lines.append(f"- Found on one site only: {', '.join(f'“{claim}”' for claim in alone)}")
    if lines:
        body = _add_to_section(body, UNVERIFIED, "\n".join(lines))
    if checked.cited:
        body += "\n\n## Sources\n" + "\n".join(_source(u) for u in checked.cited)
    return body + "\n", checked


def _code(text: str) -> str:
    """``text`` as inline code: shown as typed, never a link."""
    return "`" + text.replace("`", "'") + "`"


def _source(url: str) -> str:
    return f"- [{_words(page_name(url))}]({_destination(url)})"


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
    # Without a summary (a partial run's notes), the findings are the point: show it whole.
    has_summary = any(_heading(s) == "summary" for s in rest)
    shown = head.strip() + "\n\n" + "\n\n".join(s.strip() for s in wanted) if has_summary else text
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

    def __init__(
        self,
        store: Store,
        helpers: HelperStore,
        library: Library | None,
        outputs: OutputStore | None = None,
    ) -> None:
        self.store = store
        self.helpers = helpers
        self.library = library
        #: Where a page too long for the context was kept whole (the ledger has its start).
        self.outputs = outputs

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
                page = self._whole(helper.chat_id, call.result) or page_of(call.result)
                for url in (_argument_url(call.arguments_json), page.get("url")):
                    if isinstance(url, str) and url:
                        for form in read_as(url):
                            found[address(form)] = str(page.get("text") or "")
        return found

    def _whole(self, chat: uuid.UUID, result: str) -> dict[str, object]:
        """A long read's whole result, kept in the step's chat: its own address and all its
        text, not only the start the ledger holds. Empty if it was not shortened."""
        found = POINTER.search(result.rstrip())
        if found is None or self.outputs is None:
            return {}
        token = conversation_var.set(str(chat))
        try:
            return page_of(self.outputs.text(found.group(1)))
        except StoredTextError:
            return {}
        finally:
            conversation_var.reset(token)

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
            chat = run.conversation_id
            info = await self.store.conversation(chat) if chat is not None else None
            if info is not None and info.temporary:
                return path  # in the folder; the Library never finds it (ADR 0065)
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


def page_of(result: str) -> dict[str, object]:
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
