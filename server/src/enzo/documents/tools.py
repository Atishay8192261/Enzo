"""Document tools (spec §7.2.2 Documents, ADR 0042), in the "documents" toolbox (ADR 0040).

- ``read_document``: a PDF, Word file or text document. One in the Enzo folder (one the user
  dropped in lands in ``Documents/``) is read at once; one elsewhere on the computer only after
  the user approves that exact file. Only document types are read, so a path to anything else
  (a key file, a database) is refused whatever it is called. The text is outside content,
  fenced as untrusted (§12.4).
- ``create_sheet``: a CSV sheet; ``create_web_page``: one safe HTML page. Both are written in
  the Enzo folder from the first write and go with the reply (ADR 0038), so they also join the
  Library.
- ``keep_in_library``: the user asks to keep a file that Enzo did not make.
"""

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from enzo.documents.make import Cell, page_images, sheet_csv, web_page
from enzo.documents.read import READERS, DocumentError, document_text
from enzo.images.store import SUFFIXES
from enzo.library import Library
from enzo.paths import shown
from enzo.tools.files import A_PICTURE, FileToolError, Workspace
from enzo.tools.registry import Outgoing, Prepared, SessionRule, Tool, plain_words, tool
from enzo.tools.web import address_words

MAX_COLUMNS = 50
MAX_ROWS = 5_000


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadDocumentParams(_Params):
    path: str = Field(
        min_length=1,
        max_length=1000,
        description=(
            "The document: a path in the Enzo folder (Documents/lease.pdf), or a full path "
            "elsewhere on this computer (~/Downloads/lease.pdf), which the user approves first."
        ),
    )
    max_chars: int = Field(
        default=30_000,
        ge=500,
        le=1_000_000,
        description="Longest text returned. A longer one is kept whole: you get its start and "
        "an id to read on.",
    )


class DocumentOut(BaseModel):
    location: str
    #: Enzo made or changed it: its words may be Enzo's own (ADR 0104).
    made_by_enzo: bool = False
    title: str | None
    pages: int | None
    text: str
    truncated: bool
    #: Something the user should know: scanned pages without text.
    note: str | None


class SheetParams(_Params):
    path: str = Field(
        min_length=5,
        max_length=500,
        pattern=r"(?i)^[^~/].*\.csv$",
        description="Where to save it in the Enzo folder, ending in .csv: trips/budget.csv.",
    )
    columns: list[str] = Field(
        min_length=1,
        max_length=MAX_COLUMNS,
        description="The header row: one name per column.",
    )
    rows: list[list[Cell]] = Field(
        max_length=MAX_ROWS,
        description="The rows, each a list of cells in column order (text, numbers, true/false "
        "or null for empty). Numbers as numbers, not text.",
    )


class WebPageParams(_Params):
    path: str = Field(
        min_length=6,
        max_length=500,
        pattern=r"(?i)^[^~/].*\.html$",
        description="Where to save it in the Enzo folder, ending in .html: trips/lisbon.html.",
    )
    title: str = Field(min_length=1, max_length=200, description="The page's title and heading.")
    markdown: str = Field(
        min_length=1,
        max_length=500_000,
        description="The page's body in Markdown: headings, lists, tables, links, images by "
        "https address. Raw HTML is shown as text; there are no scripts.",
    )


class Made(BaseModel):
    path: str
    location: str
    bytes: int


class KeepParams(_Params):
    path: str = Field(
        min_length=1, max_length=500, description="The file in the Enzo folder: notes/lease.pdf."
    )


class Kept(BaseModel):
    title: str
    kind: str
    location: str


