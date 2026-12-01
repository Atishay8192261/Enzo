"""Blocks as a Word document (.docx), with python-docx and its built-in styles.

Headings, lists, tables, quotes and captions use Word's own styles, so the user can restyle the
document in Word in one go. Each numbered list starts at 1. Links are real links. The file says
nothing about who made it beyond its title (no author or "python-docx" in its properties).
"""

import io
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

from docx import Document
from docx.document import Document as WordDocument
from docx.enum.text import WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Inches, Pt, RGBColor
from docx.table import _Row
from docx.text.paragraph import Paragraph as WordParagraph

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
    runs,
)

#: An image's bytes by id, or None when Enzo no longer has it.
type ImageBytes = Callable[[str], tuple[bytes, int, int] | None]

MONO = "Consolas"
LINK_BLUE = RGBColor(0x05, 0x63, 0xC1)
#: The text width of a Letter or A4 page with Word's default 1-inch margins.
TEXT_WIDTH = {"letter": Inches(6.5), "a4": Emu(5_760_720)}
PAGE = {"letter": (Inches(8.5), Inches(11)), "a4": (Emu(7_560_310), Emu(10_692_130))}


def word(content: Content, images: ImageBytes, *, paper: str = "letter") -> bytes:
    """The document as .docx bytes."""
    doc: WordDocument = Document()
    _page(doc, paper)
    _properties(doc, content.title)
    if content.title:
        doc.add_paragraph(content.title, style="Title")
    numbered = _Numbering(doc)
    width = TEXT_WIDTH.get(paper, TEXT_WIDTH["letter"])
    for block in content.blocks:
        if isinstance(block, Bullets | Numbered | Table | Picture):
            _structured(doc, block, numbered, images, width)
        else:
            _text(doc, block)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _text(doc: WordDocument, block: Heading | Paragraph | Quote | Code | PageBreak) -> None:
    match block:
        case Heading():
            _runs(doc.add_heading(level=block.level), runs(block.text))
        case Paragraph():
            _runs(doc.add_paragraph(), runs(block.text))
        case Quote():
            _runs(doc.add_paragraph(style="Quote"), runs(block.text))
        case Code():
            _runs(doc.add_paragraph(), [Run(block.text, code=True)])
        case PageBreak():
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def _structured(
    doc: WordDocument,
    block: Bullets | Numbered | Table | Picture,
    numbered: "_Numbering",
    images: ImageBytes,
    width: int,
) -> None:
    match block:
        case Bullets():
            for item in block.items:
                _runs(doc.add_paragraph(style="List Bullet"), runs(item))
        case Numbered():
            num = numbered.fresh()
            for item in block.items:
                paragraph = doc.add_paragraph(style="List Number")
                numbered.use(paragraph, num)
                _runs(paragraph, runs(item))
        case Table():
            _table(doc, block)
        case Picture():
            _picture(doc, block, images, width)


def _page(doc: WordDocument, paper: str) -> None:
    width, height = PAGE.get(paper, PAGE["letter"])
    for section in doc.sections:
        section.page_width, section.page_height = width, height
        section.left_margin = section.right_margin = Inches(1)


def _properties(doc: WordDocument, title: str | None) -> None:
    props = doc.core_properties
    props.author = ""
    props.last_modified_by = ""
    props.comments = ""
    props.title = title or ""
    now = datetime.now(UTC).replace(microsecond=0, tzinfo=None)
    props.created = props.modified = now
    props.revision = 1


def _runs(paragraph: WordParagraph, found: list[Run]) -> None:
    for run in found:
        parts = run.text.split("\n")
        for n, part in enumerate(parts):
            if run.link is not None:
                _link(paragraph, part, run)
            else:
                piece = paragraph.add_run(part)
                piece.bold = run.bold or None
                piece.italic = run.italic or None
                if run.code:
                    piece.font.name = MONO
            if n < len(parts) - 1:
                paragraph.add_run().add_break()


def _link(paragraph: WordParagraph, text: str, run: Run) -> None:
    """A clickable link (python-docx has no call for adding one: this is its XML)."""
    rel = paragraph.part.relate_to(run.link or "", RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), rel)
    piece = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), str(LINK_BLUE))
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    props.extend([color, underline])
    for on, tag in ((run.bold, "w:b"), (run.italic, "w:i")):
        if on:
            props.append(OxmlElement(tag))
    piece.append(props)
    words = OxmlElement("w:t")
    words.text = text
    words.set(qn("xml:space"), "preserve")
    piece.append(words)
    link.append(piece)
    cast("Any", paragraph._p).append(link)


class _Numbering:
    """Each numbered list restarts at 1: a new numbering instance over the style's own."""

    def __init__(self, doc: WordDocument) -> None:
        self.doc = doc
        self._abstract: Any = None

    def fresh(self) -> int:
        numbering = self.doc.part.numbering_part.element
        if self._abstract is None:
            style = self.doc.styles["List Number"]
            num_id = cast("Any", style.element).pPr.numPr.numId.val
            self._abstract = numbering.num_having_numId(num_id).abstractNumId.val
        num = numbering.add_num(self._abstract)
        num.add_lvlOverride(ilvl=0).add_startOverride(1)
        return int(num.numId)

    @staticmethod
    def use(paragraph: WordParagraph, num: int) -> None:
        numbers = cast("Any", paragraph._p.get_or_add_pPr()).get_or_add_numPr()
        numbers.get_or_add_ilvl().val = 0
        numbers.get_or_add_numId().val = num


def _table(doc: WordDocument, block: Table) -> None:
    width = len(block.header)
    table = doc.add_table(rows=1 + len(block.rows), cols=width)
    table.style = "Table Grid"
    for column, text in enumerate(block.header):
        cell = table.cell(0, column).paragraphs[0]
        _runs(cell, [Run(r.text, True, r.italic, r.code, r.link) for r in runs(text)])
    for r, row in enumerate(block.rows, 1):
        for column, text in enumerate(row):
            _runs(table.cell(r, column).paragraphs[0], runs(text))
    _repeat_header(table.rows[0])


def _repeat_header(row: _Row) -> None:
    """The header row repeats on every page the table runs onto."""
    props = cast("Any", row._tr.get_or_add_trPr())
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    props.append(header)


def _picture(doc: WordDocument, block: Picture, images: ImageBytes, text_width: int) -> None:
    found = images(block.image)
    if found is None:
        doc.add_paragraph(f"[An image was here ({block.image}), but Enzo no longer has it.]")
        return
    data, width_px, _height = found
    # 96 pixels to the inch, never wider than the text.
    width = min(int(Inches(width_px / 96)), int(text_width))
    doc.add_picture(io.BytesIO(data), width=Emu(width))
    if block.caption:
        caption = doc.add_paragraph(style="Caption")
        _runs(caption, runs(block.caption))
    else:
        doc.paragraphs[-1].paragraph_format.space_after = Pt(8)
