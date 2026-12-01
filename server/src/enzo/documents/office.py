"""Word and PDF documents Enzo makes and edits in the user's Enzo folder (spec §7.2.2; ADR 0044).

- **Create** from structured content (``create_document``): the brain sends headings,
  paragraphs, lists, tables, images by id, quotes, code and page breaks; the file's extension
  (.docx or .pdf) picks the format. It fails if the file exists: Enzo never overwrites a file.
- **Edit** by block number (``edit_document``): Enzo keeps each document's content in its hidden
  folder, next to a fingerprint of the file it wrote. An edit replaces, inserts or deletes blocks
  and makes the file again; the previous file is kept in ``.enzo/history`` first. A document
  changed outside Enzo (opened and saved in Word) or not made by Enzo is never rewritten: the
  user's own changes would be lost, so the brain is told to make a new version instead.
- **Export** a Markdown file in the folder (``export_document``) as .docx or .pdf.
- Each file goes with the reply (``Tool.delivers``, ADR 0038), in the user-visible folder from
  its first write (§11.2), written whole or not at all.
"""

import contextlib
import hashlib
import os
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from enzo.documents.blocks import (
    MAX_BLOCKS,
    Block,
    Content,
    ContentError,
    Picture,
    check,
    outline,
)
from enzo.documents.markdown import FindPicture, read_markdown
from enzo.documents.pdf import pdf
from enzo.documents.word import ImageBytes, word
from enzo.images.store import ImageError, ImageStore
from enzo.paths import shown
from enzo.tools.files import HIDDEN, FileToolError, Workspace
from enzo.tools.registry import Tool, tool

FORMATS = {".docx": "Word", ".pdf": "PDF"}
type Paper = Literal["letter", "a4"]
#: The longest Markdown file exported (about 500 pages of text).
MAX_MARKDOWN = 2_000_000
#: Rendering a long document with images can take a while.
TIMEOUT_S = 120.0

_PATH = Field(
    min_length=6,
    max_length=500,
    description="Where to save it in the Enzo folder, ending in .docx (Word) or .pdf, like "
    "reports/march.docx.",
)


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateDocParams(_Params):
    path: str = _PATH
    title: str | None = Field(default=None, max_length=300, description="Shown at the top.")
    blocks: list[Block] = Field(min_length=1, max_length=MAX_BLOCKS)
    paper: Paper = Field(default="letter", description="Page size: letter (US) or a4.")


class Edit(_Params):
    action: Literal["replace", "insert_before", "insert_after", "delete"]
    block: int = Field(ge=1, description="The block's number, as the outline shows it.")
    blocks: list[Block] = Field(
        default_factory=list, max_length=MAX_BLOCKS, description="New blocks (not for delete)."
    )


class EditDocParams(_Params):
    path: str = Field(min_length=6, max_length=500, description="The document to change.")
    edits: list[Edit] = Field(
        default_factory=list,
        max_length=100,
        description="Changes, applied in order; block numbers are those before any change.",
    )
    title: str | None = Field(default=None, max_length=300, description="A new title, if any.")


class OutlineParams(_Params):
    path: str = Field(min_length=6, max_length=500)


class ExportParams(_Params):
    source: str = Field(
        min_length=1, max_length=500, description="A Markdown file in the Enzo folder."
    )
    path: str = _PATH
    paper: Paper = "letter"


class Made(BaseModel):
    path: str
    location: str
    format: str
    blocks: int
    #: Each block, numbered: edit by these numbers.
    outline: list[str]


class Outline(BaseModel):
    path: str
    title: str | None
    outline: list[str]


class _Pathed(Protocol):
    @property
    def path(self) -> str: ...


def _path[P: _Pathed](p: P) -> str:
    return p.path


def _words[P: _Pathed](doing: str) -> Callable[[P], str]:
    """The step in plain words: "Writing march.docx"."""
    return lambda p: f"{doing} {PurePosixPath(p.path).name}"


