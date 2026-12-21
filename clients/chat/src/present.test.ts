import type { Card, LibraryItem } from "@enzo/sdk";
import { describe, expect, it } from "vitest";
import {
  cardLines,
  choiceText,
  diffLine,
  dollarWords,
  isCitation,
  isDiff,
  isDocument,
  libraryFacts,
  libraryOrigin,
  limitAsks,
  offerWords,
  pageName,
  placeCitations,
  reasonOf,
  sourcesByService,
  toolsWord,
  uncheckedWords,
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

describe("prices nothing Enzo read (ADR 0079)", () => {
  it("are named under the reply, one or several", () => {
    expect(uncheckedWords(["£59"])).toBe(
      "Not checked live: £59. Ask Enzo to check before you rely on it.",
    );
    expect(uncheckedWords(["£59", "$12"])).toBe(
      "Not checked live: £59, $12. Ask Enzo to check before you rely on them.",
    );
  });
});

describe("sources of unkept results (ADR 0080)", () => {
  it("are grouped by service in the order each first appears", () => {
    const a = { service: "Google Maps", title: "A", url: "https://maps.google.com/a" };
    const b = { service: "Other", title: "B", url: "https://other.example/b" };
    const c = { service: "Google Maps", title: "C", url: "https://maps.google.com/c" };
    expect(sourcesByService([a, b, c])).toEqual([
      ["Google Maps", [a, c]],
      ["Other", [b]],
    ]);
  });
});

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

  it("writes an event, a trip and a link card as plain lines", () => {
    const event = cardLines({
      kind: "event",
      title: "Dinner",
      items: [
        { title: "Dinner with Sam", when: "Fri 19:00", date: "2026-12-18", where: "Left Bank" },
      ],
    });
    expect(event[1]?.text).toBe("Fri 19:00  Dinner with Sam · Left Bank");
    const trip = {
      kind: "trips" as const,
      title: "New York to Cancun",
      items: [
        {
          title: "American",
          depart: "07:27",
          arrive: "12:37",
          origin: "JFK",
          destination: "CUN",
          duration: "6h 10m",
          stops: "1 stop, MIA",
          price: "$598",
        },
      ],
    };
    expect(cardLines(trip)[1]?.text).toBe(
      "1. American · 07:27 JFK → 12:37 CUN · 6h 10m · 1 stop, MIA · $598",
    );
    expect(choiceText(trip, 0)).toBe("I'll go with 1: American, 07:27 JFK → 12:37 CUN");
    const links = cardLines({
      kind: "links",
      title: "Read",
      items: [{ title: "Visa rules", source: "https://www.gob.mx/visa", site: "gob.mx/visa" }],
    });
    expect(links.map((l) => l.text)).toEqual(["Links: Read", "• Visa rules", "   gob.mx/visa"]);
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
    // A recording is dropped in to be turned into text (ADR 0078).
    expect(isDocument("Standup.M4A")).toBe(true);
    expect(isDocument("call.mp3")).toBe(true);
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

describe("approval details and limits", () => {
  it("reads a unified diff line by line", () => {
    const diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new\n same";
    expect(isDiff(diff)).toBe(true);
    expect(isDiff("Folder: /home/me/app\n- not a diff")).toBe(false);
    expect(diff.split("\n").map(diffLine)).toEqual([
      "file",
      "file",
      "hunk",
      "removed",
      "added",
      "context",
    ]);
  });

  it("asks before a limit lets Enzo spend more, never before it spends less", () => {
    expect(limitAsks(2, 5)).toBe(true);
    expect(limitAsks(2, null)).toBe(true);
    expect(limitAsks(2, 1)).toBe(false);
    expect(limitAsks(2, 2)).toBe(false);
    expect(limitAsks(null, 3)).toBe(false);
    expect(limitAsks(null, null)).toBe(false);
  });

  it("keeps the gateway's reason and drops the request around it", () => {
    expect(reasonOf(new Error("/projects failed: HTTP 422: Not your home folder."))).toBe(
      "Not your home folder.",
    );
    expect(reasonOf("offline")).toBe("offline");
    expect(reasonOf(new Error("/home?timezone=UTC failed: HTTP 502"))).toBe(
      "Enzo isn't answering right now. Try again in a minute.",
    );
    expect(reasonOf(new Error("/brains failed: HTTP 500"))).toBe("Enzo hit an error. Try again.");
    expect(reasonOf(new Error("/brains failed: HTTP 401"))).toBe(
      "You're signed out. Run enzo web to sign in again.",
    );
    expect(reasonOf(new Error("/brains failed: HTTP 418"))).toBe(
      "Something went wrong (error 418). Try again.",
    );
    expect(dollarWords(0.053)).toBe("$0.053");
    expect(dollarWords(2)).toBe("$2.00");
  });

  it("says what a connector offers in words that agree with the numbers (ADR 0062)", () => {
    const tools = (...changes: boolean[]) => changes.map((c) => ({ changes: c }));
    expect(offerWords({ label: "Notes", tools: tools(false, false, true) })).toBe(
      "Notes offers 3 tools: 2 only read, 1 changes things (Enzo asks you before using it).",
    );
    expect(offerWords({ label: "Notes", tools: tools(false, true) })).toBe(
      "Notes offers 2 tools: 1 only reads, 1 changes things (Enzo asks you before using it).",
    );
    expect(offerWords({ label: "Shop", tools: tools(true, true) })).toBe(
      "Shop offers 2 tools: 0 only read, 2 change things (Enzo asks you before using each).",
    );
    expect(offerWords({ label: "Wiki", tools: tools(false) })).toBe(
      "Wiki offers 1 tool: 1 only reads, 0 change things.",
    );
    expect([toolsWord(1), toolsWord(0), toolsWord(3)]).toEqual(["1 tool", "0 tools", "3 tools"]);
  });
});
