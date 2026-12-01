import type { Card, LibraryItem } from "@enzo/sdk";
import { describe, expect, it } from "vitest";
import {
  cardLines,
  choiceText,
  isCitation,
  isDocument,
  libraryFacts,
  libraryOrigin,
  pageName,
  placeCitations,
  withAttached,
} from "./present.ts";

const CITE = "[bbc.com/news/x](https://www.bbc.com/news/x)";

describe("citations (spec §10.3)", () => {
  it("names a page the way the gateway does", () => {
    expect(pageName("https://www.bbc.com/news/x?a=1#b")).toBe("bbc.com/news/x");
    expect(pageName("https://example.com/")).toBe("example.com");
  });

  it("knows a citation from an ordinary link", () => {
    expect(isCitation("bbc.com/news/x", "https://www.bbc.com/news/x")).toBe(true);
    expect(isCitation("bbc.com", "https://www.bbc.com/news/x")).toBe(true);
    expect(isCitation("the docs", "https://www.bbc.com/news/x")).toBe(false);
    expect(isCitation("bbc.com/news/x", "javascript:alert(1)")).toBe(false);
  });

  it("puts punctuation before a citation, never before an ordinary link", () => {
    expect(placeCitations(`Prices rose ${CITE}.`)).toBe(`Prices rose. ${CITE}`);
    expect(placeCitations(`Prices rose ${CITE} [x.org](https://x.org),`)).toBe(
      `Prices rose, ${CITE} [x.org](https://x.org)`,
    );
    expect(placeCitations(`Prices rose. ${CITE}`)).toBe(`Prices rose. ${CITE}`);
    expect(placeCitations("Read [the docs](https://x.org/a).")).toBe(
      "Read [the docs](https://x.org/a).",
    );
    // Code stays exactly as written.
    expect(placeCitations(`\`${CITE}.\``)).toBe(`\`${CITE}.\``);
    expect(placeCitations(`\`\`\`\n${CITE}.\n\`\`\``)).toBe(`\`\`\`\n${CITE}.\n\`\`\``);
  });
});

const KETTLES: Card = {
  kind: "products",
  title: "Kettles under £40",
  items: [
    {
      title: "Steel kettle",
      price: "£29.99",
      note: "Best value",
      source: "https://www.argos.co.uk/p/1",
      site: "argos.co.uk/p/1",
      detail: "1.7 litres",
    },
    { title: "Glass kettle", price: "£35", source: "https://shop.example/g", site: null },
  ],
};

describe("cards as text (the terminal)", () => {
  it("draws a title, numbered items, details and each source on its own line", () => {
    expect(cardLines(KETTLES)).toEqual([
      { text: "Products: Kettles under £40", tone: "title" },
      { text: "1. Steel kettle · £29.99 · Best value", tone: "item" },
      { text: "   1.7 litres", tone: "detail" },
      { text: "   argos.co.uk/p/1", tone: "link", href: "https://www.argos.co.uk/p/1" },
      { text: "2. Glass kettle · £35", tone: "item" },
      { text: "   shop.example/g", tone: "link", href: "https://shop.example/g" },
    ]);
  });

  it("leads an agenda with times and a list with bullets", () => {
    const agenda = cardLines({
      kind: "agenda",
      title: "Tuesday",
      items: [{ title: "Dentist", when: "09:00", where: "High St" }],
    });
    expect(agenda[1]?.text).toBe("09:00  Dentist · High St");
    const list = cardLines({ kind: "list", title: "Pack", items: [{ title: "Passport" }] });
    expect(list[1]?.text).toBe("• Passport");
  });

  it("words a picked option for the composer", () => {
    expect(choiceText(KETTLES, 1)).toBe("I'll go with 2: Glass kettle");
    expect(choiceText(KETTLES, 5)).toBe("");
  });
});

const ITEM: LibraryItem = {
  id: 1,
  path: "trip/budget.csv",
  title: "budget.csv",
  kind: "sheet",
  origin: "delivered",
  conversation_id: "c",
  chat: "Lisbon trip",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-02T10:00:00Z",
  location: "~/Enzo/trip/budget.csv",
  bytes: 2048,
  media_type: "text/csv",
};

describe("the Library", () => {
  it("says what an item is and where it came from", () => {
    expect(libraryFacts(ITEM)).toBe("Sheet · 2.0 KB");
    expect(libraryOrigin(ITEM)).toBe("Made in “Lisbon trip”, 2 Dec");
    expect(libraryOrigin({ ...ITEM, origin: "marked" })).toBe("Kept by you, 2 Dec");
    expect(libraryOrigin({ ...ITEM, chat: null })).toBe("Made by Enzo, 2 Dec");
  });
});

describe("documents the user drops in", () => {
  it("knows a document by its name", () => {
    expect(isDocument("Lease.PDF")).toBe(true);
    expect(isDocument("notes.docx")).toBe(true);
    expect(isDocument("photo.png")).toBe(false);
  });

  it("names them at the end of the message", () => {
    const f = {
      path: "Documents/lease.pdf",
      name: "lease.pdf",
      location: "~/Enzo/Documents/lease.pdf",
      bytes: 1,
      media_type: "application/pdf",
    };
    expect(withAttached("What is the rent?", [f])).toBe(
      "What is the rent?\n\nAttached: Documents/lease.pdf",
    );
    expect(withAttached("", [f])).toBe("Attached: Documents/lease.pdf");
    expect(withAttached("hi", [])).toBe("hi");
  });
});
