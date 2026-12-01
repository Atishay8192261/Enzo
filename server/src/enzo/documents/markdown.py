"""A Markdown file read into document blocks, to export it as Word or PDF.

CommonMark plus tables. Raw HTML stays text. The first heading, when it is the first thing in the
file and a top-level one, becomes the document's title. A list inside a list joins its parent
(one level: Word and PDF lists here are flat). An image on its own line is placed when it is a
picture in the user's Enzo folder (``picture`` decides); otherwise its words are kept.
"""

from collections.abc import Callable, Sequence
from functools import cache
from itertools import pairwise

from markdown_it import MarkdownIt
from markdown_it.token import Token

from enzo.documents.blocks import (
    MAX_BLOCKS,
    Block,
    Bullets,
    Code,
    Content,
    ContentError,
    Heading,
    Numbered,
    Paragraph,
    Picture,
    Quote,
    Table,
)

#: Finds a picture for ``![alt](src)``: the kept image, or None to keep the words instead.
type FindPicture = Callable[[str, str], Picture | None]


@cache
def _parser() -> MarkdownIt:
    return MarkdownIt("commonmark", {"html": False}).enable("table")


def read_markdown(text: str, picture: FindPicture | None = None) -> Content:
    """The blocks of a Markdown text. Raises ``ContentError`` when nothing is in it."""
    tokens = _parser().parse(text)
    blocks = _Reader(tokens, picture).blocks()
    title: str | None = None
    first = blocks[0] if blocks else None
    if isinstance(first, Heading) and first.level == 1:
        title = first.text
        blocks.pop(0)
    if not blocks:
        blocks = [Paragraph(type="paragraph", text="")] if title else []
    if not blocks:
        msg = "the file has no text to put in a document"
        raise ContentError(msg)
    if len(blocks) > MAX_BLOCKS:
        msg = f"the file has {len(blocks)} parts; the most a document takes is {MAX_BLOCKS}"
        raise ContentError(msg)
    return Content(title=title, blocks=blocks)


def _inline(token: Token) -> str:
    """An inline token's source with Markdown's soft line breaks as spaces (hard ones kept)."""
    lines = token.content.split("\n")
    out = lines[0]
    for before, line in pairwise(lines):
        hard = before.endswith("  ") or before.endswith("\\")
        out += ("\n" if hard else " ") + line
    return out


class _Reader:
    def __init__(self, tokens: Sequence[Token], picture: FindPicture | None) -> None:
        self.tokens = tokens
        self.picture = picture
        self.at = 0

    def blocks(self) -> list[Block]:
        out: list[Block] = []
        while self.at < len(self.tokens):
            out.extend(self._block())
        return out

    def _next(self) -> Token:
        token = self.tokens[self.at]
        self.at += 1
        return token

    def _until(self, closing: str) -> list[Token]:
        """The tokens up to (not including) the matching ``closing`` token, which is skipped."""
        depth = 0
        opening = closing.replace("_close", "_open")
        inner: list[Token] = []
        while self.at < len(self.tokens):
            token = self._next()
            if token.type == opening:
                depth += 1
            elif token.type == closing:
                if depth == 0:
                    return inner
                depth -= 1
            inner.append(token)
        return inner

    def _block(self) -> list[Block]:
        token = self._next()
        kind = token.type
        if kind == "heading_open":
            inner = self._until("heading_close")
            text = "".join(_inline(t) for t in inner if t.type == "inline").strip()
            level = min(int(token.tag[1]), 3)
            return [Heading(type="heading", text=text, level=level)] if text else []
        if kind == "paragraph_open":
            inner = self._until("paragraph_close")
            return self._paragraph(inner)
        return self._container(token)

    def _container(self, token: Token) -> list[Block]:
        kind = token.type
        if kind in ("bullet_list_open", "ordered_list_open"):
            inner = self._until(kind.replace("_open", "_close"))
            return _list(kind, _items(inner))
        if kind == "blockquote_open":
            inner = self._until("blockquote_close")
            text = "\n".join(_inline(t) for t in inner if t.type == "inline")
            return [Quote(type="quote", text=text)] if text else []
        if kind in ("fence", "code_block"):
            return [Code(type="code", text=token.content.rstrip("\n"))]
        if kind == "table_open":
            return [_table(self._until("table_close"))]
        return []  # a rule (---) or anything else: nothing to place

    def _paragraph(self, inner: Sequence[Token]) -> list[Block]:
        inline = next((t for t in inner if t.type == "inline"), None)
        if inline is None:
            return []
        children = [c for c in inline.children or [] if not (c.type == "text" and not c.content)]
        if len(children) == 1 and children[0].type == "image" and self.picture is not None:
            image = children[0]
            src = str(image.attrGet("src") or "")
            alt = "".join(c.content for c in image.children or [])
            found = self.picture(src, alt)
            if found is not None:
                return [found]
        text = _inline(inline)
        return [Paragraph(type="paragraph", text=text)] if text.strip() else []


def _list(kind: str, items: list[str]) -> list[Block]:
    if not items:
        return []
    if kind == "bullet_list_open":
        return [Bullets(type="bullets", items=items)]
    return [Numbered(type="numbered", items=items)]


def _items(tokens: Sequence[Token]) -> list[str]:
    """Each list item's text; items of a list inside it follow it in the same list."""
    return [_inline(t) for t in tokens if t.type == "inline" and t.content.strip()]


def _table(tokens: Sequence[Token]) -> Table:
    header: list[str] = []
    rows: list[list[str]] = []
    row: list[str] | None = None
    in_head = False
    for token in tokens:
        if token.type == "thead_open":
            in_head = True
        elif token.type == "thead_close":
            in_head = False
        elif token.type == "tr_open":
            row = []
        elif token.type == "inline" and row is not None:
            row.append(_inline(token))
        elif token.type == "tr_close" and row is not None:
            if in_head:
                header = row
            else:
                rows.append(row[: max(len(header), 1)])
            row = None
    return Table(type="table", header=header or [""], rows=rows)
