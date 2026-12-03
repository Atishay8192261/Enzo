import type { MarkdownInlineContext, MarkdownInlineSpan } from "@opentui/core";

/** A URL at least this long goes on its own line; a shorter one rarely meets a line's end. */
export const LONG_URL = 30;

/**
 * Puts each long URL in a reply on a line of its own (#56). In the middle of a sentence, the
 * terminal app wraps it at a "-" or "/", and a terminal can then neither click nor copy it
 * whole (macOS Terminal.app has no OSC 8 links). A link with a title keeps its title; the
 * brackets around its address go, since the line break already sets it apart.
 */
export function urlsOnTheirOwnLines(
  spans: MarkdownInlineSpan[],
  context?: Pick<MarkdownInlineContext, "tableCell">,
): MarkdownInlineSpan[] {
  if (context?.tableCell) return spans; // a table cell has no room for lines of its own
  const isUrl = (span: MarkdownInlineSpan | undefined) =>
    span?.link !== undefined && span.text === span.link.url && span.text.length >= LONG_URL;
  const out: MarkdownInlineSpan[] = [];
  let breakNext = false;
  spans.forEach((span, i) => {
    const bracket =
      span.link !== undefined &&
      ((span.text === "(" && isUrl(spans[i + 1])) || (span.text === ")" && isUrl(spans[i - 1])));
    if (bracket) return;
    if (isUrl(span)) {
      // End the line before it, without the space that led up to it.
      const last = out.at(-1);
      if (last) out[out.length - 1] = { ...last, text: `${last.text.trimEnd()}\n` };
      out.push(span);
      breakNext = true;
      return;
    }
    if (!breakNext) {
      out.push(span);
      return;
    }
    const text = span.text.trimStart();
    if (!text) return; // only the space after the URL
    out.push({ ...span, text: `\n${text}` });
    breakNext = false;
  });
  return out;
}

const TITLED = /\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g;
const BARE = /(?<![(\w])https?:\/\/[^\s|)]+/g;

/**
 * Moves long links out of table rows (#93): a table cell has no room for a line of its own, so a
 * long address wraps mid-link there and can be neither clicked nor copied. In the row, a titled
 * link keeps its title and gets a number ("hp.com/laptops [1]"); a bare address becomes the
 * number. Under the table, each number is listed with its whole address, one per line.
 */
export function linksOutOfTables(markdown: string): string {
  const out: string[] = [];
  let listed: string[] = [];
  let n = 0;
  let fenced = false;
  const flush = () => {
    if (listed.length > 0) out.push("", ...listed, "");
    listed = [];
  };
  const number = (url: string) => {
    n += 1;
    listed.push(`${n}. ${url}`);
    return `[${n}]`;
  };
  for (const line of markdown.split("\n")) {
    if (line.trimStart().startsWith("```")) fenced = !fenced;
    if (fenced || !line.trimStart().startsWith("|")) {
      flush();
      out.push(line);
      continue;
    }
    out.push(
      line
        .replace(TITLED, (whole, title: string, url: string) =>
          url.length >= LONG_URL ? `${title} ${number(url)}` : whole,
        )
        .replace(BARE, (url) => (url.length >= LONG_URL ? number(url) : url)),
    );
  }
  flush();
  return out.join("\n");
}
