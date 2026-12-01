"""Decks: PowerPoint (.pptx) slides from structured content, with python-pptx (ADR 0047).

The brain never writes a file format. It sends slides (a title, bullets or a paragraph, an image
from the image store, a simple table, speaker notes), and Enzo lays them out on PowerPoint's own
layouts (Title Slide, Title and Content, Section Header, Title Only), so the user can restyle the
whole deck in PowerPoint, Keynote or Google Slides in one go. Text may use the same inline marks
as documents (``**bold**``, ``*italic*``, `` `code` ``, ``[links](https://…)``).

Slides are numbered as PowerPoint numbers them: when the deck has a title slide, it is slide 1.
The file says nothing about who made it (python-pptx's own author and comment are cleared).
"""

import io
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast

from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.presentation import Presentation as PptxPresentation
from pptx.shapes.base import BaseShape
from pptx.slide import Slide as PptxSlide
from pptx.text.text import TextFrame, _Paragraph
from pptx.util import Emu, Pt
from pydantic import BaseModel, ConfigDict, Field, model_validator

from enzo.brain.models import IMAGE_ID_PATTERN
from enzo.documents.blocks import ContentError, Run, plain, runs
from enzo.documents.word import ImageBytes

MAX_SLIDES = 200
MAX_BULLETS = 20
MAX_IMAGES = 50
#: Cells in one slide's table (a slide is not a spreadsheet: a bigger table belongs in a sheet).
MAX_SLIDE_CELLS = 300
type Size = Literal["16:9", "4:3"]

#: python-pptx's built-in template is 4:3 (10 x 7.5 in); 16:9 is 13.333 x 7.5 in.
WIDTH = {"16:9": Emu(12_192_000), "4:3": Emu(9_144_000)}
HEIGHT = Emu(6_858_000)
TEMPLATE_WIDTH = 9_144_000
#: The built-in layouts, by name (their index in the template).
TITLE_SLIDE, CONTENT, SECTION, TITLE_ONLY = 0, 1, 2, 5
MARGIN = Emu(457_200)  # half an inch
GAP = Emu(228_600)


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SlideTable(_Model):
    header: list[Annotated[str, Field(max_length=300)]] = Field(min_length=1, max_length=10)
    rows: list[list[Annotated[str, Field(max_length=500)]]] = Field(max_length=30)


class Slide(_Model):
    title: str | None = Field(default=None, max_length=300)
    bullets: list[Annotated[str, Field(max_length=1000)]] = Field(
        default_factory=list, max_length=MAX_BULLETS
    )
    text: str | None = Field(
        default=None, max_length=3000, description="A paragraph, instead of bullets."
    )
    image: str | None = Field(
        default=None,
        pattern=IMAGE_ID_PATTERN,
        description="An image Enzo keeps, by id (one the user shared or Enzo made). With "
        "bullets or text it sits beside them; alone it fills the slide.",
    )
    caption: str | None = Field(default=None, max_length=300)
    table: SlideTable | None = Field(default=None, description="A simple table, on its own.")
    notes: str | None = Field(
        default=None, max_length=10_000, description="Speaker notes: shown to the presenter."
    )
    section: bool = Field(
        default=False, description="A section divider: a big title and an optional line."
    )

    @model_validator(mode="after")
    def _one_layout(self) -> "Slide":
        if self.bullets and self.text:
            msg = "give a slide bullets or text, not both"
            raise ValueError(msg)
        if self.table is not None and (self.bullets or self.text or self.image):
            msg = "a table goes on a slide of its own (with a title and notes only)"
            raise ValueError(msg)
        if self.section and (self.bullets or self.image or self.table):
            msg = "a section slide has a title and an optional line of text only"
            raise ValueError(msg)
        if self.caption and not self.image:
            msg = "a caption needs an image"
            raise ValueError(msg)
        if not (self.title or self.bullets or self.text or self.image or self.table):
            msg = "a slide needs a title, bullets, text, an image or a table"
            raise ValueError(msg)
        return self


