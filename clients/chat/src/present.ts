/**
 * How the chat presents what Enzo made (spec §10.3, ADR 0042): citations, cards, the Library
 * and documents the user drops in. Shared by the web app and the terminal.
 */
import type { Card, LibraryItem, LibraryKind, Source } from "@enzo/sdk";
import { fileSize } from "./chat.ts";

/** An address as people say it: `https://www.bbc.com/news/` is `bbc.com/news` (as the gateway). */
export function pageName(url: string): string {
  const rest = (url.split("://", 2)[1] ?? url).split("#")[0]?.split("?")[0] ?? "";
  const name = rest.replace(/^www\./, "").replace(/\/+$/, "");
  return name.length <= 60 ? name : `${name.slice(0, 59).trimEnd()}…`;
}

/**
 * A link is a citation when its words are its own address as people say it (what the gateway
 * hands the brain to cite: `[bbc.com/news/x](https://www.bbc.com/news/x)`), or its site.
 */
export function isCitation(label: string, href: string): boolean {
  if (!/^https?:\/\//i.test(href)) return false;
  const name = pageName(href);
  const words = label.trim().replace(/\(/g, "[").replace(/\)/g, "]");
  const site = name.split("/")[0];
  return (
    label.trim() === name ||
    words === name.replace(/\(/g, "[").replace(/\)/g, "]") ||
    label.trim() === site
  );
}

const CITATIONS = /([ \t]*)((?:\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)[ \t]*)+)([.,;:!?]+)(?=\s|$)/g;
const LINK = /\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g;

/**
 * Punctuation goes before a citation (spec §10.3): `costs £30 [argos.co.uk/k](…).` reads
 * `costs £30. [argos.co.uk/k](…)`. Only citations move; an ordinary link in a sentence and
 * anything in code stay as written.
 */
export function placeCitations(text: string): string {
  return text
    .split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/)
    .map((piece, i) =>
      i % 2 === 1
        ? piece
        : piece.replace(CITATIONS, (whole, _space: string, links: string, mark: string) => {
            const all = [...links.matchAll(LINK)];
            if (
              all.length === 0 ||
              !all.every(([, label, href]) => isCitation(label ?? "", href ?? ""))
            )
              return whole;
            return `${mark} ${links.trim()}`;
          }),
    )
    .join("");
}

/** One line of a card drawn as text (the terminal). */
export interface CardLine {
  text: string;
  tone: "title" | "item" | "detail" | "link";
  /** For a link line: where it goes. */
  href?: string;
}

const CARD_MARK: Record<Card["kind"], string> = {
  options: "Options",
  list: "List",
  agenda: "Agenda",
  products: "Products",
  event: "Event",
  trips: "Trips",
  links: "Links",
};

/** A trip's leg in one line: "07:27 JFK → 12:37 CUN". */
export function tripLeg(item: Card["items"][number]): string {
  return `${item.depart ?? ""} ${item.origin ?? ""} → ${item.arrive ?? ""} ${item.destination ?? ""}`
    .replace(/\s+/g, " ")
    .trim();
}

/** A card as lines of text: its title, then each item; a source on its own line (#36). */
export function cardLines(card: Card): CardLine[] {
  const lines: CardLine[] = [{ text: `${CARD_MARK[card.kind]}: ${card.title}`, tone: "title" }];
  card.items.forEach((item, i) => {
    const lead =
      card.kind === "agenda" || card.kind === "event"
        ? `${item.when ?? ""}  `
        : card.kind === "list" || card.kind === "links"
          ? "• "
          : `${i + 1}. `;
    const trip = card.kind === "trips" ? [tripLeg(item), item.duration, item.stops] : [];
    const extras = [...trip, item.where, item.price, item.note].filter(Boolean).join(" · ");
    lines.push({ text: `${lead}${item.title}${extras ? ` · ${extras}` : ""}`, tone: "item" });
    if (item.detail) lines.push({ text: `   ${item.detail}`, tone: "detail" });
    if (item.source)
      lines.push({
        text: `   ${item.site ?? pageName(item.source)}`,
        tone: "link",
        href: item.source,
      });
  });
  return lines;
}

/** What picking an option says, put in the composer for the user to send. */
/**
 * The line under a reply whose prices nothing Enzo read holds (spec §14, ADR 0079): the brain
 * may have recalled them, and a price is acted on.
 */
/**
 * A reply's sources by service, in the order each service first appears (ADR 0080): each app
 * names the service ("Google Maps", as written) and then links each title.
 */
export function sourcesByService(sources: readonly Source[]): [string, Source[]][] {
  const groups = new Map<string, Source[]>();
  for (const s of sources) groups.set(s.service, [...(groups.get(s.service) ?? []), s]);
  return [...groups];
}

export function uncheckedWords(prices: readonly string[]): string {
  return `Not checked live: ${prices.join(", ")}. Ask Enzo to check before you rely on ${
    prices.length === 1 ? "it" : "them"
  }.`;
}

export function choiceText(card: Card, index: number): string {
  const item = card.items[index];
  if (!item) return "";
  const leg = card.kind === "trips" ? `, ${tripLeg(item)}` : "";
  return `I'll go with ${index + 1}: ${item.title}${leg}`;
}

/** Each kind of thing the Library holds, in words. */
export const KIND_WORDS: Record<LibraryKind, string> = {
  document: "Document",
  sheet: "Sheet",
  deck: "Deck",
  web_page: "Web page",
  other: "File",
};