def office_tools(root: Path, images: ImageStore) -> list[Tool[Any, Any]]:
    docs = Documents(root, images)

    @tool(
        name="create_document",
        description=(
            "Make a Word (.docx) or PDF document in the user's Enzo folder from structured "
            "content: headings, paragraphs, bullet and numbered lists, tables, images Enzo keeps "
            "(by id), quotes, code and page breaks. Text may use **bold**, *italic*, `code` and "
            "[links](https://...). Fails if the file exists. The file is attached to your reply."
        ),
        activity=_words("Writing"),
        delivers=_path,
        timeout_s=TIMEOUT_S,
    )
    async def create_document(p: CreateDocParams) -> Made:
        content = Content(title=p.title, blocks=p.blocks)
        return docs.create(p.path, content, p.paper)

    @tool(
        name="edit_document",
        description=(
            "Change a Word or PDF document Enzo made: replace, insert or delete blocks by their "
            "number (document_outline lists them), or give it a new title. The previous version "
            "is kept. A document changed outside Enzo cannot be edited: make a new one."
        ),
        activity=_words("Editing"),
        delivers=_path,
        timeout_s=TIMEOUT_S,
    )
    async def edit_document(p: EditDocParams) -> Made:
        return docs.edit(p.path, p.edits, p.title)

    @tool(
        name="document_outline",
        description="The numbered blocks of a Word or PDF document Enzo made, to edit it.",
        activity=_words("Looking through"),
        untrusted_output=True,
    )
    async def document_outline(p: OutlineParams) -> Outline:
        return docs.outline(p.path)

    @tool(
        name="export_document",
        description=(
            "Turn a Markdown file in the Enzo folder into a Word (.docx) or PDF document saved as "
            "path. The file is attached to your reply."
        ),
        activity=_words("Making"),
        delivers=_path,
        timeout_s=TIMEOUT_S,
    )
    async def export_document(p: ExportParams) -> Made:
        return docs.export(p.source, p.path, p.paper)

    return [create_document, edit_document, document_outline, export_document]


class Documents:
    def __init__(self, root: Path, images: ImageStore) -> None:
        self.workspace = Workspace(root)
        self.images = images

    # -- the three actions --------------------------------------------------------------------

    def create(self, relative: str, content: Content, paper: Paper) -> Made:
        path = self._target(relative)
        if path.exists():
            msg = (
                f"{relative} already exists; pick another name, or change it with edit_document "
                "if Enzo made it"
            )
            raise FileToolError(msg)
        return self._save(relative, path, content, paper)

    def edit(self, relative: str, edits: list[Edit], title: str | None) -> Made:
        path = self._target(relative)
        source = self._source(relative, path)
        blocks = _applied(list(source.content.blocks), edits)
        if not edits and title is None:
            msg = "nothing to change: give edits or a new title"
            raise FileToolError(msg)
        if not blocks:
            msg = "that would leave the document empty; delete the file instead"
            raise FileToolError(msg)
        try:
            content = Content(title=title or source.content.title, blocks=blocks)
        except ValidationError as exc:
            raise FileToolError(_plain(exc)) from None
        self._keep_previous(path)
        return self._save(relative, path, content, source.paper)

    def outline(self, relative: str) -> Outline:
        path = self._target(relative)
        source = self._source(relative, path)
        return Outline(
            path=relative, title=source.content.title, outline=outline(source.content, 200)
        )

    def export(self, source: str, relative: str, paper: Paper) -> Made:
        origin = self.workspace.resolve(source)
        if not origin.is_file():
            msg = f"{source} is not a file in the Enzo folder"
            raise FileToolError(msg)
        if origin.suffix.lower() not in (".md", ".markdown", ".txt"):
            msg = f"{source} is not a Markdown file (.md); only Markdown can be exported"
            raise FileToolError(msg)
        if origin.stat().st_size > MAX_MARKDOWN:
            msg = f"{source} is too long to export (over {MAX_MARKDOWN // 1_000_000} MB)"
            raise FileToolError(msg)
        try:
            text = origin.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            msg = f"{source} is not a text file"
            raise FileToolError(msg) from None
        content = read_markdown(text, self._picture(origin.parent))
        return self.create(relative, content, paper)

    # -- making the file ----------------------------------------------------------------------

    def _save(self, relative: str, path: Path, content: Content, paper: Paper) -> Made:
        check(content)
        kind = FORMATS[path.suffix.lower()]
        make = word if kind == "Word" else pdf
        data = make(content, self._image_bytes, paper=paper)
        path.parent.mkdir(parents=True, exist_ok=True)
        _write(path, data, 0o644)
        record = _Source(
            content=content, paper=paper, sha256=_digest(data), written=datetime.now(UTC)
        )
        meta = self._meta(path)
        meta.parent.mkdir(parents=True, exist_ok=True)
        _write(meta, record.model_dump_json().encode(), 0o600)
        return Made(
            path=self._show(path),
            location=shown(path),
            format=kind,
            blocks=len(content.blocks),
            outline=outline(content),
        )

    def _image_bytes(self, found: str) -> tuple[bytes, int, int] | None:
        stored = self.images.get(found)
        if stored is None:
            return None
        try:
            return self.images.read(stored), stored.width, stored.height
        except FileNotFoundError:
            return None

    def _picture(self, folder: Path) -> FindPicture:
        """``![alt](src)`` in an exported file: a picture in the Enzo folder, kept and placed."""

        def find(src: str, alt: str) -> Picture | None:
            if "://" in src or not src:
                return None
            try:
                where = self.workspace.resolve(
                    (folder / src)
                    .relative_to(self.workspace.resolve(".", folder_ok=True))
                    .as_posix()
                )
                data = where.read_bytes()
                kept = self.images.keep(data, source="file", name=where.name)
            except (FileToolError, OSError, ValueError, ImageError):
                return None
            return Picture(type="image", image=kept.id, caption=alt or None)

        return find

    # -- where things are ---------------------------------------------------------------------

    def _target(self, relative: str) -> Path:
        path = self.workspace._writable(relative)
        if path.suffix.lower() not in FORMATS:
            msg = f"{relative} must end in .docx (Word) or .pdf"
            raise FileToolError(msg)
        return path

    def _meta(self, path: Path) -> Path:
        root = self.workspace.resolve(".", folder_ok=True)
        inside = path.relative_to(root)
        return root / HIDDEN / "documents" / inside.parent / f"{inside.name}.json"

    def _source(self, relative: str, path: Path) -> "_Source":
        if not path.is_file():
            msg = f"{relative} is not a file in the Enzo folder"
            raise FileToolError(msg)
        try:
            source = _Source.model_validate_json(self._meta(path).read_bytes())
        except (OSError, ValidationError):
            msg = (
                f"{relative} was not made by Enzo, so Enzo cannot change it safely; make a new "
                "document with create_document instead"
            )
            raise FileToolError(msg) from None
        if _digest(path.read_bytes()) != source.sha256:
            msg = (
                f"{relative} was changed outside Enzo since Enzo made it; editing would lose "
                "those changes, so make a new document (a new name) instead"
            )
            raise FileToolError(msg)
        return source

    def _keep_previous(self, path: Path) -> None:
        root = self.workspace.resolve(".", folder_ok=True)
        inside = path.relative_to(root)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup = root / HIDDEN / "history" / inside.parent / f"{inside.name}.{stamp}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        _write(backup, path.read_bytes(), 0o644)

    def _show(self, path: Path) -> str:
        return path.relative_to(self.workspace.resolve(".", folder_ok=True)).as_posix()


