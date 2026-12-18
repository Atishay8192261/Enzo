"""Sheets and web pages Enzo makes (spec §7.2.2 Documents, ADR 0042).

- A sheet is a CSV file: any spreadsheet app opens it. A cell that starts like a formula
  (``=``, ``+``, ``-``, ``@``) is written as text, so a value copied from a web page can never run
  as a formula when the user opens the sheet (CSV injection). Numbers stay numbers.
- A web page is one HTML file, from Markdown, with its style inside and no scripts: raw HTML in
  the Markdown is shown as text, links only go to web, mail and phone addresses, and the page's
  own Content-Security-Policy forbids scripts, frames, forms and outside styles. It opens
  offline, in any browser, the same way everywhere. Its pictures from the web load as it opens,
  so their addresses leave like a page Enzo reads (``page_images``): one Enzo made up after
  outside content, or one that carries a private detail, asks first (ADR 0104).
"""

import csv
import html
import io
import math
import re

from markdown_it import MarkdownIt

#: A cell that a spreadsheet app would run as a formula.
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_NUMBER = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")

type Cell = str | int | float | bool | None


def sheet_csv(columns: list[str], rows: list[list[Cell]]) -> str:
    """The CSV text of a sheet: a header row, then the rows (each padded to the header)."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow([_cell(c) for c in columns])
    for row in rows:
        cells = [_cell(c) for c in row]
        writer.writerow(cells + [""] * (len(columns) - len(cells)))
    return out.getvalue()


def _cell(value: Cell) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float):
        return "" if isinstance(value, float) and not math.isfinite(value) else str(value)
    text = value.replace("\r\n", "\n")
    if text.startswith(FORMULA_START) and not _NUMBER.match(text):
        return f"'{text}"  # shown as text, never run
    return text


#: What a page Enzo writes may load: its own style, and pictures from the web. No scripts.
PAGE_POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; img-src https: data:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

_STYLE = """
:root { color-scheme: light dark; --ink: #1d1d1f; --muted: #6e6e73; --line: #d2d2d7;
  --paper: #ffffff; --tint: #f5f5f7; --link: #0a66c2; }
@media (prefers-color-scheme: dark) { :root { --ink: #f5f5f7; --muted: #a1a1a6;
  --line: #3a3a3c; --paper: #161617; --tint: #1f1f21; --link: #6cb4ff; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink);
  font: 17px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
main { max-width: 720px; margin: 0 auto; padding: 48px 20px 64px; }
h1 { font-size: 2rem; line-height: 1.2; margin: 0 0 1rem; }
h2 { font-size: 1.4rem; margin: 2rem 0 .5rem; } h3 { font-size: 1.15rem; margin: 1.5rem 0 .4rem; }
a { color: var(--link); } img { max-width: 100%; height: auto; }
table { border-collapse: collapse; width: 100%; margin: 1rem 0; display: block; overflow-x: auto; }
th, td { border: 1px solid var(--line); padding: 6px 10px; text-align: left; vertical-align: top; }
th { background: var(--tint); }
code { background: var(--tint); padding: 1px 5px; border-radius: 4px; font-size: .9em; }
pre { background: var(--tint); padding: 12px 14px; border-radius: 8px; overflow-x: auto; }
pre code { background: none; padding: 0; }
blockquote { margin: 1rem 0; padding: 0 1rem; border-left: 3px solid var(--line);
  color: var(--muted); }
footer { margin-top: 3rem; color: var(--muted); font-size: .85rem; }
""".strip()

#: Links may go to these places only (markdown-it already refuses javascript: and the like).
_SAFE_LINK = re.compile(r"^(https?:|mailto:|tel:|#)", re.IGNORECASE)


def _markdown() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
    md.enable("table")
    md.enable("strikethrough")
    default = md.validateLink

    def safe(url: str) -> bool:
        return default(url) and bool(_SAFE_LINK.match(url.strip()))

    md.validateLink = safe  # type: ignore[method-assign]  # markdown-it's documented hook
    return md


def page_images(markdown: str) -> list[str]:
    """The web addresses a page made from ``markdown`` loads pictures from as it opens, in order.
    Each is as the page writes it (markdown-it's own form), so a check sees what the site gets."""
    found: list[str] = []
    for block in _markdown().parse(markdown):
        stack = list(block.children or ())
        while stack:
            token = stack.pop(0)
            src = token.attrGet("src") if token.type == "image" else None
            if isinstance(src, str) and src.lower().startswith(("http:", "https:")):
                found.append(src)
            stack[:0] = token.children or ()
    return list(dict.fromkeys(found))


def web_page(title: str, markdown: str) -> str:
    """One self-contained HTML page: ``title`` as its heading, ``markdown`` as its body."""
    body = _markdown().render(markdown)
    name = html.escape(" ".join(title.split()))
    return (
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{PAGE_POLICY}">\n'
        '<meta name="referrer" content="no-referrer">\n'
        '<meta name="generator" content="Enzo">\n'
        f"<title>{name}</title>\n<style>\n{_STYLE}\n</style>\n</head>\n<body>\n<main>\n"
        f"<h1>{name}</h1>\n{body}</main>\n</body>\n</html>\n"
    )