def document_tools(
    workspace: Path,
    library: Library | None,
    *,
    private: Sequence[Path] = (),
    outside_ok: bool = True,
) -> list[Tool[Any, Any]]:
    """``private``: Enzo's own folders (settings, the user's playbooks): never read (ADR 0050).
    ``outside_ok``: a document elsewhere on the computer may be read once the user approves it.
    Off in the hosted demo, where the one who approves is a visitor, not the computer's owner."""
    files = Workspace(workspace)

    async def ask_outside(p: ReadDocumentParams) -> Prepared[ReadDocumentParams]:
        """Inside the Enzo folder: no question. Elsewhere: the exact file, approved first."""
        real, inside = _locate(files, p.path, private, outside_ok=outside_ok)
        if inside:
            return Prepared(p)
        pinned = p.model_copy(update={"path": str(real)})
        # More documents from the same folder are one kind (ADR 0049).
        rule = SessionRule(f"read\n{real.parent}", f"reading documents in {shown(real.parent)}")
        return Prepared(
            pinned, ask=True, summary=f"Read {shown(real)} from your computer", session=rule
        )

    @tool(
        name="read_document",
        description=(
            "Read a PDF, Word (.docx), PowerPoint (.pptx) or text document (Markdown, text, CSV, "
            "a saved web page). "
            "A document the user dropped in is in the Enzo folder under Documents/. A file "
            "elsewhere on the computer is read once the user approves it."
        ),
        untrusted_output=True,
        local_output=True,
        timeout_s=60,
        activity=_reading,
        summary=_read_summary,
        prepare=ask_outside,
        reads=True,
    )
    async def read_document(p: ReadDocumentParams) -> DocumentOut:
        real, _ = _locate(files, p.path, private, outside_ok=outside_ok)
        try:
            doc = await asyncio.to_thread(document_text, real)
        except DocumentError as exc:
            raise FileToolError(str(exc)) from exc
        note = (
            f"{doc.empty_pages} of {doc.pages} pages have no text (scanned pictures): what they "
            "show was not read"
            if doc.empty_pages and doc.pages
            else None
        )
        return DocumentOut(
            location=shown(real),
            made_by_enzo=files.enzo_wrote(real),
            title=doc.title,
            pages=doc.pages,
            text=doc.text[: p.max_chars],
            truncated=len(doc.text) > p.max_chars,
            note=note,
        )

    @tool(
        name="create_sheet",
        description=(
            "Make a sheet (a CSV file any spreadsheet app opens) in the Enzo folder: a table of "
            "prices, a budget, a comparison. It goes with your reply. Fails if the file exists."
        ),
        activity=_making_sheet,
        delivers=_sheet_path,
    )
    async def create_sheet(p: SheetParams) -> Made:
        wide = next((i for i, r in enumerate(p.rows) if len(r) > len(p.columns)), None)
        if wide is not None:
            msg = f"row {wide + 1} has more cells than there are columns ({len(p.columns)})"
            raise FileToolError(msg)
        return _made(files, p.path, sheet_csv(p.columns, p.rows))

    @tool(
        name="create_web_page",
        description=(
            "Make a web page (one HTML file that opens in any browser, offline) in the Enzo "
            "folder from Markdown: a trip plan, a guide, a summary to share. It goes with your "
            "reply. Fails if the file exists."
        ),
        activity=_making_page,
        delivers=_page_path,
        summary=_page_summary,
        # Its pictures from the web load as the page opens: an address Enzo made up after
        # outside content asks first, as does one that carries a private detail (ADR 0104).
        address=_page_images,
        outbound=_page_sends,
    )
    async def create_web_page(p: WebPageParams) -> Made:
        return _made(files, p.path, web_page(p.title, p.markdown))

    tools: list[Tool[Any, Any]] = [read_document, create_sheet, create_web_page]
    if library is not None:

        @tool(
            name="keep_in_library",
            description=(
                "Keep a file from the Enzo folder in the user's Library, when they ask to keep "
                "it. Files you make are kept there by themselves."
            ),
            activity=_keeping,
        )
        async def keep_in_library(p: KeepParams) -> Kept:
            item = await library.keep(p.path, origin="marked")
            return Kept(title=item.title, kind=item.kind, location=item.location)

        tools.append(keep_in_library)
    return tools


def _reading(p: ReadDocumentParams) -> str:
    return f"Reading {_name(p.path)}"


def _read_summary(p: ReadDocumentParams) -> str:
    return f"Read {plain_words(p.path, 200)} from your computer"


def _making_sheet(p: SheetParams) -> str:
    return f"Making the sheet {_name(p.path)}"


def _sheet_path(p: SheetParams) -> str:
    return p.path


def _making_page(p: WebPageParams) -> str:
    return f"Making the page {_name(p.path)}"


def _page_path(p: WebPageParams) -> str:
    return p.path


def _page_images(p: WebPageParams) -> list[str]:
    return page_images(p.markdown)


def _page_sends(p: WebPageParams) -> list[Outgoing]:
    """What the page tells the sites its pictures come from: each address's path and query."""
    return [Outgoing(address_words(url), "address") for url in page_images(p.markdown)]


def _page_summary(p: WebPageParams) -> str:
    sites = list(dict.fromkeys(urlsplit(u).hostname or u for u in page_images(p.markdown)))
    where = f", with pictures from {', '.join(sites)}" if sites else ""
    return plain_words(f"Make the page {_name(p.path)}{where}", 200)


def _keeping(p: KeepParams) -> str:
    return f"Keeping {_name(p.path)} in your Library"


def _locate(
    files: Workspace, path: str, private: Sequence[Path] = (), *, outside_ok: bool = True
) -> tuple[Path, bool]:
    """The real file, and whether it is inside the Enzo folder. A file elsewhere must be a
    document type: nothing else is ever read from outside (and nothing at all when not
    ``outside_ok``)."""
    if not (Path(path).is_absolute() or path.startswith("~")):
        real = files.resolve(path)
        inside = True
    else:
        real = Path(path).expanduser().resolve()
        root = files.resolve(".", folder_ok=True)
        inside = real.is_relative_to(root)
        if inside:  # the same rules as a path inside: never Enzo's own hidden folder
            real = files.resolve(real.relative_to(root).as_posix())
        elif not outside_ok:
            # The same answer whatever is there, so nothing outside can be guessed at.
            msg = "only documents in the Enzo folder can be read here"
            raise FileToolError(msg)
    if any(_within(real, folder) for folder in private):
        msg = f"{shown(real)} is in Enzo's own settings folder; Enzo never reads it"
        raise FileToolError(msg)
    if real.suffix.lower() in SUFFIXES:
        raise FileToolError(f"{real.name} {A_PICTURE}")
    if real.suffix.lower() not in READERS:
        kinds = ", ".join(sorted(READERS))
        msg = f"{real.name} is not a document Enzo reads ({kinds})"
        raise FileToolError(msg)
    if not real.is_file():
        msg = f"there is no file at {shown(real)}"
        raise FileToolError(msg)
    return real, inside


def _made(files: Workspace, path: str, content: str) -> Made:
    written = files.create(path, content)
    real = files.resolve(written.path)
    return Made(path=written.path, location=written.location, bytes=real.stat().st_size)


def _name(path: str) -> str:
    return plain_words(path.replace("\\", "/").rsplit("/", 1)[-1], 60) or "a document"


def _within(path: Path, folder: Path) -> bool:
    """Inside ``folder`` (as its real path, and by case, as macOS compares names)."""
    real = folder.expanduser().resolve()
    return (
        path == real
        or path.is_relative_to(real)
        or (str(path).casefold().startswith(str(real).casefold() + "/"))
    )