def _applied(original: list[Block], edits: list[Edit]) -> list[Block]:
    """``edits`` applied to ``original``: every number means the block it had before any edit.

    Around each block: what is inserted before it (in the order given), the block itself (or
    its replacement, or nothing), then what is inserted after it.
    """
    count = len(original)
    before: dict[int, list[Block]] = {}
    after: dict[int, list[Block]] = {}
    instead: dict[int, list[Block]] = {}
    for change in edits:
        if change.block > count:
            msg = f"there is no block {change.block}: the document has {count}"
            raise FileToolError(msg)
        if change.action != "delete" and not change.blocks:
            msg = f"the {change.action} of block {change.block} has no blocks to add"
            raise FileToolError(msg)
        at = change.block - 1
        if change.action in ("replace", "delete"):
            if at in instead:
                msg = f"block {change.block} is replaced or deleted twice; change it once"
                raise FileToolError(msg)
            instead[at] = list(change.blocks) if change.action == "replace" else []
        else:
            side = before if change.action == "insert_before" else after
            side.setdefault(at, []).extend(change.blocks)
    out: list[Block] = []
    for at, block in enumerate(original):
        out.extend(before.get(at, []))
        out.extend(instead.get(at, [block]))
        out.extend(after.get(at, []))
    return out


class _Source(BaseModel):
    """What Enzo keeps to edit a document again: its content and the file it wrote."""

    content: Content
    paper: Paper
    sha256: str
    written: datetime


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _plain(exc: ValidationError) -> str:
    first = exc.errors()[0]
    where = ".".join(str(p) for p in first["loc"])
    return f"the changed document is not valid ({where}: {first['msg']})"


def _write(path: Path, data: bytes, mode: int) -> None:
    """Written whole or not at all: a crash never leaves half a document."""
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
        raise


__all__ = ["ContentError", "ImageBytes", "office_tools"]
