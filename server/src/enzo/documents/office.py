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
- **Decks** (ADR 0047): ``create_deck`` makes a PowerPoint (.pptx) from slides, ``edit_deck``
  changes slides by number the same way (versions kept, never a deck changed outside Enzo), and
  ``document_outline`` lists a deck's numbered slides.
- Each file goes with the reply (``Tool.delivers``, ADR 0038), in the user-visible folder from
  its first write (§11.2), written whole or not at all.
"""

import contextlib
import hashlib
import os
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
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
from enzo.documents.deck import MAX_SLIDES, Deck, Size, Slide, pptx
from enzo.documents.deck import check as check_deck
from enzo.documents.deck import outline as deck_outline
from enzo.documents.markdown import FindPicture, read_markdown
from enzo.documents.pdf import pdf
from enzo.documents.word import ImageBytes, word
from enzo.images.store import ImageError, ImageStore
from enzo.paths import shown
from enzo.tools.files import HIDDEN, FileToolError, Workspace
from enzo.tools.registry import Tool, tool

FORMATS = {".docx": "Word", ".pdf": "PDF"}
DECK = ".pptx"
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


class CreateDeckParams(_Params):
    path: str = Field(
        min_length=6,
        max_length=500,
        description="Where to save it in the Enzo folder, ending in .pptx, like talks/q3.pptx.",
    )
    title: str | None = Field(
        default=None, max_length=300, description="Makes a title slide first (slide 1)."
    )
    subtitle: str | None = Field(default=None, max_length=500)
    slides: list[Slide] = Field(min_length=1, max_length=MAX_SLIDES)
    size: Size = "16:9"


class SlideEdit(_Params):
    action: Literal["replace", "insert_before", "insert_after", "delete"]
    slide: int = Field(ge=1, description="The slide's number, as the outline shows it.")
    slides: list[Slide] = Field(
        default_factory=list, max_length=MAX_SLIDES, description="New slides (not for delete)."
    )


class EditDeckParams(_Params):
    path: str = Field(min_length=6, max_length=500, description="The deck to change.")
    edits: list[SlideEdit] = Field(
        default_factory=list,
        max_length=100,
        description="Changes, applied in order; slide numbers are those before any change.",
    )
    title: str | None = Field(
        default=None, max_length=300, description="A new title for the title slide, if any."
    )
    subtitle: str | None = Field(default=None, max_length=500, description="A new subtitle.")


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


class MadeDeck(BaseModel):
    path: str
    location: str
    slides: int
    #: Each slide, numbered as PowerPoint numbers it: edit by these numbers.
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
        description=(
            "The numbered blocks of a Word or PDF document Enzo made, or the numbered slides of "
            "a deck (.pptx) Enzo made, to edit it."
        ),
        activity=_words("Looking through"),
        untrusted_output=True,
        local_output=True,
        reads=True,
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

    @tool(
        name="create_deck",
        description=(
            "Make a PowerPoint deck (.pptx) in the user's Enzo folder from slides: each with a "
            "title and bullets or a short paragraph, an image Enzo keeps (by id, beside the text "
            "or on its own), or a simple table; speaker notes; section dividers. A title makes "
            "a title slide first. Text may use **bold**, *italic*, `code` and [links](https://"
            "...). Keep slides short: a few bullets each. Fails if the file exists. The file is "
            "attached to your reply."
        ),
        activity=_words("Making"),
        delivers=_path,
        timeout_s=TIMEOUT_S,
    )
    async def create_deck(p: CreateDeckParams) -> MadeDeck:
        deck = Deck(title=p.title, subtitle=p.subtitle, slides=p.slides, size=p.size)
        return docs.create_deck(p.path, deck)

    @tool(
        name="edit_deck",
        description=(
            "Change a deck Enzo made: replace, insert or delete slides by their number "
            "(document_outline lists them; with a title slide, that is slide 1), or give it a "
            "new title or subtitle. The previous version is kept. A deck changed outside Enzo "
            "cannot be edited: make a new one."
        ),
        activity=_words("Editing"),
        delivers=_path,
        timeout_s=TIMEOUT_S,
    )
    async def edit_deck(p: EditDeckParams) -> MadeDeck:
        return docs.edit_deck(p.path, p.edits, p.title, p.subtitle)

    return [
        create_document,
        edit_document,
        document_outline,
        export_document,
        create_deck,
        edit_deck,
    ]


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
        source = self._source(relative, path, _Source)
        changes = [Change(e.action, e.block, list(e.blocks)) for e in edits]
        blocks = _applied(list(source.content.blocks), changes)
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
        if relative.lower().endswith(DECK):
            path = self._deck_target(relative)
            deck = self._source(relative, path, _DeckSource).deck
            return Outline(path=relative, title=deck.title, outline=deck_outline(deck, 200))
        path = self._target(relative)
        source = self._source(relative, path, _Source)
        return Outline(
            path=relative, title=source.content.title, outline=outline(source.content, 200)
        )

    def create_deck(self, relative: str, deck: Deck) -> MadeDeck:
        path = self._deck_target(relative)
        if path.exists():
            msg = (
                f"{relative} already exists; pick another name, or change it with edit_deck if "
                "Enzo made it"
            )
            raise FileToolError(msg)
        return self._save_deck(path, deck)

    def edit_deck(
        self,
        relative: str,
        edits: list[SlideEdit],
        title: str | None,
        subtitle: str | None,
    ) -> MadeDeck:
        path = self._deck_target(relative)
        deck = self._source(relative, path, _DeckSource).deck
        if not edits and title is None and subtitle is None:
            msg = "nothing to change: give edits, a new title or a new subtitle"
            raise FileToolError(msg)
        first = deck.first
        changes: list[Change[Slide]] = []
        for e in edits:
            if deck.title and e.slide == 1:
                msg = "slide 1 is the title slide: change it with title and subtitle"
                raise FileToolError(msg)
            changes.append(Change(e.action, e.slide - first + 1, list(e.slides)))
        slides = _applied(list(deck.slides), changes, noun="slide", whole="deck", first=first)
        if not slides:
            msg = "that would leave the deck with no slides; delete the file instead"
            raise FileToolError(msg)
        try:
            changed = Deck(
                title=title if title is not None else deck.title,
                subtitle=subtitle if subtitle is not None else deck.subtitle,
                slides=slides,
                size=deck.size,
            )
        except ValidationError as exc:
            raise FileToolError(_plain(exc, "deck")) from None
        self._keep_previous(path)
        return self._save_deck(path, changed)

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
        _write(path, data, _mode(path))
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

    def _save_deck(self, path: Path, deck: Deck) -> MadeDeck:
        check_deck(deck)
        data = pptx(deck, self._image_bytes)
        path.parent.mkdir(parents=True, exist_ok=True)
        _write(path, data, _mode(path))
        record = _DeckSource(deck=deck, sha256=_digest(data), written=datetime.now(UTC))
        meta = self._meta(path)
        meta.parent.mkdir(parents=True, exist_ok=True)
        _write(meta, record.model_dump_json().encode(), 0o600)
        return MadeDeck(
            path=self._show(path),
            location=shown(path),
            slides=len(deck.slides) + (1 if deck.title else 0),
            outline=deck_outline(deck),
        )

    # -- where things are ---------------------------------------------------------------------

    def _target(self, relative: str) -> Path:
        path = self.workspace._writable(relative)
        if path.suffix.lower() not in FORMATS:
            msg = (
                f"{relative} must end in .docx (Word) or .pdf. A text file is made with "
                'create_file (toolbox "files").'
            )
            raise FileToolError(msg)
        return path

    def _deck_target(self, relative: str) -> Path:
        path = self.workspace._writable(relative)
        if path.suffix.lower() != DECK:
            msg = f"{relative} must end in .pptx"
            raise FileToolError(msg)
        return path

    def _meta(self, path: Path) -> Path:
        root = self.workspace.resolve(".", folder_ok=True)
        inside = path.relative_to(root)
        return root / HIDDEN / "documents" / inside.parent / f"{inside.name}.json"

    def _source[R: ("_Source", "_DeckSource")](self, relative: str, path: Path, kind: type[R]) -> R:
        if not path.is_file():
            msg = f"{relative} is not a file in the Enzo folder"
            raise FileToolError(msg)
        try:
            source = kind.model_validate_json(self._meta(path).read_bytes())
        except (OSError, ValidationError):
            make = "create_deck" if kind is _DeckSource else "create_document"
            msg = (
                f"{relative} was not made by Enzo, so Enzo cannot change it safely; make a new "
                f"one with {make} instead"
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
        _write(backup, path.read_bytes(), _mode(path))

    def _show(self, path: Path) -> str:
        return path.relative_to(self.workspace.resolve(".", folder_ok=True)).as_posix()


@dataclass(frozen=True, slots=True)
class Change[T]:
    """One edit: ``number`` is the place (from 1) in the list being changed."""

    action: Literal["replace", "insert_before", "insert_after", "delete"]
    number: int
    items: list[T]


def _applied[T](
    original: Sequence[T],
    edits: Sequence[Change[T]],
    *,
    noun: str = "block",
    whole: str = "document",
    first: int = 1,
) -> list[T]:
    """``edits`` applied to ``original``: every number means the item it had before any edit.
    ``first``: the number the user sees on the first item (a deck's title slide is slide 1).

    Around each item: what is inserted before it (in the order given), the item itself (or
    its replacement, or nothing), then what is inserted after it.
    """
    count = len(original)
    before: dict[int, list[T]] = {}
    after: dict[int, list[T]] = {}
    instead: dict[int, list[T]] = {}
    for change in edits:
        shown_as = change.number + first - 1
        if not 1 <= change.number <= count:
            if first == 1:
                msg = f"there is no {noun} {shown_as}: the {whole} has {count}"
            else:
                msg = (
                    f"there is no {noun} {shown_as}: the {whole}'s {noun}s are numbered "
                    f"{first} to {count + first - 1}"
                )
            raise FileToolError(msg)
        if change.action != "delete" and not change.items:
            msg = f"the {change.action} of {noun} {shown_as} has no {noun}s to add"
            raise FileToolError(msg)
        at = change.number - 1
        if change.action in ("replace", "delete"):
            if at in instead:
                msg = f"{noun} {shown_as} is replaced or deleted twice; change it once"
                raise FileToolError(msg)
            instead[at] = list(change.items) if change.action == "replace" else []
        else:
            side = before if change.action == "insert_before" else after
            side.setdefault(at, []).extend(change.items)
    out: list[T] = []
    for at, item in enumerate(original):
        out.extend(before.get(at, []))
        out.extend(instead.get(at, [item]))
        out.extend(after.get(at, []))
    return out


class _Source(BaseModel):
    """What Enzo keeps to edit a document again: its content and the file it wrote."""

    content: Content
    paper: Paper
    sha256: str
    written: datetime


class _DeckSource(BaseModel):
    """The same for a deck: its slides and the file Enzo wrote."""

    deck: Deck
    sha256: str
    written: datetime


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _plain(exc: ValidationError, what: str = "document") -> str:
    first = exc.errors()[0]
    where = ".".join(str(p) for p in first["loc"])
    return f"the changed {what} is not valid ({where}: {first['msg']})"


def _mode(path: Path) -> int:
    """Who may read the document: as it was, so a private one stays private when edited."""
    return path.stat().st_mode & 0o777 if path.exists() else 0o644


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
