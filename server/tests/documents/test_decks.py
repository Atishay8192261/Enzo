"""PowerPoint decks (ADR 0047): made from slides, edited by slide number with versions kept, read
back as text, and checked by opening the files with python-pptx itself."""

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from pptx import Presentation
from pptx.util import Emu
from pydantic import ValidationError

from enzo.brain.models import ToolCall
from enzo.documents.blocks import ContentError
from enzo.documents.deck import Deck, Slide, check, outline, pptx
from enzo.documents.office import Documents, SlideEdit, office_tools
from enzo.documents.read import MAX_UNPACKED_BYTES, DocumentError, document_text, pptx_text
from enzo.images.store import ImageStore
from enzo.tools import ToolRegistry
from enzo.tools.files import FileToolError
from tests.images.pictures import screenshot


@pytest.fixture
def images(tmp_path: Path) -> ImageStore:
    return ImageStore(tmp_path / "images")


@pytest.fixture
def docs(tmp_path: Path, images: ImageStore) -> Documents:
    return Documents(tmp_path / "Enzo", images)


def deck(**fields: Any) -> Deck:
    return Deck.model_validate(fields)


def no_images(_id: str) -> None:
    return None


def opened(data: bytes | Path) -> Any:
    return Presentation(io.BytesIO(data) if isinstance(data, bytes) else str(data))


def texts(slide: Any) -> list[str]:
    return [s.text_frame.text for s in slide.shapes if s.has_text_frame and s.text_frame.text]


REVIEW: dict[str, Any] = {
    "title": "Quarterly review",
    "subtitle": "Q3 2026",
    "slides": [
        {
            "title": "Highlights",
            "bullets": ["Revenue **up 12%**", "See [the site](https://x.test)"],
        },
        {"title": "Numbers", "table": {"header": ["Region", "Sales"], "rows": [["EU", "10"]]}},
        {"title": "Next", "section": True, "text": "Plans for Q4"},
        {"text": "Thanks for listening.", "notes": "Take questions for ten minutes."},
    ],
}


# -- the file -------------------------------------------------------------------------------------


def test_a_deck_has_its_slides_text_table_notes_and_links() -> None:
    prs = opened(pptx(deck(**REVIEW), no_images))
    slides = list(prs.slides)
    assert len(slides) == 5
    assert slides[0].shapes.title.text == "Quarterly review"
    assert "Q3 2026" in texts(slides[0])
    assert slides[1].shapes.title.text == "Highlights"
    body = next(t for t in texts(slides[1]) if "Revenue" in t)
    assert body == "Revenue up 12%\nSee the site"
    runs = [r for p in slides[1].placeholders[1].text_frame.paragraphs for r in p.runs]
    assert next(r for r in runs if r.text == "up 12%").font.bold
    assert next(r for r in runs if r.text == "the site").hyperlink.address == "https://x.test"
    (table,) = [s.table for s in slides[2].shapes if s.has_table]
    assert [[c.text for c in row.cells] for row in table.rows] == [
        ["Region", "Sales"],
        ["EU", "10"],
    ]
    assert slides[3].slide_layout.name == "Section Header"
    assert slides[4].notes_slide.notes_text_frame.text == "Take questions for ten minutes."
    # No empty "Click to add title" placeholder on a slide without a title.
    assert slides[4].shapes.title is None


def test_a_deck_says_nothing_about_who_made_it() -> None:
    props = opened(pptx(deck(**REVIEW), no_images)).core_properties
    assert props.title == "Quarterly review"
    assert (props.author, props.last_modified_by, props.comments) == ("", "", "")
    assert props.created is not None
    assert props.created.year >= 2026


def test_widescreen_layouts_keep_their_heights() -> None:
    """Regression: widening a layout placeholder by setting only its left and width left its top
    and height at 0, so every title sat at the top edge with no height."""
    prs = opened(pptx(deck(slides=[{"title": "One", "bullets": ["a"]}]), no_images))
    assert prs.slide_width == Emu(12_192_000)
    layout = prs.slide_layouts[1]
    title = next(p for p in layout.placeholders if p.placeholder_format.idx == 0)
    assert (title.top, title.height) == (274_638, 1_143_000)
    assert title.width == round(8_229_600 * 12_192_000 / 9_144_000)
    slide_title = prs.slides[0].shapes.title
    assert slide_title.top == 274_638


def test_four_by_three_keeps_the_template_size() -> None:
    prs = opened(pptx(deck(slides=[{"title": "One"}], size="4:3"), no_images))
    assert (prs.slide_width, prs.slide_height) == (9_144_000, 6_858_000)