/** Where a Library item came from: "Made in “Trip plan”, 2 Dec" or "Kept by you, 2 Dec". */
export function libraryOrigin(item: LibraryItem): string {
  const day = new Date(item.updated_at).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
  });
  if (item.origin === "marked") return `Kept by you, ${day}`;
  return item.chat ? `Made in “${item.chat}”, ${day}` : `Made by Enzo, ${day}`;
}

/** One line for an item: its kind and size. */
export function libraryFacts(item: LibraryItem): string {
  return `${KIND_WORDS[item.kind]} · ${fileSize(item.bytes)}`;
}

/** Recordings a user can drop in to turn into a transcript (the gateway's list, ADR 0078). */
export const RECORDING_EXTENSIONS = [
  ".aac",
  ".flac",
  ".m4a",
  ".mp3",
  ".mp4",
  ".mpeg",
  ".mpga",
  ".ogg",
  ".opus",
  ".wav",
  ".webm",
] as const;

/** Documents a user can drop in for Enzo to read, and recordings (the gateway's list). */
export const DOCUMENT_EXTENSIONS = [
  ".pdf",
  ".docx",
  ".pptx",
  ".md",
  ".markdown",
  ".txt",
  ".csv",
  ".tsv",
  ".html",
  ".htm",
  ...RECORDING_EXTENSIONS,
] as const;

export function isDocument(name: string): boolean {
  const lower = name.toLowerCase();
  return DOCUMENT_EXTENSIONS.some((ext) => lower.endsWith(ext));
}

/**
 * The message with the documents the user dropped in named at its end, so Enzo knows to read
 * them: "Attached: Documents/lease.pdf".
 */
export function withAttached(text: string, files: readonly { path: string }[]): string {
  if (files.length === 0) return text;
  const line = `Attached: ${files.map((f) => f.path).join(", ")}`;
  return text.trim() ? `${text.trim()}\n\n${line}` : line;
}

/** An approval's detail holds a unified diff (a change to a file, a commit: ADR 0041). */
export function isDiff(text: string): boolean {
  return /^(--- |\+\+\+ |@@ )/m.test(text) && /^@@ /m.test(text);
}

/** What one line of a diff is, for its color: an added or removed line, a hunk header, a file
 * name, or context. */
export type DiffLine = "added" | "removed" | "hunk" | "file" | "context";

export function diffLine(line: string): DiffLine {
  if (line.startsWith("+++") || line.startsWith("---")) return "file";
  if (line.startsWith("+")) return "added";
  if (line.startsWith("-")) return "removed";
  if (line.startsWith("@@")) return "hunk";
  return "context";
}

/** Dollars as people read them: "$2.00", "$0.053". */
export function dollarWords(usd: number): string {
  if (usd >= 1 || usd === 0) return `$${usd.toFixed(2)}`;
  const words = usd.toFixed(3);
  return `$${words.endsWith("0") ? words.slice(0, -1) : words}`;
}

/** A new daily limit for images and videos asks first when it lets Enzo spend more (ADR 0045):
 * a higher limit, or none at all (null). Lowering it runs at once. */
export function limitAsks(current: number | null, next: number | null): boolean {
  if (current === null) return false;
  return next === null || next > current;
}

/** The gateway's reason for a refusal, without the request plumbing around it
 * ("/projects failed: HTTP 422: Enzo never works in your home folder" → the reason). */
export function reasonOf(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  // No reason from the gateway, only the request and its code: say what the code means.
  const bare = /^\S+ failed: HTTP (\d+)$/.exec(text);
  if (bare) return codeWords(Number(bare[1]));
  return text.replace(/^.*?HTTP \d+: /, "");
}

/** What an HTTP code with no reason means to the user. */
function codeWords(code: number): string {
  if (code === 502 || code === 503 || code === 504)
    return "Enzo isn't answering right now. Try again in a minute.";
  if (code === 401) return "You're signed out. Run enzo web to sign in again.";
  if (code >= 500) return "Enzo hit an error. Try again.";
  return `Something went wrong (error ${code}). Try again.`;
}

/** After connecting a service Enzo offers, in one press: what it can do now. */
export function connectedWords(
  c: { label: string; tools: { changes: boolean }[] },
  note?: string | null,
): string {
  const has = `Connected ${c.label}: ${toolsWord(c.tools.length)}.`;
  if (note) return `${has} ${note}`; // "Enzo can only read here…"
  return `${has} Anything that changes something asks you first.`;
}

/** After removing a connector: what is gone, and what only its own service can end. */
export function removedWords(c: { label: string; has_key: boolean; sign_in: boolean }): string {
  if (c.sign_in) {
    return `Removed ${c.label} and its sign-in from this computer. To end Enzo's access there too, remove Enzo in ${c.label}'s own settings.`;
  }
  return `Removed ${c.label}: its tools${c.has_key ? " and its key" : ""} are gone.`;
}

/** "1 tool", "3 tools". */
export const toolsWord = (n: number) => `${n} tool${n === 1 ? "" : "s"}`;

/** What a connector offers, before the user decides (ADR 0062): reads run, changes ask first.
 * "Notes offers 3 tools: 2 only read, 1 changes things (Enzo asks you before using it)." */
export function offerWords(p: {
  label: string;
  tools: { changes: boolean }[];
  note?: string | null;
}): string {
  const all = p.tools.length;
  const changes = p.tools.filter((t) => t.changes).length;
  const reads = all - changes;
  const asks =
    changes === 0 ? "" : ` (Enzo asks you before using ${changes === 1 ? "it" : "each"})`;
  return `${p.label} offers ${toolsWord(all)}: ${reads} only ${reads === 1 ? "reads" : "read"}, ${changes} ${changes === 1 ? "changes" : "change"} things${asks}.${p.note ? ` ${p.note}` : ""}`;
}