class Deck(_Model):
    """A whole deck: an optional title slide, then the slides, in order."""

    title: str | None = Field(
        default=None, max_length=300, description="The title slide's title (and the file's)."
    )
    subtitle: str | None = Field(default=None, max_length=500)
    slides: list[Slide] = Field(min_length=1, max_length=MAX_SLIDES)
    size: Size = Field(default="16:9", description="16:9 (widescreen) or 4:3.")

    @property
    def first(self) -> int:
        """The number PowerPoint shows on ``slides[0]``: 2 after a title slide."""
        return 2 if self.title else 1


def check(deck: Deck) -> None:
    """Limits a schema cannot state: images in all, cells per table, rows as wide as the header."""
    pictures = 0
    for n, slide in enumerate(deck.slides, deck.first):
        pictures += slide.image is not None
        table = slide.table
        if table is None:
            continue
        width = len(table.header)
        for r, row in enumerate(table.rows, 1):
            if len(row) > width:
                msg = (
                    f"slide {n}: row {r} has {len(row)} cells but the header has {width}; give "
                    "every row at most as many cells as the header"
                )
                raise ContentError(msg)
        if width * (len(table.rows) + 1) > MAX_SLIDE_CELLS:
            msg = (
                f"slide {n}: the table has more than {MAX_SLIDE_CELLS} cells; split it over "
                "slides or make a sheet"
            )
            raise ContentError(msg)
    if pictures > MAX_IMAGES:
        msg = f"the deck has {pictures} images; the most is {MAX_IMAGES}"
        raise ContentError(msg)


def outline(deck: Deck, width: int = 80) -> list[str]:
    """Each slide, numbered as PowerPoint numbers it: what the brain reads to edit by number."""
    lines = []
    if deck.title:
        sub = f" ({plain(deck.subtitle)})" if deck.subtitle else ""
        lines.append(_cut(f"1. title slide: {plain(deck.title)}{sub}", width))
    for n, slide in enumerate(deck.slides, deck.first):
        lines.append(_cut(f"{n}. {describe(slide)}", width))
    return lines


def describe(slide: Slide) -> str:
    parts = ["section" if slide.section else "slide"]
    if slide.title:
        parts.append(f"“{plain(slide.title)}”")
    if slide.bullets:
        parts.append(f"{len(slide.bullets)} bullets: {plain(slide.bullets[0])}")
    elif slide.text:
        parts.append(f"text: {plain(slide.text)}")
    if slide.table is not None:
        parts.append(f"table ({len(slide.table.rows)} rows): {' | '.join(slide.table.header)}")
    if slide.image:
        parts.append(f"image {slide.image}")
    if slide.notes:
        parts.append("with notes")
    return " ".join(" ".join(parts).split())


def _cut(line: str, width: int) -> str:
    return line if len(line) <= width else f"{line[: width - 1]}…"


# -- the .pptx ------------------------------------------------------------------------------------


def pptx(deck: Deck, images: ImageBytes) -> bytes:
    """The deck as .pptx bytes."""
    prs: PptxPresentation = Presentation()
    _size(prs, deck.size)
    _properties(prs, deck.title)
    if deck.title:
        slide = prs.slides.add_slide(prs.slide_layouts[TITLE_SLIDE])
        _fill(_title_frame(slide), deck.title)
        subtitle = _placeholder(slide, 1)
        if deck.subtitle and subtitle is not None:
            _fill(subtitle.text_frame, deck.subtitle)
        elif subtitle is not None:
            _drop(subtitle)
    for slide in deck.slides:
        _slide(prs, slide, images)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def _size(prs: PptxPresentation, size: Size) -> None:
    """The slide size; for 16:9 the template's masters and layouts are widened to match, so a
    slide the user adds in PowerPoint lays out the same way."""
    width = WIDTH[size]
    prs.slide_width, prs.slide_height = width, HEIGHT
    if width == TEMPLATE_WIDTH:
        return
    scale = width / TEMPLATE_WIDTH
    # Every place is read before any is changed: a layout's may come from its master, which
    # would otherwise be widened twice. Then all four are set: setting the left and width alone
    # would leave the top and height at 0.
    places = [
        (shape, shape.left, shape.top, shape.width, shape.height)
        for master in prs.slide_masters
        for owner in (master, *master.slide_layouts)
        for shape in owner.placeholders
    ]
    for shape, left, top, wide, high in places:
        if left is None or top is None or wide is None or high is None:
            continue
        shape.left, shape.top = Emu(round(left * scale)), top
        shape.width, shape.height = Emu(round(wide * scale)), high


