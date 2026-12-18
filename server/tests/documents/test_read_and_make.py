"""Reading PDFs and Word files; making sheets and web pages (spec §7.2.2 Documents, ADR 0042)."""

import csv
import io
from pathlib import Path

import pytest

from enzo.documents.make import PAGE_POLICY, page_images, sheet_csv, web_page
from enzo.documents.read import DocumentError, document_text
from tests.documents.samples import blank_pdf, docx, locked_pdf, pdf, zip_bomb_docx


def write(folder: Path, name: str, data: bytes) -> Path:
    path = folder / name
    path.write_bytes(data)
    return path


def test_a_pdf_is_read_page_by_page_with_its_title(tmp_path: Path) -> None:
    path = write(
        tmp_path, "lease.pdf", pdf(["Rent: 1200 a month", "Deposit (two months)"], "Lease")
    )
    doc = document_text(path)
    assert doc.title == "Lease"
    assert doc.pages == 2
    assert doc.empty_pages == 0
    assert doc.text == "[page 1]\nRent: 1200 a month\n\n[page 2]\nDeposit (two months)"


def test_a_scanned_pdf_says_it_has_no_text_instead_of_reading_nothing(tmp_path: Path) -> None:
    with pytest.raises(DocumentError, match="pictures"):
        document_text(write(tmp_path, "scan.pdf", blank_pdf()))


def test_a_password_protected_pdf_is_refused_in_plain_words(tmp_path: Path) -> None:
    with pytest.raises(DocumentError, match="protected with a password"):
        document_text(write(tmp_path, "locked.pdf", locked_pdf("private")))


def test_a_broken_pdf_is_refused_not_crashed(tmp_path: Path) -> None:
    with pytest.raises(DocumentError, match="not a PDF Enzo can read"):
        document_text(write(tmp_path, "broken.pdf", b"%PDF-1.4\nnot really"))


def test_a_word_file_keeps_its_order_headings_and_tables(tmp_path: Path) -> None:
    doc = document_text(write(tmp_path, "lease.docx", docx(title="Flat lease")))
    assert doc.title == "Flat lease"
    lines = [line for line in doc.text.splitlines() if line]
    assert lines == [
        "# Lease terms",
        "The rent is 1200 per month.",
        "Deposit | 2400",
        "Start | 1 Jan 2027",
        "## Pets",
        "No pets without written consent.",
    ]


def test_a_word_file_that_unpacks_to_too_much_is_refused_before_it_is_opened(
    tmp_path: Path,
) -> None:
    with pytest.raises(DocumentError, match="unpacks to more than"):
        document_text(write(tmp_path, "bomb.docx", zip_bomb_docx()))


def test_only_documents_are_read(tmp_path: Path) -> None:
    with pytest.raises(DocumentError, match="not a document"):
        document_text(write(tmp_path, "id_ed25519", b"-----BEGIN KEY-----"))


def test_a_sheet_never_runs_a_formula_from_its_cells() -> None:
    text = sheet_csv(
        ["Item", "Price", "Note"],
        [
            ["Kettle", 29.99, '=HYPERLINK("http://evil.example","x")'],
            ["Toaster", -5, "+1 extra"],
            ["Mug", "-3.5", "@SUM(A1)"],
            ["Plate", None, True],
            ["Short row"],
        ],
    )
    rows = list(csv.reader(io.StringIO(text)))
    assert rows == [
        ["Item", "Price", "Note"],
        ["Kettle", "29.99", '\'=HYPERLINK("http://evil.example","x")'],
        ["Toaster", "-5", "'+1 extra"],
        ["Mug", "-3.5", "'@SUM(A1)"],  # a number written as text stays a number
        ["Plate", "", "TRUE"],
        ["Short row", "", ""],
    ]


def test_a_web_page_has_no_scripts_and_only_safe_links() -> None:
    page = web_page(
        "Trip <plan>",
        "# Day 1\n\n<script>alert(1)</script>\n\n"
        "[ok](https://example.com) [bad](javascript:alert(1)) [file](file:///etc/passwd)\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n",
    )
    assert "<script" not in page
    assert "&lt;script&gt;" in page  # shown as text
    assert 'href="https://example.com"' in page
    assert "javascript:" not in page.replace("[bad](javascript:alert(1))", "")
    assert 'href="javascript' not in page
    assert 'href="file' not in page
    assert "<table>" in page
    assert f'content="{PAGE_POLICY}"' in page
    assert "script-src" not in PAGE_POLICY  # default-src 'none' forbids scripts
    assert "<title>Trip &lt;plan&gt;</title>" in page


def test_a_pages_pictures_are_every_web_address_it_loads_as_it_opens() -> None:
    markdown = (
        "Look ![a](https://a.example/1.png?d=x) and [a link](https://link.example) "
        "![inline](data:image/png;base64,AA) ![ref][r]\n\n[r]: https://ref.example/2.png\n\n"
        "- ![again](https://a.example/1.png?d=x)\n\n"
        "| cell |\n|---|\n| ![t](https://t.example/3) |\n\n"
        "[![inside a link](https://nest.example/4)](https://x.example) <img src=https://raw.example>"
    )
    assert page_images(markdown) == [
        "https://a.example/1.png?d=x",
        "https://ref.example/2.png",
        "https://t.example/3",
        "https://nest.example/4",
    ]
    # Raw HTML is shown as text: it loads nothing.
    assert "raw.example" not in "".join(page_images(markdown))
