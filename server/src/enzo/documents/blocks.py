"""A document as structured content: what the brain writes, and what Word and PDF are made from.

The brain never writes a file format. It sends blocks (headings, paragraphs, lists, tables,
images by id, quotes, code, page breaks), and Enzo lays them out the same way in both formats.
Text inside a block may use Markdown's inline marks: ``**bold**``, ``*italic*``, `` `code` ``
and ``[words](https://link)``. A Markdown file the user has is read into the same blocks.
"""

from dataclasses import dataclass
from functools import cache
from typing import Annotated, Literal

from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field

from enzo.brain.models import IMAGE_ID_PATTERN

#: Limits that keep one document reasonable to make in a step (a long book is many steps).
MAX_BLOCKS = 2000
MAX_TEXT = 20_000
MAX_ITEMS = 500
MAX_CELLS = 5000
MAX_IMAGES = 50

_TEXT = Field(max_length=MAX_TEXT)


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Heading(_Block):
    type: Literal["heading"]
    text: str = Field(min_length=1, max_length=500)
    level: int = Field(default=1, ge=1, le=3, description="1 is a section, 2 and 3 go under it.")


class Paragraph(_Block):
    type: Literal["paragraph"]
    text: str = _TEXT


class Bullets(_Block):
    type: Literal["bullets"]
    items: list[Annotated[str, _TEXT]] = Field(min_length=1, max_length=MAX_ITEMS)


class Numbered(_Block):
    type: Literal["numbered"]
    items: list[Annotated[str, _TEXT]] = Field(min_length=1, max_length=MAX_ITEMS)


class Table(_Block):
    type: Literal["table"]
    header: list[Annotated[str, Field(max_length=2000)]] = Field(min_length=1, max_length=20)
    rows: list[list[Annotated[str, Field(max_length=2000)]]] = Field(max_length=MAX_ITEMS)


class Picture(_Block):
    type: Literal["image"]
    image: str = Field(
        pattern=IMAGE_ID_PATTERN,
        description="An image Enzo keeps, by id (one the user shared or Enzo made).",
    )
    caption: str | None = Field(default=None, max_length=500)


class Quote(_Block):
    type: Literal["quote"]
    text: str = _TEXT


class Code(_Block):
    type: Literal["code"]
    text: str = _TEXT


class PageBreak(_Block):
    type: Literal["page_break"]


type Block = Annotated[
    Heading | Paragraph | Bullets | Numbered | Table | Picture | Quote | Code | PageBreak,
    Field(discriminator="type"),
]


class Content(BaseModel):
    """A whole document: its title and blocks, in order."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str | None = Field(default=None, max_length=300)
    blocks: list[Block] = Field(min_length=1, max_length=MAX_BLOCKS)


class ContentError(ValueError):
    """Content that cannot be laid out, in plain words for the brain."""


def check(content: Content) -> None:
    """Limits a schema cannot state: cells in all tables, images, rows as wide as the header."""
    cells = 0
    pictures = 0
    for n, block in enumerate(content.blocks, 1):
        if isinstance(block, Table):
            width = len(block.header)
            for r, row in enumerate(block.rows, 1):
                if len(row) > width:
                    msg = (
                        f"block {n}: row {r} has {len(row)} cells but the header has {width}; "
                        "give every row at most as many cells as the header"
                    )
                    raise ContentError(msg)
            cells += width * (len(block.rows) + 1)
        elif isinstance(block, Picture):
            pictures += 1
    if cells > MAX_CELLS:
        msg = f"the tables have {cells} cells; the most is {MAX_CELLS}"
        raise ContentError(msg)
    if pictures > MAX_IMAGES:
        msg = f"the document has {pictures} images; the most is {MAX_IMAGES}"
        raise ContentError(msg)


# -- inline marks ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Run:
    """A piece of text with one look."""

    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    #: Only http, https and mailto links are kept; any other target stays plain text.
    link: str | None = None


@cache
def _inline() -> MarkdownIt:
    # No raw HTML: a tag in the text stays text, never markup.
    return MarkdownIt("commonmark", {"html": False}).disable("image")


SAFE_SCHEMES = ("http://", "https://", "mailto:")


def runs(text: str, *, soft: str = "\n") -> list[Run]:
    """``text`` split into runs by its inline Markdown marks. A line break in the brain's text is
    kept (``soft``); a Markdown file's single line breaks are spaces (``soft=" "``)."""
    if not text:
        return []
    tokens = _inline().parseInline(text)
    children = (tokens[0].children or []) if tokens else []
    out: list[Run] = []
    bold = italic = 0
    link: str | None = None
    for token in children:
        kind = token.type
        if kind == "strong_open":
            bold += 1
        elif kind == "strong_close":
            bold -= 1
        elif kind == "em_open":
            italic += 1
        elif kind == "em_close":
            italic -= 1
        elif kind == "link_open":
            href = str(token.attrGet("href") or "")
            link = href if href.lower().startswith(SAFE_SCHEMES) else None
        elif kind == "link_close":
            link = None
        elif kind in ("text", "code_inline", "softbreak", "hardbreak", "html_inline"):
            words = {"softbreak": soft, "hardbreak": "\n"}.get(kind, token.content)
            out.append(Run(words, bold > 0, italic > 0, kind == "code_inline", link))
    return _merged(out)


def _merged(found: list[Run]) -> list[Run]:
    merged: list[Run] = []
    for run in found:
        last = merged[-1] if merged else None
        if last is not None and (last.bold, last.italic, last.code, last.link) == (
            run.bold,
            run.italic,
            run.code,
            run.link,
        ):
            merged[-1] = Run(last.text + run.text, run.bold, run.italic, run.code, run.link)
        else:
            merged.append(run)
    return merged


def plain(text: str) -> str:
    """The text without its marks (for outlines and checks)."""
    return "".join(r.text for r in runs(text))


def outline(content: Content, width: int = 80) -> list[str]:
    """Each block, numbered, in a line: what the brain reads to edit a document by number."""
    lines = []
    for n, block in enumerate(content.blocks, 1):
        lines.append(f"{n}. {describe(block, width)}")
    return lines


def describe(block: Block, width: int = 80) -> str:
    match block:
        case Heading():
            words = f"heading {block.level}: {plain(block.text)}"
        case Paragraph():
            words = f"paragraph: {plain(block.text)}"
        case Bullets() | Numbered():
            words = f"{block.type} ({len(block.items)}): {plain(block.items[0])}"
        case Table():
            words = f"table ({len(block.rows)} rows): {' | '.join(block.header)}"
        case Picture():
            words = f"image {block.image}" + (f": {block.caption}" if block.caption else "")
        case Quote():
            words = f"quote: {plain(block.text)}"
        case Code():
            words = f"code: {block.text}"
        case PageBreak():
            words = "page break"
    line = " ".join(words.split())
    return line if len(line) <= width else f"{line[: width - 1]}…"