def _properties(prs: PptxPresentation, title: str | None) -> None:
    props = prs.core_properties
    props.author = ""
    props.last_modified_by = ""
    props.comments = ""
    props.keywords = ""
    props.subject = ""
    props.title = title or ""
    now = datetime.now(UTC).replace(microsecond=0, tzinfo=None)
    props.created = props.modified = now
    props.revision = 1


def _slide(prs: PptxPresentation, spec: Slide, images: ImageBytes) -> None:
    if spec.section:
        layout = SECTION
    elif spec.bullets or spec.text:
        layout = CONTENT
    else:
        layout = TITLE_ONLY
    slide = prs.slides.add_slide(prs.slide_layouts[layout])
    width, height = int(prs.slide_width or 0), int(prs.slide_height or 0)
    title = _placeholder(slide, 0)
    _fill_or_drop(title, spec.title)
    top = int(title.top or 0) + int(title.height or 0) + GAP if spec.title and title else MARGIN
    box = (MARGIN, top, width - 2 * MARGIN, height - top - MARGIN)
    if spec.section:
        _fill_or_drop(_placeholder(slide, 1), spec.text)
    elif spec.bullets or spec.text:
        _body(slide, spec, images, box)
    elif spec.table is not None:
        _table(slide, spec.table, box)
    elif spec.image:
        _picture(slide, spec.image, spec.caption, images, box)
    if spec.notes:
        notes = slide.notes_slide.notes_text_frame
        if notes is not None:
            notes.text = spec.notes


def _body(
    slide: PptxSlide, spec: Slide, images: ImageBytes, box: tuple[int, int, int, int]
) -> None:
    left, top, width, height = box
    body = _placeholder(slide, 1)
    if body is None:  # the layout always has one; never fail a deck over it
        return
    text_width = (width - GAP) // 2 if spec.image else width
    body.left, body.top, body.width, body.height = (
        Emu(left),
        Emu(top),
        Emu(text_width),
        Emu(height),
    )
    frame = body.text_frame
    items = spec.bullets or [spec.text or ""]
    size = _font_size(items, wide=not spec.image)
    for n, item in enumerate(items):
        paragraph = frame.paragraphs[0] if n == 0 else frame.add_paragraph()
        _runs(paragraph, runs(item), size)
        if spec.text:  # a paragraph, not a bullet
            _no_bullet(paragraph)
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE  # PowerPoint shrinks it further if needed
    if spec.image:
        side = (left + text_width + GAP, top, width - text_width - GAP, height)
        _picture(slide, spec.image, spec.caption, images, side)


