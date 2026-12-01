"""The text of a document: PDF and Word (.docx) files, and the text kinds (spec §7.2.2 Documents).

- PDF: ``pypdf`` (pure Python, maintained; its own limits stop decompression bombs). A
  password-protected PDF is refused in plain words; a scanned one (pages without text) says so.
- Word: ``python-docx``: paragraphs and tables in document order, headings marked with ``#``.
  A .docx is a zip: its declared sizes are checked before it is opened (a zip bomb is refused).
- Markdown, text and CSV: as they are; a web page: its main text (``trafilatura``).

A document's text is outside content: the tools that return it fence it as untrusted (§12.4).
"""

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader
from pypdf.errors import PdfReadError

#: Larger files are not read (a 30 MB PDF is already hundreds of pages).
MAX_DOCUMENT_BYTES = 30_000_000
#: A .docx whose parts add up to more than this once unpacked is refused (a zip bomb).
MAX_UNPACKED_BYTES = 200_000_000
MAX_PAGES = 1_000

type DocumentKind = Literal["pdf", "docx", "text", "html"]

#: What each extension is read as.
READERS: dict[str, DocumentKind] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".md": "text",
    ".markdown": "text",
    ".txt": "text",
    ".csv": "text",
    ".tsv": "text",
    ".html": "html",
    ".htm": "html",
}


class DocumentError(Exception):
    """A document that cannot be read, in plain words."""


@dataclass(frozen=True, slots=True)
class DocumentText:
    #: Its own title (a PDF's or Word file's properties, a page's <title>), if it has one.
    title: str | None
    text: str
    #: PDF pages, or None.
    pages: int | None
    #: Pages that had no text (a scanned page is a picture of text).
    empty_pages: int = 0


def readable(path: Path) -> bool:
    return path.suffix.lower() in READERS


def document_text(path: Path) -> DocumentText:
    """The text of the document at ``path``. Raises ``DocumentError`` in plain words."""
    kind = READERS.get(path.suffix.lower())
    if kind is None:
        names = ", ".join(sorted(READERS))
        msg = f"{path.name} is not a document Enzo can read (it reads {names})"
        raise DocumentError(msg)
    try:
        size = path.stat().st_size
    except OSError as exc:
        msg = f"{path.name} could not be opened ({exc.strerror or type(exc).__name__})"
        raise DocumentError(msg) from exc
    if size > MAX_DOCUMENT_BYTES:
        msg = f"{path.name} is larger than {MAX_DOCUMENT_BYTES // 1_000_000} MB; it was not read"
        raise DocumentError(msg)
    data = path.read_bytes()
    if kind == "pdf":
        return pdf_text(data, path.name)
    if kind == "docx":
        return docx_text(data, path.name)
    if kind == "html":
        return _html_text(data, path.name)
    return DocumentText(title=None, text=data.decode("utf-8", errors="replace"), pages=None)


def pdf_text(data: bytes, name: str = "the PDF") -> DocumentText:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            msg = f"{name} is protected with a password; Enzo cannot read it"
            raise DocumentError(msg)
        pages = reader.pages
        count = len(pages)
        texts: list[str] = []
        empty = 0
        for page in list(pages)[:MAX_PAGES]:
            words = (page.extract_text() or "").strip()
            empty += not words
            texts.append(words)
        title = reader.metadata.title if reader.metadata else None
    except DocumentError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, OSError) as exc:
        msg = f"{name} is not a PDF Enzo can read ({type(exc).__name__})"
        raise DocumentError(msg) from exc
    if count and empty == min(count, MAX_PAGES):
        msg = (
            f"{name} has no text Enzo can read: its pages are pictures (a scan). "
            "Enzo cannot read scanned pages yet"
        )
        raise DocumentError(msg)
    body = "\n\n".join(f"[page {i + 1}]\n{t}" for i, t in enumerate(texts) if t)
    if count > MAX_PAGES:
        body += f"\n\n[only the first {MAX_PAGES} of {count} pages were read]"
    return DocumentText(title=_clean(title), text=body, pages=count, empty_pages=empty)


def docx_text(data: bytes, name: str = "the Word file") -> DocumentText:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as packed:
            unpacked = sum(i.file_size for i in packed.infolist())
        if unpacked > MAX_UNPACKED_BYTES:
            msg = f"{name} unpacks to more than {MAX_UNPACKED_BYTES // 1_000_000} MB; not read"
            raise DocumentError(msg)
        doc = Document(io.BytesIO(data))
        lines = [line for block in doc.iter_inner_content() for line in _block(block)]
        title = doc.core_properties.title
    except DocumentError:
        raise
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        msg = f"{name} is not a Word file Enzo can read ({type(exc).__name__})"
        raise DocumentError(msg) from exc
    return DocumentText(title=_clean(title), text="\n".join(lines).strip(), pages=None)


def _block(block: Paragraph | Table) -> list[str]:
    if isinstance(block, Paragraph):
        text = block.text.strip()
        if not text:
            return [""]
        style = (block.style.name if block.style is not None else "") or ""
        if style.startswith("Heading ") and style[8:].isdigit():
            return ["", f"{'#' * min(int(style[8:]), 6)} {text}"]
        if style == "Title":
            return [f"# {text}"]
        return [text]
    rows = [" | ".join(cell.text.strip() for cell in row.cells) for row in block.rows]
    return ["", *rows, ""]


def _html_text(data: bytes, name: str) -> DocumentText:
    from enzo.tools.web import WebToolError, main_text  # noqa: PLC0415 - trafilatura is slow to import

    try:
        title, text = main_text(f"file:///{name}", "text/html", data)
    except WebToolError as exc:
        msg = f"{name} has no readable text"
        raise DocumentError(msg) from exc
    return DocumentText(title=_clean(title), text=text, pages=None)


def _clean(title: str | None) -> str | None:
    words = " ".join((title or "").split())
    return words or None
