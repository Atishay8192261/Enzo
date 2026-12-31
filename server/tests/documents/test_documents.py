"""Word and PDF documents (ADR 0044): made from blocks, edited by number, exported from Markdown,
and checked by opening the files with real parsers (python-docx, pypdf)."""

import io
import json
from pathlib import Path
from typing import Any, cast

import docx
import pypdf
import pytest
from pydantic import TypeAdapter, ValidationError

from enzo.brain.models import ToolCall
from enzo.documents.blocks import Block, Content, ContentError, Run, check, runs
from enzo.documents.markdown import read_markdown
from enzo.documents.office import Documents, Edit, office_tools
from enzo.documents.pdf import pdf
from enzo.documents.word import word
from enzo.images.store import ImageStore
from enzo.tools import ToolRegistry
from enzo.tools.files import FileToolError
from tests.images.pictures import screenshot

BLOCKS: TypeAdapter[list[Block]] = TypeAdapter(list[Block])


def blocks(*items: dict[str, Any]) -> list[Block]:
    return BLOCKS.validate_python(list(items))


def para(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "text": text}


def no_images(_id: str) -> None:
    return None


@pytest.fixture
def images(tmp_path: Path) -> ImageStore:
    return ImageStore(tmp_path / "images")


@pytest.fixture
def docs(tmp_path: Path, images: ImageStore) -> Documents:
    return Documents(tmp_path / "Enzo", images)


def opened_word(path: Path) -> Any:
    return docx.Document(str(path))


def pdf_text(path: Path) -> str:
    return "\n".join(p.extract_text() for p in pypdf.PdfReader(str(path)).pages)


# -- inline marks ---------------------------------------------------------------------------------


def test_runs_read_bold_italic_code_and_links() -> None:
    found = runs("a **b** *c* `d` [e](https://x.test/p)")
    assert Run("b", bold=True) in found
    assert Run("c", italic=True) in found
    assert Run("d", code=True) in found
    assert Run("e", link="https://x.test/p") in found


def test_runs_keep_only_safe_links_and_never_html() -> None:
    found = runs("[click](javascript:alert(1)) [f](ftp://h/a) [r](notes/a.md) <b>x</b>")
    assert all(r.link is None for r in found)
    assert "<b>x</b>" in "".join(r.text for r in found)


# -- Markdown -------------------------------------------------------------------------------------

MARKDOWN = """# Trip plan

We leave **Friday**.
Back on Sunday.

## Packing

- socks
  - wool ones
- tent

1. book
2. pay

| Day | Where |
|-----|-------|
| Fri | Lake |

> pack light

```
ls -la
```
"""


def test_markdown_becomes_blocks() -> None:
    content = read_markdown(MARKDOWN)
    assert content.title == "Trip plan"
    kinds = [b.type for b in content.blocks]
    assert kinds == ["paragraph", "heading", "bullets", "numbered", "table", "quote", "code"]
    first = content.blocks[0]
    assert first.type == "paragraph"
    assert first.text == "We leave **Friday**. Back on Sunday."  # a soft break is a space
    bullets = content.blocks[2]
    assert bullets.type == "bullets"
    assert bullets.items == ["socks", "wool ones", "tent"]  # a list inside a list joins it
    table = content.blocks[4]
    assert table.type == "table"
    assert (table.header, table.rows) == (["Day", "Where"], [["Fri", "Lake"]])


def test_markdown_with_no_text_is_refused() -> None:
    with pytest.raises(ContentError, match="no text"):
        read_markdown("\n\n---\n")


# -- Word -----------------------------------------------------------------------------------------


def test_word_has_styles_lists_links_and_no_author(tmp_path: Path) -> None:
    content = Content(
        title="Report",
        blocks=blocks(
            {"type": "heading", "text": "Intro", "level": 1},
            para("See [the site](https://example.test) **now**"),
            {"type": "numbered", "items": ["a", "b"]},
            {"type": "bullets", "items": ["x"]},
            {"type": "numbered", "items": ["c"]},
            {"type": "table", "header": ["H1", "H2"], "rows": [["1", "2"], ["3"]]},
            {"type": "quote", "text": "q"},
            {"type": "page_break"},
            {"type": "code", "text": "x = 1"},
        ),
    )
    path = tmp_path / "r.docx"
    path.write_bytes(word(content, no_images))
    doc = opened_word(path)
    styles = [(p.style.name, p.text) for p in doc.paragraphs if p.text]
    assert styles[:3] == [
        ("Title", "Report"),
        ("Heading 1", "Intro"),
        ("Normal", "See the site now"),
    ]
    assert ("List Bullet", "x") in styles
    assert ("Quote", "q") in styles
    links = doc.paragraphs[2].hyperlinks
    assert [(h.text, h.address) for h in links] == [("the site", "https://example.test")]
    table = doc.tables[0]
    assert [c.text for c in table.rows[0].cells] == ["H1", "H2"]
    assert [c.text for c in table.rows[2].cells] == ["3", ""]
    props = doc.core_properties
    assert (props.author, props.last_modified_by, props.title) == ("", "", "Report")


