import type { ChatItem } from "@enzo/chat";
import { stepLine } from "@enzo/chat";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Markdown } from "./Markdown.tsx";
import { Icon } from "./Shell.tsx";

/** A reply longer than this many words shows as a report card (the reader opens it). */
export const REPORT_WORDS = 400;
/** Runs of finished tool steps this long fold into one quiet "Used N tools" caption. */
export const FOLD_STEPS = 4;
export const LONG_PRESS_MS = 500;
const QUOTE_CHARS = 160;

export const wordCount = (text: string): number => text.split(/\s+/).filter(Boolean).length;

/** A reply's title for its report card: the first heading, else its first line. */
export function reportTitle(text: string): string {
  const line =
    text.split("\n").find((l) => /^#{1,6}\s+\S/.test(l)) ?? text.split("\n").find((l) => l.trim());
  return (
    (line ?? "")
      .replace(/^#{1,6}\s+/, "")
      .replace(/[*_`>#]/g, "")
      .trim() || "Report"
  );
}

/** The first lines of a report without the markup, for the card. */
export function reportLines(text: string): string {
  const title = reportTitle(text);
  return text
    .split("\n")
    .map((l) =>
      l
        .replace(/^#{1,6}\s+/, "")
        .replace(/^\s*[-*]\s+/, "• ")
        .replace(/[*_`]/g, "")
        .trim(),
    )
    .filter((l) => l && l !== title)
    .slice(0, 8)
    .join("\n");
}

/** A reply put as a quote in front of what the user writes (the gateway has no reply field). */
export function withQuote(quote: string | null, text: string): string {
  if (!quote) return text;
  const short = quote.replace(/\s+/g, " ").trim();
  const clipped = short.length > QUOTE_CHARS ? `${short.slice(0, QUOTE_CHARS - 1)}…` : short;
  return `> ${clipped}\n\n${text}`;
}

/** The quote a sent message carries, and the words after it. */
export function splitQuote(text: string): { quote: string | null; rest: string } {
  const m = /^> (.+)\n\n([\s\S]*)$/.exec(text);
  return m ? { quote: m[1] ?? null, rest: m[2] ?? "" } : { quote: null, rest: text };
}

/** A table block (a header row, then the `---` row) is cut out of a reply, to be its own card. */
function isTable(block: string): boolean {
  const lines = block.split("\n");
  return (
    lines.length >= 2 &&
    (lines[0] ?? "").includes("|") &&
    /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[1] ?? "")
  );
}

export type Segment = { kind: "text" | "table"; text: string };

/** A reply cut into its text and its tables, in order. */
export function segments(text: string): Segment[] {
  const out: Segment[] = [];
  let fence: string | null = null;
  let current: string[] = [];
  const flush = () => {
    const block = current.join("\n").trim();
    current = [];
    if (!block) return;
    const kind = isTable(block) ? "table" : "text";
    const last = out.at(-1);
    if (kind === "text" && last?.kind === "text") last.text += `\n\n${block}`;
    else out.push({ kind, text: block });
  };
  for (const line of text.split("\n")) {
    const opener = /^ {0,3}(`{3,}|~{3,})/.exec(line)?.[1];
    if (fence === null && opener) fence = opener;
    else if (fence !== null && opener?.startsWith(fence) && line.trim() === opener) fence = null;
    if (fence === null && line.trim() === "") flush();
    else current.push(line);
  }
  flush();
  return out;
}

/** Escape closes; focus goes back to what had it when this opened. */
export function useDismiss(onClose: () => void) {
  const [opener] = useState(() => document.activeElement);
  const latest = useRef(onClose);
  latest.current = onClose;
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") latest.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [opener]);
}

/** What a bubble's menu needs: the words, where it was, and a copy of it to show lifted. */
export interface MenuTarget {
  text: string;
  rect: { left: number; top: number; width: number; height: number };
  side: "left" | "right";
  node: ReactNode;
}

export async function copyText(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // No clipboard (an insecure page or a denied permission): nothing to do
  }
}

const hour = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/**
 * One bubble. Right-click, long-press or the menu key opens Copy and Reply; the time shows
 * beside it on hover.
 */
export function Bubble({
  side,
  text,
  time,
  tail = false,
  card = false,
  onMenu,
  children,
}: {
  side: "left" | "right";
  /** What Copy and Reply take. */
  text: string;
  time?: string | undefined;
  /** A short comment under a table: it overlaps the table's bottom-left corner. */
  tail?: boolean;
  /** A table: its own glass card, not a bubble. */
  card?: boolean;
  onMenu: (target: MenuTarget) => void;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const press = useRef<ReturnType<typeof setTimeout> | null>(null);
  const open = () => {
    const r = box.current?.getBoundingClientRect();
    if (!r) return;
    box.current?.focus(); // Escape gives the focus back here
    onMenu({
      text,
      side,
      node: children,
      rect: { left: r.left, top: r.top, width: r.width, height: r.height },
    });
  };
  const cancel = () => {
    if (press.current) clearTimeout(press.current);
    press.current = null;
  };
  return (
    <div className={`bubble-row ${side}`}>
      <article
        ref={box}
        className={["bubble", card && "table-card", tail && "tail"].filter(Boolean).join(" ")}
        // biome-ignore lint/a11y/noNoninteractiveTabindex: a bubble is text; keyboard focus reaches its menu
        tabIndex={0}
        aria-label={side === "right" ? "Your message" : "Enzo's message"}
        aria-haspopup="menu"
        onContextMenu={(e) => {
          e.preventDefault();
          open();
        }}
        onKeyDown={(e) => {
          if (e.key === "ContextMenu" || (e.key === "F10" && e.shiftKey)) {
            e.preventDefault();
            open();
          }
        }}
        onPointerDown={(e) => {
          if (e.pointerType !== "touch") return;
          cancel();
          press.current = setTimeout(open, LONG_PRESS_MS);
        }}
        onPointerUp={cancel}
        onPointerMove={cancel}
        onPointerCancel={cancel}
      >
        {children}
      </article>
      {time && <time className="when">{hour(time)}</time>}
    </div>
  );
}

/** The menu over a dimmed, blurred thread: the bubble lifted, with Copy and Reply beside it. */
export function MessageMenu({
  target,
  onCopy,
  onReply,
  onClose,
}: {
  target: MenuTarget;
  onCopy: () => void;
  onReply: () => void;
  onClose: () => void;
}) {
  useDismiss(onClose);
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => first.current?.focus(), []);
  const { rect, side } = target;
  const below = rect.top + Math.min(rect.height, 320) + 8;
  return createPortal(
    <div className="menu-layer">
      <button
        type="button"
        className="thread-scrim"
        aria-label="Close the menu"
        tabIndex={-1}
        onClick={onClose}
      />
      <div
        className={`bubble lifted ${side}`}
        aria-hidden="true"
        style={{ left: rect.left, top: rect.top, width: rect.width }}
      >
        {target.node}
      </div>
      <fieldset
        className="menu bubble-menu"
        aria-label="Message menu"
        style={{
          top: Math.min(below, window.innerHeight - 120),
          [side]: side === "left" ? rect.left : window.innerWidth - rect.left - rect.width,
        }}
      >
        <button ref={first} type="button" className="item" onClick={onCopy}>
          Copy
        </button>
        <button type="button" className="item" onClick={onReply}>
          Reply
        </button>
      </fieldset>
    </div>,
    document.body,
  );
}

/** A finished step: a solid pill, the check in `--good`. */
export function StepPill({ item }: { item: ChatItem }) {
  const status = item.status ?? "ok";
  if (status === "running")
    return (
      <span className="pill-step running" role="status">
        <span className="sweep">{stepLine(item)}</span>
      </span>
    );
  return (
    <span className={`pill-step ${status}`}>
      <span className="mark" aria-hidden="true">
        {status === "ok" ? "✓" : status === "failed" ? "✗" : status === "stopped" ? "■" : "–"}
      </span>{" "}
      <span className="line">{stepLine(item)}</span>
    </span>
  );
}

/** "● Needs you": an approval waits; the pill scrolls to its card. */
export function NeedsYou({ onClick }: { onClick: () => void }) {
  return (
    <button type="button" className="pill-step needs" onClick={onClick}>
      <span className="dot" aria-hidden="true" /> Needs you
    </button>
  );
}

/** A long reply as a card: title, first lines, a fade. Click opens the reader. */
export function ReportCard({ text, onOpen }: { text: string; onOpen: () => void }) {
  const title = reportTitle(text);
  return (
    <button
      type="button"
      className="report"
      aria-label={`Open the report: ${title}`}
      onClick={(e) => {
        e.currentTarget.focus(); // the reader gives it back on close
        onOpen();
      }}
    >
      <span className="report-title">{title}</span>
      <span className="report-lines">{reportLines(text)}</span>
      <span className="report-fade" aria-hidden="true" />
    </button>
  );
}

/** A report's words without the line its title came from (the reader shows the title on top). */
export function withoutTitle(text: string): string {
  const lines = text.split("\n");
  const at = lines.findIndex((l) => /^#{1,6}\s+\S/.test(l));
  const i = at >= 0 ? at : lines.findIndex((l) => l.trim());
  return i < 0 ? text : [...lines.slice(0, i), ...lines.slice(i + 1)].join("\n").trim();
}

/** A full-window layer over the dimmed thread: Escape and the scrim close it. */
function Layer({
  label,
  className,
  onClose,
  children,
}: {
  label: string;
  className: string;
  onClose: () => void;
  children: ReactNode;
}) {
  useDismiss(onClose);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.querySelector<HTMLElement>("button")?.focus();
  }, []);
  return createPortal(
    <div
      ref={box}
      className={`layer ${className}`}
      role="dialog"
      aria-modal="true"
      aria-label={label}
    >
      <button
        type="button"
        className="thread-scrim"
        aria-label={`Close ${label.toLowerCase()}`}
        tabIndex={-1}
        onClick={onClose}
      />
      {children}
    </div>,
    document.body,
  );
}

/** The reader: a centered page, "Summary" on top, collapse at the left, `•••` at the right. */
export function Reader({
  text,
  onClose,
  onReply,
}: {
  text: string;
  onClose: () => void;
  onReply: () => void;
}) {
  const [more, setMore] = useState(false);
  const download = () => {
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${
      reportTitle(text)
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "") || "report"
    }.md`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };
  return (
    <Layer label="Summary" className="reader" onClose={onClose}>
      <article className="reader-sheet">
        <header>
          <button type="button" className="round" aria-label="Collapse" onClick={onClose}>
            <Icon name="back" />
          </button>
          <h2>Summary</h2>
          <button
            type="button"
            className="round"
            aria-label="More"
            aria-haspopup="true"
            aria-expanded={more}
            onClick={() => setMore((on) => !on)}
          >
            <Icon name="more" />
          </button>
          {more && (
            <fieldset className="menu" aria-label="Summary menu">
              <button type="button" className="item" onClick={onReply}>
                Reply
              </button>
              <button type="button" className="item" onClick={() => void copyText(text)}>
                Copy
              </button>
              <button type="button" className="item" onClick={download}>
                Download
              </button>
            </fieldset>
          )}
        </header>
        <div className="reader-body">
          <h1 className="reader-title">{reportTitle(text)}</h1>
          <Markdown text={withoutTitle(text)} />
        </div>
      </article>
    </Layer>
  );
}

/** An image large and centered: × at the left, its name on top, a white Download pill at the right. */
export function Lightbox({
  name,
  src,
  onDownload,
  onClose,
}: {
  name: string;
  src: string;
  onDownload: () => void;
  onClose: () => void;
}) {
  return (
    <Layer label="Image" className="lightbox" onClose={onClose}>
      <header>
        <button type="button" className="round" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
        <span className="file-title">{name}</span>
        <button type="button" className="white-pill" onClick={onDownload}>
          Download
        </button>
      </header>
      <img src={src} alt={name} />
    </Layer>
  );
}

/** A reply's words: text bubbles, tables as their own cards, or a report card when it is long. */
export function ReplyBody({
  text,
  live = false,
  onMenu,
  onOpen,
}: {
  text: string;
  live?: boolean;
  onMenu: (target: MenuTarget) => void;
  onOpen: (text: string) => void;
}) {
  if (!live && wordCount(text) > REPORT_WORDS)
    return <ReportCard text={text} onOpen={() => onOpen(text)} />;
  const parts = segments(text);
  return (
    <>
      {parts.map((part, i) => (
        <Bubble
          // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one reply only grow at the end
          key={i}
          side="left"
          text={part.text}
          card={part.kind === "table"}
          tail={part.kind === "text" && parts[i - 1]?.kind === "table" && wordCount(part.text) < 40}
          onMenu={onMenu}
        >
          <Markdown text={part.text} />
        </Bubble>
      ))}
    </>
  );
}
