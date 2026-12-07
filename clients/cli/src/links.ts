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

// An address may hold balanced parentheses ("ThinkPad_X1_(series)"); a destination in <…> may
// hold anything but a line end, with Markdown escapes (deep research writes those, ADR 0066).
const TITLED =
  /\[((?:[^\]\\\n]|\\.)+)\]\((?:<((?:[^<>\n\\]|\\.)+)>|(https?:\/\/(?:[^\s()]|\([^\s()]*\))+))\)/g;
const ANGLE = /<(https?:\/\/[^\s<>]+)>/g;
const BARE = /(?<![(\w])https?:\/\/(?:[^\s|()`<>]|\([^\s|()`<>]*\))+/g;
const FENCE = /^\s*(`{3,}|~{3,})/;
// One pass, whole links first: a link's title may hold code; a code span alone is left as is.
const PIECE = new RegExp(`${TITLED.source}|\`[^\`]*\`|${ANGLE.source}|${BARE.source}`, "g");
const unescaped = (url: string) => url.replace(/\\([!-/:-@[-`{-~])/g, "$1");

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
  let fence: string | null = null;
  const flush = () => {
    if (listed.length > 0) out.push("", ...listed, "");
    listed = [];
  };
  const number = (url: string) => {
    n += 1;
    listed.push(`${n}. ${url}`);
    return `[${n}]`;
  };
  const links = (row: string) =>
    row.replace(PIECE, (whole, title?: string, angled?: string, plain?: string, auto?: string) => {
      const url = angled === undefined ? plain : unescaped(angled);
      if (title !== undefined && url !== undefined) {
        if (!/^https?:\/\//i.test(url)) return whole;
        return url.length >= LONG_URL ? `${title} ${number(url)}` : whole;
      }
      if (whole.startsWith("`")) return whole; // code
      const bare = auto ?? whole;
      return bare.length >= LONG_URL ? number(bare) : whole;
    });
  for (const line of markdown.split("\n")) {
    const mark = FENCE.exec(line)?.[1];
    if (mark && (fence === null || (mark[0] === fence[0] && mark.length >= fence.length))) {
      fence = fence === null ? mark : null;
    } else if (fence === null && line.trimStart().startsWith("|")) {
      out.push(links(line));
      continue;
    }
    flush();
    out.push(line);
  }
  flush();
  return out.join("\n");
}
