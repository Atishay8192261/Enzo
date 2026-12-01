"""Enzo's Markdown replies as Telegram's HTML (Formatting options, Bot API 10.5).

Telegram's HTML takes a few tags only (b, i, s, u, code, pre, a, blockquote); every other ``<``,
``>`` and ``&`` must be an entity. So the text is escaped first and only known Markdown becomes
tags: a reply can never smuggle markup, and anything unusual stays as plain words. Headings
become bold lines, lists keep their bullets, tables are kept in a fixed-width block.

A reply longer than one message (4096 characters) is cut between lines, never inside a tag:
each piece is converted on its own. If Telegram still refuses a piece, it is sent as plain text.
"""

import html
import re

#: Room for the tags a piece gains when converted (its source is cut shorter than the limit).
PIECE = 3500

_FENCE = re.compile(r"^\s*(```|~~~)\s*([\w+#.-]*)\s*$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_TABLE = re.compile(r"^\s*\|.*\|\s*$")

_CODE = re.compile(r"`([^`\n]+)`")
_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|__(?=\S)(.+?)(?<=\S)__")
_ITALIC = re.compile(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])|(?<![\w_])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w_])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_SAFE_LINK = re.compile(r"^(https?://|mailto:|tg://)", re.IGNORECASE)
_HOLD = "\x00{}\x00"


def to_html(markdown: str) -> str:
    """One piece of Markdown as Telegram HTML."""
    out: list[str] = []
    lines = markdown.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = _FENCE.match(line)
        if fence:
            body, i = _until_fence(lines, i + 1, fence.group(1))
            lang = fence.group(2)
            code = html.escape("\n".join(body), quote=False)
            out.append(
                f'<pre><code class="language-{html.escape(lang)}">{code}</code></pre>'
                if lang
                else f"<pre>{code}</pre>"
            )
            continue
        if _TABLE.match(line):
            rows = []
            while i < len(lines) and _TABLE.match(lines[i]):
                rows.append(lines[i].strip())
                i += 1
            out.append(f"<pre>{html.escape(chr(10).join(rows), quote=False)}</pre>")
            continue
        if _QUOTE.match(line):
            quoted = []
            while i < len(lines) and (m := _QUOTE.match(lines[i])):
                quoted.append(inline(m.group(1)))
                i += 1
            out.append(f"<blockquote>{chr(10).join(quoted)}</blockquote>")
            continue
        out.append(_line(line))
        i += 1
    return "\n".join(out).strip("\n")


def _until_fence(lines: list[str], start: int, mark: str) -> tuple[list[str], int]:
    body = []
    i = start
    while i < len(lines):
        if lines[i].strip().startswith(mark):
            return body, i + 1
        body.append(lines[i])
        i += 1
    return body, i  # an unclosed block runs to the end


def _line(line: str) -> str:
    if _RULE.match(line):
        return "———"
    if heading := _HEADING.match(line):
        return f"<b>{inline(heading.group(1))}</b>"
    if bullet := _BULLET.match(line):
        return f"{bullet.group(1)}• {inline(bullet.group(2))}"
    return inline(line)


def inline(text: str) -> str:
    """Escape, then turn inline Markdown into tags. Code spans are kept verbatim."""
    held: list[str] = []

    def hold(tag: str) -> str:
        held.append(tag)
        return _HOLD.format(len(held) - 1)

    text = _CODE.sub(lambda m: hold(f"<code>{html.escape(m.group(1), quote=False)}</code>"), text)

    def link(m: re.Match[str]) -> str:
        label, url = m.group(1), m.group(2)
        if not _SAFE_LINK.match(url):
            return hold(html.escape(m.group(0), quote=False))
        return hold(f'<a href="{html.escape(url, quote=True)}">{_styled(html.escape(label, quote=False))}</a>')

    text = _LINK.sub(link, text)
    text = _styled(html.escape(text.replace("\x00", ""), quote=False) if not held else _escape_outside(text))
    return re.sub("\x00(\\d+)\x00", lambda m: held[int(m.group(1))], text)


def _escape_outside(text: str) -> str:
    """Escape everything but the placeholders (they hold finished tags)."""
    parts = re.split("(\x00\\d+\x00)", text)
    return "".join(p if re.fullmatch("\x00\\d+\x00", p) else html.escape(p, quote=False) for p in parts)


def _styled(text: str) -> str:
    text = _BOLD.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", text)
    text = _STRIKE.sub(lambda m: f"<s>{m.group(1)}</s>", text)
    return _ITALIC.sub(lambda m: f"<i>{m.group(1) or m.group(2)}</i>", text)


def pieces(markdown: str, limit: int = PIECE) -> list[str]:
    """Cut a long reply into pieces of at most ``limit`` characters, between lines and outside
    code blocks where it can (a long code block is cut into several, each fenced again)."""
    text = markdown.strip()
    if len(text) <= limit:
        return [text] if text else []
    out: list[str] = []
    current: list[str] = []
    size = 0
    fence: str | None = None

    def flush() -> None:
        nonlocal current, size
        if current:
            if fence is not None:
                current.append("```")
            out.append("\n".join(current).strip("\n"))
        current = [f"```{fence}"] if fence is not None else []
        size = sum(len(c) + 1 for c in current)

    for raw in text.split("\n"):
        for line in _hard_wrap(raw, limit - 16):
            if size + len(line) + 1 > limit - 4:
                flush()
            current.append(line)
            size += len(line) + 1
            if m := _FENCE.match(line):
                fence = None if fence is not None else m.group(2)
    if current:
        out.append("\n".join(current).strip("\n"))
    return [p for p in out if p.strip()]


def _hard_wrap(line: str, width: int) -> list[str]:
    if len(line) <= width:
        return [line]
    return [line[i : i + width] for i in range(0, len(line), width)]


def plain(text: str, limit: int = 4000) -> str:
    """Plain text for a preview: the last ``limit`` characters (what is being written now)."""
    return text if len(text) <= limit else "…" + text[-(limit - 1) :]