def _font_size(items: list[str], *, wide: bool) -> int:
    """Points for body text: smaller as there is more of it (PowerPoint has no layout engine
    here to measure it, and python-pptx cannot shrink text without the fonts)."""
    per_line = 70 if wide else 34
    lines = sum(1 + len(plain(i)) // per_line for i in items)
    for most, points in ((5, 28), (7, 24), (10, 20), (14, 16)):
        if lines <= most:
            return points
    return 14


def _table(slide: PptxSlide, spec: SlideTable, box: tuple[int, int, int, int]) -> None:
    left, top, width, height = box
    rows, cols = len(spec.rows) + 1, len(spec.header)
    row_height = min(Emu(457_200), height // rows)
    shape = slide.shapes.add_table(
        rows, cols, Emu(left), Emu(top), Emu(width), Emu(row_height * rows)
    )
    table = shape.table
    size = 18 if rows <= 6 else 14 if rows <= 12 else 11
    for c, words in enumerate(spec.header):
        _runs(table.cell(0, c).text_frame.paragraphs[0], runs(words), size)
    for r, row in enumerate(spec.rows, 1):
        for c in range(cols):
            words = row[c] if c < len(row) else ""
            _runs(table.cell(r, c).text_frame.paragraphs[0], runs(words), size)


def _picture(
    slide: PptxSlide,
    found: str,
    caption: str | None,
    images: ImageBytes,
    box: tuple[int, int, int, int],
) -> None:
    left, top, width, height = box
    image = images(found)
    caption_height = Emu(457_200 if caption else 0)
    if image is None:
        missing = slide.shapes.add_textbox(Emu(left), Emu(top), Emu(width), Emu(914_400))
        missing.text_frame.word_wrap = True
        missing.text_frame.text = f"[An image was here ({found}), but Enzo no longer has it.]"
        return
    data, px_width, px_height = image
    room = height - caption_height
    scale = min(width / max(px_width, 1), room / max(px_height, 1))
    shown_width, shown_height = int(px_width * scale), int(px_height * scale)
    x = left + (width - shown_width) // 2
    slide.shapes.add_picture(
        io.BytesIO(data), Emu(x), Emu(top), Emu(shown_width), Emu(shown_height)
    )
    if caption:
        box_top = top + shown_height
        words = slide.shapes.add_textbox(Emu(left), Emu(box_top), Emu(width), caption_height)
        words.text_frame.word_wrap = True
        _runs(words.text_frame.paragraphs[0], runs(caption), 14)


# -- text -----------------------------------------------------------------------------------------


def _placeholder(slide: PptxSlide, idx: int) -> Any:  # noqa: ANN401 - python-pptx's placeholder kinds
    for shape in slide.placeholders:
        if shape.placeholder_format.idx == idx:
            return shape
    return None


def _title_frame(slide: PptxSlide) -> TextFrame:
    title = _placeholder(slide, 0)  # the Title Slide layout always has one
    frame: TextFrame = title.text_frame
    return frame


def _fill_or_drop(shape: Any, text: str | None) -> None:  # noqa: ANN401 - a placeholder
    if shape is None:
        return
    if text:
        _fill(shape.text_frame, text)
    else:
        _drop(shape)


def _drop(shape: BaseShape) -> None:
    """An empty placeholder would show "Click to add text" in PowerPoint: it goes."""
    element: Any = shape.element
    element.getparent().remove(element)


def _fill(frame: TextFrame, text: str) -> None:
    _runs(frame.paragraphs[0], runs(text), None)


def _runs(paragraph: _Paragraph, found: list[Run], size: int | None) -> None:
    for n, line in enumerate(_lines(found)):
        if n:
            paragraph.add_line_break()  # type: ignore[no-untyped-call]  # python-pptx 1.0.2
        for run in line:
            piece = paragraph.add_run()
            piece.text = run.text
            font = piece.font
            if size is not None:
                font.size = Pt(size)
            if run.bold:
                font.bold = True
            if run.italic:
                font.italic = True
            if run.code:
                font.name = "Consolas"
            if run.link is not None:
                piece.hyperlink.address = run.link


def _lines(found: list[Run]) -> list[list[Run]]:
    """Runs split at line breaks (a line break inside a run becomes a break in the slide)."""
    lines: list[list[Run]] = [[]]
    for run in found:
        parts = run.text.split("\n")
        for n, part in enumerate(parts):
            if n:
                lines.append([])
            if part:
                lines[-1].append(Run(part, run.bold, run.italic, run.code, run.link))
    return lines


def _no_bullet(paragraph: _Paragraph) -> None:
    properties = cast("Any", paragraph._p).get_or_add_pPr()
    properties.set("indent", "0")
    properties.set("marL", "0")
    for old in properties.findall("{http://schemas.openxmlformats.org/drawingml/2006/main}buNone"):
        properties.remove(old)
    properties.insert(
        0,
        properties.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}buNone", {}),
    )
