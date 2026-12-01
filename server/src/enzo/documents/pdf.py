"""Blocks as a PDF, with fpdf2 (pure Python) and the DejaVu fonts shipped with Enzo.

DejaVu covers Latin, Greek, Cyrillic and many symbols, so text is never limited to Latin-1. Its
headings become the PDF's bookmarks. Links are real links. The file carries its title and
nothing about who made it (no author, creator or producer).
"""

import io
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from fpdf.fonts import FontFace

from enzo.documents.blocks import (
    Bullets,
    Code,
    Content,
    Heading,
    Numbered,
    PageBreak,
    Paragraph,
    Picture,
    Quote,
    Run,
    Table,
    plain,
    runs,
)
from enzo.documents.word import ImageBytes

SANS = "DejaVu"
MONO = "DejaVuMono"
BODY = 11
LINE = BODY * 1.45
HEADINGS = {1: 18, 2: 14.5, 3: 12.5}
TITLE = 24
LINK_BLUE = (5, 99, 193)
GREY = (90, 90, 90)
MARGIN = 72  # one inch, in points


def _fonts() -> Path:
    return Path(str(resources.files("enzo.documents").joinpath("fonts")))


def pdf(content: Content, images: ImageBytes, *, paper: str = "letter") -> bytes:
    """The document as PDF bytes."""
    doc = _new(paper, content.title)
    if content.title:
        doc.set_font(SANS, "B", TITLE)
        doc.multi_cell(0, TITLE * 1.25, content.title, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        doc.ln(BODY)
    for block in content.blocks:
        if isinstance(block, Bullets | Numbered | Table | Picture):
            _structured(doc, block, images)
        else:
            _text(doc, block)
    return bytes(doc.output())


def _text(doc: FPDF, block: Heading | Paragraph | Quote | Code | PageBreak) -> None:
    match block:
        case Heading():
            _heading(doc, block)
        case Paragraph():
            _write(doc, runs(block.text))
            doc.ln(LINE * 0.5)
        case Quote():
            _quote(doc, block)
        case Code():
            doc.set_font(MONO, "", BODY - 1.5)
            doc.set_fill_color(244, 244, 244)
            doc.multi_cell(
                0, LINE * 0.9, block.text, fill=True, new_x=XPos.LMARGIN, new_y=YPos.NEXT
            )
            doc.ln(LINE * 0.5)
        case PageBreak():
            doc.add_page()


def _structured(doc: FPDF, block: Bullets | Numbered | Table | Picture, images: ImageBytes) -> None:
    match block:
        case Bullets():
            for item in block.items:
                _item(doc, "•", runs(item))
            doc.ln(LINE * 0.4)
        case Numbered():
            for number, item in enumerate(block.items, 1):
                _item(doc, f"{number}.", runs(item))
            doc.ln(LINE * 0.4)
        case Table():
            _table(doc, block)
        case Picture():
            _picture(doc, block, images)


def _new(paper: str, title: str | None) -> FPDF:
    doc = FPDF(unit="pt", format="a4" if paper == "a4" else "letter")
    doc.set_margins(MARGIN, MARGIN, MARGIN)
    doc.set_auto_page_break(auto=True, margin=MARGIN)
    fonts = _fonts()
    doc.add_font(SANS, "", fonts / "DejaVuSans.ttf")
    doc.add_font(SANS, "B", fonts / "DejaVuSans-Bold.ttf")
    doc.add_font(SANS, "I", fonts / "DejaVuSans-Oblique.ttf")
    doc.add_font(SANS, "BI", fonts / "DejaVuSans-BoldOblique.ttf")
    doc.add_font(MONO, "", fonts / "DejaVuSansMono.ttf")
    doc.set_title(title or "")
    doc.set_author("")
    doc.set_creator("")
    doc.set_producer("")
    doc.set_creation_date(datetime.now(UTC).replace(microsecond=0))
    doc.add_page()
    doc.set_font(SANS, "", BODY)
    return doc


def _style(run: Run) -> tuple[str, str]:
    if run.code:
        return MONO, ""
    return SANS, ("B" if run.bold else "") + ("I" if run.italic else "")


def _write(
    doc: FPDF, found: list[Run], size: float = BODY, color: tuple[int, int, int] = (0,) * 3
) -> None:
    """Runs flowing as one paragraph from the current position, wrapped at the margins."""
    for run in found:
        family, style = _style(run)
        doc.set_font(family, style, size - (1 if run.code else 0))
        if run.link is not None:
            doc.set_text_color(*LINK_BLUE)
            doc.write(size * 1.45, run.text, link=run.link)
        else:
            doc.set_text_color(*color)
            doc.write(size * 1.45, run.text)
    doc.set_text_color(0, 0, 0)
    doc.ln(size * 1.45)


def _heading(doc: FPDF, block: Heading) -> None:
    size = HEADINGS[block.level]
    # Keep a heading with the start of what follows it.
    if doc.get_y() + size * 4 > doc.page_break_trigger:
        doc.add_page()
    doc.ln(size * 0.4)
    doc.start_section(plain(block.text), level=block.level - 1, strict=False)
    doc.set_font(SANS, "B", size)
    _write(doc, [Run(r.text, True, r.italic, r.code, r.link) for r in runs(block.text)], size)
    doc.ln(size * 0.2)


def _item(doc: FPDF, mark: str, found: list[Run]) -> None:
    left = doc.l_margin
    doc.set_font(SANS, "", BODY)
    doc.set_x(left + 10)
    doc.cell(18, LINE, mark)
    doc.set_left_margin(left + 28)
    _write(doc, found)
    doc.set_left_margin(left)
    doc.set_x(left)


def _quote(doc: FPDF, block: Quote) -> None:
    left = doc.l_margin
    doc.set_left_margin(left + 24)
    doc.set_x(left + 24)
    _write(doc, [Run(r.text, r.bold, True, r.code, r.link) for r in runs(block.text)], color=GREY)
    doc.set_left_margin(left)
    doc.set_x(left)
    doc.ln(LINE * 0.4)


def _table(doc: FPDF, block: Table) -> None:
    doc.set_font(SANS, "", BODY - 1)
    width = len(block.header)
    with doc.table(
        text_align="LEFT",
        line_height=(BODY - 1) * 1.4,
        padding=4,
        headings_style=FontFace(emphasis="BOLD", fill_color=(235, 235, 235)),
        repeat_headings=1,
    ) as table:
        row = table.row()
        for text in block.header:
            row.cell(plain(text))
        for cells in block.rows:
            row = table.row()
            for text in [*cells, *[""] * (width - len(cells))]:
                row.cell(plain(text))
    doc.ln(LINE * 0.6)
    doc.set_font(SANS, "", BODY)


def _picture(doc: FPDF, block: Picture, images: ImageBytes) -> None:
    found = images(block.image)
    if found is None:
        _write(doc, [Run(f"[An image was here ({block.image}), but Enzo no longer has it.]")])
        return
    data, width_px, height_px = found
    width = min(width_px * 72 / 96, doc.epw)
    height = width * height_px / width_px
    if height > doc.eph:  # a very tall image fits the page
        height = doc.eph
        width = height * width_px / height_px
    if doc.get_y() + height > doc.page_break_trigger:
        doc.add_page()
    doc.image(io.BytesIO(data), x=doc.l_margin, w=width, h=height)
    if block.caption:
        doc.set_font(SANS, "I", BODY - 1.5)
        doc.set_text_color(*GREY)
        doc.multi_cell(0, LINE * 0.85, plain(block.caption), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        doc.set_text_color(0, 0, 0)
    doc.ln(LINE * 0.6)
    doc.set_font(SANS, "", BODY)