def test_word_numbered_lists_each_start_at_one(tmp_path: Path) -> None:
    content = Content(
        blocks=blocks(
            {"type": "numbered", "items": ["a", "b"]},
            para("between"),
            {"type": "numbered", "items": ["c"]},
        )
    )
    doc = docx.Document(io.BytesIO(word(content, no_images)))
    listed = [p for p in doc.paragraphs if p.style is not None and p.style.name == "List Number"]
    ids = [cast("Any", p._p).pPr.numPr.numId.val for p in listed]
    assert ids[0] == ids[1] != ids[2]
    numbering = doc.part.numbering_part.element
    for num_id in {ids[0], ids[2]}:
        num = numbering.num_having_numId(num_id)
        assert num.xpath("./w:lvlOverride/w:startOverride/@w:val") == ["1"]


def test_word_and_pdf_place_kept_images(images: ImageStore, docs: Documents) -> None:
    kept = images.keep(screenshot(800, 400), source="pasted")
    content = Content(blocks=blocks({"type": "image", "image": kept.id, "caption": "Chart"}))
    doc = docx.Document(io.BytesIO(word(content, docs._image_bytes)))
    assert len(doc.inline_shapes) == 1
    assert doc.paragraphs[-1].text == "Chart"
    reader = pypdf.PdfReader(io.BytesIO(pdf(content, docs._image_bytes)))
    assert len(reader.pages[0].images) == 1
    assert "Chart" in reader.pages[0].extract_text()


def test_missing_image_is_said_not_dropped() -> None:
    content = Content(blocks=blocks({"type": "image", "image": "img_0123456789abcdef"}))
    doc = docx.Document(io.BytesIO(word(content, no_images)))
    assert "Enzo no longer has it" in doc.paragraphs[-1].text


# -- PDF ------------------------------------------------------------------------------------------


def test_pdf_text_bookmarks_links_unicode_and_no_producer() -> None:
    content = Content(
        title="Plan",
        blocks=blocks(
            {"type": "heading", "text": "Étape 1", "level": 1},
            para("Ωμέγα привет [site](https://example.test)"),
            {"type": "heading", "text": "Sub", "level": 3},
            {"type": "bullets", "items": ["one"]},
            {"type": "numbered", "items": ["first", "second"]},
            {"type": "table", "header": ["A", "B"], "rows": [["x", "**y**"]]},
        ),
    )
    reader = pypdf.PdfReader(io.BytesIO(pdf(content, no_images)))
    text = reader.pages[0].extract_text()
    for words in ("Plan", "Étape 1", "Ωμέγα привет", "• one", "2. second", "x y"):
        assert words in text
    marks = [o.title for o in reader.outline if not isinstance(o, list)]
    assert marks[0] == "Étape 1"
    annots = [a.get_object() for a in reader.pages[0].get("/Annots", [])]
    assert any(a["/A"]["/URI"] == "https://example.test" for a in annots)
    meta: dict[str, Any] = dict(reader.metadata or {})
    assert meta.get("/Title") == "Plan"
    assert not meta.get("/Producer")
    assert not meta.get("/Author")


def test_pdf_a4_and_letter_sizes() -> None:
    content = Content(blocks=blocks(para("x")))
    a4 = pypdf.PdfReader(io.BytesIO(pdf(content, no_images, paper="a4"))).pages[0].mediabox
    letter = pypdf.PdfReader(io.BytesIO(pdf(content, no_images))).pages[0].mediabox
    assert (round(a4.width), round(a4.height)) == (595, 842)
    assert (round(letter.width), round(letter.height)) == (612, 792)


# -- limits ---------------------------------------------------------------------------------------


def test_rows_wider_than_the_header_are_refused() -> None:
    content = Content(blocks=blocks({"type": "table", "header": ["A"], "rows": [["1", "2"]]}))
    with pytest.raises(ContentError, match="row 1 has 2 cells but the header has 1"):
        check(content)