def test_images_from_the_store_sit_beside_text_or_fill_the_slide(
    images: ImageStore, docs: Documents
) -> None:
    kept = images.keep(screenshot(800, 400), source="pasted")
    made = deck(
        slides=[
            {"title": "Beside", "bullets": ["left"], "image": kept.id, "caption": "Chart"},
            {"title": "Alone", "image": kept.id},
        ]
    )
    prs = opened(pptx(made, docs._image_bytes))
    width = prs.slide_width
    for slide in prs.slides:
        (picture,) = [s for s in slide.shapes if s.shape_type == 13]  # MSO_SHAPE_TYPE.PICTURE
        assert picture.left + picture.width <= width
        assert picture.width / picture.height == pytest.approx(2.0, rel=0.01)
    first = prs.slides[0]
    body = first.placeholders[1]
    assert body.left + body.width <= next(s for s in first.shapes if s.shape_type == 13).left
    assert "Chart" in texts(first)


def test_a_missing_image_is_said_not_dropped() -> None:
    prs = opened(pptx(deck(slides=[{"image": "img_0123456789abcdef"}]), no_images))
    assert any("Enzo no longer has it" in t for t in texts(prs.slides[0]))


@pytest.mark.parametrize(
    ("slide", "why"),
    [
        ({"bullets": ["a"], "text": "b"}, "bullets or text"),
        ({"table": {"header": ["a"], "rows": []}, "bullets": ["x"]}, "slide of its own"),
        ({"section": True, "bullets": ["x"]}, "section slide"),
        ({"caption": "x", "title": "t"}, "caption needs an image"),
        ({}, "a slide needs"),
    ],
)
def test_slides_that_cannot_be_laid_out_are_refused(slide: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        Slide.model_validate(slide)


def test_rows_wider_than_the_header_and_huge_tables_are_refused() -> None:
    wide = deck(slides=[{"table": {"header": ["a"], "rows": [["1", "2"]]}}])
    with pytest.raises(ContentError, match="slide 1: row 1 has 2 cells"):
        check(wide)
    big = deck(slides=[{"table": {"header": ["c"] * 10, "rows": [["x"] * 10] * 30}}])
    with pytest.raises(ContentError, match="more than 300 cells"):
        check(big)


def test_the_outline_numbers_slides_as_powerpoint_does() -> None:
    lines = outline(deck(**REVIEW))
    assert lines[0] == "1. title slide: Quarterly review (Q3 2026)"
    assert lines[1].startswith("2. slide “Highlights” 2 bullets: Revenue up 12%")
    assert lines[2] == "3. slide “Numbers” table (1 rows): Region | Sales"
    assert lines[3] == "4. section “Next” text: Plans for Q4"
    assert lines[4] == "5. slide text: Thanks for listening. with notes"
    untitled = outline(deck(slides=[{"title": "Only"}]))
    assert untitled == ["1. slide “Only”"]


# -- reading a deck -------------------------------------------------------------------------------


def test_a_deck_is_read_slide_by_slide_with_its_notes(tmp_path: Path) -> None:
    path = tmp_path / "talk.pptx"
    path.write_bytes(pptx(deck(**REVIEW), no_images))
    read = document_text(path)
    assert read.title == "Quarterly review"
    assert read.pages == 5
    assert read.text.startswith("[slide 1]\n# Quarterly review\nQ3 2026")
    assert "[slide 3]\n# Numbers\nRegion | Sales\nEU | 10" in read.text
    assert "[slide 5]\nThanks for listening.\nNotes: Take questions for ten minutes." in read.text


def test_a_deck_made_elsewhere_is_read_too() -> None:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Made in PowerPoint"
    group = slide.shapes.add_group_shape()
    box = group.shapes.add_textbox(Emu(0), Emu(0), Emu(100), Emu(100))
    box.text_frame.text = "inside a group"
    out = io.BytesIO()
    prs.save(out)
    assert pptx_text(out.getvalue()).text == "[slide 1]\n# Made in PowerPoint\ninside a group"


def test_a_broken_or_bomb_deck_is_refused_in_words() -> None:
    with pytest.raises(DocumentError, match="not a PowerPoint file Enzo can read"):
        pptx_text(b"not a zip", "x.pptx")
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("ppt/big.bin", b"\0" * (MAX_UNPACKED_BYTES + 1))
    with pytest.raises(DocumentError, match="unpacks to more than"):
        pptx_text(bomb.getvalue(), "bomb.pptx")


# -- making and editing in the Enzo folder --------------------------------------------------------


def test_create_writes_the_deck_and_never_overwrites(docs: Documents, tmp_path: Path) -> None:
    made = docs.create_deck("talks/q3.pptx", deck(**REVIEW))
    assert made.path == "talks/q3.pptx"
    assert made.slides == 5
    assert len(opened(tmp_path / "Enzo/talks/q3.pptx").slides) == 5
    with pytest.raises(FileToolError, match="already exists"):
        docs.create_deck("talks/q3.pptx", deck(**REVIEW))
    with pytest.raises(FileToolError, match=r"must end in \.pptx"):
        docs.create_deck("talks/q3.docx", deck(**REVIEW))
    meta = tmp_path / "Enzo/.enzo/documents/talks/q3.pptx.json"
    assert meta.stat().st_mode & 0o777 == 0o600


def edits(*items: dict[str, Any]) -> list[SlideEdit]:
    return [SlideEdit.model_validate(i) for i in items]


def test_edit_by_slide_number_keeps_the_previous_version(docs: Documents, tmp_path: Path) -> None:
    docs.create_deck("q3.pptx", deck(**REVIEW))
    made = docs.edit_deck(
        "q3.pptx",
        edits(
            {"action": "replace", "slide": 3, "slides": [{"title": "Sales", "bullets": ["Up"]}]},
            {"action": "delete", "slide": 4},
            {"action": "insert_after", "slide": 2, "slides": [{"title": "New"}]},
        ),
        title="Q3 review",
        subtitle=None,
    )
    titles = [
        s.shapes.title.text if s.shapes.title else None
        for s in opened(tmp_path / "Enzo/q3.pptx").slides
    ]
    assert titles == ["Q3 review", "Highlights", "New", "Sales", None]
    assert made.outline[0] == "1. title slide: Q3 review (Q3 2026)"
    (previous,) = (tmp_path / "Enzo/.enzo/history").glob("q3.pptx.*")
    assert opened(previous).slides[0].shapes.title.text == "Quarterly review"
    assert docs.outline("q3.pptx").outline == made.outline


def test_a_private_deck_stays_private_when_edited(docs: Documents, tmp_path: Path) -> None:
    docs.create_deck("q3.pptx", deck(**REVIEW))
    (tmp_path / "Enzo/q3.pptx").chmod(0o600)
    docs.edit_deck("q3.pptx", edits({"action": "delete", "slide": 3}), title=None, subtitle=None)
    (previous,) = (tmp_path / "Enzo/.enzo/history").glob("q3.pptx.*")
    files = (tmp_path / "Enzo/q3.pptx", previous)
    assert [f.stat().st_mode & 0o777 for f in files] == [0o600, 0o600]


def test_edit_checks_slide_numbers_and_the_title_slide(docs: Documents) -> None:
    docs.create_deck("q3.pptx", deck(**REVIEW))
    with pytest.raises(FileToolError, match="slide 1 is the title slide"):
        docs.edit_deck("q3.pptx", edits({"action": "delete", "slide": 1}), None, None)
    with pytest.raises(FileToolError, match="no slide 6: the deck's slides are numbered 2 to 5"):
        docs.edit_deck("q3.pptx", edits({"action": "delete", "slide": 6}), None, None)
    with pytest.raises(FileToolError, match="nothing to change"):
        docs.edit_deck("q3.pptx", [], None, None)
    every = [{"action": "delete", "slide": n} for n in (2, 3, 4, 5)]
    with pytest.raises(FileToolError, match="no slides"):
        docs.edit_deck("q3.pptx", edits(*every), None, None)
    docs.create_deck("plain.pptx", deck(slides=[{"title": "A"}, {"title": "B"}]))
    docs.edit_deck("plain.pptx", edits({"action": "delete", "slide": 1}), None, None)
    assert docs.outline("plain.pptx").outline == ["1. slide “B”"]


def test_edit_refuses_a_deck_changed_outside_enzo_or_not_made_by_it(
    docs: Documents, tmp_path: Path
) -> None:
    docs.create_deck("q3.pptx", deck(**REVIEW))
    path = tmp_path / "Enzo/q3.pptx"
    path.write_bytes(path.read_bytes() + b"\0")  # saved again in PowerPoint
    with pytest.raises(FileToolError, match="changed outside Enzo"):
        docs.edit_deck("q3.pptx", edits({"action": "delete", "slide": 2}), None, None)
    (tmp_path / "Enzo/theirs.pptx").write_bytes(pptx(deck(**REVIEW), no_images))
    with pytest.raises(FileToolError, match=r"not made by Enzo.*create_deck"):
        docs.edit_deck("theirs.pptx", edits({"action": "delete", "slide": 2}), None, None)


async def test_deck_tools_deliver_the_file_and_say_steps_in_words(
    tmp_path: Path, images: ImageStore
) -> None:
    registry = ToolRegistry(office_tools(tmp_path / "Enzo", images))
    call = ToolCall(
        id="d1",
        name="create_deck",
        arguments_json=json.dumps({"path": "talk.pptx", **REVIEW}),
    )
    outcome = await registry.execute(call)
    assert outcome.status == "ok", outcome.result.content
    assert registry.delivered(call) == "talk.pptx"
    assert registry.activity(call) == "Making talk.pptx"
    edit = ToolCall(
        id="d2",
        name="edit_deck",
        arguments_json=json.dumps(
            {"path": "talk.pptx", "edits": [{"action": "delete", "slide": 5}]}
        ),
    )
    assert (await registry.execute(edit)).status == "ok"
    assert registry.activity(edit) == "Editing talk.pptx"
    look = ToolCall(id="d3", name="document_outline", arguments_json='{"path": "talk.pptx"}')
    done = await registry.execute(look)
    assert done.status == "ok"
    assert "4. section “Next”" in done.result.content
    bad = ToolCall(
        id="d4",
        name="create_deck",
        arguments_json=json.dumps({"path": "x.pptx", "slides": [{"bullets": ["a"], "text": "b"}]}),
    )
    assert (await registry.execute(bad)).status == "invalid_arguments"