def test_unknown_block_kinds_are_refused() -> None:
    with pytest.raises(ValidationError):
        blocks({"type": "video", "text": "x"})


# -- the tools ------------------------------------------------------------------------------------


def test_create_writes_the_file_and_never_overwrites(docs: Documents, tmp_path: Path) -> None:
    content = Content(title="T", blocks=blocks(para("hello")))
    made = docs.create("work/t.docx", content, "letter")
    assert (made.path, made.format, made.location.endswith("Enzo/work/t.docx")) == (
        "work/t.docx",
        "Word",
        True,
    )
    assert made.outline == ["1. paragraph: hello"]
    before = (tmp_path / "Enzo/work/t.docx").read_bytes()
    with pytest.raises(FileToolError, match="already exists"):
        docs.create("work/t.docx", Content(blocks=blocks(para("other"))), "letter")
    assert (tmp_path / "Enzo/work/t.docx").read_bytes() == before


@pytest.mark.parametrize(
    ("path", "why"),
    [
        ("notes.txt", "must end in .docx"),
        ("notes.txt", "create_file"),
        ("../out.pdf", "leads outside"),
        (".enzo/x.pdf", "internal folder"),
        ("/abs/x.pdf", "not inside the workspace"),
    ],
)
def test_create_refuses_bad_places(docs: Documents, path: str, why: str) -> None:
    with pytest.raises(FileToolError, match=why):
        docs.create(path, Content(blocks=blocks(para("x"))), "letter")


def test_edit_by_number_keeps_the_previous_version(docs: Documents, tmp_path: Path) -> None:
    docs.create("r.docx", Content(blocks=blocks(para("one"), para("two"), para("three"))), "a4")
    made = docs.edit(
        "r.docx",
        [
            Edit(action="replace", block=1, blocks=blocks(para("ONE"))),
            Edit(action="delete", block=2),
            Edit(action="insert_after", block=3, blocks=blocks(para("four"))),
            Edit(action="insert_before", block=1, blocks=blocks(para("zero"))),
        ],
        "New title",
    )
    assert made.outline == [
        "1. paragraph: zero",
        "2. paragraph: ONE",
        "3. paragraph: three",
        "4. paragraph: four",
    ]
    doc = opened_word(tmp_path / "Enzo/r.docx")
    assert [p.text for p in doc.paragraphs] == ["New title", "zero", "ONE", "three", "four"]
    # The page size carries over, and the old file is kept for undo.
    assert round(doc.sections[0].page_width.mm) == 210
    history = list((tmp_path / "Enzo/.enzo/history").glob("r.docx.*"))
    assert len(history) == 1
    assert [p.text for p in docx.Document(str(history[0])).paragraphs] == ["one", "two", "three"]


@pytest.mark.parametrize("name", ["r.docx", "r.pdf"])
def test_a_private_document_stays_private_when_edited(
    docs: Documents, tmp_path: Path, name: str
) -> None:
    docs.create(name, Content(blocks=blocks(para("one"))), "a4")
    file = tmp_path / "Enzo" / name
    file.chmod(0o600)
    docs.edit(name, [Edit(action="replace", block=1, blocks=blocks(para("ONE")))], None)
    assert file.stat().st_mode & 0o777 == 0o600
    (previous,) = (tmp_path / "Enzo/.enzo/history").glob(f"{name}.*")
    assert previous.stat().st_mode & 0o777 == 0o600


def test_edit_refuses_a_document_changed_outside_enzo(docs: Documents, tmp_path: Path) -> None:
    docs.create("r.pdf", Content(blocks=blocks(para("one"))), "letter")
    path = tmp_path / "Enzo/r.pdf"
    path.write_bytes(path.read_bytes() + b"\n% saved by another app")
    with pytest.raises(FileToolError, match="changed outside Enzo"):
        docs.edit("r.pdf", [Edit(action="delete", block=1)], "x")
    assert path.read_bytes().endswith(b"another app")


def test_edit_refuses_a_document_enzo_did_not_make(docs: Documents, tmp_path: Path) -> None:
    (tmp_path / "Enzo").mkdir(parents=True)
    (tmp_path / "Enzo/theirs.docx").write_bytes(word(Content(blocks=blocks(para("x"))), no_images))
    with pytest.raises(FileToolError, match="not made by Enzo"):
        docs.outline("theirs.docx")


def test_edit_checks_numbers_and_empty_results(docs: Documents) -> None:
    docs.create("r.docx", Content(blocks=blocks(para("one"))), "letter")
    with pytest.raises(FileToolError, match="no block 2: the document has 1"):
        docs.edit("r.docx", [Edit(action="delete", block=2)], None)
    with pytest.raises(FileToolError, match="empty"):
        docs.edit("r.docx", [Edit(action="delete", block=1)], None)
    with pytest.raises(FileToolError, match="no blocks to add"):
        docs.edit("r.docx", [Edit(action="replace", block=1)], None)
    twice = [
        Edit(action="delete", block=1),
        Edit(action="replace", block=1, blocks=blocks(para("x"))),
    ]
    with pytest.raises(FileToolError, match="replaced or deleted twice"):
        docs.edit("r.docx", twice, None)
    with pytest.raises(FileToolError, match="nothing to change"):
        docs.edit("r.docx", [], None)


def test_export_markdown_to_pdf_and_word_with_a_folder_picture(
    docs: Documents, tmp_path: Path
) -> None:
    root = tmp_path / "Enzo"
    (root / "notes/pics").mkdir(parents=True)
    (root / "notes/pics/chart.png").write_bytes(screenshot(400, 200))
    (root / "notes/plan.md").write_text(MARKDOWN + "\n![The chart](pics/chart.png)\n")
    made = docs.export("notes/plan.md", "notes/plan.pdf", "letter")
    assert made.format == "PDF"
    text = pdf_text(root / "notes/plan.pdf")
    assert "Trip plan" in text
    assert "Fri Lake" in text
    assert "The chart" in text
    assert len(pypdf.PdfReader(str(root / "notes/plan.pdf")).pages[0].images) == 1
    docs.export("notes/plan.md", "notes/plan.docx", "letter")
    doc = opened_word(root / "notes/plan.docx")
    assert doc.paragraphs[0].text == "Trip plan"
    # The exported document can be edited like one Enzo made.
    assert (
        docs.outline("notes/plan.docx").outline[0]
        == "1. paragraph: We leave Friday. Back on Sunday."
    )


def test_export_refuses_what_is_not_markdown(docs: Documents, tmp_path: Path) -> None:
    (tmp_path / "Enzo").mkdir()
    (tmp_path / "Enzo/a.pdf").write_bytes(b"%PDF")
    with pytest.raises(FileToolError, match="not a Markdown file"):
        docs.export("a.pdf", "b.docx", "letter")
    with pytest.raises(FileToolError, match="not a file"):
        docs.export("missing.md", "b.docx", "letter")


def test_export_never_reads_a_picture_outside_the_folder(docs: Documents, tmp_path: Path) -> None:
    (tmp_path / "secret.png").write_bytes(screenshot(40, 40))
    (tmp_path / "Enzo").mkdir()
    (tmp_path / "Enzo/a.md").write_text("![x](../secret.png)\n")
    docs.export("a.md", "a.docx", "letter")
    doc = opened_word(tmp_path / "Enzo/a.docx")
    assert len(doc.inline_shapes) == 0


def test_source_is_private_and_holds_the_blocks(docs: Documents, tmp_path: Path) -> None:
    docs.create("a.docx", Content(blocks=blocks(para("x"))), "letter")
    meta = tmp_path / "Enzo/.enzo/documents/a.docx.json"
    assert meta.stat().st_mode & 0o777 == 0o600
    assert json.loads(meta.read_text())["content"]["blocks"] == [para("x")]


async def test_tools_deliver_the_file_and_say_steps_in_words(
    tmp_path: Path, images: ImageStore
) -> None:
    registry = ToolRegistry(office_tools(tmp_path / "Enzo", images))
    call = ToolCall(
        id="c1",
        name="create_document",
        arguments_json=json.dumps({"path": "out/memo.pdf", "blocks": [para("hi")]}),
    )
    outcome = await registry.execute(call)
    assert outcome.status == "ok", outcome.result.content
    assert registry.delivered(call) == "out/memo.pdf"
    assert registry.activity(call) == "Writing memo.pdf"
    assert "hi" in pdf_text(tmp_path / "Enzo/out/memo.pdf")
    bad = ToolCall(
        id="c2",
        name="create_document",
        arguments_json=json.dumps({"path": "Memory.docx", "blocks": [{"type": "nope"}]}),
    )
    assert (await registry.execute(bad)).status == "invalid_arguments"
